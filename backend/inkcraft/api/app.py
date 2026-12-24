"""FastAPI application factory with lifespan, CORS, error envelopes, and SPA static serving."""

from __future__ import annotations

from contextlib import AsyncExitStack, asynccontextmanager
import logging
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from inkcraft import CONTRACT_VERSION, __version__
from inkcraft.api.origin_guard import LOOPBACK_ORIGIN_REGEX, OriginGuardMiddleware
from inkcraft.api.routes import (
    alignment,
    ai_writing,
    backgrounds,
    backup,
    copybook,
    calibration,
    document_versions,
    documents,
    drawings,
    font_autofill,
    font_builder,
    font_supplement,
    form_fields,
    glyph_editor,
    glyphs,
    handoff,
    handwriting,
    health,
    jobs,
    layouts,
    machine,
    phone,
    queue,
    photo_text,
    storage,
    tasks,
    updates,
    writers,
)
from inkcraft.api.responses import ApiErrorEnvelope
from inkcraft.api.state import ApiError, AppContext
from inkcraft.api.ws import router as ws_router
from inkcraft.config import Settings
from inkcraft.gcode.optimizer import WorkspaceBoundsError
from inkcraft.grbl.controller import MachineStateError
from inkcraft.machine.alignment import AlignmentError

logger = logging.getLogger(__name__)


def _error_response(
    status_code: int,
    code: str,
    message: str,
    details: dict | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details,
            }
        },
    )


_LOOPBACK_BINDS = frozenset({"127.0.0.1", "localhost", "::1"})


class _McpEndpoint:
    """Forwards ``/mcp`` to the handler that lives for one application lifespan."""

    handler: ASGIApp | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        app = self.handler or _error_response(503, "MCP_UNAVAILABLE", "MCP 服务未启用")
        await app(scope, receive, send)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the InkCraft FastAPI application."""
    cfg = settings or Settings.from_env()
    mcp_endpoint = _McpEndpoint()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        ctx = AppContext(cfg)
        app.state.ctx = ctx
        app.state.settings = ctx.settings
        app.state.db = ctx.db
        app.state.event_bus = ctx.event_bus
        app.state.tasks = ctx.tasks
        app.state.writers = ctx.writers
        app.state.machine = ctx.machine
        ctx.startup()
        try:
            async with AsyncExitStack() as stack:
                if cfg.mcp_enabled:
                    try:
                        from inkcraft.mcp_server.http import mcp_http_app
                    except ImportError as exc:  # environment installed before MCP support
                        logger.warning("MCP disabled, reinstall the backend dependencies: %s", exc)
                    else:
                        mcp_endpoint.handler = await stack.enter_async_context(
                            mcp_http_app(
                                app,
                                allowed_origins=cfg.allowed_origins,
                                allow_local_files=cfg.host in _LOOPBACK_BINDS,
                            )
                        )
                yield
        finally:
            mcp_endpoint.handler = None
            ctx.shutdown()

    app = FastAPI(
        title="InkCraft API",
        version=__version__,
        description=f"Standalone AI Multi-Writer Handwriting & GRBL Writing Arm Host System (Contract v{CONTRACT_VERSION})",
        lifespan=lifespan,
        responses={"4XX": {"model": ApiErrorEnvelope, "description": "Request rejected"}},
    )

    app.add_middleware(OriginGuardMiddleware, allowed_origins=cfg.allowed_origins)
    # CORS for local browser dev (Vite dev server & direct localhost)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.allowed_origins),
        allow_origin_regex=LOOPBACK_ORIGIN_REGEX,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            "X-Page-Width-Mm",
            "X-Page-Height-Mm",
            "X-Bbox",
            "X-Stroke-Count",
            "X-Seg-Count",
            "X-Pen-Runs",
            "Content-Disposition",
        ],
    )

    # Global unified error envelope handlers
    @app.exception_handler(ApiError)
    async def _handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return _error_response(exc.status_code, exc.code, exc.message, exc.details)

    @app.exception_handler(WorkspaceBoundsError)
    async def _handle_bounds_error(
        _request: Request, exc: WorkspaceBoundsError
    ) -> JSONResponse:
        return _error_response(
            422,
            "OUT_OF_BOUNDS",
            str(exc),
            {"violations": exc.violations},
        )

    @app.exception_handler(AlignmentError)
    async def _handle_alignment_error(_request: Request, exc: AlignmentError) -> JSONResponse:
        return _error_response(422, "ALIGNMENT_UNUSABLE", str(exc))

    @app.exception_handler(MachineStateError)
    async def _handle_machine_state_error(
        _request: Request, exc: MachineStateError
    ) -> JSONResponse:
        return _error_response(409, "INVALID_MACHINE_STATE", str(exc))

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return _error_response(
            422,
            "VALIDATION_ERROR",
            "请求参数校验失败",
            # Without the rejected input: it can hold an API key or a whole manuscript
            {"errors": [{k: e[k] for k in ("type", "loc", "msg") if k in e} for e in exc.errors()]},
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_error(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return _error_response(
            exc.status_code,
            f"HTTP_{exc.status_code}",
            str(exc.detail),
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server exception: %s", exc)
        return _error_response(500, "INTERNAL_ERROR", str(exc))

    # Mount REST v1 routers
    api_prefix = "/api/v1"
    app.include_router(health.router, prefix=api_prefix, tags=["system"])
    app.include_router(tasks.router, prefix=api_prefix, tags=["tasks"])
    app.include_router(writers.router, prefix=api_prefix, tags=["writers"])
    app.include_router(glyphs.router, prefix=api_prefix, tags=["writers"])
    app.include_router(glyph_editor.router, prefix=api_prefix, tags=["writers"])
    app.include_router(font_builder.router, prefix=api_prefix, tags=["font-builder"])
    app.include_router(font_supplement.router, prefix=api_prefix, tags=["font-supplement"])
    app.include_router(font_autofill.router, prefix=api_prefix, tags=["font-autofill"])
    app.include_router(handwriting.router, prefix=api_prefix, tags=["handwriting"])
    app.include_router(drawings.router, prefix=api_prefix, tags=["drawings"])
    app.include_router(copybook.router, prefix=api_prefix, tags=["copybook"])
    app.include_router(backgrounds.router, prefix=api_prefix, tags=["backgrounds"])
    app.include_router(form_fields.router, prefix=api_prefix, tags=["backgrounds"])
    app.include_router(documents.router, prefix=api_prefix, tags=["documents"])
    app.include_router(document_versions.router, prefix=api_prefix, tags=["documents"])
    app.include_router(photo_text.router, prefix=api_prefix, tags=["documents"])
    app.include_router(layouts.router, prefix=api_prefix, tags=["layouts"])
    app.include_router(machine.router, prefix=api_prefix, tags=["machine"])
    app.include_router(alignment.router, prefix=api_prefix, tags=["machine"])
    app.include_router(calibration.router, prefix=api_prefix, tags=["machine"])
    app.include_router(jobs.router, prefix=api_prefix, tags=["jobs"])
    app.include_router(queue.router, prefix=api_prefix, tags=["queue"])
    app.include_router(handoff.router, prefix=api_prefix, tags=["handoff"])
    app.include_router(phone.router, prefix=api_prefix, tags=["phone"])
    app.include_router(storage.router, prefix=api_prefix, tags=["storage"])
    app.include_router(updates.router, prefix=api_prefix, tags=["updates"])
    app.include_router(backup.router, prefix=api_prefix, tags=["backup"])
    app.include_router(ai_writing.router, prefix=api_prefix, tags=["ai-writing"])

    # MCP tools for AI assistants (a protocol of its own, so not part of the OpenAPI contract)
    app.router.routes.append(Route("/mcp", endpoint=mcp_endpoint, include_in_schema=False))

    # Mount WebSocket endpoint
    app.include_router(ws_router)

    # Serve built frontend SPA when frontend/dist exists
    dist_dir = cfg.FRONTEND_DIST_DIR
    if dist_dir.is_dir() and (dist_dir / "index.html").is_file():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def _serve_spa(full_path: str):
            if full_path.startswith("api/") or full_path.startswith("ws/"):
                return _error_response(404, "NOT_FOUND", f"Route '/{full_path}' not found")
            dist_root = dist_dir.resolve()
            candidate = (dist_root / full_path).resolve()
            if (
                full_path
                and candidate.is_file()
                and candidate.is_relative_to(dist_root)
            ):
                return FileResponse(candidate)
            return FileResponse(dist_dir / "index.html")

    return app

"""System health and GPU availability endpoint."""

from __future__ import annotations

import platform
import shutil
import subprocess
import time
from typing import Any

from fastapi import APIRouter, Request

from inkcraft import CONTRACT_VERSION, __version__
from inkcraft.api.responses import HealthResponse, UsageResponse
from inkcraft.api.routes.backgrounds import has_uploaded_backgrounds
from inkcraft.api.state import AppContext
from inkcraft.writers.registry import is_demo_writer

router = APIRouter()

_GPU_CACHE: tuple[float, dict[str, Any]] | None = None


def _probe_gpu() -> dict[str, Any]:
    global _GPU_CACHE
    now = time.monotonic()
    if _GPU_CACHE is not None and (now - _GPU_CACHE[0]) < 30.0:
        return _GPU_CACHE[1]

    info: dict[str, Any] = {"available": False, "name": None, "vram_free_mb": None}
    nvsmi = shutil.which("nvidia-smi")
    if nvsmi:
        try:
            proc = subprocess.run(
                [nvsmi, "--query-gpu=name,memory.free", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                line = proc.stdout.strip().splitlines()[0]
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 2:
                    info = {
                        "available": True,
                        "name": parts[0],
                        "vram_free_mb": int(float(parts[1])),
                    }
        except Exception:
            pass

    _GPU_CACHE = (now, info)
    return info


@router.get("/health", responses={200: {"model": HealthResponse}})
def get_health() -> dict[str, Any]:
    # Not async: nvidia-smi and the Windows version lookup can block, and the E-STOP must not wait
    return {
        "status": "ok",
        "version": __version__,
        "contract_version": CONTRACT_VERSION,
        "gpu": _probe_gpu(),
        "os": f"{platform.system()} {platform.release()} ({platform.version()}) {platform.machine()}",
        "python": platform.python_version(),
    }


@router.get("/usage", responses={200: {"model": UsageResponse}})
def get_usage(request: Request) -> dict[str, Any]:
    """Whether this installation holds anything of the user's, so that only new users see the guide."""
    ctx: AppContext = request.app.state.ctx
    return {
        "has_data": any(row["doc_id"] != "doc_demo" for row in ctx.db.list_documents())
        or ctx.db.get_latest_job_id() is not None
        or any(not is_demo_writer(meta) for meta in ctx.writers.list_writers())
        or bool(ctx.presets.list_user())
        or has_uploaded_backgrounds(ctx)
    }

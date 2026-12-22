"""MCP tools, implemented as a thin client of the REST API.

Nothing here can start a job or move the machine. An assistant hands a finished layout to the
workbench, where a person who can see the paper and the pen checks it and starts writing. The only
machine controls are the ones that stop it: pause and E-Stop.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
import time
from typing import Annotated, Any, Literal

import httpx2
from mcp.server import MCPServer
from mcp.server.mcpserver import Image
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from inkcraft import __version__
from inkcraft.mcp_server.render import render_page_png

IMPORT_EXTENSIONS = (".docx", ".pdf", ".txt", ".md")
_MAX_IMPORT_BYTES = 100 * 1024 * 1024
# Clients commonly give up on a tool call after 60 s.
_TASK_WAIT_S = 45.0
_TASK_POLL_S = 0.15

_PAGE_SIZES_MM = {"A4": (210.0, 297.0), "A5": (148.0, 210.0), "B5": (176.0, 250.0), "Letter": (215.9, 279.4)}

_INSTRUCTIONS = """\
墨迹工坊（InkCraft）把文稿排版成手写笔迹，再由写字机写到纸上。
常用流程：create_document 或 import_document → compose_layout → preview_page 检查 → send_to_workbench 交给用户。
你不能启动书写，也不能移动写字机：用户在工作台核对纸张和笔之后自己点「开始书写」。
页码从 1 开始。只有用户要求停下，或情况明显危险时，才调用 pause_writing 或 emergency_stop。
"""

_READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
_CREATE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
_OVERWRITE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)

# Identifiers become URL path segments, so they must not be able to name another endpoint.
_ID_PATTERN = r"^[A-Za-z0-9_-]+$"
DocId = Annotated[str, Field(description="文稿标识，形如 doc_xxx", pattern=_ID_PATTERN)]
LayoutId = Annotated[str, Field(description="排版标识，形如 ly_xxx", pattern=_ID_PATTERN)]
TaskId = Annotated[str, Field(description="任务标识，形如 tsk_xxx", pattern=_ID_PATTERN)]


class _Api:
    """REST calls whose failures reach the assistant as readable tool errors."""

    def __init__(self, client: httpx2.AsyncClient) -> None:
        self._client = client

    async def __call__(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = await self._client.request(method, f"/api/v1{path}", **kwargs)
        except httpx2.TransportError as exc:
            raise ToolError("连接不到墨迹工坊，请先启动它（python -m inkcraft）") from exc
        if response.is_success:
            return response.json()
        try:
            message = response.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = f"HTTP {response.status_code}"
        raise ToolError(message)


def _read_import_file(raw_path: str) -> tuple[str, bytes]:
    # Opening a UNC path would send the user's Windows credentials to that server.
    if raw_path.startswith(("\\\\", "//")):
        raise ToolError("不支持网络路径，请先把文件复制到本机")
    path = Path(raw_path).expanduser()
    if path.suffix.lower() not in IMPORT_EXTENSIONS:
        raise ToolError("仅支持 .docx / .pdf / .txt / .md 文件")
    if not path.is_absolute():
        raise ToolError("请提供文件的绝对路径")
    try:
        if not path.is_file():
            raise ToolError(f"找不到文件：{path}")
        if path.stat().st_size > _MAX_IMPORT_BYTES:
            raise ToolError("文件超过 100MB 限制")
        return path.name, path.read_bytes()
    except OSError as exc:
        raise ToolError(f"无法读取文件：{exc.strerror or exc}") from exc


def _layout_summary(layout: dict[str, Any]) -> dict[str, Any]:
    missing: dict[str, int] = {}
    pages = []
    for page in layout["pages"]:
        for glyph in page["missing_glyphs"]:
            missing[glyph["char"]] = missing.get(glyph["char"], 0) + 1
        pages.append(
            {
                "page": page["page_index"] + 1,
                "strokes": page["stats"]["stroke_count"],
                "estimated_minutes": round(page["stats"]["est_s"] / 60, 1),
            }
        )
    return {
        "state": "done",
        "layout_id": layout["layout_id"],
        "doc_id": layout["doc_id"],
        "writer_id": layout["writer_id"],
        "page_count": layout["page_count"],
        "pages": pages,
        "estimated_minutes": round(sum(p["stats"]["est_s"] for p in layout["pages"]) / 60, 1),
        # Characters the writer's font lacks; by default they are left blank on paper.
        "missing_characters": missing,
    }


def _apply_layout_options(
    config: dict[str, Any],
    *,
    mode: str | None,
    page_size: str | None,
    font_size_mm: float | None,
    line_spacing: float | None,
    neatness: float | None,
) -> None:
    if mode is not None:
        config["mode"] = mode
    if page_size is not None:
        width, height = _PAGE_SIZES_MM[page_size]
        config["page"].update(size=page_size, width_mm=width, height_mm=height, orientation="portrait")
    if neatness is not None:
        config["perturb"]["neatness"] = neatness

    text: dict[str, Any] = {}
    if font_size_mm is not None:
        text.update(font_size_mm=font_size_mm, auto_font_size=False)
    if line_spacing is not None:
        text.update(line_spacing=line_spacing, line_spacing_mm=None, lines_per_page=None)
    config["text"].update(text)
    # Presets may set the same values per page, which would win over the ones asked for.
    rules = config["page_rules"]
    for rule in (*(r for r in rules.values() if isinstance(r, dict) and "background_id" in r),
                 *rules["custom_pages"].values()):
        rule.update(dict.fromkeys(text))


def build_mcp_server(client: httpx2.AsyncClient, *, allow_local_files: bool) -> MCPServer:
    """Build the server; ``allow_local_files`` lets ``import_document`` read paths on this computer."""
    api = _Api(client)
    server = MCPServer("inkcraft", title="墨迹工坊 InkCraft", version=__version__, instructions=_INSTRUCTIONS)

    async def finish_task(task_id: str) -> dict[str, Any]:
        """Wait for a background task; one that outlasts the call is reported as still running."""
        deadline = time.monotonic() + _TASK_WAIT_S
        while True:
            task = await api("GET", f"/tasks/{task_id}")
            if task["state"] == "failed":
                raise ToolError(task.get("error") or task["message"] or "任务失败")
            if task["state"] == "done":
                result = task.get("result") or {}
                if "layout_id" in result:
                    return _layout_summary(await api("GET", f"/layouts/{result['layout_id']}"))
                return {"state": "done", **result}
            if time.monotonic() >= deadline:
                return {
                    "state": "running",
                    "task_id": task_id,
                    "progress_percent": task["pct"],
                    "message": "尚未完成，请稍后用 wait_for_task 继续等待",
                }
            await asyncio.sleep(_TASK_POLL_S)

    @server.tool(title="列出文稿", annotations=_READ)
    async def list_documents() -> list[dict[str, Any]]:
        """列出墨迹工坊里已有的文稿，最近的在前。"""
        docs = (await api("GET", "/documents"))["documents"]
        return [
            {key: doc[key] for key in ("doc_id", "filename", "file_type", "page_count", "status", "created_at")}
            for doc in docs
        ]

    @server.tool(title="读取文稿", annotations=_READ)
    async def read_document(doc_id: DocId) -> str:
        """以 Markdown 返回一份文稿的内容。"""
        return (await api("GET", f"/documents/{doc_id}/markdown"))["markdown"]

    @server.tool(title="新建文稿", annotations=_CREATE)
    async def create_document(
        title: Annotated[str, Field(description="标题；正文不以 # 标题开头时会写在正文上方", min_length=1, max_length=200)],
        markdown: Annotated[str, Field(description="正文。支持 # 标题、$行内公式$、$$独立公式$$ 和表格", min_length=1)],
    ) -> dict[str, Any]:
        """用文字新建一份文稿。"""
        doc = await api("POST", "/documents/text", json={"title": title, "text": markdown})
        return {"doc_id": doc["doc_id"], "status": doc["status"]}

    @server.tool(title="修改文稿", annotations=_OVERWRITE)
    async def update_document(
        doc_id: DocId,
        markdown: Annotated[str, Field(description="新的完整正文，会替换原有内容", min_length=1)],
    ) -> dict[str, Any]:
        """用新的 Markdown 替换一份文稿的全部内容。先用 read_document 读取原文，再在其基础上修改。"""
        doc = await api("PUT", f"/documents/{doc_id}/markdown", json={"markdown": markdown})
        return {"doc_id": doc["doc_id"], "status": "ready"}

    if allow_local_files:

        @server.tool(title="导入文件", annotations=_CREATE)
        async def import_document(
            path: Annotated[str, Field(description="本机文件的绝对路径（.docx / .pdf / .txt / .md）")],
            keep_original_positions: Annotated[
                bool, Field(description="PDF 需要按原位置套打（如填写印好的表格）时设为 true")
            ] = False,
        ) -> dict[str, Any]:
            """导入用户指定的本机文件。只导入用户明确提到的文件。"""
            name, data = await asyncio.to_thread(_read_import_file, path)
            created = await api(
                "POST",
                "/documents",
                files={"file": (name, data)},
                data={"mode_hint": "overlay" if keep_original_positions else "reflow"},
            )
            return {"doc_id": created["doc_id"], **await finish_task(created["task_id"])}

    @server.tool(title="列出书写者", annotations=_READ)
    async def list_writers() -> dict[str, Any]:
        """列出可用的书写者（笔迹字库）和当前选中的书写者。"""
        data = await api("GET", "/writers")
        return {
            "active_writer_id": data["active_writer_id"],
            "writers": [
                {key: w.get(key) for key in ("writer_id", "writer_name", "writer_alias")} for w in data["writers"]
            ],
        }

    @server.tool(title="列出版式", annotations=_READ)
    async def list_presets() -> list[dict[str, Any]]:
        """列出可用的版式预设，供 compose_layout 的 preset_id 使用。"""
        presets = (await api("GET", "/layout/presets"))["presets"]
        return [{key: p[key] for key in ("preset_id", "name", "description")} for p in presets]

    @server.tool(title="生成手写排版", annotations=_CREATE)
    async def compose_layout(
        doc_id: DocId,
        writer_id: Annotated[str | None, Field(description="书写者；不填则用当前选中的")] = None,
        preset_id: Annotated[str | None, Field(description="版式预设；不填则用默认版式")] = None,
        mode: Annotated[
            Literal["reflow", "overlay"] | None, Field(description="reflow 重新排版；overlay 按原 PDF 位置套打")
        ] = None,
        page_size: Annotated[Literal["A4", "A5", "B5", "Letter"] | None, Field(description="纸张大小（竖版）")] = None,
        font_size_mm: Annotated[float | None, Field(description="字高（毫米），常用 5–8", ge=1.5, le=40)] = None,
        line_spacing: Annotated[float | None, Field(description="行距倍数，常用 1.3–2", ge=0.5, le=8)] = None,
        neatness: Annotated[float | None, Field(description="工整程度，0 潦草，1 工整", ge=0, le=1)] = None,
    ) -> dict[str, Any]:
        """把文稿排版成手写笔迹，返回页数、预计书写时间和字库缺少的字。不会让写字机动作。"""
        if preset_id is None:
            config = (await api("GET", "/layout/defaults", params={"doc_id": doc_id}))["config"]
        else:
            presets = (await api("GET", "/layout/presets"))["presets"]
            config = next((p["config"] for p in presets if p["preset_id"] == preset_id), None)
            if config is None:
                raise ToolError(f"没有这个版式预设：{preset_id}，请用 list_presets 查看")
        _apply_layout_options(
            config,
            mode=mode,
            page_size=page_size,
            font_size_mm=font_size_mm,
            line_spacing=line_spacing,
            neatness=neatness,
        )
        created = await api("POST", "/layouts", json={"doc_id": doc_id, "writer_id": writer_id, "config": config})
        return await finish_task(created["task_id"])

    @server.tool(title="等待任务完成", annotations=_READ)
    async def wait_for_task(task_id: TaskId) -> dict[str, Any]:
        """继续等待一个返回了 state=running 的导入或排版任务。"""
        return await finish_task(task_id)

    @server.tool(title="预览排版页面", annotations=_READ)
    async def preview_page(
        layout_id: LayoutId,
        page: Annotated[int, Field(description="页码，从 1 开始", ge=1)] = 1,
    ) -> Image:
        """返回一页手写效果图，用来检查排版。灰框是字库缺少的字；不显示底稿和原 PDF。"""
        layout = await api("GET", f"/layouts/{layout_id}")
        if page > layout["page_count"]:
            raise ToolError(f"这份排版只有 {layout['page_count']} 页")
        paths = await api("GET", f"/layouts/{layout_id}/pages/{page - 1}/paths", params={"format": "json"})
        missing = [glyph["bbox_mm"] for glyph in layout["pages"][page - 1]["missing_glyphs"]]
        return Image(data=await asyncio.to_thread(render_page_png, paths, missing), format="png")

    @server.tool(title="送到工作台", annotations=_CREATE)
    async def send_to_workbench(
        layout_id: LayoutId,
        note: Annotated[str, Field(description="给用户的一句话说明", max_length=200)] = "",
    ) -> dict[str, Any]:
        """把排版交给用户。工作台会显示提示，用户打开核对后自己开始书写；这一步不会让写字机动作。"""
        await api("POST", "/handoff", json={"layout_id": layout_id, "note": note})
        return {"state": "waiting_for_user", "message": "已送到工作台，请用户打开核对，准备好纸笔后点「开始书写」"}

    @server.tool(title="查看写字机状态", annotations=_READ)
    async def get_machine_status() -> dict[str, Any]:
        """返回写字机的连接状态和当前书写进度。"""
        status = await api("GET", "/machine/status")
        job = (await api("GET", "/jobs/current"))["active"]
        return {
            "machine_state": status["machine_state"],
            "simulated": status["mock"],
            "pen": status["pen"],
            "alarm_code": status["alarm_code"],
            "job": job
            and {
                "job_state": job["job_state"],
                "layout_id": job["layout_id"],
                "current_page": job["current_page_index"] + 1,
                "pages": [index + 1 for index in job["page_indices"]],
                "duplex": job["duplex"],
                "progress": job["progress"],
            },
        }

    @server.tool(title="暂停书写", annotations=_CREATE)
    async def pause_writing() -> dict[str, Any]:
        """暂停正在进行的书写并抬笔。续写要由用户在工作台操作。"""
        job = (await api("GET", "/jobs/current"))["active"]
        if job is None:
            raise ToolError("当前没有正在进行的书写")
        return await api("POST", f"/jobs/{job['job_id']}/pause")

    @server.tool(title="急停", annotations=_OVERWRITE)
    async def emergency_stop() -> dict[str, Any]:
        """立即停止写字机并抬笔，当前作业会中断。用户要求急停或情况危险时使用；一般停顿请用 pause_writing。"""
        return await api("POST", "/machine/estop")

    return server

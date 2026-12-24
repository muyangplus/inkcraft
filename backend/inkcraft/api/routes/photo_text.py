"""Recognizing the text of a photo, for the user to correct before it becomes a manuscript.

Nothing is stored: neither the photo nor the text.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Request, UploadFile

from inkcraft.api.responses import PhotoTextResponse, PhotoTextStatusResponse
from inkcraft.api.state import ApiError, AppContext

router = APIRouter()

MAX_PHOTO_BYTES = 40 * 1024 * 1024


@router.get("/photo-text", responses={200: {"model": PhotoTextStatusResponse}})
async def get_photo_text_status() -> dict[str, Any]:
    from inkcraft.docparse.photo_text import is_photo_text_available

    return {"available": is_photo_text_available()}


@router.post("/photo-text", responses={200: {"model": PhotoTextResponse}})
async def recognize_photo_text(request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
    from inkcraft.docparse.photo_text import InvalidPhoto, PhotoTextUnavailable, recognize_photo

    ctx: AppContext = request.app.state.ctx
    data = await file.read()
    if not data:
        raise ApiError(400, "EMPTY_FILE", "照片内容为空")
    if len(data) > MAX_PHOTO_BYTES:
        raise ApiError(413, "FILE_TOO_LARGE", "照片超过 40MB 限制")
    try:
        result = await ctx.run_slow(recognize_photo, data)
    except InvalidPhoto as exc:
        raise ApiError(400, "INVALID_PHOTO", str(exc)) from exc
    except PhotoTextUnavailable as exc:
        raise ApiError(503, "OCR_UNAVAILABLE", "文字识别组件不可用，请按说明安装 ocr 可选组件后重启") from exc
    width, height = result.width, result.height
    return {
        "text": result.text,
        "lines": [
            {
                "text": line.text,
                "score": round(line.score, 3),
                "box": [
                    round(line.box[0] / width, 4),
                    round(line.box[1] / height, 4),
                    round(line.box[2] / width, 4),
                    round(line.box[3] / height, 4),
                ],
            }
            for line in result.lines
        ],
        "sideways": result.sideways,
    }

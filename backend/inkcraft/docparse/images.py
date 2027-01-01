"""Reading pictures the way viewers show them."""

from __future__ import annotations

from PIL import Image, ImageOps


def upright_rgb(image: Image.Image) -> Image.Image:
    """Turned as its orientation tag says, and on white paper where it is transparent."""
    upright = ImageOps.exif_transpose(image)
    if upright.mode in ("RGBA", "LA", "PA") or "transparency" in upright.info:
        rgba = upright.convert("RGBA")
        upright = Image.new("RGB", rgba.size, "white")
        upright.paste(rgba, mask=rgba.getchannel("A"))
    return upright.convert("RGB")


def upright_size(image: Image.Image) -> tuple[int, int]:
    """Width and height once it is turned as its orientation tag says."""
    width, height = image.size
    return (height, width) if image.getexif().get(0x0112, 1) in (5, 6, 7, 8) else (width, height)

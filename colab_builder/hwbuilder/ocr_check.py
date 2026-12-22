"""Offline single-glyph recognizer backing the readability gate (§16.5) of `qc_export`.

Uses the Chinese PP-OCR recognition model bundled in the `rapidocr-onnxruntime` wheel, so nothing is
downloaded and no scan leaves the machine. Install with the `ocr` extra; without it
`load_glyph_recognizer()` returns `None` and callers export without the readability check.
"""

from __future__ import annotations

from functools import lru_cache
import importlib.util
import logging
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)

_INPUT_SIZE = 48  # PP-OCR recognition models take 48 px high text lines
_TOP_K = 10

# Level-1 characters the bundled PP-OCRv4 model misreads even when drawn correctly (`一` as `I`, `工` as `H`):
# the standard MakeMeAHanzi glyph, or both of two styled variants of it, missed the top 3. A miss says
# nothing about these, so they are not judged. Re-measure when the model changes.
_UNRELIABLE_CHARS = frozenset(
    "一丁三世业丫二佯侩兰兴凹刁卜卫厩唁嚷墒壮屉山岿巡工当总恿抡抨捎掇掣揩搀摈撅撵攫敝"
    "旧晌晤曰枷梆榷橇毗氖氦沤泄滓狈狰瓤甭畦瘪皿瞥砒硷碉篙缮肄胯腆臼舀芦芯蓖蔫蕊螟衅讣"
    "诧谆谰跺踌蹿躇迸酗铡锨镣阂雹鸵"
)


def _bundled_model_path() -> Path | None:
    """Locate the recognition model without importing rapidocr (which would pull in OpenCV)."""
    try:
        spec = importlib.util.find_spec("rapidocr_onnxruntime")
    except (ImportError, ValueError):
        return None
    for root in (spec.submodule_search_locations or []) if spec is not None else []:
        found = sorted((Path(root) / "models").glob("*rec*.onnx"))
        if found:
            return found[0]
    return None


def _is_gb2312_level1(char: str) -> bool:
    try:
        raw = char.encode("gb2312")
    except UnicodeEncodeError:
        return False
    return len(raw) == 2 and 0xB0 <= raw[0] <= 0xD7


def is_ocr_available() -> bool:
    """Whether the optional recognizer dependencies are installed."""
    return importlib.util.find_spec("onnxruntime") is not None and _bundled_model_path() is not None


class GlyphRecognizer:
    """`OcrHook` returning the most likely characters for one rendered glyph bitmap."""

    def __init__(self, session: Any, charset: list[str]) -> None:
        self._session = session
        self._input_name = session.get_inputs()[0].name
        # CTC class 0 is "blank"; class i + 1 is charset[i]; the trailing class is a space.
        self._charset = charset
        self._known = frozenset(charset)

    def supports(self, char: str) -> bool:
        """Whether a miss on `char` is evidence of a malformed glyph.

        Limited to GB2312 level-1 characters, the target charset of §16.4. The model misreads many
        well-formed level-2 characters, and isolated letters, digits and punctuation are ambiguous
        without context (`O`/`0`, `l`/`1`).
        """
        return _is_gb2312_level1(char) and char in self._known and char not in _UNRELIABLE_CHARS

    def __call__(self, image: Image.Image) -> list[tuple[str, float]]:
        gray = image.convert("L").resize((_INPUT_SIZE, _INPUT_SIZE), Image.Resampling.BOX)
        arr = np.asarray(gray, dtype=np.float32) / 127.5 - 1.0
        batch = np.repeat(arr[None, None], 3, axis=1)
        probs = self._session.run(None, {self._input_name: batch})[0][0]
        best = probs[:, 1 : len(self._charset) + 1].max(axis=0)
        order = np.argsort(-best, kind="stable")[:_TOP_K]
        return [(self._charset[i], float(best[i])) for i in order]


@lru_cache(maxsize=1)
def load_glyph_recognizer() -> GlyphRecognizer | None:
    """Load the bundled recognizer once, or return `None` when it is not usable."""
    path = _bundled_model_path()
    if path is None:
        return None
    try:
        import onnxruntime as ort  # type: ignore[import-not-found]

        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        session = ort.InferenceSession(str(path), sess_options=opts, providers=["CPUExecutionProvider"])
        charset = session.get_modelmeta().custom_metadata_map["character"].splitlines()
        return GlyphRecognizer(session, charset)
    except Exception as exc:
        logger.warning("识字检查模型加载失败，已跳过识字检查: %s", exc)
        return None

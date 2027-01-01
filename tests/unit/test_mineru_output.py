"""MinerU 2.x output, laid out as its command line writes it, becomes a whole document."""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat

import pymupdf
import pytest

from inkcraft.docparse import mineru_worker
from inkcraft.docparse.mineru_worker import MinerUExecutionError, run_mineru_pipeline
from inkcraft.docparse.pdf_parser import parse_pdf

# Fails for more than one page, as when the video memory runs out
_MINERU = """#!{python}
import json, pathlib, sys
import pymupdf
args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
pdf = pathlib.Path(args["-p"])
pages = [p.get_text().strip() for p in pymupdf.open(pdf)]
sys.stderr.buffer.write("进度 ✓ 100%\\n".encode("utf-8"))
if len(pages) > {limit}:
    sys.exit(1)
out = pathlib.Path(args["-o"]) / pdf.stem / args["-m"]
(out / "images").mkdir(parents=True)
(out / "images" / (pages[0] + ".jpg")).write_bytes(pathlib.Path({image!r}).read_bytes())
line = lambda text, y: {{"bbox": [50, y, 300, y + 10], "spans": [{{"type": "text", "content": text}}]}}
info = [
    {{
        "page_idx": i,
        "page_size": [595, 842],
        "para_blocks": [
            {{"type": "text", "bbox": [50, 50, 300, 70], "lines": [line(name + " ends", 50), line("here", 60)]}},
            {{
                "type": "image",
                "bbox": [50, 100, 300, 420],
                "blocks": [
                    {{
                        "type": "image_body",
                        "bbox": [50, 100, 300, 400],
                        "lines": [{{"spans": [{{"type": "image", "image_path": pages[0] + ".jpg"}}]}}],
                    }},
                    {{"type": "image_caption", "bbox": [50, 405, 300, 420], "lines": [line("图 1 " + name, 405)]}},
                ],
            }},
        ],
    }}
    for i, name in enumerate(pages)
]
(out / (pdf.stem + "_middle.json")).write_text(json.dumps({{"pdf_info": info}}), encoding="utf-8")
"""


@pytest.fixture
def mineru(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    for name in ("MINERU_CHUNK_PAGES", "MINERU_VIRTUAL_VRAM_SIZE", "MINERU_DEVICE_MODE"):
        monkeypatch.delenv(name, raising=False)
    image = tmp_path / "photo.jpg"
    picture = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 400, 400))
    picture.set_rect(picture.irect, (200, 120, 40))
    picture.save(str(image))

    def install(*, limit: int = 99, script: str = _MINERU) -> None:
        import sys

        exe = tmp_path / "mineru"
        exe.write_text(script.format(python=sys.executable, limit=limit, image=str(image)), encoding="utf-8")
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        monkeypatch.setattr(mineru_worker, "find_mineru_executable", lambda _bin=None: exe)

    return install


def _pdf(tmp_path: Path, pages: int) -> Path:
    path = tmp_path / "in.pdf"
    with pymupdf.open() as doc:
        for i in range(pages):
            doc.new_page().insert_text((72, 72), f"page{i}")
        doc.save(str(path))
    return path


pytestmark = pytest.mark.skipif(os.name == "nt", reason="the stand-in is a script with a #! line")


def test_pages_stay_in_order_when_a_chunk_is_halved(tmp_path: Path, mineru) -> None:
    mineru(limit=1)
    found = run_mineru_pipeline(_pdf(tmp_path, 4), tmp_path / "work")
    assert not found.used_cpu_fallback
    assert [p["page_idx"] for p in found.pdf_info] == [0, 1, 2, 3]
    assert ["page%d" % p["page_idx"] in json.dumps(p) for p in found.pdf_info] == [True] * 4


def test_images_captions_and_words_are_kept(tmp_path: Path, mineru) -> None:
    mineru()
    out = tmp_path / "doc"
    doc = parse_pdf(_pdf(tmp_path, 1), doc_id="doc", out_dir=out)
    assert doc.source.parser.startswith("mineru")
    text, picture, caption = doc.blocks
    assert text.plain_text() == "page0 ends here"
    assert picture.asset_name == "page0.jpg" and (out / "assets" / "page0.jpg").is_file()
    assert picture.image_path == str(out / "assets" / "page0.jpg")
    assert caption.type == "caption" and caption.plain_text() == "图 1 page0"
    assert picture.bbox_mm and caption.bbox_mm and picture.bbox_mm[3] <= caption.bbox_mm[1]


@pytest.mark.parametrize(
    "script",
    [
        "#!/bin/sh\nexec sleep 30\n",
        '#!/bin/sh\nwhile [ "$1" != -o ]; do shift; done\nmkdir -p "$2/a"\necho "{{" > "$2/a/a_middle.json"\n',
    ],
    ids=["hangs", "broken output"],
)
def test_a_failing_mineru_falls_back_to_the_built_in_parser(
    tmp_path: Path, mineru, monkeypatch: pytest.MonkeyPatch, script: str
) -> None:
    mineru(script=script)
    invoke = mineru_worker._invoke_mineru_chunk
    monkeypatch.setattr(
        mineru_worker, "_invoke_mineru_chunk", lambda *a, **kw: invoke(*a, **{**kw, "timeout_s": 0.3})
    )
    with pytest.raises(MinerUExecutionError):
        run_mineru_pipeline(_pdf(tmp_path, 1), tmp_path / "work")
    doc = parse_pdf(_pdf(tmp_path, 1), doc_id="doc", out_dir=tmp_path / "doc")
    assert doc.source.parser == "pymupdf-structured"

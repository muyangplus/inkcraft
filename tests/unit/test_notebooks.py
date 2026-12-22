"""Run the Colab notebooks' own code locally on small inputs."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from hwbuilder import local_runner, model_sdt, ocr_check
from hwbuilder.priors import load_builtin_priors
from hwfont_sdk import HwFontReader

NOTEBOOKS = Path(__file__).resolve().parents[2] / "colab_builder" / "notebooks"
HANZI = {ch: st for ch, st in load_builtin_priors().items() if "\u4e00" <= ch <= "\u9fff"}


def _run(name: str) -> dict[str, Any]:
    cells = json.loads((NOTEBOOKS / name).read_text(encoding="utf-8"))["cells"]
    scope: dict[str, Any] = {}
    for cell in cells:
        if cell["cell_type"] == "code":
            source = "".join(line for line in cell["source"] if not line.lstrip().startswith("!"))
            exec(compile(source, name, "exec"), scope)  # noqa: S102
    return scope


@pytest.mark.parametrize("name", ["01_generate_sheets", "02_scan_to_trajectories", "03_train_and_export"])
def test_notebook_code_compiles(name: str) -> None:
    for cell in json.loads((NOTEBOOKS / f"{name}.ipynb").read_text(encoding="utf-8"))["cells"]:
        if cell["cell_type"] == "code":
            compile("".join(ln for ln in cell["source"] if not ln.lstrip().startswith("!")), name, "exec")


@pytest.mark.parametrize(("better", "model"), [(True, "sdt-lora-r8"), (False, "local-style-transfer-v1")])
def test_exported_font_names_the_model_that_drew_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, better: bool, model: str
) -> None:
    """The font used to be labelled SDT whenever SDT was trained, though it never drew a glyph."""
    written = {ch: [np.asarray(s) * 0.9 + 40 for s in HANZI[ch]] for ch in list(HANZI)[:20]}
    by_template = {id(HANZI[ch]): ch for ch in HANZI}
    drawn: list[str] = []

    def generate(template: Any, _style: Any, *, n_variants: int = 1, **_k: Any) -> list[Any]:
        ch = by_template.get(id(template))
        if ch is None or not better:
            return []
        drawn.append(ch)
        base = written.get(ch, HANZI[ch])
        return [[(np.asarray(s) + 12 * i).astype(np.int16) for s in base] for i in range(n_variants)]

    trainer = SimpleNamespace(
        fit=lambda *_a, **_k: {"loss": [0.1]}, generate_variants=generate, save_checkpoint=lambda _p: None
    )
    monkeypatch.setattr(local_runner, "SDTTrainer", lambda _cfg: trainer)
    for module in (local_runner, model_sdt):
        monkeypatch.setattr(module, "is_torch_available", lambda: True)
    monkeypatch.setattr(ocr_check, "load_glyph_recognizer", lambda: None)
    monkeypatch.setattr("hwbuilder.skeleton_align.load_builtin_priors", lambda: dict(HANZI))
    monkeypatch.chdir(tmp_path)
    work = tmp_path / "work" / "zhangsan"
    work.mkdir(parents=True)
    records = [{"char": ch, "strokes": [np.asarray(s).astype(int).tolist() for s in st]} for ch, st in written.items()]
    (work / "02_trajectories.json").write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")

    scope = _run("03_train_and_export.ipynb")
    with HwFontReader(scope["OUT_HWFONT"]) as reader:
        assert reader.meta.model == model
    unwritten = set(HANZI) - set(written)
    assert unwritten <= set(drawn) if better else not drawn

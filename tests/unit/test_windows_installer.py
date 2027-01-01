"""The Windows installer, run with a stand-in for uv (needs PowerShell, as on the CI runners)."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
PWSH = shutil.which("pwsh")

_UV = """#!/bin/sh
case "$1" in
  venv)
    mkdir -p "$2/Scripts" "$2/Lib/site-packages"
    printf '#!/bin/sh\\nexit {check}\\n' > "$2/Scripts/python.exe"
    chmod +x "$2/Scripts/python.exe"
    exit {venv};;
  pip) exit {pip};;
esac
"""


def _install(tmp_path: Path, **codes: int) -> tuple[subprocess.CompletedProcess[str], Path]:
    # A folder name as users have it
    root = tmp_path / "墨迹"
    shutil.copytree(ROOT / "windows", root / "windows")
    (root / "fonts").mkdir()
    (root / "fonts" / "a.hwfont").touch()
    (root / "frontend" / "dist").mkdir(parents=True)
    (root / "frontend" / "dist" / "index.html").touch()
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "uv").write_text(_UV.format(**{"venv": 0, "pip": 0, "check": 0, **codes}), encoding="utf-8")
    (tools / "uv").chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT": "1",
    }
    assert PWSH is not None
    done = subprocess.run(
        [PWSH, "-NoProfile", "-File", str(root / "windows" / "install_windows.ps1")],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    return done, root


@pytest.mark.skipif(PWSH is None or os.name == "nt", reason="needs PowerShell on Linux or macOS")
@pytest.mark.parametrize("step", ["venv", "pip", "check"])
def test_a_failed_step_is_not_reported_as_installed(tmp_path: Path, step: str) -> None:
    done, _ = _install(tmp_path, **{step: 1})
    assert done.returncode != 0
    assert "安装完成" not in done.stdout


@pytest.mark.skipif(PWSH is None or os.name == "nt", reason="needs PowerShell on Linux or macOS")
def test_the_workspace_paths_do_not_depend_on_the_system_encoding(tmp_path: Path) -> None:
    done, root = _install(tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    site = root / ".venv" / "Lib" / "site-packages"
    lines = (site / "inkcraft_workspace.pth").read_bytes().decode("ascii").split()
    folders = [(site / line.replace("\\", "/")).resolve() for line in lines]
    assert folders == [root / "packages" / "hwfont_sdk", root / "backend", root / "colab_builder"]

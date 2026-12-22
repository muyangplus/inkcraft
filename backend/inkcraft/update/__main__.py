"""`python -m inkcraft.update`: install a downloaded update. Run by the launcher before the server."""

from __future__ import annotations

from pathlib import Path
import sys

from inkcraft.update.apply import run_pending


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")  # type: ignore[union-attr]
    message = run_pending(Path(__file__).resolve().parents[3])
    if message:
        print(message, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

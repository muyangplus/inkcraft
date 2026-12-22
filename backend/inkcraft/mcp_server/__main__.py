"""stdio bridge for MCP clients that start a command: ``python -m inkcraft.mcp_server``.

It talks to an already running workbench and never opens the serial port itself.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

import httpx2

from inkcraft.mcp_server.tools import build_mcp_server


async def _serve(url: str) -> None:
    # trust_env=False: a system proxy must not be asked for 127.0.0.1.
    async with httpx2.AsyncClient(base_url=url, timeout=60.0, trust_env=False) as client:
        await build_mcp_server(client, allow_local_files=True).run_stdio_async()


def main(argv: list[str] | None = None) -> int:
    default_url = f"http://127.0.0.1:{os.environ.get('INKCRAFT_PORT', '8765')}"
    parser = argparse.ArgumentParser(prog="inkcraft.mcp_server", description="InkCraft MCP stdio bridge")
    parser.add_argument("--url", default=default_url, help=f"Running workbench (default: {default_url})")
    args = parser.parse_args(argv)
    asyncio.run(_serve(args.url))
    return 0


if __name__ == "__main__":
    sys.exit(main())

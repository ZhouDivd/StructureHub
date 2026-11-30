"""CLI entrypoint for ``yjk-mcp`` / ``python -m structai.yjk_mcp``."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from structai.yjk_mcp.server import mcp


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for ``yjk-mcp``."""
    parser = argparse.ArgumentParser(
        prog="yjk-mcp",
        description="YJK 8.1 FastMCP stdio server.",
    )
    parser.add_argument(
        "--list-tools",
        action="store_true",
        help="Print registered MCP tool names as JSON and exit.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list_tools:
        tools = asyncio.run(mcp.list_tools())
        sys.stdout.write(json.dumps([t.name for t in tools], indent=2) + "\n")
        return 0
    mcp.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

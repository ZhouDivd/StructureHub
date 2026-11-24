"""CLI entrypoint for ``structai-mcp`` / ``python -m structai.mcp_server``."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from structai.mcp_server.server import mcp


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for ``structai-mcp``."""
    parser = argparse.ArgumentParser(
        prog="structai-mcp",
        description="StructAI Hub FastMCP stdio orchestration server.",
    )
    parser.add_argument(
        "--list-tools",
        action="store_true",
        help="Print registered MCP tool names as JSON and exit.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Parse CLI arguments and either list tools or start the stdio MCP server."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_tools:
        tools = asyncio.run(mcp.list_tools())
        sys.stdout.write(json.dumps([tool.name for tool in tools], indent=2) + "\n")
        return 0

    mcp.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

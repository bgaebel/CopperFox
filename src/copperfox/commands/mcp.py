"""``cfx mcp``: serve the cfx commands as tools of a Model Context Protocol server (stdio)."""

from __future__ import annotations

import argparse


def register(subparsers: argparse._SubParsersAction) -> None:
    """Add the command to the cfx parser."""
    parser = subparsers.add_parser(
        "mcp",
        help="serve the cfx commands as MCP tools over stdio",
        description="Start a Model Context Protocol server on stdin/stdout that offers every cfx "
        "command as a tool (pcb_place, pcb_pour_gnd, lib_normalize …). Each call runs the "
        "command as on the command line, with the same write guard, logs and exit codes. "
        "Register it in an MCP client, e.g. `claude mcp add copperfox -- <venv>\\Scripts\\cfx.exe "
        "mcp`.",
    )
    parser.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    """Serve until the client closes the connection."""
    from copperfox.mcp.server import main

    return main()

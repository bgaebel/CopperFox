"""The ``cfx`` command line."""

from __future__ import annotations

import argparse
import importlib
import sys

from copperfox.commands import COMMANDS
from copperfox.guard import GuardError


def build_parser() -> argparse.ArgumentParser:
    """Parser with one sub-command per module in copperfox.commands."""
    parser = argparse.ArgumentParser(
        prog="cfx", description="CopperFox: work directly on Altium Designer files."
    )
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")
    for name in COMMANDS:
        importlib.import_module(f"copperfox.commands.{name.replace('-', '_')}").register(subparsers)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point of ``cfx``; returns the process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return args.func(args)
    except GuardError as exc:
        print(f"cfx: refused: {exc}", file=sys.stderr)
        return 3

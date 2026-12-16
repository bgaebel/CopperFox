"""``cfx doctor``: check the installation and a project folder before running the commands."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from copperfox.doctor import Status, exit_code, run_checks


def register(subparsers: argparse._SubParsersAction) -> None:
    """Add the command to the cfx parser."""
    parser = subparsers.add_parser(
        "doctor",
        help="check the installation and a project folder (writes nothing)",
        description="Check what the cfx commands need: Python, the pinned altium-monkey, "
        "shapely, OpenCascade (optional), git, whether Altium Designer runs, and for a "
        "project folder whether it is a git repository and whether any Altium file in it is "
        "held by another program. Each line is ok, note (works with less) or problem. Exit 0 "
        "without problems, 1 with at least one. Writes nothing.",
    )
    parser.add_argument(
        "folder",
        nargs="?",
        type=Path,
        help="project folder to check (default: the current folder)",
    )
    parser.add_argument("--json", action="store_true", help="print the checks as JSON")
    parser.set_defaults(func=run, read_only=True)


def run(args: argparse.Namespace) -> int:
    """Print one line per check (or JSON); exit 1 if any check found a problem."""
    checks = run_checks(args.folder if args.folder is not None else Path.cwd())
    code = exit_code(checks)
    if args.json:
        problems = sum(c.status is Status.PROBLEM for c in checks)
        print(json.dumps({"checks": [c.as_dict() for c in checks], "problems": problems}))
    else:
        for check in checks:
            print(check.line())
    return code

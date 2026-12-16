"""``cfx version``: show CopperFox and library versions."""

from __future__ import annotations

import argparse
import importlib.metadata
import sys

import copperfox


def register(subparsers: argparse._SubParsersAction) -> None:
    """Add the command to the cfx parser."""
    parser = subparsers.add_parser("version", help="show versions of CopperFox and its libraries")
    parser.set_defaults(func=run, read_only=True)


def run(args: argparse.Namespace) -> int:
    """Print one line per component."""
    print(f"copperfox {copperfox.__version__}")
    print(f"python {sys.version.split()[0]}")
    for dist in ("altium-monkey", "shapely", "PySide6-Essentials", "cadquery-ocp", "vtk"):
        try:
            print(f"{dist} {importlib.metadata.version(dist)}")
        except importlib.metadata.PackageNotFoundError:
            print(f"{dist} (not installed)")
    return 0

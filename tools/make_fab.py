"""Write Gerber and NC drill files of a PcbDoc with altium-monkey (milestone M0).

Usage:
    python tools/make_fab.py BOARD.PcbDoc --out DIR [--moment 2026-12-12T23:46:00]

--moment sets what .Print_Date and .Print_Time draw (ISO 8601 local time); without it they
are drawn as written. Writes the Gerber files (classic Altium extensions with X2 attributes)
and the Excellon drill files to --out, which must lie outside the board's folder, and lists
every warning or error diagnostic. Exit code 0 if both outputs were written completely.
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

import altium_monkey as am


def main(argv: list[str] | None = None) -> int:
    """Parse arguments, write the fabrication files and report diagnostics."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("board", type=Path, help="PcbDoc (only read)")
    parser.add_argument("--out", required=True, type=Path, help="output folder")
    parser.add_argument("--moment", help="output date and time for .Print_Date/.Print_Time")
    args = parser.parse_args(argv)

    board, out = args.board.resolve(), args.out.resolve()
    if out == board.parent or out.is_relative_to(board.parent):
        raise SystemExit(f"output folder {out} lies inside the board folder {board.parent}")
    out.mkdir(parents=True, exist_ok=True)
    doc = am.AltiumPcbDoc.from_file(board)
    fab = doc.fab(moment=args.moment) if args.moment else doc.fab()
    complete = True
    for title, output in (("Gerber", fab.to_gerbers()), ("NC drill", fab.to_nc_drill())):
        written = output.write(out, overwrite=True)
        print(f"{title}: {len(written)} files, status {output.status}")
        complete = complete and output.status == "written" and not output.omitted
        counts = Counter((d.severity, d.code) for d in output.diagnostics)
        for (severity, code), count in sorted(counts.items()):
            if severity in ("warning", "error"):
                example = next(d for d in output.diagnostics if d.code == code)
                print(f"  {severity} {code} ({count}x): {example.message}")
    return 0 if complete else 1


if __name__ == "__main__":
    sys.exit(main())

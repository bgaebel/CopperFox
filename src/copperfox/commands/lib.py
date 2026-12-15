"""``cfx lib …``: library commands that replace the template's DelphiScripts."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from copperfox.commands._output import InputError, check_out, write_copy
from copperfox.guard import WriteSession
from copperfox.io.handoff import HandoffError, dropbox_root_of, log_path, read_text
from copperfox.lib.create_parts import Creator


def register(subparsers: argparse._SubParsersAction) -> None:
    """Add ``cfx lib`` and its sub-commands."""
    lib = subparsers.add_parser("lib", help="create and edit libraries")
    commands = lib.add_subparsers(dest="lib_command", metavar="COMMAND", required=True)
    create = commands.add_parser(
        "create-parts",
        help="create footprints and symbols from a parts/modul job (replaces CreateLibParts.pas)",
        description="Execute a parts_job.txt or modul_job.txt of the Altium project template: "
        "create new PcbLib/SchLib files (never over an existing file) or add parts to existing "
        "ones (LIB …|ADD; names already there are skipped). Writes <job>.log next to the job; "
        "existing libraries are saved first (git or a copy in .cfx/backup).",
    )
    create.add_argument("job", type=Path, help="parts_job.txt or modul_job.txt")
    create.add_argument(
        "--lib-root",
        type=Path,
        help="refuse libraries outside this folder (default: any folder the job names)",
    )
    create.add_argument("--out", type=Path, help="write the libraries and the log into this folder")
    create.add_argument(
        "--allow-altium",
        action="store_true",
        help="write although Altium runs (only if the libraries are closed in Altium)",
    )
    create.set_defaults(func=run_create_parts)


def run_create_parts(args: argparse.Namespace) -> int:
    """Execute a library job; exit 0 without errors, 1 with errors, 2 input refused."""
    job = args.job.resolve()
    try:
        if not job.is_file():
            raise InputError(f"job not found: {job}")
        text = read_text(job)  # build_parts.py / build_modul.py write Windows-1252
    except (InputError, HandoffError) as exc:
        print(f"cfx lib create-parts: {exc}", file=sys.stderr)
        return 2
    creator = Creator(dropbox_root=dropbox_root_of(job))
    for number, line in enumerate(text.splitlines(), start=1):
        creator.execute(number, line)
    creator.finish()
    creator.log.append(
        f"Done: {creator.footprints} footprints, {creator.symbols} symbols, "
        f"{len(creator.outputs)} libraries saved, {creator.errors} errors."
    )
    log_text = "\n".join(creator.log) + "\n"
    print("\n".join(line for line in creator.log if not line.startswith("    ")))

    log = log_path(job)
    outputs = creator.outputs
    try:
        if log in outputs:
            raise InputError(f"the log {log.name} would replace a library of the job")
        if args.lib_root is not None:
            root = args.lib_root.resolve()
            outside = [p for p in outputs if not p.is_relative_to(root)]
            if outside:
                raise InputError(
                    f"{outside[0]} lies outside the library folder {root} (--lib-root)"
                )
        if args.out is not None:
            check_out(args.out, sorted({job.parent, *(p.parent for p in outputs)}))
            log_bytes = log_text.replace("\n", "\r\n").encode("utf-8")
            files = [*((p.name, data) for p, data in outputs.items()), (log.name, log_bytes)]
            write_copy(args.out, files, "lib create-parts --out")
            return 0 if creator.errors == 0 else 1
    except InputError as exc:
        print(f"cfx lib create-parts: {exc}", file=sys.stderr)
        return 2

    roots = [args.lib_root.resolve()] if args.lib_root else sorted({p.parent for p in outputs})
    with WriteSession(
        job.parent,
        [log, *outputs],
        "lib create-parts",
        allow_altium=args.allow_altium,
        extra_roots=[r for r in roots if not r.is_relative_to(job.parent)],
    ) as write:
        write.write_text(log, log_text)
        for target, data in outputs.items():
            write.write_bytes(target, data)
    for snapshot in write.snapshots:
        print(snapshot.describe())
    return 0 if creator.errors == 0 else 1

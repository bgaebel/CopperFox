"""``cfx lib …``: library commands that replace the template's DelphiScripts."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from copperfox.commands._output import InputError, check_input, check_out, write_copy
from copperfox.guard import WriteSession
from copperfox.io.handoff import HandoffError, dropbox_root_of, log_path, read_text
from copperfox.lib.create_parts import Creator
from copperfox.lib.normalize import Normalizer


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
        "existing libraries are saved first (git or a copy in .cfx/History).",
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

    normalize = commands.add_parser(
        "normalize",
        help="set parameters, detach parts from the vault in SchLibs and SchDocs "
        "(replaces NormalizeLibParams.pas)",
        description="Execute a libparams_job.txt of the Altium project template "
        "(normalize_libs.py): set and delete parameters, make footprint models and parts local "
        "(no Altium Content Vault), set pin types; in SchLibs and in placed parts of SchDocs. "
        "A file is saved only if its block changed something. Writes <job>.log next to the job; "
        "the files are saved first (git or a copy in .cfx/History).",
    )
    normalize.add_argument("job", type=Path, help="libparams_job.txt")
    normalize.add_argument(
        "--lib-root",
        type=Path,
        help="refuse SchLibs outside this folder (default: any folder the job names)",
    )
    normalize.add_argument("--out", type=Path, help="write the files and the log into this folder")
    normalize.add_argument(
        "--allow-altium",
        action="store_true",
        help="write although Altium runs (only if the files are closed in Altium)",
    )
    normalize.set_defaults(func=run_normalize)


def run_create_parts(args: argparse.Namespace) -> int:
    """Execute a library job; exit 0 without errors, 1 with errors, 2 input refused.

    The log is printed once the files are written (a refused run prints only the refusal).
    """
    try:
        job = check_input(args.job)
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
    console = "\n".join(line for line in creator.log if not line.startswith("    "))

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
            check_out(args.out, sorted({job.parent, *creator.sources}))
            log_bytes = log_text.replace("\n", "\r\n").encode("utf-8")
            files = [*((p.name, data) for p, data in outputs.items()), (log.name, log_bytes)]
            write_copy(args.out, files, "lib create-parts --out")
            print(console)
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
    print(console)
    for snapshot in write.snapshots:
        print(snapshot.describe())
    return 0 if creator.errors == 0 else 1


def run_normalize(args: argparse.Namespace) -> int:
    """Execute a libparams job; exit 0 without errors, 1 with errors, 2 input refused.

    The log is printed once the files are written (a refused run prints only the refusal).
    """
    try:
        job = check_input(args.job)
        text = read_text(job)  # normalize_libs.py writes Windows-1252
    except (InputError, HandoffError) as exc:
        print(f"cfx lib normalize: {exc}", file=sys.stderr)
        return 2
    normalizer = Normalizer(dropbox_root=dropbox_root_of(job))
    for number, line in enumerate(text.splitlines(), start=1):
        normalizer.execute(number, line)
    normalizer.finish()
    normalizer.log.append(
        f"Done: {normalizer.saved_libraries} libraries and {normalizer.saved_sheets} sheets "
        f"saved, {normalizer.unchanged} unchanged, {normalizer.errors} errors."
    )
    log_text = "\n".join(normalizer.log) + "\n"
    console = "\n".join(line for line in normalizer.log if not line.startswith("    "))

    log = log_path(job)
    outputs = normalizer.outputs
    libraries = [p for p in outputs if p.suffix.lower() == ".schlib"]
    try:
        if log in outputs:
            raise InputError(f"the log {log.name} would replace a file of the job")
        if args.lib_root is not None:
            root = args.lib_root.resolve()
            outside = [p for p in libraries if not p.is_relative_to(root)]
            if outside:
                raise InputError(
                    f"{outside[0]} lies outside the library folder {root} (--lib-root)"
                )
        if args.out is not None:
            check_out(args.out, sorted({job.parent, *normalizer.sources}))
            log_bytes = log_text.replace("\n", "\r\n").encode("utf-8")
            files = [*((p.name, data) for p, data in outputs.items()), (log.name, log_bytes)]
            write_copy(args.out, files, "lib normalize --out")
            print(console)
            return 0 if normalizer.errors == 0 else 1
    except InputError as exc:
        print(f"cfx lib normalize: {exc}", file=sys.stderr)
        return 2

    roots = {p.parent for p in outputs if p not in libraries}  # sheets: their project folder
    roots |= {args.lib_root.resolve()} if args.lib_root else {p.parent for p in libraries}
    with WriteSession(
        job.parent,
        [log, *outputs],
        "lib normalize",
        allow_altium=args.allow_altium,
        extra_roots=sorted(r for r in roots if not r.is_relative_to(job.parent)),
    ) as write:
        write.write_text(log, log_text)
        for target, data in outputs.items():
            write.write_bytes(target, data)
    print(console)
    for snapshot in write.snapshots:
        print(snapshot.describe())
    return 0 if normalizer.errors == 0 else 1

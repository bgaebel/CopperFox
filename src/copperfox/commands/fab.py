"""``cfx fab``: Altium's Gerber X2 file set (and a zip of it) from a PcbDoc."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from copperfox.commands._output import InputError, check_input
from copperfox.fab.altium_drawing import altium_drawing, clear_child_boards, prepare
from copperfox.fab.gerber_x2 import FileSet, build, zip_bytes
from copperfox.fab.panel_layers import stack_order
from copperfox.fab.settings import SettingsError, find_project, read_settings
from copperfox.fab.strings import (
    DateFormats,
    FormatError,
    decimal_separator,
    locale_formats,
    print_parameters,
)
from copperfox.guard import WriteSession


def register(subparsers: argparse._SubParsersAction) -> None:
    """Add the command to the cfx parser."""
    parser = subparsers.add_parser(
        "fab",
        help="write the Gerber X2 file set of a PcbDoc, as Altium's Gerber X2 output",
        description="Write the Gerber X2 files of a board (single board or panel) as Altium's "
        "'Gerber X2 Files' output names and attributes them: <PcbDoc>_Copper_Signal_Top.gbr "
        "…, drill files as Gerber (PTH_Drill, NPTH_Drill). Which layers, the number format, "
        "profile and drill files come from the Gerber X2 output of the project (PrjPcb); "
        "without one: all copper, overlay, mask and paste layers, profile and drills. Reads "
        "the PcbDoc only. .Print_Date and .Print_Time are drawn at --moment in the date and "
        "time format of the Windows regional settings, as Altium draws them. Writes the files "
        "and <PcbDoc>.fab.log into the output folder; "
        "existing files only with --force (a snapshot of them first). Exit 0 written, 1 "
        "written with --force despite errors, 2 refused (nothing written), 3 write "
        "protection, 4 internal error.",
    )
    parser.add_argument("pcbdoc", type=Path, help="the PcbDoc (board or panel)")
    parser.add_argument(
        "--project",
        type=Path,
        help="PrjPcb with the Gerber X2 settings (default: the only PrjPcb next to the PcbDoc "
        "that lists it)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="output folder (default: 'Project Outputs for <project>' next to the PrjPcb, as "
        "Altium)",
    )
    parser.add_argument(
        "--zip", metavar="NAME", help="also write NAME.zip with the Gerber files into the folder"
    )
    parser.add_argument(
        "--moment",
        metavar="ISO",
        help="local date and time .Print_Date and .Print_Time draw, e.g. 2026-12-12T23:46 "
        "(default: now)",
    )
    parser.add_argument(
        "--date-format",
        metavar="PATTERN",
        help="date pattern in Windows notation, e.g. dd.MM.yyyy (default: Windows short date)",
    )
    parser.add_argument(
        "--time-format",
        metavar="PATTERN",
        help="time pattern in Windows notation, e.g. HH:mm:ss (default: Windows long time)",
    )
    parser.add_argument(
        "--decimal-separator",
        choices=(".", ","),
        help="decimal separator of dimensions (default: Windows regional settings)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace existing files, and write although cfx found errors (exit 1)",
    )
    parser.set_defaults(func=run)


def output_folder(pcb: Path, project: Path | None, out: Path | None) -> Path:
    """The folder to write into: --out, else Altium's ``Project Outputs for <project>``."""
    if out is not None:
        return out.resolve()
    anchor = project if project is not None else pcb
    return anchor.parent / f"Project Outputs for {anchor.stem}"


def zip_name(name: str) -> str:
    """The zip's file name: NAME with ``.zip`` added if missing; refuses a path."""
    if Path(name).name != name or name in ("", ".", ".."):
        raise InputError(f"--zip {name}: give a file name, not a path")
    return name if name.lower().endswith(".zip") else f"{name}.zip"


def moment_of(value: str | None) -> datetime:
    """The output moment: --moment as local time, else now (seconds)."""
    if value is None:
        return datetime.now().replace(microsecond=0)
    try:
        moment = datetime.fromisoformat(value)
    except ValueError as exc:
        raise InputError(f"--moment {value}: not an ISO date and time ({exc})") from exc
    if moment.tzinfo is not None:
        raise InputError(f"--moment {value}: give local time without a time zone")
    return moment


def formats_of(date: str | None, time: str | None) -> DateFormats:
    """The date and time patterns: the given ones over the Windows regional settings."""
    found = locale_formats()
    if date is None and time is None:
        return found
    return DateFormats(date or found.date, time or found.time, "--date-format/--time-format")


def log_text(pcb: Path, source: str, folder: Path, built: FileSet, names: list[str]) -> str:
    """The log: settings, files, errors, warnings and notes."""
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [f"cfx fab {pcb.name} ({stamp})", f"settings: {source}", f"folder: {folder}"]
    lines += [f"written: {name}" for name in names]
    lines += [f"ERROR: {e}" for e in built.errors]
    lines += [f"warning: {w}" for w in built.warnings]
    lines += [f"note: {n}" for n in built.notes]
    return "\n".join(lines) + "\n"


def run(args: argparse.Namespace) -> int:
    """cfx fab: exit 0 written, 1 written despite errors, 2 refused, 3 protection, 4 internal."""
    name = "cfx fab"
    try:
        pcb = check_input(args.pcbdoc)
        if pcb.suffix.lower() != ".pcbdoc":
            raise InputError(f"{pcb.name} is not a PcbDoc")
        project = find_project(pcb, check_input(args.project) if args.project else None)
        settings = read_settings(project, pcb)
        folder = output_folder(pcb, project, args.out)
        if folder.exists() and not folder.is_dir():
            raise InputError(f"{folder} is a file, not a folder")
        archive = zip_name(args.zip) if args.zip else None
        moment = moment_of(args.moment)
        formats = formats_of(args.date_format, args.time_format)
        printed = print_parameters(moment, formats)
    except (InputError, SettingsError, FormatError) as exc:
        print(f"{name}: {exc}", file=sys.stderr)
        return 2
    try:
        import altium_monkey

        doc = altium_monkey.AltiumPcbDoc.from_file(pcb)
        document_notes = prepare(doc, pcb.name)
        fab = doc.fab(parameters=printed)
    except Exception as exc:  # altium-monkey raises various errors on unreadable files
        print(f"{name}: cannot read {pcb.name}: {exc}", file=sys.stderr)
        return 2
    try:
        decimal = args.decimal_separator or decimal_separator()
        with (
            altium_drawing(doc, decimal) as drawing,
            stack_order(bool(doc.embedded_boards)) as panel,
        ):
            if doc.embedded_boards:
                clear_child_boards(doc, fab.view(), drawing)
                fab = doc.fab(parameters=printed)  # a new view that sees the added regions
            built = build(fab, pcb.stem, settings, creation_date=moment.astimezone().isoformat())
    except Exception as exc:  # nothing is written when the output cannot be made
        print(f"{name}: internal error, nothing written: {exc}", file=sys.stderr)
        return 4
    built.notes.insert(
        0,
        f".Print_Date {printed['Print_Date']}, .Print_Time {printed['Print_Time']} "
        f"({formats.date} {formats.time}, {formats.source})",
    )
    built.notes.extend(document_notes)
    for report in (drawing, panel):
        built.notes.extend(dict.fromkeys(report.notes))
        built.errors.extend(dict.fromkeys(report.errors))
    for error in built.errors:
        print(f"{name}: ERROR: {error}", file=sys.stderr)
    if built.errors and not args.force:
        print(
            f"{name}: refused, nothing written ({len(built.errors)} errors; --force writes anyway)",
            file=sys.stderr,
        )
        return 2
    files = list(built.files)
    if archive:
        files.append((archive, zip_bytes(built.files)))
    names = [n for n, _ in files]
    log = (f"{pcb.stem}.fab.log", log_text(pcb, settings.source, folder, built, names))
    targets = [folder / n for n in [*names, log[0]]]
    existing = [t.name for t in targets if t.exists()]
    if existing and not args.force:
        print(
            f"{name}: refused, files exist in {folder} (--force replaces them): "
            + ", ".join(existing),
            file=sys.stderr,
        )
        return 2
    project_dir = pcb.parent if folder.is_relative_to(pcb.parent) else folder
    # output files are not Altium documents: Altium may run while they are written
    with WriteSession(project_dir, targets, "fab", allow_altium=True) as write:
        for target, (_, data) in zip(targets[:-1], files, strict=True):
            write.write_bytes(target, data)
        write.write_text(folder / log[0], log[1])
    for snapshot in write.snapshots:
        print(snapshot.describe())
    for line in log[1].splitlines()[1:]:
        print(line)
    print(
        f"{pcb.name}: {len(built.files)} Gerber files"
        + (f", {archive}" if archive else "")
        + f" in {folder}"
    )
    return 1 if built.errors else 0

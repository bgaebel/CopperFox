"""``cfx pcb …``: board commands that replace the template's PCB DelphiScripts."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from copperfox.commands._output import InputError, check_input, check_out, write_copy
from copperfox.guard import WriteSession, same_file
from copperfox.io.handoff import HandoffError, log_path, read_lines
from copperfox.io.pcb import PcbSession
from copperfox.pcb.millpath import LAYERS, MillPath, layer_of
from copperfox.pcb.place import Placer, has_work
from copperfox.pcb.route import Router


def register(subparsers: argparse._SubParsersAction) -> None:
    """Add ``cfx pcb`` and its sub-commands."""
    pcb = subparsers.add_parser("pcb", help="edit a PcbDoc")
    commands = pcb.add_subparsers(dest="pcb_command", metavar="COMMAND", required=True)

    route = commands.add_parser(
        "route",
        help="apply routing_*.txt files (replaces RouteOnPcb.pas)",
        description="Apply routing files of the Altium project template to a PcbDoc. Writes the "
        "PcbDoc in place (with a snapshot first) and <file>.log next to each routing file.",
    )
    route.add_argument("routing", nargs="+", type=Path, help="routing files, applied in order")
    add_common(route)
    route.set_defaults(func=run_route)

    mill = commands.add_parser(
        "millpath",
        help="place a milling contour <Board>_fraeskontur.txt (replaces FraesKontur.pas)",
        description="Place the milling contour written by the template's fraeskontur.py as "
        "tracks and arcs on a mechanical layer. Writes the PcbDoc in place (with a snapshot "
        "first) and <file>.log next to the contour file.",
    )
    mill.add_argument("contour", type=Path, help="<Board>_fraeskontur.txt")
    mill.add_argument(
        "--layer", type=int, help="mechanical layer 1..32 (default: the LAGE line of the file)"
    )
    add_common(mill)
    mill.set_defaults(func=run_millpath)

    place = commands.add_parser(
        "place",
        help="place components from placement.txt (replaces PlaceOnPcb.pas)",
        description="Place components (position, rotation, side, lock) and keep-out tracks from "
        "a placement file of the template (placement.txt from build_placement.py, or a "
        "hand-written file such as feste_teile.txt). Writes the PcbDoc in place (with a snapshot "
        "first) and <file>.log next to the placement file.",
    )
    place.add_argument("placement", type=Path, help="placement.txt or feste_teile.txt")
    add_common(place)
    place.set_defaults(func=run_place)


def add_common(parser: argparse.ArgumentParser) -> None:
    """Options shared by the commands that write a PcbDoc."""
    parser.add_argument(
        "--pcb", type=Path, help="PcbDoc to edit (default: the only PcbDoc next to the input)"
    )
    parser.add_argument(
        "--out", type=Path, help="write the PcbDoc and logs into this folder instead (a copy)"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="apply even if the input looks wrong (name, folder, older than the PcbDoc)",
    )
    parser.add_argument(
        "--allow-altium",
        action="store_true",
        help="write although Altium runs (only if the PcbDoc is closed in Altium)",
    )


def find_pcb(inputs: list[Path], given: Path | None) -> Path:
    """The PcbDoc to edit: the given one, or the only PcbDoc next to the first input."""
    if given is not None:
        if not given.is_file():
            raise InputError(f"PcbDoc not found: {given}")
        return given.resolve()
    folder = inputs[0].resolve().parent
    found = sorted(folder.glob("*.PcbDoc"))
    if len(found) != 1:
        names = ", ".join(p.name for p in found) or "none"
        raise InputError(f"choose the PcbDoc with --pcb (found in {folder}: {names})")
    return found[0]


def check_inputs(inputs: list[Path], pcb: Path, force: bool) -> None:
    """The checks RouteOnPcb.pas asked about: file name, folder and age against the PcbDoc."""
    for given in inputs:
        path = check_input(given)  # also: not a data stream, log not the input itself
        log = log_path(path)
        if same_file(log, pcb):
            raise InputError(f"the log of {path.name} would replace {log.name}")
        if force:
            continue
        name = path.name.upper()
        if not (name.startswith("ROUTING_") and name.endswith(".TXT")):
            raise InputError(
                f"{path.name} is not a routing file (routing_*.txt); reports such as "
                "gnd_flaechen.txt contain nothing to place (use --force to apply anyway)"
            )
        if path.resolve().parent != pcb.parent:
            raise InputError(
                f"{path.name} is not in the folder of {pcb.name} (use --force to apply anyway)"
            )
        if path.stat().st_mtime < pcb.stat().st_mtime:
            raise InputError(
                f"{path.name} is older than {pcb.name}; it probably no longer fits the board. "
                "Run the Python tool again (tools/schritt.py) or use --force."
            )


def run_route(args: argparse.Namespace) -> int:
    """Apply routing files; exit 0 if every line applied, 1 on line problems."""
    try:
        pcb = find_pcb(args.routing, args.pcb)
        check_inputs(args.routing, pcb, args.force)
        folders = sorted({pcb.parent, *(p.resolve().parent for p in args.routing)})
        check_out(args.out, folders)
        inputs = [(path, read_lines(path)) for path in args.routing]
        logs_named = [log_path(path).resolve() for path in args.routing]
        if len(set(logs_named)) != len(logs_named):
            raise InputError("the same routing file is given twice")
    except (InputError, HandoffError) as exc:
        print(f"cfx pcb route: {exc}", file=sys.stderr)
        return 2
    try:
        session = PcbSession.open(pcb)
    except Exception as exc:  # altium-monkey raises various errors on unreadable files
        print(f"cfx pcb route: cannot read {pcb.name}: {exc}", file=sys.stderr)
        return 2
    router = Router(session)
    logs: list[tuple[Path, str]] = []
    problems = 0
    for path, lines in inputs:
        result = router.apply(lines)
        problems += result.problems
        logs.append((log_path(path), "\n".join(result.log) + "\n"))
        print(
            f"{path.name}: {result.summary()}"
            + (f" {result.problems} problems" * bool(result.problems))
        )
    data = session.to_bytes()
    if args.out is not None:
        crlf = [(log.name, text.replace("\n", "\r\n").encode("utf-8")) for log, text in logs]
        try:
            written = write_copy(args.out, [*crlf, (pcb.name, data)], "pcb route --out")
        except InputError as exc:
            print(f"cfx pcb route: {exc}", file=sys.stderr)
            return 2
        print(f"written: {written[-1]}")
    else:
        targets = [log for log, _ in logs] + [pcb]
        others = [f for f in folders if f != pcb.parent]  # inputs elsewhere (only with --force)
        with WriteSession(
            pcb.parent, targets, "pcb route", allow_altium=args.allow_altium, extra_roots=others
        ) as write:
            for log, text in logs:  # logs first: schritt.py expects the PcbDoc to be newer
                write.write_text(log, text)
            write.write_bytes(pcb, data)
        for snapshot in write.snapshots:
            print(snapshot.describe())
        print(f"written: {pcb}")
    return 0 if problems == 0 else 1


def run_millpath(args: argparse.Namespace) -> int:
    """Place a milling contour; exit 0 if every line applied, 1 on line problems."""
    try:
        path = check_input(args.contour)
        pcb = find_pcb([path], args.pcb)
        if path.resolve().parent != pcb.parent and not args.force:
            raise InputError(
                f"{path.name} is not in the folder of {pcb.name} (use --force to apply anyway)"
            )
        log = log_path(path)
        if same_file(log, pcb):
            raise InputError(f"the log of {path.name} would replace {log.name}")
        check_out(args.out, sorted({pcb.parent, path.parent}))
        lines = read_lines(path)
        number = args.layer if args.layer is not None else layer_of(lines)
        if number is None:
            raise InputError(f"{path.name} names no layer (LAGE line); give --layer")
        if number not in LAYERS:
            raise InputError(f"mechanical layer must be 1..32, not {number}")
    except (InputError, HandoffError, ValueError) as exc:
        print(f"cfx pcb millpath: {exc}", file=sys.stderr)
        return 2
    try:
        session = PcbSession.open(pcb)
    except Exception as exc:  # altium-monkey raises various errors on unreadable files
        print(f"cfx pcb millpath: cannot read {pcb.name}: {exc}", file=sys.stderr)
        return 2
    mill = MillPath(session, number)
    total, ours = mill.existing(lines)
    if total > ours and not args.force:
        # FraesKontur.pas asked first; a layer with other objects is probably the wrong one
        print(
            f"cfx pcb millpath: Mechanical {number} already holds {total - ours} other tracks or "
            "arcs; choose another layer with --layer, or --force to place the contour anyway",
            file=sys.stderr,
        )
        return 2
    result = mill.apply(lines)
    print(
        f"{path.name}: {result.summary()}" + f" {result.problems} problems" * bool(result.problems)
    )
    data = session.to_bytes()
    text = "\n".join(result.log) + "\n"
    if args.out is not None:
        try:
            files = [(log.name, text.replace("\n", "\r\n").encode("utf-8")), (pcb.name, data)]
            written = write_copy(args.out, files, "pcb millpath --out")
        except InputError as exc:
            print(f"cfx pcb millpath: {exc}", file=sys.stderr)
            return 2
        print(f"written: {written[-1]}")
    else:
        others = [path.resolve().parent] if path.resolve().parent != pcb.parent else []
        with WriteSession(
            pcb.parent,
            [log, pcb],
            "pcb millpath",
            allow_altium=args.allow_altium,
            extra_roots=others,
        ) as write:
            write.write_text(log, text)
            write.write_bytes(pcb, data)
        for snapshot in write.snapshots:
            print(snapshot.describe())
        print(f"written: {pcb}")
    return 0 if result.problems == 0 else 1


def run_place(args: argparse.Namespace) -> int:
    """Place components; exit 0 all lines applied, 1 line problems, 4 internal error."""
    try:
        path = check_input(args.placement)
        pcb = find_pcb([path], args.pcb)
        log = log_path(path)
        if same_file(log, pcb):
            raise InputError(f"the log of {path.name} would replace {log.name}")
        if not args.force:  # the questions PlaceOnPcb.pas asked
            if path.resolve().parent != pcb.parent:
                raise InputError(
                    f"{path.name} is not in the folder of {pcb.name} (use --force to apply anyway)"
                )
            if path.stat().st_mtime < pcb.stat().st_mtime:
                raise InputError(
                    f"{path.name} is older than {pcb.name}; it probably no longer fits the board. "
                    "Save the board, run the Python tool again (tools/build_placement.py) or use "
                    "--force."
                )
        check_out(args.out, sorted({pcb.parent, path.parent}))
        lines = read_lines(path)
        if not has_work(lines) and not args.force:
            raise InputError(
                f"{path.name} holds no PLACE or KEEPOUT line (use --force to apply anyway)"
            )
    except (InputError, HandoffError) as exc:
        print(f"cfx pcb place: {exc}", file=sys.stderr)
        return 2
    try:
        session = PcbSession.open(pcb)
    except Exception as exc:  # altium-monkey raises various errors on unreadable files
        print(f"cfx pcb place: cannot read {pcb.name}: {exc}", file=sys.stderr)
        return 2
    try:
        result = Placer(session).apply(lines)
        data = session.to_bytes()
    except Exception as exc:  # PlaceAbort or a failing save: nothing is written
        print(f"cfx pcb place: internal error, nothing written: {exc}", file=sys.stderr)
        return 4
    text = "\n".join(result.log) + "\n"
    if args.out is not None:
        try:
            files = [(log.name, text.replace("\n", "\r\n").encode("utf-8")), (pcb.name, data)]
            written = write_copy(args.out, files, "pcb place --out")
        except InputError as exc:
            print(f"cfx pcb place: {exc}", file=sys.stderr)
            return 2
        target = written[-1]
    else:
        others = [path.resolve().parent] if path.resolve().parent != pcb.parent else []
        with WriteSession(
            pcb.parent,
            [log, pcb],
            "pcb place",
            allow_altium=args.allow_altium,
            extra_roots=others,
        ) as write:
            write.write_text(log, text)  # log first: schritt.py expects the PcbDoc to be newer
            write.write_bytes(pcb, data)
        for snapshot in write.snapshots:
            print(snapshot.describe())
        target = pcb
    print(
        f"{path.name}: {result.summary()}" + f" {result.problems} problems" * bool(result.problems)
    )
    print(
        "Ratsnest, net lengths and the pad/via cache are not recalculated; Altium does that "
        "when the board changes (move a part or Design > Netlist > Clean All Nets)."
    )
    print(f"written: {target}")
    return 0 if result.problems == 0 else 1

"""``cfx sch …``: schematic commands that replace the template's DelphiScripts."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from copperfox.commands._output import InputError, check_out, write_copy
from copperfox.guard import WriteSession
from copperfox.io.handoff import HandoffError, log_path, read_text
from copperfox.sch.apply_job import Executor, dropbox_root_of


def register(subparsers: argparse._SubParsersAction) -> None:
    """Add ``cfx sch`` and its sub-commands."""
    sch = subparsers.add_parser("sch", help="edit schematic sheets")
    commands = sch.add_subparsers(dest="sch_command", metavar="COMMAND", required=True)
    job = commands.add_parser(
        "apply-job",
        help="execute a job.txt (replaces PlaceFromNetlist.pas)",
        description="Execute a job.txt of the Altium project template. Writes the sheets named "
        "in the job in place (with a snapshot first) and <job>.log next to the job.",
    )
    job.add_argument("job", type=Path, help="job.txt from build_job.py")
    job.add_argument("--blank", type=Path, help="start every sheet from this blank SchDoc")
    job.add_argument("--out", type=Path, help="write the sheets and the log into this folder")
    job.add_argument(
        "--force",
        action="store_true",
        help="also fill sheets that already hold placed objects (components, wires, labels …)",
    )
    job.add_argument(
        "--allow-altium",
        action="store_true",
        help="write although Altium runs (only if the sheets are closed in Altium)",
    )
    job.set_defaults(func=run_apply_job)


def run_apply_job(args: argparse.Namespace) -> int:
    """Execute a job; exit 0 without errors, 1 with errors.

    As PlaceFromNetlist did, every sheet whose block reaches SAVE is written, also when some of
    its lines failed (job.log lists them); refused, unreadable or unsaved sheets are not.
    """
    job = args.job.resolve()
    if not job.is_file():
        print(f"cfx sch apply-job: job not found: {job}", file=sys.stderr)
        return 2
    try:
        text = read_text(job)  # build_job.py writes Windows-1252
    except HandoffError as exc:
        print(f"cfx sch apply-job: {exc}", file=sys.stderr)
        return 2
    executor = Executor(
        blank=args.blank.resolve() if args.blank else None,
        dropbox_root=dropbox_root_of(job),
        force=args.force,
    )
    for number, line in enumerate(text.splitlines(), start=1):
        executor.execute(number, line.strip())
    if executor.state.value == "sheet":
        executor.error(f"job ended without SAVE: {executor.target}")
    executor.log.append(f"Done: {len(executor.outputs)} sheets, {executor.errors} errors.")
    log_text = "\n".join(executor.log) + "\n"
    print("\n".join(line for line in executor.log if not line.startswith("  ")))

    if args.out is not None:
        try:
            check_out(args.out, sorted({job.parent, *executor.sources}))
            files = [(target.name, data) for target, data in executor.outputs.items()]
            log_bytes = log_text.replace("\n", "\r\n").encode("utf-8")
            write_copy(args.out, [*files, (log_path(job).name, log_bytes)], "sch apply-job --out")
        except InputError as exc:
            print(f"cfx sch apply-job: {exc}", file=sys.stderr)
            return 2
        return 0 if executor.errors == 0 else 1

    log = log_path(job)
    targets = [log, *executor.outputs]
    with WriteSession(
        job.parent, targets, "sch apply-job", allow_altium=args.allow_altium
    ) as write:
        write.write_text(log, log_text)
        for target, data in executor.outputs.items():
            write.write_bytes(target, data)
    for snapshot in write.snapshots:
        print(snapshot.describe())
    return 0 if executor.errors == 0 else 1

"""Checks behind ``cfx doctor``: is this machine and this project folder ready for the commands?

Every check gives one :class:`Check` with a status: ``ok``; ``note`` (works, but differently or
with less, e.g. without git the snapshots are copies); ``problem`` (a command will refuse or
fail). Nothing is written: the lock check opens Altium files for a moment without sharing, as
the write guard does, and closes them again.
"""

from __future__ import annotations

import importlib.metadata
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path

import copperfox
from copperfox import guard

MIN_PYTHON = (3, 12)
ALTIUM_SUFFIXES = (".pcbdoc", ".schdoc", ".pcblib", ".schlib", ".prjpcb")
ASK = object()
"""Default of :func:`check_altium`: look at the process list."""


class Status(StrEnum):
    """Outcome of one check."""

    OK = "ok"
    NOTE = "note"
    PROBLEM = "problem"


@dataclass(frozen=True)
class Check:
    """One line of the doctor's report."""

    name: str
    status: Status
    detail: str

    def line(self) -> str:
        """The check as a report line."""
        return f"{self.status.value:<7} {self.name}: {self.detail}"

    def as_dict(self) -> dict[str, str]:
        """The check for JSON output."""
        return {k: str(v) for k, v in asdict(self).items()}


def _pinned(dist: str) -> str | None:
    """The version copperfox pins for ``dist`` (``dist==X`` in its requirements), or None."""
    try:
        requirements = importlib.metadata.requires("copperfox") or []
    except importlib.metadata.PackageNotFoundError:
        return None
    for requirement in requirements:
        match = re.fullmatch(rf"{re.escape(dist)}\s*==\s*([^\s;]+)(\s*;.*)?", requirement.strip())
        if match:
            return match.group(1)
    return None


def _installed(dist: str) -> str | None:
    try:
        return importlib.metadata.version(dist)
    except importlib.metadata.PackageNotFoundError:
        return None


def check_python(version: tuple[int, ...] = tuple(sys.version_info[:3])) -> Check:
    """Python is new enough for CopperFox."""
    text = ".".join(map(str, version))
    if tuple(version[:2]) >= MIN_PYTHON:
        return Check("python", Status.OK, f"{text} ({sys.executable})")
    need = ".".join(map(str, MIN_PYTHON))
    return Check("python", Status.PROBLEM, f"{text}; CopperFox needs {need} or newer")


def check_altium_monkey(installed: str | None = None, pinned: str | None = None) -> Check:
    """altium-monkey is installed in exactly the version CopperFox is pinned to (L14)."""
    installed = installed if installed is not None else _installed("altium-monkey")
    pinned = pinned if pinned is not None else _pinned("altium-monkey")
    if installed is None:
        return Check("altium-monkey", Status.PROBLEM, "not installed")
    if pinned is None:
        return Check("altium-monkey", Status.NOTE, f"{installed}; pin unknown (copperfox metadata)")
    if installed != pinned:
        return Check(
            "altium-monkey",
            Status.PROBLEM,
            f"{installed} installed, CopperFox is tested with {pinned} only (it reaches into "
            f"internals); install altium-monkey=={pinned}",
        )
    return Check("altium-monkey", Status.OK, installed)


def check_shapely() -> Check:
    """shapely (geometry of the pour) is installed."""
    version = _installed("shapely")
    if version is None:
        return Check(
            "shapely", Status.PROBLEM, "not installed (cfx pcb pour-gnd and repour need it)"
        )
    return Check("shapely", Status.OK, version)


def check_opencascade(available: bool | None = None) -> Check:
    """OpenCascade for sizing 3D bodies from STEP solids (optional)."""
    if available is None:
        from copperfox.io.step import opencascade_available

        available = opencascade_available()
    if available:
        return Check("opencascade", Status.OK, _installed("cadquery-ocp") or "available")
    return Check(
        "opencascade",
        Status.NOTE,
        "not installed: cfx lib create-parts sizes 3D bodies with altium-monkey's estimate, "
        "which counts loose curves and can come out wider (pip install cadquery-ocp)",
    )


def check_git() -> Check:
    """git on the PATH, for snapshots of tracked files (E18)."""
    try:
        result = subprocess.run(["git", "--version"], capture_output=True, text=True, check=False)
    except OSError:
        result = None
    if result is None or result.returncode != 0:
        return Check(
            "git",
            Status.NOTE,
            "not found: files are secured as copies in .cfx/History instead of git snapshots",
        )
    return Check("git", Status.OK, result.stdout.strip())


def check_altium(running: object = ASK) -> Check:
    """Altium Designer is not running (the write guard refuses writes while it does).

    ``running`` is what :func:`guard.altium_running` returned (True, False or None for "cannot
    tell"); left away, it is asked now.
    """
    if running is ASK:
        running = guard.altium_running()
    match running:
        case False:
            return Check("altium", Status.OK, "Altium Designer is not running")
        case True:
            return Check(
                "altium",
                Status.NOTE,
                "Altium Designer is running: writes in place are refused unless the files are "
                "closed in Altium and --allow-altium is given (copies with --out are not affected)",
            )
        case _:
            return Check(
                "altium",
                Status.PROBLEM,
                "cannot tell whether Altium Designer runs (process list failed); writes in place "
                "are refused as if it did",
            )


def check_venv(prefix: str = sys.prefix) -> Check:
    """The Python environment lies outside Dropbox (E9)."""
    if "dropbox" in prefix.lower():
        return Check(
            "environment",
            Status.NOTE,
            f"{prefix} lies in a Dropbox folder; keep the venv outside (decision E9)",
        )
    return Check("environment", Status.OK, prefix)


def check_folder(folder: Path) -> list[Check]:
    """The project folder: exists, git or not, Altium files present and free to write."""
    folder = folder.resolve()
    if not folder.is_dir():
        return [Check("folder", Status.PROBLEM, f"{folder} is not a folder")]
    checks = []
    root = guard.git_root(folder)
    if root is None:
        checks.append(
            Check("folder", Status.NOTE, f"{folder}: no git repository, backups are copies")
        )
    else:
        checks.append(Check("folder", Status.OK, f"{folder} (git repository {root})"))
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in ALTIUM_SUFFIXES)
    if not files:
        checks.append(Check("altium files", Status.NOTE, "none in this folder"))
        return checks
    counts: dict[str, int] = {}
    for path in files:
        counts[path.suffix] = counts.get(path.suffix, 0) + 1
    summary = ", ".join(f"{n} {suffix}" for suffix, n in sorted(counts.items()))
    checks.append(Check("altium files", Status.OK, summary))
    held = [p.name for p in files if guard.is_locked(p)]
    if held:
        checks.append(
            Check(
                "file access",
                Status.PROBLEM,
                f"cannot be opened for writing (open in another program, or read-only): "
                f"{', '.join(held)}",
            )
        )
    else:
        checks.append(Check("file access", Status.OK, "no Altium file is held by another program"))
    return checks


def run_checks(folder: Path | None) -> list[Check]:
    """All checks: the installation, then the folder (if given)."""
    checks = [
        Check("copperfox", Status.OK, copperfox.__version__),
        check_python(),
        check_altium_monkey(),
        check_shapely(),
        check_opencascade(),
        check_git(),
        check_altium(),
        check_venv(),
    ]
    if folder is not None:
        checks += check_folder(folder)
    return checks


def exit_code(checks: list[Check]) -> int:
    """0 without problems, 1 with at least one."""
    return int(any(c.status is Status.PROBLEM for c in checks))

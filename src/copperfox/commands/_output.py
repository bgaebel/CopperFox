"""Shared output handling of the commands: input errors, the ``--out`` copy folder."""

from __future__ import annotations

import os
from pathlib import Path

from copperfox.guard import WriteSession


class InputError(Exception):
    """An input that the command refuses before touching anything (exit code 2)."""


def _same_or_inside(path: Path, folder: Path) -> bool:
    """True if path is folder or lies inside it, also through aliases (\\\\?\\, UNC, junctions).

    Compares file identity (``os.path.samefile``) for path and each existing ancestor, and the
    normalised real paths for the rest.
    """
    real_folder = os.path.normcase(os.path.realpath(folder))
    for candidate in (path, *path.parents):
        if candidate.exists():
            try:
                if os.path.samefile(candidate, folder):
                    return True
            except OSError:
                pass
        real = os.path.normcase(os.path.realpath(candidate))
        if real == real_folder:
            return True
    return False


def check_out(out: Path | None, folders: list[Path]) -> None:
    """``--out`` is for a copy elsewhere: refuse a folder that is (or lies in) a source folder."""
    if out is None:
        return
    if out.exists() and not out.is_dir():
        raise InputError(f"--out {out} is a file, not a folder")
    for folder in folders:
        if _same_or_inside(out, folder):
            raise InputError(
                f"--out {out} lies inside the source folder {folder}; it is meant for a copy "
                "elsewhere (leave --out away to write in place, with a snapshot first)"
            )


def write_copy(out: Path, files: list[tuple[str, bytes]], reason: str) -> list[Path]:
    """Write files into the copy folder, all or nothing; refuses two files of the same name."""
    names = [name for name, _ in files]
    folded = [n.casefold() for n in names]  # Windows: Part.PcbLib and part.pcblib collide
    doubles = sorted({n for n in names if folded.count(n.casefold()) > 1})
    if doubles:
        raise InputError(f"two outputs would get the same name in --out: {', '.join(doubles)}")
    out = out.resolve()
    try:
        out.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise InputError(f"cannot create the --out folder {out}: {exc}") from exc
    targets = [out / name for name in names]
    # a copy folder is not a project folder: Altium may run, it does not know these files
    with WriteSession(out, targets, reason, allow_altium=True) as write:
        for target, (_, data) in zip(targets, files, strict=True):
            write.write_bytes(target, data)
    return targets

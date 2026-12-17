"""Guarded writes to project files (gap L11).

Every command that changes Altium files goes through :class:`WriteSession`:

1. all targets must lie inside the project folder (or another declared root, e.g. the shared
   Libraries folder);
2. no editor may hold them: a file locked by another process is refused, and so is any write
   while Altium Designer runs, because Altium could later save its older copy over ours
   (override with ``allow_altium=True`` once the document is known to be closed);
3. the current state is secured first: files tracked by git as a snapshot commit under
   ``refs/cfx/snapshots/`` (branch, index and working tree stay untouched; nothing at all if
   they equal HEAD), all other files as a copy under ``.cfx/History/<stamp>/`` in their root
   folder (the backup folder ignores itself in git);
4. new contents go to temporary files next to the targets and replace them only when the whole
   session succeeded. If putting one file in place fails, the files already replaced get their
   old contents back, so the targets are either all new or all old. Modification times rise
   in the order the files were written: a log written before its PcbDoc is never newer than
   the PcbDoc (the template's ``schritt.py`` reads the stage state from these times).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum, auto
from pathlib import Path

ALTIUM_PROCESSES = ("X2.EXE", "DXP.EXE")
TEMP_SUFFIX = ".cfx-tmp"
OLD_SUFFIX = ".cfx-old"


class GuardError(RuntimeError):
    """A write was refused, or failed and was rolled back; the targets are unchanged."""


class State(Enum):
    """Life cycle of a write session."""

    OPEN = auto()
    SECURED = auto()
    COMMITTED = auto()
    ABORTED = auto()


@dataclass
class Snapshot:
    """Where the state before the write can be restored from."""

    kind: str  # "git-ref", "git-head" or "copy"
    where: str

    def describe(self) -> str:
        """One line telling the user how to get the old files back."""
        match self.kind:
            case "git-ref":
                return f"previous state saved as git snapshot {self.where}"
            case "git-head":
                return f"files were committed and clean at {self.where}"
            case _:
                return f"previous files copied to {self.where}"


def altium_running() -> bool | None:
    """True if Altium Designer runs on this machine, None if that cannot be told.

    Windows only; elsewhere always False.
    """
    if sys.platform != "win32":
        return False
    try:
        result = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, check=False)
    except OSError:
        return None
    # tasklist writes in the console code page; decoding it as text can fail on a process name
    # with an umlaut, so decode the bytes leniently
    out = (result.stdout or b"").decode("ascii", errors="replace").upper()
    if result.returncode != 0 or '"' not in out:  # no process list at all
        return None
    return any(f'"{name}"' in out for name in ALTIUM_PROCESSES)


def is_locked(path: Path) -> bool:
    """True if another process holds the file so that it cannot be opened exclusively."""
    if not path.exists():
        return False
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateFileW.restype = wintypes.HANDLE
        kernel32.CreateFileW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        generic_read_write, no_sharing, open_existing = 0xC0000000, 0, 3
        handle = kernel32.CreateFileW(
            str(path), generic_read_write, no_sharing, None, open_existing, 0, None
        )
        if handle == wintypes.HANDLE(-1).value:
            return True
        kernel32.CloseHandle(handle)
        return False
    try:
        with open(path, "r+b"):
            return False
    except OSError:
        return True


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)


def _tracked(repo: Path, path: Path) -> bool:
    """True if git tracks the file."""
    if not path.is_relative_to(repo):
        return False
    rel = path.relative_to(repo).as_posix()
    return _git(repo, "ls-files", "--error-unmatch", "--", rel).returncode == 0


def _equals_head(repo: Path, path: Path) -> bool:
    """True if the file's content is the one committed at HEAD.

    Compares blob ids instead of trusting ``git status``, which skips files marked
    ``--assume-unchanged`` or ``--skip-worktree``.
    """
    rel = path.relative_to(repo).as_posix()
    committed = _git(repo, "rev-parse", "--verify", "--quiet", f"HEAD:{rel}").stdout.strip()
    current = _git(repo, "hash-object", "--", rel).stdout.strip()
    return bool(committed) and committed == current


def _in_commit(repo: Path, commit: str, path: Path) -> bool:
    """True if the commit holds the file's current content."""
    rel = path.relative_to(repo).as_posix()
    saved = _git(repo, "rev-parse", "--verify", "--quiet", f"{commit}:{rel}").stdout.strip()
    current = _git(repo, "hash-object", "--", rel).stdout.strip()
    return bool(saved) and saved == current


def same_file(a: Path, b: Path) -> bool:
    """True if two paths name the same file, also via UNC, ``\\\\?\\``, case or short names.

    For files that do not exist yet the parent folders are compared and the names without case.
    """
    a, b = Path(a), Path(b)
    if os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b)):
        return True
    try:
        if a.exists() and b.exists():
            return os.path.samefile(a, b)
        (base_a, rest_a), (base_b, rest_b) = _existing_part(a), _existing_part(b)
        return bool(rest_a) and rest_a == rest_b and os.path.samefile(base_a, base_b)
    except OSError:
        return False


def _existing_part(path: Path) -> tuple[Path, tuple[str, ...]]:
    """Deepest existing folder of path and the rest of the path below it (without case)."""
    path = Path(os.path.abspath(path))
    rest: list[str] = []
    while not path.exists():
        if path.parent == path:
            raise OSError(f"no part of {path} exists")
        rest.append(path.name.casefold())
        path = path.parent
    return path, tuple(reversed(rest))


def git_root(path: Path) -> Path | None:
    """Top folder of the git repository containing path, or None."""
    try:
        result = _git(path, "rev-parse", "--show-toplevel")
    except OSError:
        return None
    return Path(result.stdout.strip()) if result.returncode == 0 else None


@dataclass
class WriteSession:
    """Write a set of project files safely; use as a context manager.

    >>> with WriteSession(project_dir, [pcb_path], "route") as session:
    ...     session.write_bytes(pcb_path, data)
    """

    project_dir: Path
    targets: list[Path]
    reason: str
    allow_altium: bool = False
    extra_roots: list[Path] = field(default_factory=list)
    state: State = State.OPEN
    snapshots: list[Snapshot] = field(default_factory=list)
    _pending: dict[Path, Path] = field(default_factory=dict)
    _made_dirs: list[Path] = field(default_factory=list)  # folders created for new files

    def __post_init__(self) -> None:
        self.project_dir = Path(self.project_dir).resolve()
        self.targets = [Path(t).resolve() for t in self.targets]
        self.extra_roots = [Path(r).resolve() for r in self.extra_roots]
        for i, first in enumerate(self.targets):  # all or nothing needs distinct files
            for second in self.targets[i + 1 :]:
                if same_file(first, second):
                    raise GuardError(f"{first} and {second} are the same file")

    def root_of(self, target: Path) -> Path | None:
        """The allowed root folder that contains target, or None."""
        for root in (self.project_dir, *self.extra_roots):
            if target.is_relative_to(root):
                return root
        return None

    # checks -----------------------------------------------------------------------------------

    def check(self) -> None:
        """Refuse targets outside the project, locked files and a running Altium."""
        for target in self.targets:
            if self.root_of(target) is None:
                raise GuardError(f"{target} lies outside the project folder {self.project_dir}")
            if is_locked(target):
                raise GuardError(f"{target.name} is open in another program; close it first")
        if self.allow_altium:
            return
        match altium_running():
            case True:
                raise GuardError(
                    "Altium Designer is running; it could later save its older copy over this "
                    "change. Close the documents in Altium (or Altium itself) and repeat, or "
                    "pass --allow-altium once they are closed."
                )
            case None:
                raise GuardError(
                    "cannot tell whether Altium Designer is running (process list failed); "
                    "pass --allow-altium if it is not"
                )

    def secure(self) -> list[Snapshot]:
        """Save the current state of the targets before anything is written."""
        snapshots = []
        for root in (self.project_dir, *self.extra_roots):
            mine = [t for t in self.targets if self.root_of(t) == root and t.exists()]
            if mine:  # nothing to secure where all targets are new files
                snapshots.extend(self._secure_root(root, mine))
        return snapshots

    def _secure_root(self, folder: Path, existing: list[Path]) -> list[Snapshot]:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        snapshots = []
        repo = git_root(folder)
        tracked = [t for t in existing if repo is not None and _tracked(repo, t)]
        if tracked:
            unchanged = all(_equals_head(repo, t) for t in tracked)
            if unchanged:
                head = _git(repo, "rev-parse", "--short", "HEAD").stdout.strip()
                snapshots.append(Snapshot("git-head", head))
            else:
                commit = _git(repo, "stash", "create", f"cfx {self.reason}").stdout.strip()
                ref = f"refs/cfx/snapshots/{stamp}"
                if commit and _git(repo, "update-ref", ref, commit).returncode == 0:
                    snapshots.append(Snapshot("git-ref", ref))
                    # git stash skips files marked --assume-unchanged/--skip-worktree: copy
                    # every target whose content the snapshot does not hold
                    tracked = [t for t in tracked if _in_commit(repo, commit, t)]
                else:
                    tracked = []  # git could not save them: copy them as well
        copies = [t for t in existing if t not in tracked]
        if copies:
            backups = folder / ".cfx" / "History"  # Altium's name: library indexes skip it
            backup = backups / stamp
            for target in copies:
                dest = backup / target.relative_to(folder)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, dest)
            ignore = backups / ".gitignore"  # copies of design files never reach git
            if not ignore.exists() or ignore.read_text(encoding="utf-8").strip() != "*":
                ignore.write_text("*\n", encoding="utf-8")
            snapshots.append(Snapshot("copy", str(backup)))
        return snapshots

    # writing ----------------------------------------------------------------------------------

    def write_bytes(self, target: Path, data: bytes) -> None:
        """Stage new contents for a target; they replace it when the session commits."""
        if self.state is not State.SECURED:
            raise GuardError("write_bytes outside an open session")
        target = Path(target).resolve()
        if target not in self.targets:
            raise GuardError(f"{target} was not declared as a target of this session")
        temp = target.with_name(target.name + TEMP_SUFFIX)
        missing = [d for d in (target.parent, *target.parent.parents) if not d.exists()]
        try:
            for folder in reversed(missing):  # a new file in a new folder (e.g. a new library)
                folder.mkdir()
                self._made_dirs.append(folder)
            temp.write_bytes(data)
        except OSError as exc:  # the session aborts: nothing is replaced, new folders go
            raise GuardError(f"cannot write {target}: {exc}") from exc
        self._pending.pop(target, None)  # a rewrite moves the file to the end of the order
        self._pending[target] = temp

    def write_text(self, target: Path, text: str, encoding: str = "utf-8") -> None:
        """Stage a text file (e.g. a log) with Windows line ends."""
        self.write_bytes(target, text.replace("\r\n", "\n").replace("\n", "\r\n").encode(encoding))

    def commit(self) -> None:
        """Move all staged files into place, all or nothing."""
        moved: list[tuple[Path, Path | None]] = []  # target, its old contents (renamed)
        try:
            for target, temp in self._pending.items():
                old = None
                if target.exists():
                    old = target.with_name(target.name + OLD_SUFFIX)
                    os.replace(target, old)
                moved.append((target, old))
                os.replace(temp, target)
        except OSError as exc:
            stuck = self._roll_back(moved)
            saved = " ".join(s.describe() for s in self.snapshots)
            if stuck:
                raise GuardError(
                    f"could not put {target.name} in place ({exc}), and could not restore "
                    f"{', '.join(stuck)}: those files hold NEW contents now (their old contents "
                    f"are in the *{OLD_SUFFIX} files next to them). {saved}"
                ) from exc
            raise GuardError(
                f"could not put {target.name} in place ({exc}); all files keep their old "
                f"contents. {saved}"
            ) from exc
        for _, old in moved:
            if old is not None:
                old.unlink(missing_ok=True)
        stamp = time.time_ns()
        for step, target in enumerate(self._pending):  # rising times in write order
            moment = max(stamp + step * 1_000_000, target.stat().st_mtime_ns)
            os.utime(target, ns=(moment, moment))
        self._pending.clear()
        self.state = State.COMMITTED

    def _roll_back(self, moved: list[tuple[Path, Path | None]]) -> list[str]:
        """Undo a partly done commit: old contents back, temp files away.

        Returns the names of targets that could not be restored.
        """
        stuck = []
        for target, old in reversed(moved):
            for attempt in range(3):  # ride out short-lived handles (scanner, Dropbox)
                try:
                    if old is not None and old.exists():
                        os.replace(old, target)
                    elif old is None:
                        target.unlink(missing_ok=True)  # was a new file
                    break
                except OSError:
                    time.sleep(0.2 * (attempt + 1))
            else:
                stuck.append(target.name)
        self.abort()
        return stuck

    def abort(self) -> list[str]:
        """Drop all staged files; the targets keep their old contents.

        Returns the names of temp files that could not be removed (left for the user).
        """
        left = []
        for temp in self._pending.values():
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                left.append(temp.name)
        self._pending.clear()
        for folder in reversed(self._made_dirs):  # deepest first; only if still empty
            try:
                folder.rmdir()
            except OSError:
                pass
        self._made_dirs.clear()
        self.state = State.ABORTED
        return left

    def __enter__(self) -> WriteSession:
        match self.state:
            case State.OPEN:
                self.check()
                try:
                    self.snapshots = self.secure()
                except OSError as exc:
                    raise GuardError(f"could not save the current state first: {exc}") from exc
                self.state = State.SECURED
                return self
            case _:
                raise GuardError(f"session cannot be entered in state {self.state.name}")

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is None:
            self.commit()
        else:
            self.abort()

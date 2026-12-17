"""Tests for copperfox.guard (gap L11): confinement, snapshot, atomic commit and abort."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from copperfox import guard
from copperfox.guard import GuardError, State, WriteSession

REAL_ALTIUM_RUNNING = guard.altium_running  # setUp replaces it with a stub


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
    ).stdout.strip()


class GuardTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.board = self.project / "board.PcbDoc"
        self.board.write_bytes(b"old board")
        patcher = mock.patch.object(guard, "altium_running", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_target_outside_project_is_refused(self) -> None:
        outside = self.root / "other.PcbDoc"
        with self.assertRaises(GuardError):
            with WriteSession(self.project, [outside], "test"):
                pass
        self.assertFalse(outside.exists())

    def test_running_altium_is_refused_unless_allowed(self) -> None:
        with mock.patch.object(guard, "altium_running", return_value=True):
            with self.assertRaises(GuardError):
                with WriteSession(self.project, [self.board], "test"):
                    pass
            with WriteSession(self.project, [self.board], "test", allow_altium=True) as s:
                s.write_bytes(self.board, b"new")
        self.assertEqual(self.board.read_bytes(), b"new")

    def test_commit_replaces_and_copy_backup_outside_git(self) -> None:
        with mock.patch.object(guard, "git_root", return_value=None):
            with WriteSession(self.project, [self.board], "test") as session:
                session.write_bytes(self.board, b"new board")
                self.assertEqual(self.board.read_bytes(), b"old board")  # not yet replaced
        self.assertEqual(session.state, State.COMMITTED)
        self.assertEqual(self.board.read_bytes(), b"new board")
        self.assertEqual(session.snapshots[0].kind, "copy")
        self.assertEqual(
            (Path(session.snapshots[0].where) / "board.PcbDoc").read_bytes(), b"old board"
        )
        self.assertEqual(list(self.project.glob("*" + guard.TEMP_SUFFIX)), [])

    def test_error_inside_session_keeps_old_file(self) -> None:
        with self.assertRaises(ValueError):
            with WriteSession(self.project, [self.board], "test") as session:
                session.write_bytes(self.board, b"half written")
                raise ValueError("command failed")
        self.assertEqual(session.state, State.ABORTED)
        self.assertEqual(self.board.read_bytes(), b"old board")
        self.assertEqual(list(self.project.glob("*" + guard.TEMP_SUFFIX)), [])

    def test_undeclared_target_is_refused(self) -> None:
        with self.assertRaises(GuardError):
            with WriteSession(self.project, [self.board], "test") as session:
                session.write_bytes(self.project / "sneaky.SchDoc", b"x")
        self.assertFalse((self.project / "sneaky.SchDoc").exists())

    def test_git_snapshot_of_dirty_file_leaves_repo_untouched(self) -> None:
        git(self.project, "init", "-q")
        git(self.project, "-c", "user.name=t", "-c", "user.email=t@t", "add", ".")
        git(self.project, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
        self.board.write_bytes(b"edited in Altium")  # uncommitted change
        status_before = git(self.project, "status", "--porcelain")
        with WriteSession(self.project, [self.board], "route") as session:
            session.write_bytes(self.board, b"routed")
        self.assertEqual(session.snapshots[0].kind, "git-ref")
        self.assertEqual(
            git(self.project, "show", f"{session.snapshots[0].where}:board.PcbDoc"),
            "edited in Altium",
        )
        self.assertEqual(git(self.project, "status", "--porcelain"), status_before)
        self.assertEqual(git(self.project, "stash", "list"), "")

    def test_clean_git_file_records_head(self) -> None:
        git(self.project, "init", "-q")
        git(self.project, "-c", "user.name=t", "-c", "user.email=t@t", "add", ".")
        git(self.project, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
        with WriteSession(self.project, [self.board], "route") as session:
            session.write_bytes(self.board, b"routed")
        self.assertEqual(session.snapshots[0].kind, "git-head")

    def test_second_root_and_write_order_times(self) -> None:
        libs = self.root / "Libraries"
        libs.mkdir()
        lib = libs / "Parts.SchLib"
        log = self.project / "routing_kurz.log"
        with mock.patch.object(guard, "git_root", return_value=None):
            with self.assertRaises(GuardError):
                with WriteSession(self.project, [lib], "lib"):
                    pass
            with WriteSession(
                self.project, [log, self.board, lib], "lib", extra_roots=[libs]
            ) as session:
                session.write_text(log, "Done\n")
                session.write_bytes(self.board, b"routed")
                session.write_bytes(lib, b"lib")
        self.assertEqual(log.read_bytes(), b"Done\r\n")
        self.assertLessEqual(log.stat().st_mtime_ns, self.board.stat().st_mtime_ns)
        self.assertLessEqual(self.board.stat().st_mtime_ns, lib.stat().st_mtime_ns)
        self.assertEqual([s.kind for s in session.snapshots], ["copy"])  # lib did not exist yet

    @unittest.skipUnless(sys.platform == "win32", "Windows sharing modes")
    def commit_repo(self) -> None:
        git(self.project, "init", "-q")
        (self.project / ".gitignore").write_text("*.log\n", encoding="utf-8")
        git(self.project, "-c", "user.name=t", "-c", "user.email=t@t", "add", ".")
        git(self.project, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")

    def test_failed_replace_rolls_back_all_files(self) -> None:
        log = self.project / "routing_kurz.log"
        log.write_bytes(b"old log")
        real_replace = guard.os.replace

        def failing(src, dst):
            if str(src).endswith("board.PcbDoc" + guard.TEMP_SUFFIX):
                raise PermissionError("held by another program")
            return real_replace(src, dst)

        with mock.patch.object(guard, "git_root", return_value=None):
            with mock.patch.object(guard.os, "replace", side_effect=failing):
                with self.assertRaises(GuardError) as caught:
                    with WriteSession(self.project, [log, self.board], "route") as session:
                        session.write_bytes(log, b"new log")
                        session.write_bytes(self.board, b"new board")
        self.assertIn("old contents", str(caught.exception))
        self.assertEqual(log.read_bytes(), b"old log")
        self.assertEqual(self.board.read_bytes(), b"old board")
        self.assertEqual(session.state, State.ABORTED)
        leftovers = [p.name for p in self.project.iterdir() if p.name.endswith(("tmp", "old"))]
        self.assertEqual(leftovers, [])

    def test_tracked_files_in_git_untracked_copied_outside_git(self) -> None:
        self.commit_repo()
        log = self.project / "routing_kurz.log"  # ignored by git, exists from an earlier run
        log.write_bytes(b"old log")
        with WriteSession(self.project, [log, self.board], "route") as session:
            session.write_text(log, "new log")
            session.write_bytes(self.board, b"routed")
        kinds = [s.kind for s in session.snapshots]
        self.assertEqual(kinds, ["git-head", "copy"])  # board clean at HEAD, log copied
        backup = Path(session.snapshots[1].where)
        self.assertEqual((backup / "routing_kurz.log").read_bytes(), b"old log")
        self.assertFalse((backup / "board.PcbDoc").exists())
        self.assertEqual(git(self.project, "status", "--porcelain"), "M board.PcbDoc")

    def test_assume_unchanged_file_is_still_secured(self) -> None:
        self.commit_repo()
        git(self.project, "update-index", "--assume-unchanged", "board.PcbDoc")
        self.board.write_bytes(b"uncommitted edit")
        with WriteSession(self.project, [self.board], "route") as session:
            session.write_bytes(self.board, b"routed")
        self.assertNotEqual(session.snapshots[0].kind, "git-head")
        if session.snapshots[0].kind == "copy":
            saved = (Path(session.snapshots[0].where) / "board.PcbDoc").read_bytes()
        else:
            saved = git(self.project, "show", f"{session.snapshots[0].where}:board.PcbDoc")
            saved = saved.encode()
        self.assertEqual(saved, b"uncommitted edit")

    def test_skip_worktree_file_is_copied_when_stash_skips_it(self) -> None:
        other = self.project / "other.txt"
        other.write_text("v1", encoding="utf-8")
        self.commit_repo()
        git(self.project, "update-index", "--skip-worktree", "board.PcbDoc")
        self.board.write_bytes(b"uncommitted edit")
        other.write_text("v2", encoding="utf-8")  # makes git stash create succeed
        with WriteSession(self.project, [self.board], "route") as session:
            session.write_bytes(self.board, b"routed")
        copies = [s for s in session.snapshots if s.kind == "copy"]
        self.assertEqual(len(copies), 1)
        saved = Path(copies[0].where) / "board.PcbDoc"
        self.assertEqual(saved.read_bytes(), b"uncommitted edit")

    def test_backup_folder_ignores_itself(self) -> None:
        self.commit_repo()
        (self.project / ".cfx").mkdir()
        (self.project / ".cfx" / ".gitignore").write_text("notes.txt\n", encoding="utf-8")
        git(self.project, "-c", "user.name=t", "-c", "user.email=t@t", "add", ".")
        git(self.project, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "cfx")
        new = self.project / "untracked.PcbDoc"
        new.write_bytes(b"untracked")
        with WriteSession(self.project, [new], "route") as session:
            session.write_bytes(new, b"routed")
        status = git(self.project, "status", "--porcelain", "-uall")
        self.assertNotIn(".cfx/History", status)

    def test_failed_restore_is_reported(self) -> None:
        log = self.project / "a.log"
        log.write_bytes(b"old log")
        real_replace = guard.os.replace

        def failing(src, dst):
            if str(src).endswith("board.PcbDoc" + guard.TEMP_SUFFIX):
                raise PermissionError("held")
            if str(src).endswith("a.log" + guard.OLD_SUFFIX):
                raise PermissionError("restore held")
            return real_replace(src, dst)

        with mock.patch.object(guard, "git_root", return_value=None):
            with mock.patch.object(guard.os, "replace", side_effect=failing):
                with mock.patch.object(guard.time, "sleep"):
                    with self.assertRaises(GuardError) as caught:
                        with WriteSession(self.project, [log, self.board], "x") as session:
                            session.write_bytes(log, b"new log")
                            session.write_bytes(self.board, b"new board")
        self.assertIn("NEW contents", str(caught.exception))
        self.assertIn("a.log", str(caught.exception))
        self.assertEqual(session.state, State.ABORTED)

    def test_abort_survives_a_held_temp_file(self) -> None:
        real_unlink = Path.unlink

        def failing(self_path, missing_ok=False):
            if self_path.name.endswith(guard.TEMP_SUFFIX):
                raise PermissionError("held")
            return real_unlink(self_path, missing_ok=missing_ok)

        with mock.patch.object(guard, "git_root", return_value=None):
            with mock.patch.object(Path, "unlink", failing):
                with self.assertRaises(ValueError):  # the command's own error comes through
                    with WriteSession(self.project, [self.board], "x") as session:
                        session.write_bytes(self.board, b"new")
                        raise ValueError("command failed")
        self.assertEqual(session.state, State.ABORTED)
        self.assertEqual(self.board.read_bytes(), b"old board")

    def test_unknown_altium_state_is_refused(self) -> None:
        with mock.patch.object(guard, "altium_running", return_value=None):
            with self.assertRaises(GuardError):
                with WriteSession(self.project, [self.board], "test"):
                    pass
        failed = subprocess.CompletedProcess([], 1, stdout=b"ERROR: no access", stderr=b"")
        with mock.patch.object(guard.sys, "platform", "win32"):
            with mock.patch.object(guard.subprocess, "run", return_value=failed):
                self.assertIsNone(REAL_ALTIUM_RUNNING())
            with mock.patch.object(guard.subprocess, "run", side_effect=OSError):
                self.assertIsNone(REAL_ALTIUM_RUNNING())

    def test_process_list_in_the_console_code_page(self) -> None:
        # "Prüfung.exe" in code page 850: the byte 0x81 is not valid in the ANSI code page
        listing = b'"Pr\x81fung.exe","12","Console","1","1.000 K"\r\n'
        with mock.patch.object(guard.sys, "platform", "win32"):
            for extra, expected in ((b"", False), (b'"X2.EXE","7","Console","1","9 K"\r\n', True)):
                done = subprocess.CompletedProcess([], 0, stdout=listing + extra, stderr=b"")
                with mock.patch.object(guard.subprocess, "run", return_value=done):
                    self.assertIs(REAL_ALTIUM_RUNNING(), expected)

    def test_file_held_by_another_program_is_refused(self) -> None:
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
        self.assertFalse(guard.is_locked(self.board))
        handle = kernel32.CreateFileW(str(self.board), 0x80000000, 0, None, 3, 0, None)
        try:
            self.assertTrue(guard.is_locked(self.board))
            with self.assertRaises(GuardError):
                with WriteSession(self.project, [self.board], "test"):
                    pass
        finally:
            kernel32.CloseHandle(handle)
        self.assertEqual(self.board.read_bytes(), b"old board")


if __name__ == "__main__":
    unittest.main()

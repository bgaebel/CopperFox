"""Tests for cfx doctor (copperfox.doctor): checks of the installation and a project folder."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from copperfox import doctor
from copperfox.cli import main
from copperfox.doctor import Status


def run_cfx(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class InstallationChecksTest(unittest.TestCase):
    def test_python_version(self) -> None:
        self.assertIs(doctor.check_python((3, 12, 0)).status, Status.OK)
        old = doctor.check_python((3, 11, 9))
        self.assertIs(old.status, Status.PROBLEM)
        self.assertIn("3.12", old.detail)

    def test_altium_monkey_must_match_the_pin(self) -> None:
        self.assertIs(doctor.check_altium_monkey("1.0", "1.0").status, Status.OK)
        other = doctor.check_altium_monkey("2.0", "1.0")
        self.assertIs(other.status, Status.PROBLEM)
        self.assertIn("altium-monkey==1.0", other.detail)
        with mock.patch.object(doctor, "_installed", return_value=None):
            self.assertIs(doctor.check_altium_monkey(pinned="1.0").status, Status.PROBLEM)

    def test_pin_is_read_from_the_package_metadata(self) -> None:
        pin = doctor._pinned("altium-monkey")
        self.assertRegex(pin or "", r"^\d{4}\.\d+\.\d+$")
        self.assertIs(doctor.check_altium_monkey().status, Status.OK)  # the test venv

    def test_optional_parts_are_notes(self) -> None:
        self.assertIs(doctor.check_opencascade(False).status, Status.NOTE)
        self.assertIs(doctor.check_opencascade(True).status, Status.OK)
        with mock.patch.object(doctor.subprocess, "run", side_effect=OSError):
            self.assertIs(doctor.check_git().status, Status.NOTE)

    def test_altium_states(self) -> None:
        self.assertIs(doctor.check_altium(False).status, Status.OK)
        running = doctor.check_altium(True)
        self.assertIs(running.status, Status.NOTE)
        self.assertIn("--allow-altium", running.detail)
        self.assertIs(doctor.check_altium(None).status, Status.PROBLEM)

    def test_venv_in_dropbox_is_a_note(self) -> None:
        self.assertIs(doctor.check_venv(r"C:\Users\x\Dropbox\venv").status, Status.NOTE)
        self.assertIs(doctor.check_venv(r"C:\Users\x\.venvs\copperfox").status, Status.OK)


class FolderChecksTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)

    def by_name(self) -> dict[str, doctor.Check]:
        with mock.patch.object(doctor.guard, "git_root", return_value=None):
            return {c.name: c for c in doctor.check_folder(self.folder)}

    def test_missing_folder(self) -> None:
        (check,) = doctor.check_folder(self.folder / "nope")
        self.assertIs(check.status, Status.PROBLEM)

    def test_folder_without_altium_files(self) -> None:
        checks = self.by_name()
        self.assertIs(checks["folder"].status, Status.NOTE)  # no git: copies
        self.assertIs(checks["altium files"].status, Status.NOTE)
        self.assertNotIn("file access", checks)

    def test_counts_and_free_files(self) -> None:
        for name in ("a.PcbDoc", "b.SchDoc", "c.SchDoc", "notes.txt"):
            (self.folder / name).write_bytes(b"x")
        checks = self.by_name()
        self.assertEqual(checks["altium files"].detail, "1 .PcbDoc, 2 .SchDoc")
        self.assertIs(checks["file access"].status, Status.OK)

    @unittest.skipUnless(sys.platform == "win32", "sharing modes are a Windows matter")
    def test_file_held_by_another_handle(self) -> None:
        path = self.folder / "board.PcbDoc"
        path.write_bytes(b"x")
        with path.open("rb"):
            checks = self.by_name()
        self.assertIs(checks["file access"].status, Status.PROBLEM)
        self.assertIn("board.PcbDoc", checks["file access"].detail)
        self.assertEqual(doctor.exit_code(list(checks.values())), 1)


class CommandTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(doctor.guard, "altium_running", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_report_lines_and_exit_code(self) -> None:
        code, out, _ = run_cfx("doctor", self.tmp.name)
        self.assertEqual(code, 0, out)
        names = [line.split()[1].rstrip(":") for line in out.splitlines()]
        self.assertEqual(names[:3], ["copperfox", "python", "altium-monkey"])
        self.assertIn("altium", names)

    def test_json(self) -> None:
        with mock.patch.object(doctor, "check_python", return_value=doctor.check_python((3, 9))):
            code, out, _ = run_cfx("doctor", self.tmp.name, "--json")
        self.assertEqual(code, 1)
        report = json.loads(out)
        self.assertEqual(report["problems"], 1)
        python = next(c for c in report["checks"] if c["name"] == "python")
        self.assertEqual(python["status"], "problem")


if __name__ == "__main__":
    unittest.main()

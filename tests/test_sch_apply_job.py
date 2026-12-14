"""Tests for cfx sch apply-job (copperfox.sch.apply_job, commands.sch).

The unit tests use a blank sheet made by altium-monkey. The regression test runs the job of a
real project (needs CFX_TESTDATA and the template's blank sheet) and is skipped without them.
"""

from __future__ import annotations

import io
import os
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import altium_monkey as am

from copperfox import guard
from copperfox.cli import main
from copperfox.sch.apply_job import dropbox_root_of

HARNESS_JOB = """\
# harness test
DOC|{sheet}|1
PARAM|Title|Harness test
HARNESS|100|500|60|40|Bus|10
HENTRY|SDA|1|10
HENTRY|SCL|1|20
SIGHARNESS|160|480|300|480
WIRE|100|100|200|100
NETLABEL|120|100|N1
SAVE
END
"""


def run_cfx(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


def objects_of(doc: am.AltiumSchDoc, name: str) -> list:
    return [o for o in doc.objects if type(o).__name__ == name]


class ApplyJobTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.sheet = self.folder / "Main.SchDoc"
        am.AltiumSchDoc().save(self.sheet)
        time.sleep(0.02)
        self.job = self.folder / "job.txt"
        self.job.write_bytes(HARNESS_JOB.format(sheet=self.sheet).encode("cp1252"))
        patcher = mock.patch.object(guard, "altium_running", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_in_place_with_harness(self) -> None:
        code, out, _ = run_cfx("sch", "apply-job", str(self.job))
        self.assertEqual(code, 0, out)
        log = self.folder / "job.log"
        self.assertIn("Done: 1 sheets, 0 errors.", log.read_text(encoding="utf-8"))
        self.assertLessEqual(log.stat().st_mtime_ns, self.sheet.stat().st_mtime_ns)
        doc = am.AltiumSchDoc(self.sheet)
        (connector,) = objects_of(doc, "AltiumSchHarnessConnector")
        self.assertEqual([e.name for e in connector.entries], ["SDA", "SCL"])
        self.assertEqual(connector.type_label.text, "Bus")
        self.assertEqual(len(objects_of(doc, "AltiumSchSignalHarness")), 1)
        self.assertEqual(len(objects_of(doc, "AltiumSchNetLabel")), 1)

    def test_out_folder_leaves_sheet(self) -> None:
        before = self.sheet.read_bytes()
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        out = Path(elsewhere.name) / "copy"
        code, _, _ = run_cfx("sch", "apply-job", str(self.job), "--out", str(out))
        self.assertEqual(code, 0)
        self.assertEqual(self.sheet.read_bytes(), before)
        self.assertTrue((out / "Main.SchDoc").is_file() and (out / "job.log").is_file())

    def test_errors_are_logged_and_counted(self) -> None:
        self.job.write_text(
            f"DOC|{self.sheet}|1\nHENTRY|X|1|10\nBOGUS|1\nWIRE|a|b|c|d\nSAVE\n", encoding="utf-8"
        )
        code, _, _ = run_cfx("sch", "apply-job", str(self.job))
        self.assertEqual(code, 1)
        log = (self.folder / "job.log").read_text(encoding="utf-8")
        self.assertIn("HENTRY without harness", log)
        self.assertIn("unknown command in line 3", log)
        self.assertIn("Done: 1 sheets, 3 errors.", log)

    def test_missing_sheet_skips_block(self) -> None:
        missing = self.folder / "Nope.SchDoc"
        self.job.write_text(f"DOC|{missing}|1\nWIRE|0|0|1|1\nSAVE\n", encoding="utf-8")
        code, _, _ = run_cfx("sch", "apply-job", str(self.job))
        self.assertEqual(code, 1)
        self.assertFalse(missing.exists())

    def test_second_run_on_filled_sheet_is_refused(self) -> None:
        self.assertEqual(run_cfx("sch", "apply-job", str(self.job))[0], 0)
        time.sleep(0.02)
        self.job.touch()
        before = self.sheet.read_bytes()
        code, _, _ = run_cfx("sch", "apply-job", str(self.job))  # sheet has wires, no components
        self.assertEqual(code, 1)
        self.assertEqual(self.sheet.read_bytes(), before)
        self.assertIn("would place everything twice", (self.folder / "job.log").read_text("utf-8"))

    def test_unreadable_sheet_does_not_stop_the_job(self) -> None:
        bad = self.folder / "Bad.SchDoc"
        bad.write_bytes(b"too small")
        self.job.write_text(
            f"DOC|{bad}|1\nWIRE|0|0|1|1\nSAVE\nDOC\nDOC|{self.sheet}|2\nWIRE|0|0|1|1\nSAVE\n",
            encoding="utf-8",
        )
        code, _, _ = run_cfx("sch", "apply-job", str(self.job))
        self.assertEqual(code, 1)
        log = (self.folder / "job.log").read_text(encoding="utf-8")
        self.assertIn("sheet not readable", log)
        self.assertIn("DOC line without sheet", log)
        self.assertEqual(len(objects_of(am.AltiumSchDoc(self.sheet), "AltiumSchWire")), 1)
        self.assertEqual(bad.read_bytes(), b"too small")

    def test_out_inside_source_folder_is_refused(self) -> None:
        before = self.sheet.read_bytes()
        code, _, err = run_cfx("sch", "apply-job", str(self.job), "--out", str(self.folder))
        self.assertEqual(code, 2)
        self.assertIn("inside the source folder", err)
        self.assertEqual(self.sheet.read_bytes(), before)

    def test_out_into_folder_of_a_refused_sheet_is_refused(self) -> None:
        other = Path(tempfile.mkdtemp(dir=self.folder.parent))
        self.addCleanup(lambda: __import__("shutil").rmtree(other, ignore_errors=True))
        filled = other / "Filled.SchDoc"
        doc = am.AltiumSchDoc()
        doc.add_object(
            am.make_sch_wire(points_mils=[am.SchPointMils(0, 0), am.SchPointMils(10, 0)])
        )
        doc.save(filled)
        before = filled.read_bytes()
        self.job.write_text(
            HARNESS_JOB.format(sheet=self.sheet).replace("END\n", "")
            + f"DOC|{filled}|2\nWIRE|0|0|1|1\nSAVE\nEND\n",
            encoding="utf-8",
        )
        code, _, err = run_cfx("sch", "apply-job", str(self.job), "--out", str(other))
        self.assertEqual(code, 2, err)
        self.assertEqual(filled.read_bytes(), before)
        self.assertFalse((other / "Main.SchDoc").exists())

    def test_harness_type_uses_sheet_font_and_navy(self) -> None:
        self.assertEqual(run_cfx("sch", "apply-job", str(self.job))[0], 0)
        (connector,) = objects_of(am.AltiumSchDoc(self.sheet), "AltiumSchHarnessConnector")
        record = connector.type_label.serialize_to_record()
        self.assertEqual(str(record.get("Color")), "8388608")
        self.assertEqual(str(record.get("FontID")), "1")

    def test_altium_running_refuses(self) -> None:
        before = self.sheet.read_bytes()
        with mock.patch.object(guard, "altium_running", return_value=True):
            code, _, err = run_cfx("sch", "apply-job", str(self.job))
        self.assertEqual(code, 3)
        self.assertIn("Altium Designer is running", err)
        self.assertEqual(self.sheet.read_bytes(), before)


TESTDATA = os.environ.get("CFX_TESTDATA")
# The Altium project template: CFX_TEMPLATE, else its usual place in the same Dropbox folder.
_dropbox = dropbox_root_of(Path(__file__).resolve())
TEMPLATE = Path(
    os.environ.get("CFX_TEMPLATE")
    or (_dropbox / "_Entwicklung" / "Elektronik" / "Altium-Projekt-Vorlage" if _dropbox else ".")
)
BLANK = TEMPLATE / "vorlagen" / "Leerblatt_A3.SchDoc"


@unittest.skipUnless(TESTDATA and BLANK.is_file(), "CFX_TESTDATA or the template not found")
class ProjectJobTest(unittest.TestCase):
    """Run DA08_CPU's job.txt (M0 point 3; the sheets passed Altium's Validate, F9)."""

    def setUp(self) -> None:
        self.job = Path(TESTDATA) / "DA08_CPU" / "job.txt"
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_blank_sheets(self) -> None:
        code, out, _ = run_cfx(
            "sch", "apply-job", str(self.job), "--blank", str(BLANK), "--out", str(self.out)
        )
        self.assertEqual(code, 0, out)
        names = sorted(p.name for p in self.out.glob("*.SchDoc"))
        self.assertEqual(
            names, ["Bedienung.SchDoc", "Controller.SchDoc", "DA08_CPU.SchDoc", "Debug.SchDoc"]
        )
        designators = {
            o.text
            for sheet in self.out.glob("*.SchDoc")
            for o in am.AltiumSchDoc(sheet).objects
            if type(o).__name__ == "AltiumSchDesignator"
        }
        self.assertEqual(
            len(designators), 93
        )  # as in the compiled netlist (multi-part: 95 symbols)

    def test_filled_sheets_are_refused(self) -> None:
        code, _, _ = run_cfx("sch", "apply-job", str(self.job), "--out", str(self.out))
        self.assertEqual(code, 1)
        self.assertEqual(list(self.out.glob("*.SchDoc")), [])
        self.assertIn("would place everything twice", (self.out / "job.log").read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()

"""Tests for tools/altium_check.py (F21 check loop) without Altium: a thread plays Altium."""

from __future__ import annotations

import importlib
import json
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import altium_monkey as am

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
check = importlib.import_module("altium_check")

DRC = """Protel Design System Design Rule Check
PCB File : C:\\work\\board.PcbDoc
Date     : 17.12.2026
Time     : 09:50:41

Processing Rule : Clearance Constraint (Gap=0.15mm) (InPolygon),(All)
Rule Violations :0

Processing Rule : Un-Routed Net Constraint ( (All) )
   Violation between Un-Routed Net Constraint: Net GND Between Pad C1-1 And Pad C2-1 \n\
   Violation between Un-Routed Net Constraint: Net GND Between Pad C3-1 And Pad C4-1 \n\
Rule Violations :2

Processing Rule : Height Constraint (Min=0mm) (Max=25.4mm) (Prefered=12.7mm) (All)
Rule Violations :0


Violations Detected : 2
Waived Violations : 0
Time Elapsed        : 00:00:01
"""


def make_board(path: Path, tracks: int = 1) -> None:
    """A tiny PcbDoc with ``tracks`` mechanical tracks."""
    doc = am.AltiumPcbDoc()
    doc.set_origin_mils(1000, 1000)
    for n in range(tracks):
        doc.add_track((0, n * 10), (50, n * 10), width_mils=5, layer=am.PcbLayerRef.mechanical(1))
    doc.save(path)


class TempCase(unittest.TestCase):
    """A temporary folder with a source project and an output folder."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "project"
        self.src.mkdir()
        self.out = self.root / "checks"
        self.board = self.src / "board.PcbDoc"
        make_board(self.board)
        self.job = self.src / "Check.OutJob"
        self.job.write_text("[OutputJobFile]\nVersion=1.0\n", encoding="utf-8")


class ScriptTest(TempCase):
    def test_pas_string_doubles_quotes_and_refuses_line_breaks(self) -> None:
        self.assertEqual(check.pas_string("C:\\a'b"), "'C:\\a''b'")
        with self.assertRaises(check.InputError):
            check.pas_string("a\nb")

    def test_ping_only_writes_start_and_done(self) -> None:
        plan = check.prepare([], self.out, ping=True, stamp="r")
        script = (plan.run / check.SCRIPT_NAME).read_text(encoding="utf-8")
        self.assertIn("01_start.txt", script)
        self.assertIn(str(plan.run / check.DONE), script)
        self.assertNotIn("OpenDocument", script.split("Procedure CfxCheck")[1])
        self.assertNotIn("QuitFromEDAClient", script)
        prjscr = (plan.run / check.SCRIPT_PROJECT).read_text(encoding="utf-8")
        self.assertIn("DocumentPath=cfx_check.pas", prjscr)

    def test_quit_only_when_asked(self) -> None:
        plan = check.prepare([], self.out, ping=True, quit_altium=True, stamp="r")
        script = (plan.run / check.SCRIPT_NAME).read_text(encoding="utf-8")
        self.assertIn("RunProcess('Client:QuitFromEDAClient');", script)

    def test_run_script_opens_only_the_work_copy(self) -> None:
        plan = check.prepare([self.board], self.out, repour=True, save=True, stamp="r")
        script = (plan.run / check.SCRIPT_NAME).read_text(encoding="utf-8")
        work = plan.run / "1_board" / "work" / "board.PcbDoc"
        self.assertIn(f"Client.OpenDocument('PCB', '{work}')", script)
        self.assertNotIn(str(self.board), script)
        for step in ("02_t1_pcb1_open", "03_t1_pcb1_repour", "04_t1_pcb1_save", "05_t1_pcb1_close"):
            self.assertIn(step, script)
        self.assertIn("Doc1_1.DoFileSave('');", script)
        self.assertTrue((plan.run / "1_board" / "orig" / "board.PcbDoc").is_file())
        self.assertTrue(work.is_file())
        # every step writes its message, also after an exception
        self.assertEqual(script.count("Msg := 'error: exception';"), 4)

    def test_outjob_gets_a_wrapper_project(self) -> None:
        plan = check.prepare([self.board], self.out, outjob=self.job, medium="Reports", stamp="r")
        work = plan.run / "1_board" / "work"
        project = (work / check.WRAPPER_PROJECT).read_text(encoding="utf-8")
        self.assertIn("DocumentPath=board.PcbDoc", project)
        self.assertIn("DocumentPath=Check.OutJob", project)
        script = (plan.run / check.SCRIPT_NAME).read_text(encoding="utf-8")
        self.assertIn("RunProcess('WorkspaceManager:OpenObject');", script)
        self.assertIn("Prj.DM_Compile;", script)
        self.assertIn("AddStringParameter('OutputMedium', 'Reports');", script)
        self.assertIn("RunProcess('WorkspaceManager:GenerateReport');", script)
        self.assertLess(script.index("t1_compile"), script.index("t1_outjob"))

    def test_command_line(self) -> None:
        run = Path("C:/w/r")
        line = check.command_line(Path("C:/Program Files/Altium/X2.EXE"), run)
        project = run / check.SCRIPT_PROJECT
        self.assertTrue(line.startswith('"C:'))
        self.assertIn(
            f'-RScriptingSystem:RunScript(ProjectName="{project}"'
            '|ProcName="cfx_check.pas>CfxCheck")',
            line,
        )


class PrepareTest(TempCase):
    def make_project(self, *documents: str) -> Path:
        project = self.src / "board.PrjPcb"
        lines = ["[Design]", "Version=1.0"]
        for n, name in enumerate(documents, 1):
            lines += [f"[Document{n}]", f"DocumentPath={name}"]
        project.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return project

    def test_project_documents_are_copied_with_folders(self) -> None:
        (self.src / "sheets").mkdir()
        (self.src / "sheets" / "Main.SchDoc").write_bytes(b"sch")
        project = self.make_project("sheets\\Main.SchDoc", "board.PcbDoc", "missing.SchDoc")
        plan = check.prepare([project], self.out, outjob=self.job, stamp="r")
        target = plan.targets[0]
        self.assertTrue((target.work / "sheets" / "Main.SchDoc").is_file())
        self.assertTrue((target.orig / "sheets" / "Main.SchDoc").is_file())
        self.assertEqual(target.pcbdocs, [target.work / "board.PcbDoc"])
        copied = (target.work / "board.PrjPcb").read_text(encoding="utf-8")
        self.assertIn("[Document4]\nDocumentPath=Check.OutJob", copied)
        self.assertNotIn("Check.OutJob", project.read_text(encoding="utf-8"))

    def test_project_paths_outside_are_refused(self) -> None:
        for name in ("..\\other\\x.SchDoc", "C:\\abs\\x.SchDoc"):
            with self.subTest(name=name):
                project = self.make_project(name)
                with self.assertRaises(check.InputError):
                    check.prepare([project], self.out, stamp=f"r{len(name)}")

    def test_refusals(self) -> None:
        cases = {
            "suffix": dict(files=[self.job]),
            "missing": dict(files=[self.src / "nope.PcbDoc"]),
            "inside": dict(files=[self.board], out=self.src / "checks"),
            "spaces": dict(files=[self.board], out=self.root / "with space"),
            "medium": dict(files=[self.board], medium="Reports"),
            "outjob": dict(files=[self.board], outjob=self.board),
        }
        for name, kwargs in cases.items():
            with self.subTest(name=name):
                files = kwargs.pop("files")
                out = kwargs.pop("out", self.out)
                with self.assertRaises(check.InputError):
                    check.prepare(files, out, stamp=name, **kwargs)

    def test_existing_run_folder_is_refused(self) -> None:
        check.prepare([], self.out, ping=True, stamp="same")
        with self.assertRaises(check.InputError):
            check.prepare([], self.out, ping=True, stamp="same")


class DrcTest(unittest.TestCase):
    def test_parse(self) -> None:
        report = check.parse_drc(DRC)
        self.assertEqual(report.pcb, "C:\\work\\board.PcbDoc")
        self.assertEqual(report.total, 2)
        self.assertEqual(len(report.rules), 3)
        unrouted = report.rules[1]
        self.assertEqual(unrouted.count, 2)
        self.assertTrue(unrouted.violations[0].startswith("Un-Routed Net Constraint: Net GND"))

    def test_diff(self) -> None:
        first = check.parse_drc(DRC)
        lines = DRC.splitlines()
        drop = next(i for i, line in enumerate(lines) if "C3-1" in line)
        del lines[drop]
        text = "\n".join(lines).replace("Rule Violations :2", "Rule Violations :1")
        second = check.parse_drc(text)
        diff = check.diff_drc(first, second)
        self.assertFalse(diff.equal)
        self.assertEqual(len(diff.only_first), 1)
        self.assertIn("C3-1", diff.only_first[0])
        self.assertEqual(diff.only_second, [])
        self.assertIn(("Un-Routed Net Constraint ( (All) )", 2, 1), diff.counts)
        self.assertTrue(check.diff_drc(first, first).equal)

    def test_diff_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a.drc", Path(tmp) / "b.drc"
            a.write_bytes(DRC.encode("cp1252"))
            b.write_bytes(DRC.encode("cp1252"))
            out: list[str] = []
            code = check.main(["diff", str(a), str(b)], echo=lambda *x, **k: out.append(x[0]))
            self.assertEqual(code, 0)
            self.assertIn("counts per rule: equal", out[0])
            code = check.main(["diff", str(a), str(Path(tmp) / "c.drc")], echo=lambda *x, **k: 0)
            self.assertEqual(code, 2)


class FakeAltium:
    """Plays Altium: writes the step files the script names, a DRC report, saves, done.txt."""

    def __init__(self, plan_root: Path, *, finish: bool = True, fail: str | None = None):
        self.plan_root = plan_root
        self.finish = finish
        self.fail = fail
        self.commands: list[str] = []
        self.thread: threading.Thread | None = None

    def __call__(self, command: str) -> None:
        self.commands.append(command)
        self.thread = threading.Thread(target=self.work, daemon=True)
        self.thread.start()

    def work(self) -> None:
        run = next(p for p in self.plan_root.iterdir() if p.is_dir())
        script = (run / check.SCRIPT_NAME).read_text(encoding="utf-8")
        for path in sorted(set(_step_files(script))):
            name = Path(path).stem
            text = "error: exception" if self.fail and self.fail in name else "ok"
            if name.endswith("_save"):
                work = run / "1_board" / "work" / "board.PcbDoc"
                make_board(work, tracks=2)
            Path(path).write_text(text, encoding="cp1252")
            time.sleep(0.05)
        drc = run / "1_board" / "work" / "Project Outputs" / "Design Rule Check - board.drc"
        drc.parent.mkdir(parents=True, exist_ok=True)
        drc.write_bytes(DRC.encode("cp1252"))
        if self.finish:
            (run / check.DONE).write_text("done", encoding="cp1252")


def _step_files(script: str) -> list[str]:
    """Step file literals in the order of the script."""
    return [m.replace("''", "'") for m in re.findall(r"CfxNote\('([^']*steps[^']*)'", script)]


class ExecuteTest(TempCase):
    def setUp(self) -> None:
        super().setUp()
        self.x2 = self.root / "X2.EXE"
        self.x2.write_bytes(b"")
        self.messages: list[str] = []

    def echo(self, *args, **kwargs) -> None:
        self.messages.append(" ".join(str(a) for a in args))

    def run_main(self, fake: FakeAltium, *extra: str) -> int:
        argv = ["run", str(self.board), "--out", str(self.out), "--x2", str(self.x2), *extra]
        code = check.main(argv, launch=fake, echo=self.echo)
        if fake.thread:
            fake.thread.join(5)
        return code

    def test_run_collects_steps_drc_and_streams(self) -> None:
        fake = FakeAltium(self.out)
        code = self.run_main(fake, "--save", "--repour", "--outjob", str(self.job))
        self.assertEqual(code, 0, self.messages)
        self.assertEqual(len(fake.commands), 1)
        self.assertIn("RunScript(ProjectName=", fake.commands[0])
        run = next(p for p in self.out.iterdir() if p.is_dir())
        result = json.loads((run / "result.json").read_text(encoding="utf-8"))
        self.assertTrue(result["finished"])
        names = [s["name"] for s in result["steps"]]
        self.assertEqual(names[0], "01_start")
        self.assertIn("03_t1_pcb1_open", names)
        drc = next(iter(result["drc"].values()))
        self.assertEqual(drc["total"], 2)
        (streams,) = result["changed_streams"].values()
        self.assertTrue(streams["changed"], streams)
        report = (run / "report.md").read_text(encoding="utf-8")
        self.assertIn("## Streams Altium changed on save (E26)", report)
        self.assertIn("2 violations", report)
        self.assertTrue(self.board.read_bytes())  # original untouched by the fake

    def test_step_error_gives_exit_1(self) -> None:
        code = self.run_main(FakeAltium(self.out, fail="_open"))
        self.assertEqual(code, 1)

    def test_timeout_gives_exit_3_and_partial_report(self) -> None:
        code = self.run_main(FakeAltium(self.out, finish=False), "--timeout", "1")
        self.assertEqual(code, 3)
        run = next(p for p in self.out.iterdir() if p.is_dir())
        self.assertIn("NO (timeout)", (run / "report.md").read_text(encoding="utf-8"))

    def test_dry_run_does_not_launch(self) -> None:
        fake = FakeAltium(self.out)
        self.assertEqual(self.run_main(fake, "--dry-run"), 0)
        self.assertEqual(fake.commands, [])
        self.assertTrue(any("dry run" in m for m in self.messages))

    def test_missing_x2(self) -> None:
        argv = ["ping", "--out", str(self.out), "--x2", str(self.root / "none.exe")]
        self.assertEqual(check.main(argv, launch=FakeAltium(self.out), echo=self.echo), 3)


if __name__ == "__main__":
    unittest.main()

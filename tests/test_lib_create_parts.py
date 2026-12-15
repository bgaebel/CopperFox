"""Tests for cfx lib create-parts (copperfox.lib.create_parts): replaces CreateLibParts.pas."""

from __future__ import annotations

import importlib.util
import io
import logging
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import altium_monkey as am

from copperfox import guard
from copperfox.cli import main
from copperfox.io.handoff import dropbox_root_of
from copperfox.io.pcb import um_to_iu

logging.disable(logging.WARNING)

TESTDATA = os.environ.get("CFX_TESTDATA")
TOOLS = Path(__file__).resolve().parents[1] / "tools"


def run_cfx(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


def make_step(path: Path, free_edge: bool = False) -> bool:
    """A 2 x 3 x 1 mm box as STEP (needs OpenCascade, the optional 'step' extra).

    With free_edge the file also holds a loose curve from x = -5 to 10 mm, like the sketch
    wires some vendor models carry; Altium sizes the body from the solid only.
    """
    try:
        from OCP.BRep import BRep_Builder
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.gp import gp_Pnt
        from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
        from OCP.TopoDS import TopoDS_Compound
    except ImportError:
        return False
    shape = BRepPrimAPI_MakeBox(2.0, 3.0, 1.0).Shape()
    if free_edge:
        builder, compound = BRep_Builder(), TopoDS_Compound()
        builder.MakeCompound(compound)
        builder.Add(compound, shape)
        builder.Add(compound, BRepBuilderAPI_MakeEdge(gp_Pnt(-5, 0, 0), gp_Pnt(10, 0, 0)).Edge())
        shape = compound
    writer = STEPControl_Writer()
    writer.Transfer(shape, STEPControl_AsIs)
    with redirect_stdout(io.StringIO()):
        writer.Write(str(path))
    return path.is_file()


def model_records(path: Path) -> list[dict[str, str]]:
    """Library/Models/Data records of a PcbLib as dicts."""
    from altium_monkey.altium_ole import AltiumOleFile

    ole = AltiumOleFile(str(path))
    data = ole.openstream("Library/Models/Data")
    ole.close()
    records, offset = [], 0
    while offset + 4 <= len(data):
        size = int.from_bytes(data[offset : offset + 4], "little")
        text = data[offset + 4 : offset + 4 + size].decode("latin-1").strip("\x00\r\n|")
        records.append(dict(x.split("=", 1) for x in text.split("|") if "=" in x))
        offset += 4 + size
    return records


PCB_BLOCK = """\
LIB|PCB|{folder}\\new\\Part.PcbLib
FP|FP1|test footprint|1200
PAD|1|-1270|0|800|1600|rect|SMD|0
PAD|2|1270|0|1500|1500|round|THT|900
PAD|M|0|2500|2000|2000|round|THT|2000|NPTH
TRACK|2000|1000|-2000|1000|150
DOT|-2500|0|300
{body}FPEND
LIBEND
"""

SCH_BLOCK = """\
LIB|SCH|{folder}\\new\\Part.SchLib
SYM|PART1|U|Part one|test symbol|1
PARAM|Manufacturer|ACME
PARAM|Datasheet|https://example.com/part1.pdf
MODEL|FP1
RECT|1|0|-30|40|0
LINE|1|0|-15|40|-15
PIN|1|1|IN|0|-10|2|0|20|1|1
PIN|1|2|OUT|40|-20|0|1|20|0|1
TEXTPOS|0|5|0|-38
SYMEND
LIBEND
END
"""


class CreatePartsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.job = self.folder / "parts_job.txt"
        patcher = mock.patch.object(guard, "altium_running", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_job(self, text: str) -> None:
        self.job.write_bytes(text.replace("\n", "\r\n").encode("cp1252"))

    def test_new_libraries(self) -> None:
        step = self.folder / "box.step"
        body = f"BODY|{step}|500|-500|0|0|90000|200\n" if make_step(step) else ""
        self.write_job(
            PCB_BLOCK.format(folder=self.folder, body=body) + SCH_BLOCK.format(folder=self.folder)
        )
        code, out, err = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 0, out + err)
        log = self.job.with_suffix(".log").read_text(encoding="utf-8")
        self.assertIn("Done: 1 footprints, 1 symbols, 2 libraries saved, 0 errors.", log)

        lib = am.AltiumPcbLib(self.folder / "new" / "Part.PcbLib")
        (fp,) = lib.footprints
        self.assertEqual(fp.parameters["HEIGHT"], "47.2441mil")
        self.assertEqual(fp.parameters["DESCRIPTION"], "test footprint")
        pads = {p.designator: p for p in fp.pads}
        self.assertEqual((pads["1"].x, pads["1"].hole_size), (um_to_iu(-1270), 0))
        self.assertTrue(pads["1"].is_plated)
        self.assertEqual(pads["2"].hole_size, um_to_iu(900))
        self.assertFalse(pads["M"].is_plated)
        for pad in fp.pads:  # Altium's defaults for new pads
            self.assertEqual(pad.cache_power_plane_clearance, 200000)
            self.assertEqual(pad.plane_connection_style, 0)
        (track,) = fp.tracks
        self.assertEqual((track.start_x, track.end_x), (um_to_iu(-2000), um_to_iu(2000)))
        (dot,) = fp.arcs
        self.assertEqual((dot.radius, dot.width), (um_to_iu(300) // 2, um_to_iu(300)))
        if body:
            (solid,) = fp.component_bodies
            self.assertEqual(len(lib.embedded_model_summaries()), 1)
            self.assertAlmostEqual(solid.overall_height_mils, (1000 + 200) / 25.4, places=2)

        sym = am.AltiumSchLib(self.folder / "new" / "Part.SchLib").symbols[0]
        self.assertEqual((sym.name, sym.description, sym.part_count), ("PART1", "test symbol", 1))
        params = {p.name: p for p in sym.parameters}
        self.assertTrue(params["Manufacturer"].is_hidden)
        self.assertNotEqual(params["Datasheet"].font_id, params["Manufacturer"].font_id)
        self.assertEqual((params["Comment"].text, params["Comment"].location.y), ("Part one", -38))
        (designator,) = sym.designators
        self.assertEqual((designator.text, designator.color), ("U", 0x800000))
        (model,) = sym.implementations
        self.assertEqual((model.model_name, model.model_type), ("FP1", "PCBLIB"))
        pins = {p.designator: p for p in sym.pins}
        self.assertTrue(all(p.is_not_accessible for p in sym.pins))
        self.assertEqual((pins["2"].location.x, pins["2"].show_name), (40, False))
        self.assertEqual(len(sym.rectangles), 1)
        self.assertEqual(len(sym.lines), 1)

    def test_existing_file_is_never_replaced(self) -> None:
        (self.folder / "new").mkdir()
        target = self.folder / "new" / "Part.PcbLib"
        target.write_bytes(b"not mine")
        self.write_job(PCB_BLOCK.format(folder=self.folder, body=""))
        code, out, _ = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 0)
        self.assertIn("skipped, file already exists", out)
        self.assertEqual(target.read_bytes(), b"not mine")

    def test_out_into_the_folder_of_a_skipped_library_is_refused(self) -> None:
        """A library the job names is a source even when it is skipped: --out into its folder
        would let a library of the same name from elsewhere replace it."""
        (self.folder / "new").mkdir()
        target = self.folder / "new" / "Part.PcbLib"
        target.write_bytes(b"not mine")
        self.write_job(PCB_BLOCK.format(folder=self.folder, body=""))
        code, out, err = run_cfx("lib", "create-parts", str(self.job), "--out", str(target.parent))
        self.assertEqual(code, 2, out + err)
        self.assertIn("inside the source folder", err)
        self.assertEqual(target.read_bytes(), b"not mine")

    def test_add_skips_existing_names_and_keeps_the_rest(self) -> None:
        lib = am.AltiumPcbLib()
        old = lib.add_footprint("OLD", description="keep me")
        old.add_pad(designator="1", position_mils=(0, 0), width_mils=50, height_mils=50)
        lib.add_footprint("fp1", description="already there")
        path = self.folder / "Parts.PcbLib"
        lib.save(path)
        job = PCB_BLOCK.format(folder=self.folder, body="").replace(
            f"{self.folder}\\new\\Part.PcbLib", f"{path}|ADD"
        )
        self.write_job(job.replace("FP|FP1|", "FP|NEW1|") + job)
        code, out, err = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 0, out + err)
        self.assertIn("skipped, footprint already exists: FP1", out)
        result = am.AltiumPcbLib(path)
        self.assertEqual(sorted(result.footprint_names()), ["NEW1", "OLD", "fp1"])
        self.assertEqual(result.find_footprint("OLD").parameters["DESCRIPTION"], "keep me")
        self.assertEqual(len(result.find_footprint("NEW1").pads), 3)
        backups = list((self.folder / ".cfx" / "History").glob("*/Parts.PcbLib"))
        self.assertEqual(len(backups), 1)  # the old library was saved first

    def test_errors_are_logged(self) -> None:
        self.write_job(
            f"LIB|PCB|{self.folder}\\missing.PcbLib|ADD\nFP|X|y|0\nFPEND\nLIBEND\n"
            f"LIB|PCB|{self.folder}\\wrong.txt\nLIBEND\n"
            f"LIB|SCH|{self.folder}\\open.SchLib\nSYM|S|U|c|d|1\nBOGUS|1\n"
        )
        code, _, _ = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 1)
        log = self.job.with_suffix(".log").read_text(encoding="utf-8")
        self.assertIn("ERROR PcbLib missing", log)
        self.assertIn("ERROR PcbLib must end in .PcbLib", log)
        self.assertIn("ERROR unknown line: BOGUS|1", log)
        self.assertIn("ERROR job ended without LIBEND, not saved", log)
        self.assertEqual(
            sorted(p.name for p in self.folder.iterdir()), ["parts_job.log", "parts_job.txt"]
        )

    def test_missing_step_is_an_error_line(self) -> None:
        body = f"BODY|{self.folder}\\none.step|0|0|0|0|0|0\n"
        self.write_job(PCB_BLOCK.format(folder=self.folder, body=body))
        code, _, _ = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 1)
        self.assertIn(
            "ERROR STEP missing", self.job.with_suffix(".log").read_text(encoding="utf-8")
        )
        self.assertTrue((self.folder / "new" / "Part.PcbLib").is_file())  # saved as the script did

    def test_lib_root_out_and_altium(self) -> None:
        self.write_job(PCB_BLOCK.format(folder=self.folder, body=""))
        root = self.folder / "elsewhere"
        code, _, err = run_cfx("lib", "create-parts", str(self.job), "--lib-root", str(root))
        self.assertEqual(code, 2)
        self.assertIn("outside the library folder", err)
        self.assertFalse((self.folder / "new").exists())

        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        code, _, err = run_cfx("lib", "create-parts", str(self.job), "--out", other.name)
        self.assertEqual(code, 0, err)
        self.assertEqual(
            sorted(p.name for p in Path(other.name).iterdir()), ["Part.PcbLib", "parts_job.log"]
        )
        self.assertFalse((self.folder / "new").exists())

        with mock.patch.object(guard, "altium_running", return_value=True):
            code, _, err = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 3)
        self.assertFalse((self.folder / "new").exists())  # no folder left behind

    def test_reopen_with_add_in_the_same_job(self) -> None:
        lib = f"{self.folder}\\R.PcbLib"
        block = "FP|{n}|{d}|0\nPAD|1|0|0|500|500|rect|SMD|0\nFPEND\n"
        sch = f"{self.folder}\\R.SchLib"
        self.write_job(
            f"LIB|PCB|{lib}\n" + block.format(n="A", d="first") + "LIBEND\n"
            f"LIB|PCB|{lib}|ADD\n"
            + block.format(n="a", d="second")
            + block.format(n="B", d="new")
            + "LIBEND\n"
            f"LIB|SCH|{sch}\nSYM|S|U|c|d|1\nSYMEND\nLIBEND\n"
            f"LIB|SCH|{sch}|ADD\nSYM|S|U|c|d|1\nSYMEND\nSYM|T|U|c|d|1\nSYMEND\nLIBEND\n"
            f"LIB|PCB|{lib}\nLIBEND\n"  # a new library over the file saved above: skipped
        )
        code, out, err = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 0, out + err)
        self.assertIn("skipped, footprint already exists: a", out)
        self.assertIn("skipped, symbol already exists: S", out)
        self.assertIn("skipped, file already exists", out)
        result = am.AltiumPcbLib(self.folder / "R.PcbLib")
        self.assertEqual(sorted(result.footprint_names()), ["A", "B"])
        self.assertEqual(result.find_footprint("A").parameters["DESCRIPTION"], "first")
        names = [s.name for s in am.AltiumSchLib(self.folder / "R.SchLib").symbols]
        self.assertEqual(sorted(names), ["S", "T"])

    def test_bad_body_lines_add_nothing(self) -> None:
        junk = self.folder / "junk.step"
        junk.write_text("this is no STEP file\n", encoding="ascii")
        good = self.folder / "box.step"
        make_step(good)
        body = f"BODY|{junk}|0|0|0|0|0|0\nBODY|{good}|0|0|0|0|0\n"  # second: no dz
        self.write_job(PCB_BLOCK.format(folder=self.folder, body=body))
        code, _, _ = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 1)
        log = self.job.with_suffix(".log").read_text(encoding="utf-8")
        self.assertIn("ERROR STEP not read", log)
        self.assertIn("BODY needs file", log)
        lib = am.AltiumPcbLib(self.folder / "new" / "Part.PcbLib")
        self.assertEqual(lib.footprints[0].component_bodies, [])
        self.assertEqual(len(lib.embedded_model_summaries()), 0)  # no model without a body

    @unittest.skipUnless(make_step(Path(tempfile.gettempdir()) / "cfx-probe.step"), "needs OCP")
    def test_body_as_altium_places_it(self) -> None:
        step = self.folder / "box.step"
        make_step(step, free_edge=True)
        # x 500 um, y -500 um, rotated 90 deg about z, dz 200 um
        body = f"BODY|{step}|500|-500|0|0|90000|200\n"
        self.write_job(PCB_BLOCK.format(folder=self.folder, body=body))
        code, out, err = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 0, out + err)
        path = self.folder / "new" / "Part.PcbLib"
        (solid,) = am.AltiumPcbLib(path).footprints[0].component_bodies
        xs = [v.x_mils for v in solid.outline]
        ys = [v.y_mils for v in solid.outline]
        mil = 1 / 0.0254
        # the box (2 x 3 mm) turned by 90 deg spans x -3..0 mm, y 0..2 mm; the loose curve
        # (along x before turning) must not widen it
        self.assertAlmostEqual(min(xs), (-3.0 + 0.5) * mil, places=2)
        self.assertAlmostEqual(max(xs), (0.0 + 0.5) * mil, places=2)
        self.assertAlmostEqual(min(ys), (0.0 - 0.5) * mil, places=2)
        self.assertAlmostEqual(max(ys), (2.0 - 0.5) * mil, places=2)
        self.assertAlmostEqual(solid.standoff_height_mils, 0.2 * mil, places=2)
        self.assertAlmostEqual(solid.overall_height_mils, 1.2 * mil, places=2)
        self.assertEqual(solid.identifier, "")
        (record,) = model_records(path)  # the model keeps the placement (M.SetState)
        self.assertEqual((record["ROTX"], record["ROTZ"]), ("0.000", "90.000"))
        self.assertEqual(int(record["DZ"]), um_to_iu(200))

    def test_records_and_catalogue_as_altium_writes_them(self) -> None:
        job = PCB_BLOCK.format(folder=self.folder, body="").replace("LIBEND\n", "")
        job += "FP|FP2|second|0\nPAD|1|0|0|500|500|rect|SMD|0\nFPEND\nLIBEND\n"
        self.write_job(job + SCH_BLOCK.format(folder=self.folder))
        code, out, err = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 0, out + err)
        from altium_monkey.altium_ole import AltiumOleFile

        ole = AltiumOleFile(str(self.folder / "new" / "Part.PcbLib"))
        toc = ole.openstream("Library/ComponentParamsTOC/Data")
        ole.close()
        # one length prefix, entries joined by CRLF, one closing NUL
        self.assertEqual(int.from_bytes(toc[:4], "little"), len(toc) - 4)
        self.assertEqual(toc[4:].count(b"Name="), 2)
        self.assertEqual(toc[4:].count(b"\x00"), 1)
        path = self.folder / "new" / "Part.SchLib"
        record = am.AltiumSchLib(path).symbols[0].raw_records[0]
        self.assertEqual(record["PartIDLocked"], "T")
        self.assertEqual(record["AllPinCount"], "2")
        self.assertEqual(record["SheetPartFileName"], "*")
        self.assertNotIn("DesignItemId", record)
        ole = AltiumOleFile(str(path))
        header = ole.openstream("FileHeader")
        ole.close()
        self.assertIn(b"CompDescr0=test symbol", header)

    def test_unreadable_library_is_not_replaced(self) -> None:
        lib = am.AltiumPcbLib()
        for name in ("OLD1", "OLD2"):
            fp = lib.add_footprint(name)
            for i in range(300):  # big enough for streams in regular sectors
                fp.add_pad(
                    designator=str(i), position_mils=(i * 60, 0), width_mils=50, height_mils=50
                )
        whole = self.folder / "whole.PcbLib"
        lib.save(whole)
        data = whole.read_bytes()
        cut = self.folder / "Cut.PcbLib"
        cut.write_bytes(data[: len(data) * 9 // 10])  # e.g. a half-synced copy
        schlib = am.AltiumSchLib()
        schlib.add_symbol("S")
        wrong = self.folder / "Wrong.PcbLib"
        schlib.save(wrong)
        empty = self.folder / "Empty.PcbLib"
        empty.write_bytes(b"")
        block = "FP|NEW|x|0\nPAD|1|0|0|500|500|rect|SMD|0\nFPEND\nLIBEND\n"
        self.write_job("".join(f"LIB|PCB|{p}|ADD\n{block}" for p in (cut, wrong, empty)))
        before = {p: p.read_bytes() for p in (cut, wrong, empty)}
        code, _, _ = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 1)
        log = self.job.with_suffix(".log").read_text(encoding="utf-8")
        self.assertEqual(log.count("cannot be read, not changed"), 3)
        for path, old in before.items():
            self.assertEqual(path.read_bytes(), old, path.name)

    def test_same_library_under_two_spellings(self) -> None:
        lib = am.AltiumPcbLib()
        lib.add_footprint("BASE").add_pad(
            designator="1", position_mils=(0, 0), width_mils=50, height_mils=50
        )
        path = self.folder / "Parts.PcbLib"
        lib.save(path)
        block = "FP|{}|x|0\nPAD|1|0|0|500|500|rect|SMD|0\nFPEND\nLIBEND\n"
        alias = "\\\\?\\" + str(path)  # \\?\C:\...
        self.write_job(
            f"LIB|PCB|{path}|ADD\n"
            + block.format("A1")
            + f"LIB|PCB|{alias}|ADD\n"
            + block.format("A2")
        )
        code, out, err = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 0, out + err)
        self.assertIn("1 libraries saved", out)
        self.assertEqual(sorted(am.AltiumPcbLib(path).footprint_names()), ["A1", "A2", "BASE"])

    def test_write_problems_are_refused_cleanly(self) -> None:
        blocker = self.folder / "blocker"
        blocker.write_text("a file where the job wants a folder", encoding="ascii")
        self.write_job(
            f"LIB|PCB|{blocker}\\sub\\Part.PcbLib\nFP|X|y|0\nPAD|1|0|0|500|500|rect|SMD|0\n"
            "FPEND\nLIBEND\n"
        )
        code, _, err = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 3, err)
        self.assertIn("cannot write", err)
        self.assertFalse(self.job.with_suffix(".log").exists())  # all or nothing

        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        (self.folder / "a").mkdir()
        (self.folder / "b").mkdir()
        block = "FP|X|y|0\nPAD|1|0|0|500|500|rect|SMD|0\nFPEND\nLIBEND\n"
        self.write_job(
            f"LIB|PCB|{self.folder}\\a\\Part.PcbLib\n{block}"
            f"LIB|PCB|{self.folder}\\b\\part.pcblib\n{block}"
        )
        code, _, err = run_cfx("lib", "create-parts", str(self.job), "--out", other.name)
        self.assertEqual(code, 2)
        self.assertIn("same name", err)
        self.write_job(f"LIB|PCB|{self.folder}\\a\\Part.PcbLib\n{block}")
        elsewhere = Path(other.name) / "afile"
        elsewhere.write_text("x", encoding="ascii")
        code, _, err = run_cfx("lib", "create-parts", str(self.job), "--out", str(elsewhere / "o"))
        self.assertEqual(code, 2, err)
        self.assertIn("cannot create the --out folder", err)

    def test_dropped_block_leaves_no_trace(self) -> None:
        pcb = f"{self.folder}\\D.PcbLib"
        sch = f"{self.folder}\\D.SchLib"
        pad = "PAD|1|0|0|500|500|rect|SMD|0\n"
        self.write_job(
            f"LIB|PCB|{pcb}\nFP|A|x|0\n{pad}FPEND\n"  # no LIBEND: dropped
            f"LIB|PCB|{pcb}|ADD\nFP|B|x|0\n{pad}FPEND\nLIBEND\n"  # file missing
            f"LIB|SCH|{sch}\nSYM|S|U|c|old|1\nSYMEND\nLIBEND\n"
            f"LIB|SCH|{sch}|ADD\nSYM|X|U|c|partial|1\n"  # unfinished, dropped
            f"LIB|SCH|{sch}|ADD\nSYM|X|U|c|complete|1\nRECT|1|0|0|100|100\nSYMEND\nLIBEND\n"
            f"LIB|PCB|{pcb}\nFP|C|x|0\n{pad}FPEND\nLIBEND\n"  # never saved: made new
        )
        code, _, _ = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 1)
        log = self.job.with_suffix(".log").read_text(encoding="utf-8")
        self.assertEqual(log.count("LIB before LIBEND, not saved"), 2)
        self.assertIn("PcbLib missing", log)
        self.assertEqual(am.AltiumPcbLib(self.folder / "D.PcbLib").footprint_names(), ["C"])
        symbols = {s.name: s for s in am.AltiumSchLib(self.folder / "D.SchLib").symbols}
        self.assertEqual(sorted(symbols), ["S", "X"])
        self.assertEqual(symbols["X"].description, "complete")

    def test_duplicates_and_long_names_in_a_new_library(self) -> None:
        pcb = f"{self.folder}\\N.PcbLib"
        sch = f"{self.folder}\\N.SchLib"
        pad = "PAD|1|0|0|500|500|rect|SMD|0\n"
        long_name = "L" * 40
        self.write_job(
            f"LIB|PCB|{pcb}\nFP|A|x|0\n{pad}FPEND\nFP|B|x|0\n{pad}FPEND\n"
            f"FP|a|x|0\n{pad}FPEND\nLIBEND\n"
            f"LIB|SCH|{sch}\nSYM|S|U|c|d|1\nSYMEND\nSYM|s|U|c|d|1\nSYMEND\n"
            f"SYM|{long_name}|U|c|d|1\nRECT|1|0|0|100|100\nPIN|1|1|A|0|0|0|300|1\nSYMEND\n"
            "LIBEND\n"
        )
        code, _, _ = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 1)
        log = self.job.with_suffix(".log").read_text(encoding="utf-8")
        self.assertEqual(log.count("ERROR"), 3)  # one line each, no follow-on errors
        self.assertEqual(
            sorted(am.AltiumPcbLib(self.folder / "N.PcbLib").footprint_names()), ["A", "B"]
        )
        lib = am.AltiumSchLib(self.folder / "N.SchLib")
        self.assertEqual([s.name for s in lib.symbols], ["S"])
        self.assertEqual(lib.file_header["CustomX"], "18000")  # Altium's library sheet

    def test_catalogue_reads_back_as_altium_writes_it(self) -> None:
        from copperfox.io.pcb import PcbLibComponentParamsToc

        entries = [
            b"Name=A|Pad Count=2|Height=10mil|Description=x",
            b"Name=B|Pad Count=1|Height=0mil|Description=y",
        ]
        body = b"\r\n".join(entries) + b"\r\n\x00"
        data = len(body).to_bytes(4, "little") + body
        toc = PcbLibComponentParamsToc.from_bytes(data)
        self.assertEqual([e.name for e in toc.entries], ["A", "B"])
        self.assertEqual(toc.to_bytes(), data)

    def test_new_library_in_a_new_folder_under_two_spellings(self) -> None:
        path = self.folder / "newdir" / "New.PcbLib"
        alias = "\\\\?\\" + str(path)
        block = "FP|{}|x|0\nPAD|1|0|0|500|500|rect|SMD|0\nFPEND\nLIBEND\n"
        self.write_job(
            f"LIB|PCB|{path}\n" + block.format("A1") + f"LIB|PCB|{alias}|ADD\n" + block.format("A2")
        )
        code, out, err = run_cfx("lib", "create-parts", str(self.job))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(sorted(am.AltiumPcbLib(path).footprint_names()), ["A1", "A2"])


def libraries_folder() -> Path | None:
    root = dropbox_root_of(Path(TESTDATA)) if TESTDATA else None
    folder = root / "_Entwicklung" / "Elektronik" / "Libraries" if root else None
    return folder if folder and folder.is_dir() else None


@unittest.skipUnless(libraries_folder(), "needs CFX_TESTDATA inside Dropbox with the Libraries")
class AltiumLibraryTest(unittest.TestCase):
    """DA08_CPU parts_job.txt against the libraries Altium wrote from it (04.12.2026)."""

    def test_swd_parts_equal_altium(self) -> None:
        spec = importlib.util.spec_from_file_location("compare_lib", TOOLS / "compare_lib.py")
        compare = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(compare)
        source = Path(TESTDATA) / "DA08_CPU" / "parts_out" / "parts_job.txt"
        altium = libraries_folder() / "Connectors" / "SWD_TC2030-CTX"
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            text = source.read_bytes().decode("cp1252")
            text = text.replace(
                text.split("|")[2].rsplit("\\", 1)[0], str(folder)
            )  # the job's library folder -> temp
            job = folder / "parts_job.txt"
            job.write_bytes(text.encode("cp1252"))
            with mock.patch.object(guard, "altium_running", return_value=False):
                code, out, err = run_cfx("lib", "create-parts", str(job))
            self.assertEqual(code, 0, out + err)
            ours = am.AltiumPcbLib(folder / "SWD_TC2030-CTX.PcbLib").footprints[0]
            theirs = am.AltiumPcbLib(altium / "SWD_TC2030-CTX.PcbLib").footprints[0]
            ignore = {"cache_power_plane_clearance_valid"}  # an Altium cache flag
            lines = compare.compare_groups("fp", ours, theirs, compare.PCB_GROUPS, ignore)
            self.assertEqual(lines, [])
            ours = am.AltiumSchLib(folder / "SWD_TC2030-CTX.SchLib").symbols[0]
            theirs = am.AltiumSchLib(altium / "SWD_TC2030-CTX.SchLib").symbols[0]
            lines = compare.compare_groups("sym", ours, theirs, compare.SCH_GROUPS, set())
            # known (L13): altium-monkey writes hidden parameters without IndexInSheet/OwnerPartId
            rest = [
                x
                for x in lines
                if not ("parameters" in x and ("index_in_sheet" in x or "owner_part_id" in x))
            ]
            self.assertEqual(rest, [])


if __name__ == "__main__":
    unittest.main()

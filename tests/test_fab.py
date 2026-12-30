"""Tests for cfx fab: Altium's Gerber X2 file set (settings, drill files, names, special
strings, command).

The unit tests build a small board with altium-monkey. The gate tests replay the three M2 gate
boards (EtherCATConnectBoard, DA08_CPU panel, AnalogBoard panel) through CFX_TESTDATA (the DA08
electronics folder) and compare with the contents of Altium's zips; skipped without it.
"""

from __future__ import annotations

import hashlib
import importlib
import io
import os
import re
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import altium_monkey as am

from copperfox.cli import main
from copperfox.fab import drill
from copperfox.fab.altium_drawing import (
    altium_drawing,
    child_area,
    drop_empty_rows,
    logical_designators,
    plane_pullback,
    prepare,
)
from copperfox.fab.gerber_x2 import attribute, build, finish, retag, safe_name
from copperfox.fab.panel_layers import copper_tokens, stack_order, token_map
from copperfox.fab.settings import (
    GerberX2Settings,
    SettingsError,
    find_project,
    layer_key,
    read_settings,
)
from copperfox.fab.strings import (
    US_DATE,
    US_TIME,
    DateFormats,
    FormatError,
    format_moment,
    locale_formats,
    print_parameters,
    resolve_layer_ids,
)

TESTDATA = os.environ.get("CFX_TESTDATA")
TOOLS = Path(__file__).resolve().parents[1] / "tools"

# a Gerber X2 output as Altium stores it in a PrjPcb (one line; the real one has more keys)
X2_ITEM = (
    "Configuration5_Item2=BoardID=CDNQPFFU|GerberUnit=Metric|NumberOfDecimals=5|"
    "PlotBoardProfile=True|PlotNPTHPair0_Checked=False|PlotPTHPair0_Checked=True|"
    "PlotX2.Set=SerializeLayerHash.Version~2,ClassName~TPlotLayerStateArray,16777217~1,"
    "16842751~1,16973830~1,16973834~0,16908290~1,16973836~1|Record=GerberX2View|"
    "DocumentPath=C:\\Users\\someone\\Board\\{doc}"
)


def project_text(*docs: str) -> str:
    """A minimal PrjPcb listing the documents, with one Gerber X2 output per document."""
    lines = ["[Design]", "Version=1.0", ""]
    for i, doc in enumerate(docs, 1):
        lines += [f"[Document{i}]", f"DocumentPath={doc}", ""]
    lines += ["[OutputGroup1]", "Name=Fab"]
    for doc in docs:
        lines += ["OutputType5=Gerber X2", X2_ITEM.format(doc=doc)]
    return "\r\n".join(lines) + "\r\n"


def make_board(path: Path) -> None:
    """A 2-layer board, origin (1000, 2000) mil: a GND track with a via, a free NPTH pad (pin
    1) and a free plated vertical slot pad (pin 2)."""
    doc = am.AltiumPcbDoc()
    doc.set_outline_rectangle_mils(1000, 2000, 2000, 2500)
    doc.set_origin_mils(1000, 2000)
    doc.add_net("GND")
    doc.add_track((1100, 2100), (1500, 2100), width_mils=10, layer=am.PcbLayer.TOP, net="GND")
    doc.add_via(position_mils=(1500, 2100), diameter_mils=24, hole_size_mils=12, net="GND")
    doc.add_pad(
        designator="1",
        position_mils=(1200, 2300),
        width_mils=120,
        height_mils=120,
        layer=am.PcbLayer.MULTI_LAYER,
        shape="round",
        hole_size_mils=100,
        plated=False,
    )
    doc.add_pad(
        designator="2",
        position_mils=(1800, 2300),
        width_mils=60,
        height_mils=100,
        layer=am.PcbLayer.MULTI_LAYER,
        shape="round",
        hole_size_mils=30,
        plated=True,
        slot_length_mils=80,
        slot_rotation_degrees=90,
        hole_shape="slot",
    )
    doc.save(path)


def run_cfx(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


def md5_ok(data: bytes) -> bool:
    """True if the file's %TF.MD5 matches its contents without CR and LF."""
    head, _, tail = data.partition(b"%TF.MD5,")
    want = tail.split(b"*", 1)[0].decode()
    return hashlib.md5(head.replace(b"\r", b"").replace(b"\n", b"")).hexdigest() == want


class SettingsTest(unittest.TestCase):
    def test_layer_keys(self) -> None:
        self.assertEqual(layer_key(0x01000001), "TOP")
        self.assertEqual(layer_key(0x0100FFFF), "BOTTOM")
        self.assertEqual(layer_key(0x01000006), "MID5")
        self.assertEqual(layer_key(0x01010002), "PLANE2")
        self.assertEqual(layer_key(0x01020004), "MECHANICAL4")
        self.assertEqual(layer_key(0x0103000A), "TOPSOLDER")
        self.assertIsNone(layer_key(0x0103000C))  # a layer cfx does not plot

    def test_reads_the_output_of_the_pcbdoc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "p.PrjPcb"
            project.write_text(project_text("other.PcbDoc", "board.PcbDoc"), encoding="utf-8")
            settings = read_settings(project, Path(tmp) / "board.PcbDoc")
        self.assertIn("for board.PcbDoc", settings.source)
        self.assertEqual(settings.layers, {"TOP", "BOTTOM", "TOPOVERLAY", "MECHANICAL2"})
        self.assertEqual(settings.skipped, ["0x0103000C"])
        self.assertEqual(settings.decimals, 5)
        self.assertTrue(settings.plated)
        self.assertFalse(settings.non_plated)

    def test_ambiguous_outputs_are_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "p.PrjPcb"
            project.write_text(project_text("a.PcbDoc", "b.PcbDoc"), encoding="utf-8")
            with self.assertRaises(SettingsError):
                read_settings(project, Path(tmp) / "board.PcbDoc")

    def test_inch_files_are_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "p.PrjPcb"
            text = project_text("board.PcbDoc").replace("GerberUnit=Metric", "GerberUnit=Imperial")
            project.write_text(text, encoding="utf-8")
            with self.assertRaises(SettingsError):
                read_settings(project, Path(tmp) / "board.PcbDoc")

    def test_defaults_without_project(self) -> None:
        settings = read_settings(None, Path("board.PcbDoc"))
        self.assertTrue(settings.wants("MID3", "conductor"))
        self.assertTrue(settings.wants("BOTTOMPASTE", "paste"))
        self.assertFalse(settings.wants("MECHANICAL1", "mechanical"))

    def test_project_must_list_the_pcbdoc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "a.PrjPcb").write_text(project_text("other.PcbDoc"), encoding="utf-8")
            self.assertIsNone(find_project(folder / "board.PcbDoc", None))
            (folder / "b.PrjPcb").write_text(project_text("board.PcbDoc"), encoding="utf-8")
            self.assertEqual(find_project(folder / "board.PcbDoc", None), folder / "b.PrjPcb")


def hole(**fields: object) -> SimpleNamespace:
    """A FabHole-like object (unset fields as None)."""
    base = {"placement": None, "backdrills": None, "cavity": None, "role": "pad", "id": "pad.0"}
    return SimpleNamespace(**{**base, **fields})


ORIGIN = SimpleNamespace(x=1_000_000, y=2_000_000)


class DrillTest(unittest.TestCase):
    def test_round_component_hole(self) -> None:
        h = hole(
            shape=SimpleNamespace(center=SimpleNamespace(x=6_000_000, y=4_500_000)),
            drill=SimpleNamespace(form="round", tool=800_000, rout=None),
        )
        owner = SimpleNamespace(component=3, pin="1", placement=None)
        flash = drill._flash(h, owner, ORIGIN)
        self.assertEqual(flash, drill.Flash("ComponentDrill", ("C", 800_000), 5e6, 2.5e6))

    def test_free_pad_is_labelled_with_pin_and_position(self) -> None:
        h = hole(
            shape=SimpleNamespace(center=SimpleNamespace(x=0, y=0)),
            drill=SimpleNamespace(form="round", tool=3_000_000, rout=None),
            placement=SimpleNamespace(a=1, b=0, c=0, d=1, tx=146_000_000, ty=7_000_000),
        )
        owner = SimpleNamespace(
            component=None,
            pin="1",
            placement=SimpleNamespace(a=1, b=0, c=0, d=1, tx=146_000_000, ty=7_000_000),
        )
        flash = drill._flash(h, owner, ORIGIN)
        self.assertEqual(flash.function, "OtherDrill,Pad Free-1 (145mm,5mm)")
        self.assertEqual((flash.x, flash.y), (145e6, 5e6))

    def test_slots_keep_their_orientation(self) -> None:
        p = SimpleNamespace
        vertical = hole(
            shape=p(length=1_700_000),
            drill=p(form="slot", tool=600_000, rout=(p(x=5e6, y=6e6), p(x=5e6, y=4.9e6))),
        )
        horizontal = hole(
            shape=p(length=1_700_000),
            drill=p(form="slot", tool=600_000, rout=(p(x=4e6, y=6e6), p(x=5.1e6, y=6e6))),
        )
        slanted = hole(
            shape=p(length=1_700_000),
            drill=p(form="slot", tool=600_000, rout=(p(x=4e6, y=6e6), p(x=5e6, y=7e6))),
        )
        owner = p(component=1, pin="1", placement=None)
        self.assertEqual(drill._flash(vertical, owner, ORIGIN).shape, ("O", 600_000, 1_700_000))
        self.assertEqual(drill._flash(horizontal, owner, ORIGIN).shape, ("O", 1_700_000, 600_000))
        self.assertIn("slanted", drill._flash(slanted, owner, ORIGIN))

    def test_gerber_groups_apertures_by_function(self) -> None:
        flashes = [
            drill.Flash("ViaDrill,NotFilled", ("C", 200_000), 1_234_567, 10),
            drill.Flash("ComponentDrill", ("C", 1_041_400), 0, 0),
            drill.Flash("ViaDrill,NotFilled", ("C", 200_000), 2_000_000, 3_000_000),
        ]
        lines = drill.gerber(flashes, ["HEAD"], 5)
        self.assertEqual(
            lines,
            [
                "HEAD",
                "G01*",
                "G75*",
                "%TA.AperFunction,ComponentDrill*%",
                "%ADD10C,1.04140*%",
                "%TA.AperFunction,ViaDrill,NotFilled*%",
                "%ADD11C,0.20000*%",
                "%TD*%",
                "D10*",
                "X0Y0D03*",
                "D11*",
                "X123457Y1D03*",
                "X200000Y300000D03*",
            ],
        )

    def test_mm_text(self) -> None:
        self.assertEqual(drill.mm_text(5_000_000), "5")
        self.assertEqual(drill.mm_text(20_320_000), "20.32")
        self.assertEqual(drill.mm_text(-1), "0")


class AttributesTest(unittest.TestCase):
    def test_finish_adds_a_valid_md5(self) -> None:
        data = finish(["%FSLAX45Y45*%", "%MOMM*%", "X0Y0D02*"])
        self.assertTrue(data.endswith(b"M02*\r\n"))
        self.assertTrue(md5_ok(data))

    def test_retag(self) -> None:
        text = (
            "%FSLAX45Y45*%\n%MOMM*%\n%TF.FileFunction,Copper,L1,Top*%\n"
            "%TF.GenerationSoftware,Wavenumber,altium-monkey,1*%\nX0Y0D02*\nM02*\n"
        )
        lines = retag(text, "Copper,L1,Top,Signal", "Single", 1)
        self.assertIn("%TF.FileFunction,Copper,L1,Top,Signal*%", lines)
        self.assertEqual(
            lines[lines.index("%TF.FileFunction,Copper,L1,Top,Signal*%") + 1], "%TF.Part,Single*%"
        )
        self.assertIn("G04 Layer_Physical_Order=1*", lines)
        self.assertNotIn("M02*", lines)
        self.assertTrue(lines[4].startswith("%TF.GenerationSoftware,CopperFox,cfx,"))
        self.assertEqual(lines[5], "G04 Layer_Physical_Order=1*")

    def test_safe_name(self) -> None:
        self.assertEqual(safe_name("V Cut"), "V_Cut")
        self.assertEqual(safe_name("PCB-Outline"), "PCB-Outline")
        self.assertEqual(safe_name("a,b*c"), "a_b_c")


class FileSetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.pcb = Path(cls.tmp.name) / "board.PcbDoc"
        make_board(cls.pcb)
        fab = am.AltiumPcbDoc.from_file(cls.pcb).fab()
        cls.built = build(fab, "board", GerberX2Settings())
        cls.files = dict(cls.built.files)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_names_and_functions(self) -> None:
        functions = {n: attribute(d.decode(), "FileFunction") for n, d in self.files.items()}
        self.assertEqual(functions["board_Copper_Signal_Top.gbr"], "Copper,L1,Top,Signal")
        self.assertEqual(functions["board_Copper_Signal_Bot.gbr"], "Copper,L2,Bot,Signal")
        self.assertEqual(functions["board_Soldermask_Top.gbr"], "Soldermask,Top")
        self.assertEqual(functions["board_Profile.gbr"], "Profile,NP")
        self.assertEqual(functions["board_PTH_Drill.gbr"], "Plated,1,2,PTH,Drill")
        self.assertEqual(functions["board_NPTH_Drill.gbr"], "NonPlated,1,2,NPTH,Drill")
        for name, data in self.files.items():
            with self.subTest(name):
                self.assertTrue(md5_ok(data))
                self.assertEqual(attribute(data.decode(), "Part"), "Single")
                self.assertIn(b"%FSLAX45Y45*%", data)

    def test_drill_files(self) -> None:
        pth = self.files["board_PTH_Drill.gbr"].decode()
        npth = self.files["board_NPTH_Drill.gbr"].decode()
        self.assertIn("%TA.AperFunction,ViaDrill,NotFilled*%\r\n%ADD10C,0.30480*%", pth)
        self.assertIn("X1270000Y254000D03*", pth)  # via at (500, 100) mil from the origin
        self.assertIn("OtherDrill,Pad Free-2 (20.32mm,7.62mm)*%\r\n%ADD11O,0.76200X2.03200", pth)
        self.assertIn("OtherDrill,Pad Free-1 (5.08mm,7.62mm)*%\r\n%ADD10C,2.54000", npth)
        same = {attribute(d.decode(), "SameCoordinates") for d in self.files.values()}
        self.assertEqual(len(same), 1)

    def test_drill_files_compare_with_the_geometry_tool(self) -> None:
        sys.path.insert(0, str(TOOLS))
        compare = importlib.import_module("compare_gerber")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "board_PTH_Drill.gbr"
            path.write_bytes(self.files["board_PTH_Drill.gbr"])
            layer = compare.read_layer(path)
        self.assertEqual(len(layer.hits), 2)  # the via and the slot (an obround flash)
        self.assertTrue(layer.geometry.contains(compare.Point(20.32, 8.5)))  # in the slot


class StringsTest(unittest.TestCase):
    MOMENT = datetime(2026, 12, 2, 23, 6, 5)

    def test_windows_patterns(self) -> None:
        self.assertEqual(format_moment("dd.MM.yyyy", self.MOMENT), "02.12.2026")
        self.assertEqual(format_moment("HH:mm:ss", self.MOMENT), "23:06:05")
        self.assertEqual(format_moment(US_DATE, self.MOMENT), "12/2/2026")
        self.assertEqual(format_moment(US_TIME, self.MOMENT), "11:06:05 PM")
        self.assertEqual(format_moment("yy-M-d h:m t", datetime(2026, 1, 5, 0, 7)), "26-1-5 12:7 A")
        self.assertEqual(format_moment("'Rev' yyyy", self.MOMENT), "Rev 2026")

    def test_names_are_refused(self) -> None:
        with self.assertRaises(FormatError):
            format_moment("dd MMM yyyy", self.MOMENT)
        with self.assertRaises(FormatError):
            format_moment("dddd", self.MOMENT)

    def test_us_form_matches_altium_monkey(self) -> None:
        from altium_monkey.fab.view.output_strings import PcbFabOutputStrings

        mine = print_parameters(self.MOMENT, DateFormats(US_DATE, US_TIME, "test"))
        theirs = PcbFabOutputStrings.date_and_time(self.MOMENT)
        self.assertEqual((mine["Print_Date"], mine["Print_Time"]), theirs)

    def test_locale_formats(self) -> None:
        formats = locale_formats()
        self.assertTrue(formats.date and formats.time and formats.source)
        format_moment(formats.date, self.MOMENT)  # the machine's own patterns are writable

    def test_layer_ids(self) -> None:
        def text(content: str, layer: int, frame: bool = False) -> SimpleNamespace:
            return SimpleNamespace(text_content=content, layer=layer, is_frame=frame)

        texts = [
            text(".Layer_ID", 1),
            text(".layer_id", 32),
            text(".Layer_ID x", 1),
            text("L .Layer_ID", 1, frame=True),
            text(".Designator", 1),
        ]
        notes = resolve_layer_ids(SimpleNamespace(texts=texts))
        self.assertEqual(
            [t.text_content for t in texts], ["1", "32", ".Layer_ID x", "L 1", ".Designator"]
        )
        self.assertEqual(len(notes), 1)
        self.assertIn("layer 32", notes[0])


class PanelLayersTest(unittest.TestCase):
    """L15: a panel places its child's copper by stack position (MID1 of the child on MID5)."""

    def test_tokens_and_map(self) -> None:
        layers = {"BOTTOM": (3, None), "TOP": (0, None), "MID6": (2, None), "MID5": (1, None)}
        self.assertEqual(copper_tokens(layers), ["TOP", "MID5", "MID6", "BOTTOM"])
        self.assertEqual(
            token_map(["TOP", "MID1", "BOTTOM"], ["TOP", "MID5", "BOTTOM"]),
            {"TOP": "TOP", "MID1": "MID5", "BOTTOM": "BOTTOM"},
        )
        self.assertIsNone(token_map(["TOP", "BOTTOM"], ["TOP", "MID1", "BOTTOM"]))

    @staticmethod
    def child(eb: object, tokens: list[str]) -> object:
        refs = {t: SimpleNamespace(token=t) for t in tokens}
        view = SimpleNamespace(_physical_copper_layers=lambda: list(refs.values()))
        flip = eb._flip_map(tuple(tokens), ())
        return eb._Child(Path("child.PcbDoc"), "0", view, refs, flip, 0)

    def test_child_layers_follow_the_stack(self) -> None:
        from altium_monkey.fab.view import embedded_boards as eb

        child = self.child(eb, ["TOP", "MID1", "MID2", "BOTTOM"])
        panel = SimpleNamespace(
            _panel_copper={"TOP": (0, 0), "MID5": (1, 0), "MID6": (2, 0), "BOTTOM": (3, 0)}
        )
        loader = mock.Mock(return_value=child)
        with mock.patch.object(eb._Composition, "_load_child", loader):
            with stack_order(True) as report:
                placed = eb._Composition._load_child(panel, Path("child.PcbDoc"))
            self.assertIs(eb._Composition._load_child, loader)  # restored
        self.assertIs(placed.layer("MID5", False), child.refs["MID1"])
        self.assertIs(placed.layer("MID6", True), child.refs["MID1"])  # a flipped copy
        self.assertIs(placed.layer("TOP", False), child.refs["TOP"])
        self.assertIsNone(placed.layer("MID1", False))
        self.assertEqual(placed.panel_token("MID2", False), "MID6")
        self.assertEqual(placed.panel_token("MID1", True), "MID6")
        self.assertEqual(placed.panel_token("TOPOVERLAY", True), "BOTTOMOVERLAY")
        self.assertEqual(
            report.notes, ["child.PcbDoc: copper by stack position MID1->MID5, MID2->MID6"]
        )
        self.assertEqual(report.errors, [])

    def test_same_tokens_and_other_counts_stay(self) -> None:
        from altium_monkey.fab.view import embedded_boards as eb

        same = self.child(eb, ["TOP", "PLANE1", "BOTTOM"])
        panel = SimpleNamespace(_panel_copper={"TOP": (0, 0), "PLANE1": (1, 0), "BOTTOM": (2, 0)})
        with mock.patch.object(eb._Composition, "_load_child", mock.Mock(return_value=same)):
            with stack_order(True) as report:
                self.assertIs(eb._Composition._load_child(panel, Path("a.PcbDoc")), same)
        two = self.child(eb, ["TOP", "BOTTOM"])
        with mock.patch.object(eb._Composition, "_load_child", mock.Mock(return_value=two)):
            with stack_order(True) as report:
                self.assertIs(eb._Composition._load_child(panel, Path("b.PcbDoc")), two)
        self.assertIn("matched by token", report.notes[0])

    def test_unknown_altium_monkey_refuses_panels(self) -> None:
        with mock.patch("copperfox.fab.panel_layers._internals", return_value=None):
            with stack_order(True) as report:
                pass
            self.assertEqual(len(report.errors), 1)
            with stack_order(False) as report:
                pass
            self.assertEqual(report.errors, [])


class AltiumDrawingTest(unittest.TestCase):
    """L16, L17, L19, L20: what Altium's films show that altium-monkey draws otherwise."""

    @staticmethod
    def channel_board(mode: str) -> SimpleNamespace:
        def text(content: str, index: int | None, designator: bool = False) -> SimpleNamespace:
            return SimpleNamespace(
                text_content=content,
                component_index=index,
                is_designator=designator,
                is_frame=False,
                layer=33,
            )

        component = SimpleNamespace(designator="U1_CH2", raw_record={"SOURCEDESIGNATOR": "U1"})
        return SimpleNamespace(
            board=SimpleNamespace(raw_record={"DESIGNATORDISPLAYMODE": mode}),
            components=[component],
            pads=[],
            texts=[
                text("U1_CH2", 0, True),
                text(".Designator", 0),
                text("renamed", 0, True),
                text("U1_CH2", None),
            ],
        )

    def test_logical_designators_follow_the_display_mode(self) -> None:
        board = self.channel_board("1")
        self.assertEqual(logical_designators(board), 2)
        self.assertEqual([t.text_content for t in board.texts], ["U1", "U1", "renamed", "U1_CH2"])
        physical = self.channel_board("0")
        self.assertEqual(logical_designators(physical), 0)
        self.assertEqual(physical.texts[0].text_content, "U1_CH2")
        self.assertIn("board.PcbDoc: 2 texts", prepare(self.channel_board("1"), "board.PcbDoc")[0])

    def test_only_simple_pads_lose_rows_without_a_size(self) -> None:
        alias, empty, sized = (4, 384, 9, 98, 118, 4), (10, 259, 1, 0, 0, 0), (10, 259, 1, 5, 5, 0)

        def pad(mode: int, *rows: tuple) -> SimpleNamespace:
            return SimpleNamespace(pad_mode=mode, full_stack_layer_entries=list(rows))

        pads = [pad(0, alias, empty), pad(0, alias, sized), pad(2, alias, empty), pad(0)]
        self.assertEqual(drop_empty_rows(SimpleNamespace(pads=pads)), 1)
        self.assertEqual(
            [p.full_stack_layer_entries for p in pads],
            [[alias], [alias, sized], [alias, empty], []],
        )

    def test_empty_rows_closed_the_mask(self) -> None:
        def openings(correct: bool) -> int:
            doc = am.AltiumPcbDoc()
            doc.set_outline_rectangle_mils(0, 0, 1000, 1000)
            pad = doc.add_pad(
                designator="9", position_mils=(500, 500), width_mils=100, height_mils=100,
                layer=am.PcbLayer.TOP_SOLDER, shape="rectangle",
            )  # fmt: skip
            pad.full_stack_layer_entries = [(8, 259, 1, 0, 0, 0)]
            if correct:
                prepare(doc, "b")
            return len(doc.fab().view().layer("TOPSOLDER").lands or ())

        self.assertEqual((openings(False), openings(True)), (0, 1))

    def test_plane_pullback(self) -> None:
        stack = {"V9_STACK_LAYER5_LAYERID": "16842754", "V9_STACK_LAYER5_PULLBACKDISTANCE": "15mil"}
        self.assertEqual(plane_pullback(stack, 2), 15.0)
        self.assertEqual(plane_pullback(stack, 1), 20.0)
        self.assertEqual(plane_pullback({"PLANE1PULLBACK": "12.5mil"}, 1), 12.5)

    def test_child_area_strokes_the_outline_only(self) -> None:
        square = [(0, 0), (100, 0), (100, 100), (0, 100)]
        slot = [(100, 40), (150, 40), (150, 60), (100, 60)]
        area = child_area([square, slot], 10)
        self.assertAlmostEqual(area.bounds[0], -10)
        self.assertAlmostEqual(area.bounds[2], 150)  # no pullback around the cutout

    def test_patches_are_removed(self) -> None:
        from altium_monkey.fab.view import dimensions
        from altium_monkey.fab.view import embedded_boards as eb
        from altium_monkey.fab.view.pcb_fab_view import PcbFabView

        def state() -> tuple:
            return (
                dimensions._fixed,
                eb.AltiumPcbDoc,
                PcbFabView._indexed_direct_aperture_sources,
            )

        before = state()
        with altium_drawing(am.AltiumPcbDoc(), ","):
            self.assertEqual(dimensions._fixed(110.0, 2), "110,00")
            self.assertIsNot(eb.AltiumPcbDoc, before[1])
        self.assertEqual(state(), before)

    def test_unknown_altium_monkey_refuses(self) -> None:
        doc = SimpleNamespace(embedded_boards=[1], dimensions=[])
        plain = SimpleNamespace(embedded_boards=[], dimensions=[])
        with mock.patch("copperfox.fab.altium_drawing._internals", return_value=None):
            with altium_drawing(doc, ".") as report:
                self.assertIn("L16", report.errors[0])
            with altium_drawing(plain, ".") as report:
                self.assertEqual(report.errors, [])


class CommandTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.pcb = self.folder / "board.PcbDoc"
        make_board(self.pcb)
        (self.folder / "board.PrjPcb").write_text(project_text("board.PcbDoc"), encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_writes_the_set_from_the_project_settings(self) -> None:
        before = self.pcb.read_bytes()
        code, out, err = run_cfx("fab", str(self.pcb), "--zip", "board_Rev1")
        self.assertEqual(code, 0, err)
        folder = self.folder / "Project Outputs for board"
        names = sorted(p.name for p in folder.iterdir())
        self.assertEqual(
            names,
            [
                "board.fab.log",
                "board_Copper_Signal_Bot.gbr",
                "board_Copper_Signal_Top.gbr",
                "board_Legend_Top.gbr",
                "board_PTH_Drill.gbr",
                "board_Profile.gbr",
                "board_Rev1.zip",
            ],
        )  # MECHANICAL2 is plotted but empty on this board, NPTH is off
        with zipfile.ZipFile(folder / "board_Rev1.zip") as archive:
            self.assertEqual(len(archive.namelist()), 5)
        self.assertEqual(self.pcb.read_bytes(), before)
        self.assertIn("settings: board.PrjPcb, Gerber X2 output for board.PcbDoc", out)

    def test_existing_files_need_force(self) -> None:
        out_dir = self.folder / "out"
        self.assertEqual(run_cfx("fab", str(self.pcb), "--out", str(out_dir))[0], 0)
        code, _, err = run_cfx("fab", str(self.pcb), "--out", str(out_dir))
        self.assertEqual(code, 2)
        self.assertIn("--force replaces them", err)
        code, _, err = run_cfx("fab", str(self.pcb), "--out", str(out_dir), "--force")
        self.assertEqual(code, 0, err)

    def test_print_date_and_time(self) -> None:
        out_dir = self.folder / "out"
        code, out, err = run_cfx(
            "fab",
            str(self.pcb),
            "--out",
            str(out_dir),
            "--moment",
            "2026-12-12T23:46:05",
            "--date-format",
            "dd.MM.yyyy",
        )
        self.assertEqual(code, 0, err)
        self.assertIn(".Print_Date 12.12.2026, .Print_Time ", out)
        log = (out_dir / "board.fab.log").read_text(encoding="utf-8")
        self.assertIn("--date-format/--time-format", log)
        top = (out_dir / "board_Copper_Signal_Top.gbr").read_text()
        self.assertIn("%TF.CreationDate,2026-12-12T23:46:05", top)

    def test_refusals(self) -> None:
        self.assertEqual(run_cfx("fab", str(self.folder / "none.PcbDoc"))[0], 2)
        code, _, err = run_cfx("fab", str(self.pcb), "--moment", "yesterday")
        self.assertEqual(code, 2)
        self.assertIn("not an ISO date", err)
        code, _, err = run_cfx("fab", str(self.pcb), "--moment", "2026-12-12T23:46+01:00")
        self.assertEqual(code, 2)
        self.assertIn("without a time zone", err)
        code, _, err = run_cfx("fab", str(self.pcb), "--date-format", "d MMMM yyyy")
        self.assertEqual(code, 2)
        self.assertIn("not supported", err)
        code, _, err = run_cfx("fab", str(self.pcb), "--zip", "sub/x")
        self.assertEqual(code, 2)
        self.assertIn("not a path", err)


GATE = (
    # (PcbDoc and Altium's zip below CFX_TESTDATA, Altium's output time, layers known to differ)
    (
        "DA08_CPU_EtherCATConnectBoard/DA08_CPU_EtherCATConnectBoard.PcbDoc",
        "DA08_CPU_EtherCATConnectBoard/Project Outputs for DA08_CPU_EtherCATConnectBoard/"
        "DA08_CPU_EtherCATConnectBoard_Rev10.zip",
        "2026-09-28T13:05",
        set(),
    ),
    (
        "DA08_CPU_Probe/DA08_CPU_Panel_150.PcbDoc",
        "DA08_CPU_Probe/Project Outputs for DA08_CPU/DA08_CPU_Panel_150_Panel_Rev11.zip",
        "2026-12-12T23:46",
        {"Legend,Top"},  # L48: Altium draws the logo's arcs as coarse chords
    ),
)


@unittest.skipUnless(TESTDATA, "CFX_TESTDATA is not set")
class GateTest(unittest.TestCase):
    """cfx fab against Altium's zip: same file names and attributes, geometry equal except the
    known gaps (research/m2.md). The AnalogBoard panel needs its board from the History and
    runs by hand (research/m2.md)."""

    def test_gate_boards(self) -> None:
        sys.path.insert(0, str(TOOLS))
        compare = importlib.import_module("compare_gerber")
        for pcb_rel, zip_rel, moment, known in GATE:
            with self.subTest(pcb_rel), tempfile.TemporaryDirectory() as tmp:
                pcb, archive = Path(TESTDATA) / pcb_rel, Path(TESTDATA) / zip_rel
                if not (pcb.is_file() and archive.is_file()):
                    self.skipTest(f"{pcb_rel} or its zip is missing")
                ref, test = Path(tmp) / "altium", Path(tmp) / "cfx"
                with zipfile.ZipFile(archive) as z:
                    z.extractall(ref)
                code, _, err = run_cfx(
                    "fab",
                    str(pcb),
                    "--out",
                    str(test),
                    "--moment",
                    moment,
                    "--date-format",
                    "dd.MM.yyyy",  # the settings Altium wrote with (German)
                    "--time-format",
                    "HH:mm:ss",
                )
                self.assertEqual(code, 0, err)
                mine = {p.name for p in test.glob("*.gbr")}
                self.assertEqual(mine, {p.name for p in ref.glob("*.gbr")})
                for name in mine:
                    a, b = (ref / name).read_text(errors="replace"), (test / name).read_text()
                    for key in ("FileFunction", "Part", "FilePolarity"):
                        self.assertEqual(attribute(a, key), attribute(b, key), f"{name} {key}")
                    self.assertEqual(
                        re.findall(r"Layer_Physical_Order=\d+", a),
                        re.findall(r"Layer_Physical_Order=\d+", b),
                    )
                results = [
                    compare.compare_layer(k, r, t, 0.0025)
                    for k, r, t in self.pairs(compare, ref, test)
                ]
                different = {r.key for r in results if not r.equal}
                self.assertEqual(different, known)

    @staticmethod
    def pairs(compare: object, ref: Path, test: Path):
        a, b = compare.read_folder(ref), compare.read_folder(test)
        for key in sorted(a):
            yield key, a[key], b.get(key)


if __name__ == "__main__":
    unittest.main()

"""Tests for cfx pcb pour-gnd and cfx pcb repour (copperfox.pcb.pour_gnd, commands.pcb).

The unit tests build a small two-layer board with altium-monkey (its default design rules) and
run the commands through the CLI entry: layer naming, refusals, the log, the write path and the
streams left untouched. The regression tests replay pour runs on DA08 History states (on temp
copies) and compare with the states Altium saved after them; they need CFX_TESTDATA (the DA08
electronics folder) and are skipped without it. Every expectation is computed from the
reference files at test time; set CFX_VERBOSE=1 to print the comparison tables.
"""

from __future__ import annotations

import io
import math
import os
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from unittest import mock

import altium_monkey as am
from altium_monkey.altium_ole import AltiumOleFile
from shapely.geometry import Point
from shapely.ops import unary_union

from copperfox import guard
from copperfox.cli import main
from copperfox.io.pcb import PcbSession
from copperfox.io.pour_records import PourRecords, kept_polygon
from copperfox.pcb import pour_gnd
from copperfox.pcb.pour.engine import PourResult
from copperfox.pcb.pour.rules import PourRules, RuleError, RuleObject
from copperfox.pcb.pour_gnd import (
    DERIVED_DATA_LINE,
    PourInputError,
    StackLayer,
    select_layers,
    stack_layers,
)
from test_pcb_pour_connectivity import connections6

TESTDATA = os.environ.get("CFX_TESTDATA")
VERBOSE = bool(os.environ.get("CFX_VERBOSE"))
MAX_XOR_PERCENT = 0.6
POUR_STREAMS = {  # the only streams a pour command may change
    "Polygons6/Data",
    "Polygons6/Header",
    "PrimitiveGuids/Data",
    "PrimitiveGuids/Header",
    "Regions6/Data",
    "Regions6/Header",
    "ShapeBasedRegions6/Data",
    "ShapeBasedRegions6/Header",
    "ExtendedPrimitiveInformation/Data",
}
KEPT_STREAMS = (  # named explicitly: the copper and the derived data stay as they are
    "Tracks6/Data",
    "Arcs6/Data",
    "Vias6/Data",
    "Pads6/Data",
    "Fills6/Data",
    "Texts6/Data",
    "Components6/Data",
    "Nets6/Data",
    "Connections6/Data",
    "Board6/Data",
    "Rules6/Data",
    "Classes6/Data",
)


# helpers ----------------------------------------------------------------------------------------


def run_cfx(*argv: str) -> tuple[int, str, str]:
    """Run the cfx CLI entry; exit code, stdout and stderr."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


def streams(path: Path) -> dict[str, bytes]:
    """All OLE streams of a compound file by name."""
    ole = AltiumOleFile(str(path))
    try:
        return {"/".join(entry): ole.openstream(entry) for entry in ole.listdir()}
    finally:
        ole.close()


def differing(a: Path, b: Path) -> set[str]:
    """Names of the streams that differ (or exist in one file only)."""
    sa, sb = streams(a), streams(b)
    return {name for name in sa.keys() | sb.keys() if sa.get(name) != sb.get(name)}


def pieces_by_name(path: Path) -> dict[str, list]:
    """Saved pour pieces (Regions6, IU) of every polygon of a PcbDoc, by polygon name."""
    records = PourRecords(PcbSession.open(path))
    return {p.name: records.saved_pieces(p.index) for p in records.polygons()}


def xor_percent(ours: list, theirs: list) -> float:
    """Area of the symmetric difference in % of the reference copper area."""
    a, b = unary_union(ours), unary_union(theirs)
    if b.area == 0:
        return 0.0 if a.area == 0 else math.inf
    return a.symmetric_difference(b).area / b.area * 100


def history(project: Path, stem: str, number: int, folder: Path) -> Path:
    """Extract a History state (a zip, also without .Zip in the name) into folder."""
    for name in (f"{stem}.~({number}).PcbDoc.Zip", f"{stem}.~({number}).PcbDoc"):
        source = project / "History" / name
        if not source.exists():
            continue
        target = folder / project.name / f"{stem}_{number}.PcbDoc"
        target.parent.mkdir(parents=True, exist_ok=True)
        if zipfile.is_zipfile(source):
            with zipfile.ZipFile(source) as archive:
                member = f"{stem}.~({number}).PcbDoc"
                if member not in archive.namelist():
                    member = next(n for n in archive.namelist() if n.lower().endswith(".pcbdoc"))
                target.write_bytes(archive.read(member))
        else:
            target.write_bytes(source.read_bytes())
        return target
    raise FileNotFoundError(f"{stem} History state {number} in {project}")


def unrelieved_vias(path: Path, net_name: str) -> set[tuple[int, int, int]]:
    """Same-net vias whose relief ring is (nearly) all pour copper: (x, y, layer).

    The ring runs from the via edge to the PolygonConnect air gap of the board's rules; a
    relieved via has at most its spokes there, a via placed after the pour sits in copper.
    """
    session = PcbSession.open(path)
    doc = session.doc
    net = next(i for i, n in enumerate(doc.nets) if n.name == net_name)
    records = PourRecords(session)
    rules = PourRules.from_doc(doc)
    found = set()
    for info in records.polygons():
        if info.net_index != net or info.layer is None or not 1 <= info.layer <= 32:
            continue
        copper = unary_union(records.saved_pieces(info.index))
        pour_obj = RuleObject("Poly", info.layer, net, in_polygon=True, polygon=info.name)
        for via in doc.vias:
            if via.net_index != net:
                continue
            style = rules.polygon_connect(RuleObject("Via", 74, net), pour_obj)
            if style.style != "Relief":
                continue
            radius = via.diameter / 2
            ring = (
                Point(via.x, via.y)
                .buffer(radius + style.air_gap * 0.9)
                .difference(Point(via.x, via.y).buffer(radius + style.air_gap * 0.1))
            )
            if not copper.intersects(ring):
                continue  # outside the pour (dead copper removed, other area)
            if copper.intersection(ring).area >= 0.9 * ring.area:
                found.add((via.x, via.y, info.layer))
    return found


def make_board(path: Path, other_polygon: bool = False) -> None:
    """A 2000 x 1000 mil two-layer board: nets GND and VCC, a VCC track, two GND vias.

    ``other_polygon`` adds a GND polygon GND_OTHER on Top (as an older hand-made pour).
    """
    doc = am.AltiumPcbDoc()
    doc.set_outline_rectangle_mils(0, 0, 2000, 1000)
    gnd = doc.add_net("GND")
    vcc = doc.add_net("VCC")
    doc.add_track((100, 500), (1900, 500), width_mils=10, layer=am.PcbLayer.TOP, net=vcc)
    for y in (300, 700):
        doc.add_via(position_mils=(300, y), diameter_mils=30, hole_size_mils=15, net=gnd)
    doc.save(path)
    if other_polygon:
        session = PcbSession.open(path)
        PourRecords(session).add_polygon_gndflaechen("GND_OTHER", 1, 0)
        session.save(path)


def edit_polygon(path: Path, name: str, old: bytes, new: bytes, pieces: list | None = None) -> None:
    """Replace bytes in the record of polygon ``name``; optionally set its pieces; save."""
    session = PcbSession.open(path)
    records = PourRecords(session)
    index = records.find(name)
    payload = records.payload(index)
    assert old in payload, (name, old)
    records.builder.polygons[index] = kept_polygon(payload.replace(old, new, 1))
    records._edited(polygons=True)
    if pieces is not None:
        records.set_pieces(index, pieces)
    session.save(path)


def has_flag(path: Path, name: str, key: bytes) -> bool:
    """Whether the record of polygon ``name`` contains ``key``."""
    records = PourRecords(PcbSession.open(path))
    return key in records.payload(records.find(name))


# unit tests -------------------------------------------------------------------------------------


class LayerNamingTest(unittest.TestCase):
    """Signal layers named TOP, MID1 …, BOTTOM in stack order; planes skipped."""

    STACK: ClassVar[list[StackLayer]] = [
        StackLayer(1, "Top Layer", "TOP"),
        StackLayer(39, "GND Plane", "", plane=True),
        StackLayer(7, "Signal A", "MID1"),
        StackLayer(6, "Signal B", "MID2"),
        StackLayer(32, "Bottom Layer", "BOTTOM"),
    ]

    def test_default_is_every_signal_layer_in_stack_order(self) -> None:
        """Without --layers every signal layer, planes left out."""
        self.assertEqual([s.layer for s in select_layers(self.STACK, None)], [1, 7, 6, 32])

    def test_short_and_layer_names_case_insensitive(self) -> None:
        """Short names and stack names in any case, comma lists and repeats, stack order."""
        chosen = select_layers(self.STACK, ["bottom,mid1", "Signal B"])
        self.assertEqual([s.short for s in chosen], ["MID1", "MID2", "BOTTOM"])

    def test_unknown_and_plane_layers_refused(self) -> None:
        """Unknown names, plane layers and empty lists are refused."""
        with self.assertRaisesRegex(PourInputError, "no signal layer 'MID3'"):
            select_layers(self.STACK, ["MID3"])
        with self.assertRaisesRegex(PourInputError, "plane layer"):
            select_layers(self.STACK, ["GND Plane"])
        with self.assertRaisesRegex(PourInputError, "names no layer"):
            select_layers(self.STACK, [" , "])

    def test_stack_of_a_two_layer_board(self) -> None:
        """A two-layer board gives TOP and BOTTOM."""
        with tempfile.TemporaryDirectory() as tmp:
            pcb = Path(tmp) / "board.PcbDoc"
            make_board(pcb)
            stack = stack_layers(PcbSession.open(pcb).doc)
        self.assertEqual([(s.layer, s.short) for s in stack], [(1, "TOP"), (32, "BOTTOM")])

    def test_inner_layers_numbered_from_one_in_stack_order(self) -> None:
        """A stack with a plane and two inner signal layers: MID1, MID2 by stack position."""

        def layer(order: int, legacy: int, name: str, kind: str = "copper") -> SimpleNamespace:
            """A stand-in entry of altium-monkey's layer stack."""
            ref = SimpleNamespace(legacy_layer=legacy)
            return SimpleNamespace(order=order, ref=ref, name=name, kind=kind)

        entries = [
            layer(5, 32, "Bottom Layer"),
            layer(3, 7, "Signal A"),
            layer(1, 1, "Top Layer"),
            layer(2, 39, "GND Plane", "plane"),
            layer(4, 6, "Signal B"),
        ]
        doc = SimpleNamespace(layers=lambda: SimpleNamespace(layers=entries))
        stack = stack_layers(doc)
        self.assertEqual(
            [(s.layer, s.short, s.plane) for s in stack],
            [(1, "TOP", False), (39, "", True), (7, "MID1", False), (6, "MID2", False),
             (32, "BOTTOM", False)],
        )  # fmt: skip


class CommandTest(unittest.TestCase):
    """The CLI on a synthetic board."""

    def setUp(self) -> None:
        """A synthetic board in a temp project folder; Altium reported as not running."""
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "project"
        self.folder.mkdir()
        self.pcb = self.folder / "board.PcbDoc"
        make_board(self.pcb)
        self.out = Path(self.tmp.name) / "out"
        patcher = mock.patch.object(guard, "altium_running", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        """Remove the temp folder."""
        self.tmp.cleanup()

    def test_pour_gnd_in_place_log_and_streams(self) -> None:
        """pour-gnd writes PcbDoc and <Board>.pour.log (log first); only pour streams change."""
        before = self.folder / "before.bin"
        before.write_bytes(self.pcb.read_bytes())
        code, out, err = run_cfx("pcb", "pour-gnd", str(self.pcb))
        self.assertEqual(code, 0, err)
        log = self.folder / "board.pour.log"
        lines = log.read_text(encoding="utf-8").splitlines()
        self.assertIn(b"\r\n", log.read_bytes())
        self.assertTrue(lines[0].startswith("cfx pcb pour-gnd board.PcbDoc ("))
        self.assertRegex(
            lines[1],
            r"^GND_TOP \(Top Layer\): new polygon; 1 piece, [\d.]+ mm2; removed 0 islands "
            r"\(0\.00 mm2\), 0 dead pieces \(0\.00 mm2\)$",
        )
        self.assertTrue(any(line.startswith("GND_BOTTOM (Bottom Layer): ") for line in lines))
        self.assertIn("GND across layers: all pads in the main group -> 0 open connections", lines)
        self.assertEqual(lines[-2], DERIVED_DATA_LINE)
        self.assertEqual(lines[-1], f"written: {self.pcb.resolve()}")
        self.assertLessEqual(log.stat().st_mtime_ns, self.pcb.stat().st_mtime_ns)
        self.assertIn("written:", out)
        self.assertLessEqual(differing(before, self.pcb), POUR_STREAMS)
        am.AltiumPcbDoc.from_file(self.pcb)
        names = [p.name for p in PourRecords(PcbSession.open(self.pcb)).polygons()]
        self.assertEqual(names, ["GND_TOP", "GND_BOTTOM"])
        # a second run replaces both and gives the same copper
        first = pieces_by_name(self.pcb)
        code, _, err = run_cfx("pcb", "pour-gnd", str(self.pcb))
        self.assertEqual(code, 0, err)
        lines = log.read_text(encoding="utf-8").splitlines()
        self.assertTrue(lines[1].startswith("GND_TOP (Top Layer): replaced 1 polygon; "))
        second = pieces_by_name(self.pcb)
        for name, pieces in first.items():
            self.assertLess(
                unary_union(pieces).symmetric_difference(unary_union(second[name])).area, 1.0
            )

    def test_default_pcbdoc_and_out(self) -> None:
        """Without PCBDOC the only PcbDoc of the current folder; --out writes a copy."""
        before = self.pcb.read_bytes()
        cwd = os.getcwd()
        os.chdir(self.folder)
        try:
            code, out, err = run_cfx("pcb", "pour-gnd", "--layers", "TOP", "--out", str(self.out))
        finally:
            os.chdir(cwd)
        self.assertEqual(code, 0, err)
        self.assertIn("board.PcbDoc: 1 polygon(s) poured, 1 piece, 0 open connection(s)", out)
        self.assertEqual(self.pcb.read_bytes(), before)
        self.assertFalse((self.folder / "board.pour.log").exists())
        self.assertTrue((self.out / "board.PcbDoc").is_file())
        lines = (self.out / "board.pour.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[-1], f"written: {(self.out / 'board.PcbDoc').resolve()}")
        names = [p.name for p in PourRecords(PcbSession.open(self.out / "board.PcbDoc")).polygons()]
        self.assertEqual(names, ["GND_TOP"])

    def test_refusals(self) -> None:
        """Missing net, bad --layers, not a PcbDoc, no or two PcbDocs, --out in the source."""
        before = self.pcb.read_bytes()
        cases = [
            (("pour-gnd", str(self.pcb), "--net", "AGND"), "net AGND not found"),
            (("pour-gnd", str(self.pcb), "--layers", "MID1"), "no signal layer 'MID1'"),
            (("repour", str(self.pcb)), "no copper polygon to repour"),
            (("repour", str(self.pcb), "--polygon", "GND_X"), "no polygon 'GND_X'"),
            (("pour-gnd", str(self.pcb), "--out", str(self.folder / "x")), "source folder"),
        ]
        text = self.folder / "notes.txt"
        text.write_text("not a board", encoding="utf-8")
        fake = self.folder / "fake.PcbDoc"
        fake.write_text("not a board", encoding="utf-8")
        cases += [
            (("pour-gnd", str(text)), "is not a PcbDoc"),
            (("pour-gnd", str(fake)), "cannot read fake.PcbDoc"),
            (("pour-gnd", str(self.folder / "missing.PcbDoc")), "input not found"),
        ]
        for argv, message in cases:
            with self.subTest(argv=argv):
                code, _, err = run_cfx("pcb", *argv)
                self.assertEqual(code, 2, err)
                self.assertIn(message, err)
        cwd = os.getcwd()
        os.chdir(self.folder)  # board.PcbDoc and fake.PcbDoc: which one?
        try:
            code, _, err = run_cfx("pcb", "repour")
        finally:
            os.chdir(cwd)
        self.assertEqual(code, 2)
        self.assertIn("name the PcbDoc", err)
        self.assertEqual(self.pcb.read_bytes(), before)
        self.assertFalse((self.folder / "board.pour.log").exists())
        self.assertFalse(self.out.exists())

    def test_other_polygon_of_the_net_needs_force(self) -> None:
        """Another GND polygon on a target layer: exit 2; with --force it stays."""
        make_board(self.pcb, other_polygon=True)
        before = self.pcb.read_bytes()
        code, _, err = run_cfx("pcb", "pour-gnd", str(self.pcb))
        self.assertEqual(code, 2)
        self.assertIn("GND_OTHER (Top Layer)", err)
        self.assertEqual(self.pcb.read_bytes(), before)
        code, _, err = run_cfx("pcb", "pour-gnd", str(self.pcb), "--force", "--out", str(self.out))
        self.assertEqual(code, 0, err)
        written = self.out / "board.PcbDoc"
        names = [p.name for p in PourRecords(PcbSession.open(written)).polygons()]
        self.assertEqual(names, ["GND_OTHER", "GND_TOP", "GND_BOTTOM"])
        log = (self.out / "board.pour.log").read_text(encoding="utf-8")
        self.assertIn("left in place (--force): GND_OTHER (Top Layer)", log)
        # --layers BOTTOM does not touch Top: no refusal without --force
        code, _, err = run_cfx(
            "pcb", "pour-gnd", str(self.pcb), "--layers", "BOTTOM", "--out", str(self.out)
        )
        self.assertEqual(code, 0, err)

    def test_repour_named_and_all(self) -> None:
        """repour keeps the definitions; Polygons6 stays byte for byte."""
        run_cfx("pcb", "pour-gnd", str(self.pcb))
        poured = self.folder / "poured.bin"
        poured.write_bytes(self.pcb.read_bytes())
        code, _, err = run_cfx("pcb", "repour", str(self.pcb), "--polygon", "gnd_bottom")
        self.assertEqual(code, 0, err)
        lines = (self.folder / "board.pour.log").read_text(encoding="utf-8").splitlines()
        self.assertTrue(lines[0].startswith("cfx pcb repour board.PcbDoc ("))
        self.assertTrue(lines[1].startswith("GND_BOTTOM (Bottom Layer): repoured; 1 piece, "))
        self.assertFalse(any(line.startswith("GND_TOP") for line in lines))
        self.assertNotIn("Polygons6/Data", differing(poured, self.pcb))
        code, out, err = run_cfx("pcb", "repour", str(self.pcb))
        self.assertEqual(code, 0, err)
        self.assertIn("2 polygon(s) poured", out)
        before, after = pieces_by_name(poured), pieces_by_name(self.pcb)
        for name in before:
            self.assertLess(xor_percent(after[name], before[name]), 1e-9)

    def test_force_only_for_the_same_net(self) -> None:
        """Regression F4 (M3): a polygon of another net on a target layer is no refusal."""
        session = PcbSession.open(self.pcb)
        vcc = next(i for i, n in enumerate(session.doc.nets) if n.name == "VCC")
        PourRecords(session).add_polygon_gndflaechen("VCC_TOP", 1, vcc)
        session.save(self.pcb)
        code, _, err = run_cfx("pcb", "pour-gnd", str(self.pcb), "--out", str(self.out))
        self.assertEqual(code, 0, err)

    def test_allow_altium_in_place_and_crlf_out_log(self) -> None:
        """Regression F4 (M4, M5): --allow-altium writes in place; the --out log uses CRLF."""
        with mock.patch.object(guard, "altium_running", return_value=True):
            code, _, err = run_cfx("pcb", "pour-gnd", str(self.pcb), "--allow-altium")
        self.assertEqual(code, 0, err)
        self.assertTrue((self.folder / "board.pour.log").is_file())
        code, _, err = run_cfx("pcb", "repour", str(self.pcb), "--out", str(self.out))
        self.assertEqual(code, 0, err)
        self.assertIn(b"\r\n", (self.out / "board.pour.log").read_bytes())

    def test_altium_running_refused_before_the_pour(self) -> None:
        """Regression F6: the write protection is checked before the (long) pour."""
        with (
            mock.patch.object(guard, "altium_running", return_value=True),
            mock.patch.object(pour_gnd, "pour", side_effect=AssertionError("poured")),
        ):
            code, _, err = run_cfx("pcb", "pour-gnd", str(self.pcb))
        self.assertEqual(code, 3, err)
        self.assertNotIn("poured", err)

    def test_shelved_polygons_stay_unpoured(self) -> None:
        """Regression F1: repour skips shelved polygons; a named shelved polygon is refused."""
        run_cfx("pcb", "pour-gnd", str(self.pcb))
        edit_polygon(self.pcb, "GND_BOTTOM", b"SHELVED=FALSE", b"SHELVED=TRUE", pieces=[])
        code, _, err = run_cfx("pcb", "repour", str(self.pcb))
        self.assertEqual(code, 0, err)
        log = (self.folder / "board.pour.log").read_text(encoding="utf-8")
        self.assertIn("GND_BOTTOM: shelved, skipped (Altium leaves it unpoured)", log)
        self.assertEqual(pieces_by_name(self.pcb)["GND_BOTTOM"], [])
        self.assertTrue(pieces_by_name(self.pcb)["GND_TOP"])
        before = self.pcb.read_bytes()
        code, _, err = run_cfx("pcb", "repour", str(self.pcb), "--polygon", "GND_BOTTOM")
        self.assertEqual(code, 2)
        self.assertIn("GND_BOTTOM is shelved", err)
        self.assertEqual(self.pcb.read_bytes(), before)

    def test_hatched_polygons_skipped_unless_named(self) -> None:
        """Regression mutation F13: repour skips a hatched polygon; named, it is refused."""
        run_cfx("pcb", "pour-gnd", str(self.pcb))
        edit_polygon(self.pcb, "GND_BOTTOM", b"HATCHSTYLE=Solid", b"HATCHSTYLE=45Degree")
        before = pieces_by_name(self.pcb)["GND_BOTTOM"]
        code, out, err = run_cfx("pcb", "repour", str(self.pcb))
        self.assertEqual(code, 0, err)
        log = (self.folder / "board.pour.log").read_text(encoding="utf-8")
        self.assertIn("GND_BOTTOM: hatch style 45Degree, not poured by cfx", log)
        self.assertIn("1 polygon(s) poured", out)
        self.assertIn("1 skipped", out)
        after = pieces_by_name(self.pcb)["GND_BOTTOM"]
        self.assertLess(xor_percent(after, before), 1e-9)
        stamp = self.pcb.read_bytes()
        code, _, err = run_cfx("pcb", "repour", str(self.pcb), "--polygon", "GND_BOTTOM")
        self.assertEqual(code, 2)
        self.assertIn("hatch style", err)
        self.assertEqual(self.pcb.read_bytes(), stamp)

    def test_isolated_piece_limit_is_the_smallest_threshold_of_the_net(self) -> None:
        """Regression mutation F14: two polygons of a net with 1000 and 2500 mil2 thresholds."""
        doc = am.AltiumPcbDoc.from_file(self.pcb)
        corners = [(800, 650), (1200, 650), (1200, 900), (800, 900)]
        for a, b in zip(corners, corners[1:] + corners[:1], strict=True):
            doc.add_track(a, b, width_mils=10, layer=am.PcbLayer.TOP, net="VCC")
        # a GND track inside the VCC ring keeps an isolated Top piece alive
        doc.add_track((900, 775), (1100, 775), width_mils=10, layer=am.PcbLayer.TOP, net="GND")
        doc.save(self.pcb)
        run_cfx("pcb", "pour-gnd", str(self.pcb))
        edit_polygon(
            self.pcb, "GND_BOTTOM", b"AREATHRESHOLD=250000000000.000000",
            b"AREATHRESHOLD=100000000000.000000",
        )  # fmt: skip
        code, _, err = run_cfx("pcb", "repour", str(self.pcb))
        self.assertEqual(code, 0, err)
        log = (self.folder / "board.pour.log").read_text(encoding="utf-8")
        self.assertIn("isolated pieces >= 0.65 mm2", log)  # 1000 mil2
        self.assertNotIn("isolated pieces >= 1.61 mm2", log)

    def test_own_saved_copper_never_keeps_a_piece_alive(self) -> None:
        """Repour: copper enclosed after the last pour dies, its stale pieces notwithstanding."""
        run_cfx("pcb", "pour-gnd", str(self.pcb), "--layers", "TOP")
        doc = am.AltiumPcbDoc.from_file(self.pcb)
        corners = [(800, 650), (1200, 650), (1200, 900), (800, 900)]
        for a, b in zip(corners, corners[1:] + corners[:1], strict=True):
            doc.add_track(a, b, width_mils=10, layer=am.PcbLayer.TOP, net="VCC")
        doc.save(self.pcb)
        inside = Point(1000 * 10000, 775 * 10000)
        self.assertTrue(unary_union(pieces_by_name(self.pcb)["GND_TOP"]).contains(inside))
        code, _, err = run_cfx("pcb", "repour", str(self.pcb))
        self.assertEqual(code, 0, err)
        self.assertFalse(unary_union(pieces_by_name(self.pcb)["GND_TOP"]).contains(inside))
        log = (self.folder / "board.pour.log").read_text(encoding="utf-8")
        self.assertIn("1 dead piece (", log)

    def test_repour_clears_copper_invalidate(self) -> None:
        """Regression F3: repour removes COPPERINVALIDATE of the polygons it pours only."""
        run_cfx("pcb", "pour-gnd", str(self.pcb))
        for name in ("GND_TOP", "GND_BOTTOM"):
            edit_polygon(self.pcb, name, b"|NET=", b"|COPPERINVALIDATE=TRUE|NET=")
        code, _, err = run_cfx("pcb", "repour", str(self.pcb), "--polygon", "GND_BOTTOM")
        self.assertEqual(code, 0, err)
        self.assertFalse(has_flag(self.pcb, "GND_BOTTOM", b"COPPERINVALIDATE"))
        self.assertTrue(has_flag(self.pcb, "GND_TOP", b"COPPERINVALIDATE"))
        code, _, err = run_cfx("pcb", "repour", str(self.pcb))
        self.assertEqual(code, 0, err)
        self.assertFalse(has_flag(self.pcb, "GND_TOP", b"COPPERINVALIDATE"))

    def test_repour_two_nets_on_one_layer(self) -> None:
        """Regression F2 (M2, M6): POURINDEX order; earlier pieces are obstacles, no short."""
        run_cfx("pcb", "pour-gnd", str(self.pcb), "--layers", "TOP")
        session = PcbSession.open(self.pcb)
        records = PourRecords(session)
        vcc = next(i for i, n in enumerate(session.doc.nets) if n.name == "VCC")
        index = records.add_polygon_gndflaechen("VCC_TOP", 1, vcc)  # POURINDEX 1
        payload = records.payload(index)
        records.delete_polygon(index)
        records.insert_polygon_record(payload, at=0)  # first in the records, poured second
        records.set_pieces(records.find("GND_TOP"), [])  # stale: no saved copper
        session.save(self.pcb)
        code, _, err = run_cfx("pcb", "repour", str(self.pcb))
        self.assertEqual(code, 0, err)
        lines = (self.folder / "board.pour.log").read_text(encoding="utf-8").splitlines()
        order = [line.split(" ", 1)[0] for line in lines if line.startswith(("GND_", "VCC_"))]
        self.assertEqual(order[:2], ["GND_TOP", "VCC_TOP"])
        pieces = pieces_by_name(self.pcb)
        gnd, vcc_copper = unary_union(pieces["GND_TOP"]), unary_union(pieces["VCC_TOP"])
        self.assertGreater(gnd.area, 0.5 * 2000 * 1000 * 1e8)  # GND took the board first
        if not vcc_copper.is_empty:
            rules = PourRules.from_doc(PcbSession.open(self.pcb).doc)
            gap = rules.clearance(
                RuleObject("Poly", 1, vcc, in_polygon=True, polygon="VCC_TOP"),
                RuleObject("Poly", 1, 0, in_polygon=True, polygon="GND_TOP"),
            )
            self.assertEqual(gnd.intersection(vcc_copper).area, 0.0)
            self.assertGreaterEqual(gnd.distance(vcc_copper), gap - 2)

    def test_repour_named_polygon_rule(self) -> None:
        """Regression F1: a rule on one polygon's name holds when both are repoured in a run."""
        run_cfx("pcb", "pour-gnd", str(self.pcb), "--layers", "TOP")
        session = PcbSession.open(self.pcb)
        records = PourRecords(session)
        vcc = next(i for i, n in enumerate(session.doc.nets) if n.name == "VCC")
        records.add_polygon_gndflaechen("VCC_TOP", 1, vcc)  # POURINDEX 1: poured second
        session.save(self.pcb)
        original = PourRules.from_doc.__func__

        def from_doc(cls, doc):
            """The board's rules with a 20 mil rule on GND_TOP's copper in front."""
            rules = original(cls, doc)
            named = replace(
                rules.clearance_rules[0], name="GndPour", priority=0, gap="20mil",
                generic_clearance="20mil", object_clearance_pairs=[],
                scope1_expression="InNamedPolygon('GND_TOP')", scope2_expression="All",
            )  # fmt: skip
            rules.clearance_rules = [named, *rules.clearance_rules]
            return rules

        with mock.patch.object(PourRules, "from_doc", classmethod(from_doc)):
            code, _, err = run_cfx("pcb", "repour", str(self.pcb))
        self.assertEqual(code, 0, err)
        pieces = pieces_by_name(self.pcb)
        gnd, vcc_copper = unary_union(pieces["GND_TOP"]), unary_union(pieces["VCC_TOP"])
        self.assertFalse(vcc_copper.is_empty)
        self.assertGreaterEqual(gnd.distance(vcc_copper), 20 * 10000 - 2)

    def test_empty_pour_and_unusable_boards(self) -> None:
        """Regression G7: empty polygons are flagged; panels and nets without pads refused."""
        empty = PourResult(pieces=[], dead_removed=1, dead_area=1e12)
        with mock.patch.object(pour_gnd, "pour", return_value=empty):
            code, out, err = run_cfx("pcb", "pour-gnd", str(self.pcb), "--out", str(self.out))
        self.assertEqual(code, 0, err)
        self.assertIn("warning: no copper in GND_TOP, GND_BOTTOM", out)
        log = (self.out / "board.pour.log").read_text(encoding="utf-8")
        self.assertIn("  warning: GND_TOP has no copper left", log)
        before = self.pcb.read_bytes()
        code, _, err = run_cfx("pcb", "pour-gnd", str(self.pcb), "--net", "VCC")
        self.assertEqual(code, 2)
        self.assertIn("net VCC has no pads or vias", err)
        self.assertEqual(self.pcb.read_bytes(), before)
        session = PcbSession.open(self.pcb)
        session.doc.embedded_boards = [object()]  # a panel (an embedded board array)
        with self.assertRaisesRegex(PourInputError, "embedded boards"):
            pour_gnd.run_pour_gnd(session)

    def test_rule_error_and_internal_error_write_nothing(self) -> None:
        """RuleError: exit 2; any other failure: exit 4; nothing written in both cases."""
        before = self.pcb.read_bytes()
        with mock.patch.object(pour_gnd, "pour", side_effect=RuleError("rule 'X' unknown")):
            code, _, err = run_cfx("pcb", "pour-gnd", str(self.pcb))
        self.assertEqual(code, 2)
        self.assertIn("design rules: rule 'X' unknown", err)
        with mock.patch.object(pour_gnd, "pour", side_effect=ValueError("boom")):
            code, _, err = run_cfx("pcb", "pour-gnd", str(self.pcb))
        self.assertEqual(code, 4)
        self.assertIn("internal error, nothing written: boom", err)
        self.assertEqual(self.pcb.read_bytes(), before)
        self.assertFalse((self.folder / "board.pour.log").exists())

    def test_board_content_refusal_is_exit_2(self) -> None:
        """Regression F3: a board cfx cannot write consistently is refused (2), not an error."""
        doc = am.AltiumPcbDoc()
        doc.set_outline_rectangle_mils(0, 0, 2000, 1000)
        gnd = doc.add_net("GND")
        doc.add_via(position_mils=(300, 300), diameter_mils=30, hole_size_mils=15, net=gnd)
        body = doc.add_region(outline_points_mils=[(10, 10), (10, 50), (50, 50), (50, 10)])
        doc.add_region(outline_points_mils=[(100, 10), (100, 50), (150, 50), (150, 10)])
        body.properties["PADINDEX"] = "1"  # a custom-pad body in front of a free region
        doc.save(self.pcb)
        before = self.pcb.read_bytes()
        code, _, err = run_cfx("pcb", "pour-gnd", str(self.pcb), "--layers", "TOP")
        self.assertEqual(code, 2, err)
        self.assertIn("do not pair up", err)
        self.assertNotIn("internal error", err)
        self.assertEqual(self.pcb.read_bytes(), before)
        self.assertFalse((self.folder / "board.pour.log").exists())

    def test_altium_running_refuses(self) -> None:
        """The write protection: exit 3, nothing written."""
        before = self.pcb.read_bytes()
        with mock.patch.object(guard, "altium_running", return_value=True):
            code, _, err = run_cfx("pcb", "pour-gnd", str(self.pcb))
        self.assertEqual(code, 3, err)
        self.assertEqual(self.pcb.read_bytes(), before)
        self.assertFalse((self.folder / "board.pour.log").exists())


# regression tests on DA08 History states --------------------------------------------------------


@unittest.skipUnless(TESTDATA, "CFX_TESTDATA is not set")
class AltiumHistoryTest(unittest.TestCase):
    """pour-gnd and repour against the pours Altium saved (temp copies of History states)."""

    tmp: ClassVar[tempfile.TemporaryDirectory]
    folder: ClassVar[Path]
    rows: ClassVar[list[str]]
    runs: ClassVar[dict[str, tuple[Path, Path, str]]]

    @classmethod
    def setUpClass(cls) -> None:
        """One temp folder for all runs; runs are cached by key."""
        cls.tmp = tempfile.TemporaryDirectory(prefix="cfx-pour-")
        cls.folder = Path(cls.tmp.name)
        cls.rows = []
        cls.runs = {}

    @classmethod
    def tearDownClass(cls) -> None:
        """Print the comparison table (CFX_VERBOSE) and remove the temp folder."""
        if VERBOSE and cls.rows:
            print("\n".join(["", "run | polygon | pieces cfx/Altium | xor %", *cls.rows]))
        cls.tmp.cleanup()

    def project(self, name: str) -> Path:
        """A DA08 project folder below CFX_TESTDATA (skipped if missing)."""
        path = Path(TESTDATA) / name
        if not path.is_dir():
            self.skipTest(f"{name} not in CFX_TESTDATA")
        return path

    def run_command(self, key: str, project: str, number: int, *argv: str) -> tuple[Path, Path]:
        """Run a pour command on a copy of a History state (once per key); input and output."""
        if key not in self.runs:
            source = history(self.project(project), "DA08_CPU", number, self.folder / key)
            out = self.folder / key / "out"
            with mock.patch.object(guard, "altium_running", return_value=False):
                code, stdout, err = run_cfx("pcb", *argv, str(source), "--out", str(out))
            self.assertEqual(code, 0, err)
            self.runs[key] = (source, out / source.name, stdout)
        source, written, _ = self.runs[key]
        return source, written

    def reference(self, project: str, number: int) -> Path:
        """Altium's own state after the run."""
        return history(self.project(project), "DA08_CPU", number, self.folder / "refs")

    def compare(
        self, label: str, ours: Path, theirs: Path, equal_counts: bool, extra_piece: str = ""
    ) -> None:
        """Every polygon within MAX_XOR_PERCENT of Altium's pour; piece counts compared.

        ``extra_piece`` names the one polygon that may differ by one piece (``equal_counts``
        False).
        """
        mine, altium = pieces_by_name(ours), pieces_by_name(theirs)
        self.assertEqual(sorted(mine), sorted(altium))
        for name, pieces in mine.items():
            xor = xor_percent(pieces, altium[name])
            self.rows.append(f"{label} | {name} | {len(pieces)}/{len(altium[name])} | {xor:.3f}")
            with self.subTest(run=label, polygon=name):
                self.assertLessEqual(xor, MAX_XOR_PERCENT)
                if equal_counts or name != extra_piece:
                    self.assertEqual(len(pieces), len(altium[name]))
                else:  # known: one extra piece kept by a single spoke (core report)
                    self.assertLessEqual(abs(len(pieces) - len(altium[name])), 1)

    def check_streams(self, source: Path, written: Path) -> None:
        """Only pour streams changed; the copper and derived data byte for byte; reopens."""
        changed = differing(source, written)
        self.assertLessEqual(changed, POUR_STREAMS)
        before, after = streams(source), streams(written)
        for name in KEPT_STREAMS:
            if name in before:
                self.assertEqual(before[name], after.get(name), name)
        am.AltiumPcbDoc.from_file(written)

    def test_a_pour_gnd_like_gndflaechen(self) -> None:
        """DA08_CPU History 80 + pour-gnd against History 81 (Altium after GndFlaechen.pas)."""
        source, written = self.run_command("a", "DA08_CPU", 80, "pour-gnd")
        altium = self.reference("DA08_CPU", 81)
        mine, theirs = streams(written), streams(altium)
        self.assertEqual(mine["Polygons6/Data"], theirs["Polygons6/Data"])
        self.assertEqual(mine["Polygons6/Header"], theirs["Polygons6/Header"])
        self.compare("pour-gnd 80 vs 81", written, altium, equal_counts=True)
        self.check_streams(source, written)
        # the copper did not change between the states: same ratsnest count as Altium's
        session = PcbSession.open(written)
        gnd = next(i for i, n in enumerate(session.doc.nets) if n.name == "GND")
        _, _, stdout = self.runs["a"]
        self.assertIn(f"-> {connections6(altium, gnd)} open connections", stdout)

    def test_b_repour_stale_pour(self) -> None:
        """DA08_CPU History 85 (vias added without repour) + repour against History 86."""
        source, written = self.run_command("b", "DA08_CPU", 85, "repour")
        altium = self.reference("DA08_CPU", 86)
        self.compare("repour 85 vs 86", written, altium, equal_counts=False, extra_piece="GND_TOP")
        self.check_streams(source, written)
        stale = unrelieved_vias(source, "GND")
        self.assertTrue(stale, "the stale state has unrelieved GND vias")
        self.assertEqual(unrelieved_vias(written, "GND") & stale, set())

    def test_c_repour_probe(self) -> None:
        """DA08_CPU_Probe History 60 + repour against History 61."""
        source, written = self.run_command("c", "DA08_CPU_Probe", 60, "repour")
        altium = self.reference("DA08_CPU_Probe", 61)
        self.compare("repour Probe 60 vs 61", written, altium, equal_counts=True)
        self.check_streams(source, written)

    def test_d_repour_is_idempotent(self) -> None:
        """repour of a pour-gnd result changes no geometry (each polygon within 1 IU^2)."""
        _, first = self.run_command("a", "DA08_CPU", 80, "pour-gnd")
        source = self.folder / "d" / "DA08_CPU.PcbDoc"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(first.read_bytes())
        out = self.folder / "d-out"
        with mock.patch.object(guard, "altium_running", return_value=False):
            code, _, err = run_cfx("pcb", "repour", str(source), "--out", str(out))
        self.assertEqual(code, 0, err)
        once, twice = pieces_by_name(first), pieces_by_name(out / source.name)
        self.assertNotIn("Polygons6/Data", differing(first, out / source.name))
        for name, pieces in once.items():
            with self.subTest(polygon=name):
                self.assertEqual(len(twice[name]), len(pieces))
                diff = unary_union(pieces).symmetric_difference(unary_union(twice[name]))
                self.assertLess(diff.area, 1.0)

    def test_e_other_polygon_of_the_net_refused(self) -> None:
        """A board with hand-made GND polygons of other names: exit 2 without --force."""
        project = self.project("DA08_CPU")
        try:
            source = history(project, "DA08_CPU", 1, self.folder / "e")
        except FileNotFoundError:
            self.skipTest("DA08_CPU History 1 is gone")
        records = PourRecords(PcbSession.open(source))
        session_doc = records.doc
        gnd = next(i for i, n in enumerate(session_doc.nets) if n.name == "GND")
        expected = [p.name for p in records.polygons() if p.net_index == gnd and p.layer == 1]
        if not expected or "GND_TOP" in expected:
            self.skipTest("History 1 has no other GND polygon on Top")
        code, _, err = run_cfx("pcb", "pour-gnd", str(source), "--out", str(self.folder / "e1"))
        self.assertEqual(code, 2)
        self.assertIn(f"{expected[0]} (", err)
        self.assertFalse((self.folder / "e1").exists())

    def test_f_log_lines(self) -> None:
        """The log of the pour-gnd run: one line per polygon, connectivity, closing lines."""
        _, written = self.run_command("a", "DA08_CPU", 80, "pour-gnd")
        log = written.with_name("DA08_CPU_80.pour.log")
        lines = log.read_text(encoding="utf-8").splitlines()
        self.assertTrue(lines[0].startswith("cfx pcb pour-gnd DA08_CPU_80.PcbDoc ("))
        polygon_lines = [line for line in lines if line.startswith("GND_")]
        self.assertEqual(
            [line.split(" ", 1)[0] for line in polygon_lines],
            ["GND_TOP", "GND_MID1", "GND_MID2", "GND_BOTTOM"],
        )
        pattern = (
            r"^GND_\w+ \([^)]+\): new polygon; (1 piece|(?!1 )\d+ pieces), [\d.]+ mm2; removed "
            r"(1 island|(?!1 )\d+ islands) \([\d.]+ mm2\), (1 dead piece|(?!1 )\d+ dead pieces) "
            r"\([\d.]+ mm2\)$"
        )
        for line in polygon_lines:
            self.assertRegex(line, pattern)
        self.assertTrue(any(line.startswith("GND across layers: ") for line in lines))
        self.assertEqual(lines[-2], DERIVED_DATA_LINE)
        self.assertEqual(lines[-1], f"written: {written.resolve()}")


if __name__ == "__main__":
    unittest.main()

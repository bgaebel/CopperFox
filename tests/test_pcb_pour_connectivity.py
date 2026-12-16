"""Tests for the connectivity check of a net through its pour (copperfox.pcb.pour.connectivity).

The unit tests build a small board with altium-monkey (pads, vias, tracks, arcs, fills, free
regions) and stand in for the pour with synthetic pieces; a light wrapper supplies polygons,
because altium-monkey cannot author a poured polygon. The regression test compares the open
connections with the Connections6 lines Altium saved in real History states; it needs
CFX_TESTDATA (the DA08 electronics folder) and is skipped without it. Its expectations are read
from the reference files at test time.
"""

from __future__ import annotations

import os
import struct
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

import altium_monkey as am
from altium_monkey.altium_ole import AltiumOleFile
from shapely.geometry import Point, Polygon, box

from copperfox.pcb.pour import connectivity as conn
from copperfox.pcb.pour.connectivity import analyse, report_lines

U = 10_000  # IU per mil
ORIGIN_MIL = (1000.0, 2000.0)
TOP, BOTTOM = 1, 32


def mil_box(x1: float, y1: float, x2: float, y2: float) -> Polygon:
    """A rectangle given in mil, returned in IU."""
    return box(x1 * U, y1 * U, x2 * U, y2 * U)


def make_board(path: Path) -> None:
    """Nets GND and VCC; GND pads A, B (Top), C (Bottom), D (Multi-Layer), a via and tracks.

    Copper (absolute mil): A 40x40 at (1100, 2100) Top, B at (1300, 2100) Top, C at
    (1500, 2300) Bottom, D through-hole at (1700, 2100), via at (1500, 2100), Bottom track
    via -> C. Without pour: {A}, {B}, {via, C}, {D} -> 3 open connections.
    """
    doc = am.AltiumPcbDoc()
    doc.set_origin_mils(*ORIGIN_MIL)
    gnd = doc.add_net("GND")
    doc.add_net("VCC")
    for name, x, y, layer in (
        ("A", 1100, 2100, am.PcbLayer.TOP),
        ("B", 1300, 2100, am.PcbLayer.TOP),
        ("C", 1500, 2300, am.PcbLayer.BOTTOM),
    ):
        doc.add_pad(
            designator=name,
            position_mils=(x, y),
            width_mils=40,
            height_mils=40,
            layer=layer,
            net=gnd,
        )
    doc.add_pad(
        designator="D",
        position_mils=(1700, 2100),
        width_mils=60,
        height_mils=60,
        layer=am.PcbLayer.MULTI_LAYER,
        shape=am.PadShape.CIRCLE,
        hole_size_mils=30,
        net=gnd,
    )
    doc.add_via(position_mils=(1500, 2100), diameter_mils=20, hole_size_mils=10, net=gnd)
    doc.add_track((1500, 2100), (1500, 2300), width_mils=10, layer=am.PcbLayer.BOTTOM, net=gnd)
    doc.save(path)


def wrap(doc: am.AltiumPcbDoc, **lists) -> SimpleNamespace:
    """The document's primitive lists, with some of them (e.g. polygons) replaced."""
    names = ("components", "polygons", "regions", "shapebased_regions", "tracks", "arcs")
    names += ("fills", "pads", "vias")
    view = {name: lists.get(name, getattr(doc, name)) for name in names}
    return SimpleNamespace(nets=doc.nets, board=doc.board, **view)


def polygon(net: int, layer: str = "TOP") -> SimpleNamespace:
    """A stand-in for a Polygons6 record."""
    return SimpleNamespace(net=net, layer=layer, layer_ref=None, keepout=False)


class SyntheticTest(unittest.TestCase):
    """Union-find, replacement of pour copper and the report on a tiny board."""

    def setUp(self) -> None:
        """Write the tiny board and open it."""
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.path = self.folder / "board.PcbDoc"
        make_board(self.path)
        self.doc = am.AltiumPcbDoc.from_file(self.path)
        self.gnd = [n.name for n in self.doc.nets].index("GND")
        self.vcc = [n.name for n in self.doc.nets].index("VCC")

    def tearDown(self) -> None:
        """Remove the temporary folder."""
        self.tmp.cleanup()

    def reload(self, edit) -> am.AltiumPcbDoc:
        """Open the board, apply edit(doc), save and read it back."""
        doc = am.AltiumPcbDoc.from_file(self.path)
        edit(doc)
        out = self.folder / "edited.PcbDoc"
        doc.save(out)
        return am.AltiumPcbDoc.from_file(out)

    def test_without_pour(self) -> None:
        """Without pour copper each pad but C (via, track) is its own group."""
        c = analyse(self.doc, self.gnd)
        self.assertEqual(c.net, "GND")
        self.assertEqual((c.pad_count, c.via_count, c.piece_count), (4, 1, 0))
        self.assertEqual(c.open_connections, 3)
        self.assertEqual(len(c.groups), 4)
        self.assertEqual(c.main, 0)
        self.assertEqual(c.groups[0].pads, ["free.D"])  # tie of pads: most copper (two layers)
        self.assertEqual(sorted(p.name for p in c.isolated_pads), ["free.A", "free.B", "free.C"])
        self.assertEqual(c.origin, (1000 * U, 2000 * U))

    def test_given_pieces_join_layers(self) -> None:
        """A given Top piece joins all pads, C through the via."""
        # One Top piece over A, B, the via and D: everything joins (C through via and track).
        c = analyse(self.doc, self.gnd, {TOP: [mil_box(1080, 2080, 1720, 2120)]})
        self.assertEqual(c.open_connections, 0)
        self.assertEqual(c.isolated_pads, [])
        self.assertEqual(c.piece_count, 1)
        self.assertEqual(len(c.groups[0].pieces), 1)
        self.assertEqual(len(c.groups[0].vias), 1)

    def test_multilayer_pad_joins_top_and_bottom(self) -> None:
        """A Multi-Layer pad is one node on Top and Bottom."""
        # A Bottom piece from D to C joins D with C; a Top piece joins A and B: two groups.
        pieces = {TOP: [mil_box(1100, 2095, 1300, 2105)], BOTTOM: [mil_box(1495, 2095, 1700, 2105)]}
        c = analyse(self.doc, self.gnd, pieces)
        self.assertEqual(c.open_connections, 1)
        self.assertEqual(len(c.groups), 2)
        self.assertEqual(sorted(c.groups[0].pads), ["free.C", "free.D"])  # more copper area
        self.assertEqual(sorted(p.name for p in c.isolated_pads), ["free.A", "free.B"])

    def test_touch_tolerance(self) -> None:
        """Copper up to 1 IU apart touches, 2 IU apart does not."""
        right = 1120 * U  # right edge of pad A
        touching = {TOP: [box(right + 0.5, 2090 * U, 1280 * U, 2110 * U)]}
        apart = {TOP: [box(right + 2, 2090 * U, 1280 * U, 2110 * U)]}
        self.assertEqual(analyse(self.doc, self.gnd, touching).open_connections, 2)
        self.assertEqual(analyse(self.doc, self.gnd, apart).open_connections, 3)

    def test_isolated_piece_and_report(self) -> None:
        """Pieces outside the main group and the report lines about them."""
        pieces = {TOP: [mil_box(1080, 2080, 1320, 2120), mil_box(1900, 2400, 2000, 2500)]}
        c = analyse(self.doc, self.gnd, pieces)
        self.assertEqual(len(c.isolated_pieces), 1)
        piece = c.isolated_pieces[0]
        self.assertEqual(piece.layer, TOP)
        self.assertAlmostEqual(piece.area, (100 * U) ** 2)
        self.assertTrue(mil_box(1900, 2400, 2000, 2500).contains(Point(piece.point)))
        lines = report_lines(c, min_piece_area=(50 * U) ** 2)
        text = "\n".join(lines)
        self.assertIn(
            "GND across layers: main group plus 2 isolated groups -> 2 open connections", text
        )
        self.assertIn("(and 1 groups without pads)", text)
        self.assertIn("isolated pads (from the board origin): ", text)
        self.assertIn("free.D at 700.0/100.0 mil (17.78/2.54 mm)", text)  # regression T3
        mm2 = (100 * 0.0254) ** 2
        self.assertIn(f"Top {mm2:.2f} mm2 at 950.0/450.0 mil (24.13/11.43 mm)", text)
        hidden = report_lines(c, min_piece_area=(200 * U) ** 2)
        self.assertIn("none (plus 1 smaller)", hidden[-1])

    def test_report_all_connected_and_cap(self) -> None:
        """The all-connected line and the capped pad list."""
        c = analyse(self.doc, self.gnd, {TOP: [mil_box(1080, 2080, 1720, 2120)]})
        lines = report_lines(c, 0)
        self.assertEqual(
            lines[1], "GND across layers: all pads in the main group -> 0 open connections"
        )
        many = conn.Connectivity(
            net="N",
            net_index=0,
            origin=(0, 0),
            groups=[conn.Group(pads=["X.1"])],
            main=0,
            open_connections=20,
            isolated_pads=[conn.PadInfo(f"R{i}.1", (TOP,), (0, 0)) for i in range(20)],
            isolated_pieces=[],
        )
        line = report_lines(many, 0)[2]
        self.assertTrue(line.endswith(", ... and 8 more"))
        self.assertEqual(line.count(" at "), conn.LIST_CAP)

    def test_saved_pour_replaced_per_layer(self) -> None:
        """Saved pour copper counts unless pieces are given for its layer."""

        def edit(doc: am.AltiumPcbDoc) -> None:
            """Saved GND pour on Top over A; VCC pour over A and B; a GND pour stroke at B."""
            doc.add_region(
                outline_points_mils=[(1080, 2060), (1240, 2060), (1240, 2140), (1080, 2140)],
                layer=am.PcbLayer.TOP,
            )
            doc.add_region(
                outline_points_mils=[(1080, 2060), (1320, 2060), (1320, 2140), (1080, 2140)],
                layer=am.PcbLayer.TOP,
            )
            doc.add_track((1250, 2100), (1300, 2100), width_mils=8, layer=am.PcbLayer.TOP)

        doc = self.reload(edit)
        regions = list(doc.regions)
        regions[0].polygon_index = 0  # GND_TOP
        regions[1].polygon_index = 1  # VCC_TOP
        tracks = list(doc.tracks)
        stroke = tracks[-1]
        stroke.polygon_index = 0
        polygons = [polygon(self.gnd), polygon(self.vcc)]
        view = wrap(doc, polygons=polygons, regions=regions, tracks=tracks)

        saved = analyse(view, self.gnd)
        self.assertEqual(saved.piece_count, 1)  # the VCC pour does not count
        self.assertEqual(saved.open_connections, 3)  # piece at A, stroke at B: not joined
        self.assertEqual(len(saved.isolated_pieces), 0)  # A's group is main (largest copper)

        stroke.start_x = 1100 * U  # the stroke now reaches A's piece: A and B join
        self.assertEqual(analyse(view, self.gnd).open_connections, 2)

        emptied = analyse(view, self.gnd, {TOP: []})  # piece and stroke dropped
        self.assertEqual(emptied.piece_count, 0)
        self.assertEqual(emptied.open_connections, 3)

        replaced = analyse(view, self.gnd, {TOP: [mil_box(1280, 2090, 1520, 2110)]})
        self.assertEqual(replaced.piece_count, 1)
        self.assertEqual(replaced.open_connections, 2)  # B joins the via; A stays alone
        self.assertIn("free.A", [p.name for p in replaced.isolated_pads])

        other_layer = analyse(view, self.gnd, {BOTTOM: [mil_box(1495, 2095, 1700, 2105)]})
        self.assertEqual(other_layer.piece_count, 2)  # saved Top piece kept, Bottom piece added
        self.assertEqual(other_layer.open_connections, 1)

    def test_through_hole_pad_joins_inner_layer_pieces(self) -> None:
        """Regression mutation F12: a TH pad joins a piece given on an inner layer."""
        # an inner-layer piece over D and the via: D, via and C (via the Bottom track) join
        c = analyse(self.doc, self.gnd, {2: [mil_box(1480, 2080, 1730, 2120)]})
        self.assertEqual(c.open_connections, 2)
        self.assertEqual(sorted(c.groups[0].pads), ["free.C", "free.D"])
        self.assertEqual(len(c.groups[0].pieces), 1)

    def test_via_pad_removed_on_a_layer(self) -> None:
        """Regression mutation F12: a via without its pad on a layer does not join a piece there."""
        (via,) = self.doc.vias
        via.is_pad_removed = [False] * 32
        via.is_pad_removed[1] = True  # no pad on layer 2 (Mid-Layer 1)
        c = analyse(self.doc, self.gnd, {2: [mil_box(1490, 2090, 1510, 2110)]})
        self.assertEqual(len(c.isolated_pieces), 1)
        self.assertFalse(any(g.vias and g.pieces for g in c.groups))
        via.is_pad_removed[1] = False
        c = analyse(self.doc, self.gnd, {2: [mil_box(1490, 2090, 1510, 2110)]})
        self.assertTrue(any(g.vias and g.pieces for g in c.groups))

    def test_main_group_by_pads_before_area(self) -> None:
        """Regression mutation F12: the main group has the most pads, not the most copper."""
        pieces = {
            TOP: [mil_box(1100, 2095, 1300, 2105)],  # joins A and B: 2 pads, little copper
            BOTTOM: [mil_box(1400, 2200, 2400, 3200)],  # 1000 x 1000 mil over C only
        }
        c = analyse(self.doc, self.gnd, pieces)
        self.assertEqual(sorted(c.groups[0].pads), ["free.A", "free.B"])
        self.assertGreater(c.groups[1].area, c.groups[0].area)

    def test_polygon_saved_only_as_shape_based_regions(self) -> None:
        """Regression mutation F12: ShapeBasedRegions6 pieces count without Regions6 twins."""
        piece = SimpleNamespace(
            polygon_index=0,
            outline=[SimpleNamespace(x=x * U, y=y * U) for x, y in
                     ((1080, 2080), (1320, 2080), (1320, 2120), (1080, 2120))],
            holes=[],
        )  # fmt: skip
        view = wrap(self.doc, polygons=[polygon(self.gnd)], regions=[], shapebased_regions=[piece])
        c = analyse(view, self.gnd)
        self.assertEqual(c.piece_count, 1)
        self.assertEqual(c.open_connections, 2)  # A and B joined by the saved piece

    def test_keepout_and_cutout_regions_are_no_copper(self) -> None:
        """Regression mutation F12: GND keep-out regions and cutouts do not join pads."""

        def edit(doc: am.AltiumPcbDoc) -> None:
            """A GND keep-out region over A and B on Top."""
            doc.add_region(
                outline_points_mils=[(1080, 2080), (1320, 2080), (1320, 2120), (1080, 2120)],
                layer=am.PcbLayer.TOP, net=doc.nets[self.gnd], is_keepout=True,
            )  # fmt: skip

        doc = self.reload(edit)
        (region,) = doc.regions
        self.assertEqual(region.net_index, self.gnd)
        self.assertEqual(analyse(doc, self.gnd).open_connections, 3)
        region.is_keepout = False
        region.kind = 1  # a polygon cutout
        self.assertEqual(analyse(doc, self.gnd).open_connections, 3)
        region.kind = 0
        self.assertEqual(analyse(doc, self.gnd).open_connections, 2)

    def test_tracks_arcs_fills_and_free_regions(self) -> None:
        """Fills, arcs and free regions of the net join; netless copper does not."""

        def edit(doc: am.AltiumPcbDoc) -> None:
            """Join A-B by a fill, B-D by an arc, D-via by a free region (all Top, GND)."""
            gnd = doc.nets[self.gnd]
            doc.add_fill((1110, 2095), (1290, 2105), layer=am.PcbLayer.TOP, net=gnd)
            doc.add_arc(
                center_mils=(1500, 2100),
                radius_mils=200,
                start_angle_degrees=0,
                end_angle_degrees=180,
                width_mils=10,
                layer=am.PcbLayer.TOP,
                net=gnd,
            )
            doc.add_region(
                outline_points_mils=[(1495, 2095), (1700, 2095), (1700, 2105), (1495, 2105)],
                layer=am.PcbLayer.TOP,
                net=gnd,
            )
            doc.add_track((1300, 2100), (1500, 2500), width_mils=10, layer=am.PcbLayer.TOP)

        doc = self.reload(edit)
        c = analyse(doc, self.gnd)
        self.assertEqual(c.open_connections, 0)  # the netless track counts for nothing
        self.assertEqual(c.piece_count, 0)  # a free region is copper, not a pour piece

    def test_pad_shapes(self) -> None:
        """Round outlines lie outside the true shape; other land shapes."""
        circle = conn.land_shape(conn.PAD_CIRCLE, 400_000, 400_000)
        self.assertTrue(circle.contains(Point(0, 0).buffer(199_990, quad_segs=256)))
        self.assertLess(circle.area, 3.1416 * 200_050**2)
        oblong = conn.land_shape(conn.PAD_CIRCLE, 600_000, 200_000)
        self.assertAlmostEqual(oblong.bounds[2], 300_050, delta=1)
        rounded = conn.land_shape(conn.PAD_ROUNDED_RECTANGLE, 400_000, 200_000, 50_000)
        self.assertTrue(rounded.contains(Point(195_000, 0)))
        self.assertFalse(rounded.contains(Point(199_000, 99_000)))
        octagon = conn.land_shape(conn.PAD_OCTAGONAL, 400_000, 400_000)
        self.assertEqual(len(octagon.exterior.coords), 9)
        self.assertIsNone(conn.land_shape(conn.PAD_RECTANGLE, 0, 100))
        arc = conn.arc_shape(0, 0, 1_000_000, 0, 0, 100_000)  # equal angles: full circle
        self.assertEqual(len(arc.interiors), 1)
        self.assertEqual(conn.layer_name(3), "Mid2")


# regression against Altium's own ratsnest ------------------------------------------------------

TESTDATA = os.environ.get("CFX_TESTDATA")
# History states with a GND pour whose saved copper matches its rules (refs/consistency.tsv),
# plus the stale states 84/85 (vias loaded onto an old pour; Altium counts the stale copper).
CPU_STATES = (81, 84, 85, 86, 87, 88, 89, 90)
PROBE_STATES = (52, 57, 61, 104, 111)
SECONDS_PER_STATE = 5.0


def connections6(path: Path, net_index: int) -> int:
    """Number of Connections6 records (ratsnest lines) of a net.

    Record: u32 length, then a layer byte, two flag bytes and the u16 net index (chain_find F7).
    """
    ole = AltiumOleFile(str(path))
    try:
        if not ole.exists("Connections6/Data"):
            return 0
        data = ole.openstream("Connections6/Data")
    finally:
        ole.close()
    count = offset = 0
    while offset + 4 <= len(data):
        size = struct.unpack_from("<I", data, offset)[0]
        payload = data[offset + 4 : offset + 4 + size]
        offset += 4 + size
        if len(payload) >= 5 and struct.unpack_from("<H", payload, 3)[0] == net_index:
            count += 1
    return count


def history_file(folder: Path, stem: str, number: int, into: Path) -> Path:
    """The PcbDoc of a History state, extracted into a temporary folder if it is a zip."""
    for name in (f"{stem}.~({number}).PcbDoc.Zip", f"{stem}.~({number}).PcbDoc"):
        path = folder / "History" / name
        if not path.exists():
            continue
        if not zipfile.is_zipfile(path):
            return path
        with zipfile.ZipFile(path) as archive:
            member = f"{stem}.~({number}).PcbDoc"
            if member not in archive.namelist():
                member = next(n for n in archive.namelist() if n.lower().endswith(".pcbdoc"))
            target = into / f"{stem}_{number}.PcbDoc"
            target.write_bytes(archive.read(member))
            return target
    raise FileNotFoundError(f"{stem} History state {number} in {folder}")


@unittest.skipUnless(TESTDATA, "needs CFX_TESTDATA (DA08 electronics folder)")
class AltiumRatsnestTest(unittest.TestCase):
    """Open connections of GND equal the Connections6 lines Altium saved for GND."""

    @classmethod
    def setUpClass(cls) -> None:
        """Extract the History states into a temporary folder."""
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(TESTDATA)
        into = Path(cls.tmp.name)
        cpu, probe = root / "DA08_CPU", root / "DA08_CPU_Probe"
        cls.cases = [
            (f"DA08_CPU ~({n})", history_file(cpu, "DA08_CPU", n, into)) for n in CPU_STATES
        ]
        cls.cases.append(("DA08_CPU current", cpu / "DA08_CPU.PcbDoc"))
        cls.cases += [
            (f"DA08_CPU_Probe ~({n})", history_file(probe, "DA08_CPU", n, into))
            for n in PROBE_STATES
        ]
        cls.rows: list[str] = []

    @classmethod
    def tearDownClass(cls) -> None:
        """Remove the extracted states; print the table with CFX_VERBOSE."""
        cls.tmp.cleanup()
        if os.environ.get("CFX_VERBOSE"):
            print(
                "\n".join(["", "state | Connections6 GND | open connections | seconds", *cls.rows])
            )

    def test_open_connections_match_connections6(self) -> None:
        """Open connections equal Connections6 lines of GND, in a few seconds."""
        for label, path in self.cases:
            with self.subTest(state=label):
                doc = am.AltiumPcbDoc.from_file(path)
                gnd = [n.name for n in doc.nets].index("GND")
                expected = connections6(path, gnd)
                start = time.perf_counter()
                result = analyse(doc, gnd)
                seconds = time.perf_counter() - start
                self.rows.append(
                    f"{label} | {expected} | {result.open_connections} | {seconds:.2f}"
                )
                self.assertEqual(result.open_connections, expected)
                self.assertLess(seconds, SECONDS_PER_STATE)
                self.assertEqual(
                    len(result.isolated_pads) > 0, expected > 0, "isolated pads iff lines"
                )

    def test_saved_pieces_handed_in_give_the_same_result(self) -> None:
        """Handing in the saved pieces changes nothing; no pieces drop them."""
        label, path = self.cases[3]  # DA08_CPU ~(86): a fresh repour with isolated parts
        doc = am.AltiumPcbDoc.from_file(path)
        gnd = [n.name for n in doc.nets].index("GND")
        layers = {i: conn._polygon_layer(p) for i, p in enumerate(doc.polygons) if p.net == gnd}
        pieces: dict[int, list] = {layer: [] for layer in layers.values()}
        for region in doc.regions:
            if region.polygon_index in layers:
                pieces[layers[region.polygon_index]].append(conn.region_shape(region))
        saved = analyse(doc, gnd)
        handed = analyse(doc, gnd, pieces)
        self.assertEqual(handed.open_connections, saved.open_connections, label)
        self.assertEqual(handed.piece_count, saved.piece_count)
        self.assertEqual(
            sorted(p.name for p in handed.isolated_pads),
            sorted(p.name for p in saved.isolated_pads),
        )
        emptied = analyse(doc, gnd, {layer: [] for layer in pieces})
        self.assertEqual(emptied.piece_count, 0)
        self.assertGreaterEqual(emptied.open_connections, saved.open_connections)


if __name__ == "__main__":
    unittest.main()

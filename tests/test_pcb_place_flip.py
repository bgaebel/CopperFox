"""Tests for cfx pcb place: flips and the children of a flipped or moved component.

The fixture is the board of test_pcb_place.py with a mechanical layer pair (1 and 2) and, on
R1, an extruded body with a hole and a multi-layer pad whose top and bottom sizes differ. The
tests flip R1 and back within one Placement and over two Placer runs on one session, and check
the sided fields of footprint vias and pads, the body holes and outlines, the in-memory values
that altium-monkey reads after set_pose, and that the saved body property text keeps every
byte Altium wrote except the keys the move rewrites. The DA08 tests (CFX_TESTDATA) do the same
on parts with bodies on paired mechanical layers of DA08_CPU History state ~(91).
"""

from __future__ import annotations

import copy
import re
import tempfile
import unittest
from pathlib import Path

import altium_monkey as am

from copperfox.io.pcb import PcbSession, um_to_iu
from copperfox.pcb.place import Placer
from copperfox.pcb.pose import Placement, Pose, mil_text, pose_of
from test_pcb_place import (
    IU,
    ORIGIN_MIL,
    TESTDATA,
    X0,
    Y0,
    children,
    history,
    make_board,
    of,
    stream,
)

BODIES = ("component_bodies", "shapebased_component_bodies")
HOLE_MIL = ((10, 20), (30, 20), (30, 40))  # R1's body hole, relative to R1's origin


def body_keys(raw: bytes) -> list[tuple[bytes, bytes]]:
    """A body's property text as (key, value) pairs in their saved order and bytes."""
    return [tuple(p.split(b"=", 1)) if b"=" in p else (p, b"") for p in raw.split(b"|")]


def r1_pose() -> Pose:
    """R1's pose in the fixture: top side, 0 degrees."""
    return Pose(X0, Y0, 0.0, False)


def r1_line(rotation: int, side: str) -> str:
    """A PLACE line that keeps R1 at its place (1500, 2500 mil; origin 1000, 2000 mil)."""
    x_um = round((X0 / IU - ORIGIN_MIL[0]) * 25.4)
    y_um = round((Y0 / IU - ORIGIN_MIL[1]) * 25.4)
    return f"PLACE|R1|{x_um}|{y_um}|{rotation}|{side}"


class FlipFixtureTest(unittest.TestCase):
    """Flips of R1 on the fixture with a mechanical layer pair, a body hole and an asymmetric
    pad stack, all saved in the file the tests open."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.pcb = self.folder / "board.PcbDoc"
        make_board(self.pcb)
        session = PcbSession.open(self.pcb)
        doc = session.doc
        doc.set_mechanical_layer_pair(am.PcbLayer.MECHANICAL_1, am.PcbLayer.MECHANICAL_2)
        body = self.extruded(doc)
        hole = [copy.copy(v) for v in body.outline[: len(HOLE_MIL)]]
        for v, (dx, dy) in zip(hole, HOLE_MIL, strict=True):
            v.x, v.y = X0 + dx * IU, Y0 + dy * IU
            v.saved_x, v.saved_y = float(v.x), float(v.y)
        body.holes = [hole]
        pad = next(p for p in of(doc, "pads") if int(p.layer) == int(am.PcbLayer.MULTI_LAYER))
        pad.top_width, pad.top_height = 600000, 700000  # bottom stays 500000 x 500000
        doc.mark_modified()
        session.save(self.pcb)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    @staticmethod
    def extruded(doc: am.AltiumPcbDoc):
        """R1's extruded body in ComponentBodies6 (no embedded model)."""
        return next(b for b in of(doc, "component_bodies") if not b.model_id)

    def reopen(self, session: PcbSession, name: str = "out.PcbDoc") -> am.AltiumPcbDoc:
        out = self.folder / name
        session.save(out)
        return am.AltiumPcbDoc.from_file(out)

    def test_fixture(self) -> None:
        doc = am.AltiumPcbDoc.from_file(self.pcb)
        self.assertEqual(doc.board.component_layer_flip_map.get(57), 58)
        self.assertEqual(len(self.extruded(doc).holes), 1)
        self.assertEqual({b.v7_layer for f in BODIES for b in of(doc, f)}, {"MECHANICAL1"})

    # mechanical bodies: the V7_LAYER token in memory --------------------------------------------

    def test_flip_and_back_in_one_placement_restores_the_bodies(self) -> None:
        original = children(am.AltiumPcbDoc.from_file(self.pcb), "R1", full=True)
        session = PcbSession.open(self.pcb)
        placement = Placement(session)
        placement.set_pose(0, Pose(X0, Y0, 90.0, True), locked=False)
        for family in BODIES:  # on the paired layer, text and legacy byte alike
            for body in of(session.doc, family):
                self.assertEqual((body.v7_layer, int(body.layer)), ("MECHANICAL2", 58), family)
        placement.set_pose(0, r1_pose(), locked=False)
        placement.finish()
        for family in BODIES:
            for body in of(session.doc, family):
                self.assertEqual((body.v7_layer, int(body.layer)), ("MECHANICAL1", 57), family)
                self.assertIn(b"|V7_LAYER=MECHANICAL1|", body._properties_raw)
        self.assertEqual(children(self.reopen(session), "R1", full=True), original)

    def test_flip_and_back_in_two_runs_on_one_session(self) -> None:
        original = children(am.AltiumPcbDoc.from_file(self.pcb), "R1", full=True)
        session = PcbSession.open(self.pcb)
        placer = Placer(session)
        first = placer.apply([r1_line(90, "BOTTOM")])
        second = placer.apply([r1_line(0, "TOP")])
        self.assertEqual((first.problems, second.problems), (0, 0), first.log + second.log)
        self.assertEqual(children(self.reopen(session), "R1", full=True), original)

    # saved property bytes ---------------------------------------------------------------------

    def test_saved_body_text_keeps_every_other_byte(self) -> None:
        """A move rewrites MODEL.2D.X/Y in Altium's mil text; the rest of the text stays."""
        before = am.AltiumPcbDoc.from_file(self.pcb)
        session = PcbSession.open(self.pcb)
        placement = Placement(session)
        placement.set_pose(0, Pose(X0 + 1000000, Y0 - 500000, 0.0, False), locked=False)
        placement.finish()
        doc = self.reopen(session)
        expected = {b"MODEL.2D.X": b"1600mil", b"MODEL.2D.Y": b"2450mil"}
        for family in BODIES:
            for old, new in zip(of(before, family), of(doc, family), strict=True):
                old_keys, new_keys = body_keys(old._properties_raw), body_keys(new._properties_raw)
                self.assertEqual([k for k, _ in new_keys], [k for k, _ in old_keys], family)
                for (key, value), (_, was) in zip(new_keys, old_keys, strict=True):
                    self.assertEqual(value, expected.get(key, was), (family, key))

    # body holes and outlines (assumed: no Altium file shows a body with a cutout) -----------

    def test_body_hole_moves_with_the_part(self) -> None:
        session = PcbSession.open(self.pcb)
        Placement(session).set_pose(0, Pose(X0 + 1000000, Y0 + 20000, 0.0, False), False)
        (hole,) = self.extruded(session.doc).holes
        shifted = [(X0 + dx * IU + 1000000, Y0 + dy * IU + 20000) for dx, dy in HOLE_MIL]
        self.assertEqual([(v.x, v.y) for v in hole], shifted)

    def test_body_hole_is_mirrored_and_reversed_on_a_flip(self) -> None:
        """Like the outline (Altium reverses a flipped body outline): mirror y, reverse."""
        session = PcbSession.open(self.pcb)
        Placement(session).set_pose(0, Pose(X0, Y0, 0.0, True), locked=False)
        doc = self.reopen(session)
        (hole,) = self.extruded(doc).holes
        mirrored = [(X0 + dx * IU, Y0 - dy * IU) for dx, dy in HOLE_MIL]
        self.assertEqual([(v.x, v.y) for v in hole], mirrored[::-1])

    def test_two_vertex_outline_keeps_its_order_on_a_flip(self) -> None:
        """Only outlines with more than two vertices are reversed (pose.py's guard; no Altium
        file shows a degenerate body outline, so this order is the module's rule, assumed)."""
        session = PcbSession.open(self.pcb)
        body = self.extruded(session.doc)
        body.outline = [copy.copy(v) for v in body.outline[:2]]
        old = [(v.x, v.y) for v in body.outline]
        Placement(session).set_pose(0, Pose(X0, Y0, 0.0, True), locked=False)
        self.assertEqual([(v.x, v.y) for v in body.outline], [(x, 2 * Y0 - y) for x, y in old])

    def test_saved_vertex_values_follow_a_move(self) -> None:
        """altium-monkey's FabView reads ``saved_x``/``saved_y`` of a body vertex before x/y."""
        session = PcbSession.open(self.pcb)
        Placement(session).set_pose(0, Pose(X0 + 1000000, Y0 - 30000, 90.0, False), False)
        checked = 0
        for body in of(session.doc, "component_bodies"):
            for v in body.outline:
                if getattr(v, "saved_x", None) is not None:
                    self.assertEqual((v.saved_x, v.saved_y), (float(v.x), float(v.y)))
                    checked += 1
        self.assertGreater(checked, 0)

    # footprint vias and pads (assumed: no Altium flip of these on record) -------------------

    def test_footprint_via_sided_fields_follow_the_flip(self) -> None:
        """As for pads: top and bottom values swap, per-layer lanes follow the layer pairs."""
        session = PcbSession.open(self.pcb)
        via = of(session.doc, "vias")[0]
        via.is_test_fab_top, via.is_test_fab_bottom = True, False
        via.is_assy_testpoint_top, via.is_assy_testpoint_bottom = True, False
        via.soldermask_expansion_front, via.soldermask_expansion_back = 11100, 22200
        via._has_soldermask_expansion_front, via._has_soldermask_expansion_back = True, False
        self.assertEqual(len(via.diameter_by_layer), 32)
        diameters = list(via.diameter_by_layer)
        diameters[0], diameters[1], diameters[31] = 300000, 250000, 200000  # top, mid 1, bottom
        via.diameter_by_layer = diameters
        removed = [False] * 32
        removed[0] = True  # the top land removed
        via.is_pad_removed = removed
        Placement(session).set_pose(0, Pose(X0, Y0, 0.0, True), locked=False)
        self.assertEqual((via.is_test_fab_top, via.is_test_fab_bottom), (False, True))
        self.assertEqual((via.is_assy_testpoint_top, via.is_assy_testpoint_bottom), (False, True))
        self.assertEqual(
            (via.soldermask_expansion_front, via.soldermask_expansion_back), (22200, 11100)
        )
        self.assertEqual(
            (via._has_soldermask_expansion_front, via._has_soldermask_expansion_back),
            (False, True),
        )
        self.assertEqual(
            (via.diameter_by_layer[0], via.diameter_by_layer[1], via.diameter_by_layer[31]),
            (200000, 250000, 300000),  # mid 1 has no pair: it stays
        )
        self.assertEqual([k for k, r in enumerate(via.is_pad_removed) if r], [31])

    def test_asymmetric_pad_swaps_top_and_bottom(self) -> None:
        session = PcbSession.open(self.pcb)
        Placement(session).set_pose(0, Pose(X0, Y0, 0.0, True), locked=False)
        doc = self.reopen(session)
        pad = next(p for p in of(doc, "pads") if int(p.layer) == int(am.PcbLayer.MULTI_LAYER))
        self.assertEqual((pad.top_width, pad.top_height), (500000, 500000))
        self.assertEqual((pad.bot_width, pad.bot_height), (600000, 700000))

    # properties dict and the key match --------------------------------------------------------

    def test_properties_dict_follows_the_patch(self) -> None:
        """altium-monkey's properties dict holds the patched values, as the saved text does."""
        session = PcbSession.open(self.pcb)
        Placement(session).set_pose(0, Pose(X0 + 1000000, Y0, 0.0, True), locked=False)
        for family in BODIES:
            for body in of(session.doc, family):
                values = {k: body.properties.get(k) for k in ("BODYPROJECTION", "MODEL.2D.X")}
                self.assertEqual(values, {"BODYPROJECTION": "1", "MODEL.2D.X": "1600mil"})

    def test_patch_rewrites_only_the_exact_key(self) -> None:
        session = PcbSession.open(self.pcb)
        body = self.extruded(session.doc)
        body._properties_raw = body._properties_raw.replace(
            b"|BODYPROJECTION=", b"|XBODYPROJECTION=0|BODYPROJECTION=", 1
        )  # a key that ends with a patched name (no such key in DA08: made up)
        Placement(session).set_pose(0, Pose(X0, Y0, 0.0, True), locked=False)
        self.assertEqual(
            re.findall(rb"\|(X?BODYPROJECTION=[^|]*)", body._properties_raw),
            [b"XBODYPROJECTION=0", b"BODYPROJECTION=1"],
        )

    # no V7_LAYER token: the legacy layer flips --------------------------------------------

    def test_flip_without_v7_token_flips_the_legacy_layer(self) -> None:
        session = PcbSession.open(self.pcb)
        (region,) = of(session.doc, "regions")
        region.v7_layer = ""
        region._properties_raw = re.sub(rb"(^|\|)V7_LAYER=[^|]*", b"", region._properties_raw)
        body = self.extruded(session.doc)
        body.v7_layer = ""
        body._properties_raw = body._properties_raw.replace(b"|V7_LAYER=MECHANICAL1", b"")
        Placement(session).set_pose(0, Pose(X0, Y0, 0.0, True), locked=False)
        self.assertEqual(int(region.layer), int(am.PcbLayer.BOTTOM))
        self.assertEqual(int(body.layer), 58)  # mechanical 1 -> its pair 2 by the legacy byte
        self.assertNotIn(b"V7_LAYER", body._properties_raw)


CPU_STATE = 91  # a fixed History state, so that later work on the board cannot change the test


def cpu_history(folder: Path) -> Path | None:
    """History state CPU_STATE of DA08_CPU.PcbDoc extracted into ``folder``; None if gone."""
    project = Path(TESTDATA) / "DA08_CPU"
    base = project / "History" / f"DA08_CPU.~({CPU_STATE}).PcbDoc"
    if not (base.exists() or base.with_name(base.name + ".Zip").exists()):
        return None
    return history(project, CPU_STATE, folder)


@unittest.skipUnless(TESTDATA, "CFX_TESTDATA not set")
class AltiumFlipTest(unittest.TestCase):
    """Flips and moves of DA08_CPU parts with bodies on paired mechanical layers (7-23)."""

    NAMES = ("D400", "J400", "U400", "F100")

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        source = cpu_history(self.folder)
        if source is None:
            self.skipTest(f"DA08_CPU History state {CPU_STATE} not found")
        self.source = source
        session = PcbSession.open(self.source)
        placement = Placement(session)
        self.names = list(self.NAMES)
        self.assertEqual([n for n in self.names if placement.find(n) is None], [])
        self.start = {n: pose_of(session.doc.components[placement.find(n)]) for n in self.names}

    def saved(self, session: PcbSession, name: str) -> am.AltiumPcbDoc:
        out = self.folder / name
        session.save(out)
        return am.AltiumPcbDoc.from_file(out)

    def lines(self, session: PcbSession, flipped: bool) -> list[str]:
        """PLACE lines at the parts' places (to the micrometre), +90 degrees on the bottom."""
        ox, oy = session.origin
        result = []
        for n, p in self.start.items():
            x, y = round((p.x - ox) * 25.4 / IU), round((p.y - oy) * 25.4 / IU)
            rotation = int(p.rotation + 90) % 360 if flipped else int(p.rotation)
            side = "BOTTOM" if flipped != p.bottom else "TOP"
            result.append(f"PLACE|{n}|{x}|{y}|{rotation}|{side}")
        return result

    def test_flip_and_back_in_one_placement(self) -> None:
        original = am.AltiumPcbDoc.from_file(self.source)
        before = {n: children(original, n, full=True) for n in self.names}
        session = PcbSession.open(self.source)
        placement = Placement(session)
        mech = [
            b
            for n in self.names
            for f in BODIES
            for b in of(session.doc, f, placement.find(n))
            if b.v7_layer.upper().startswith("MECHANICAL")
        ]
        self.assertGreater(len(mech), 0)
        for n, p in self.start.items():
            placement.set_pose(
                placement.find(n), Pose(p.x, p.y, (p.rotation + 90) % 360, True), False
            )
        for n, p in self.start.items():
            placement.set_pose(placement.find(n), p, False)
        placement.finish()
        doc = self.saved(session, "back.PcbDoc")
        for n in self.names:
            self.assertEqual(children(doc, n, full=True), before[n], n)

    def test_flip_and_back_in_two_runs_on_one_session(self) -> None:
        """Two Placer runs on one session give the same children as a plain move there."""
        reference = PcbSession.open(self.source)
        result = Placer(reference).apply(self.lines(reference, flipped=False))
        self.assertEqual(result.problems, 0, result.log)
        expected = self.saved(reference, "reference.PcbDoc")
        session = PcbSession.open(self.source)
        placer = Placer(session)
        first = placer.apply(self.lines(session, flipped=True))
        second = placer.apply(self.lines(session, flipped=False))
        self.assertEqual((first.problems, second.problems), (0, 0), first.log + second.log)
        doc = self.saved(session, "back.PcbDoc")
        for n in self.names:
            self.assertEqual(children(doc, n, full=True), children(expected, n, full=True), n)

    def test_saved_body_text_keeps_altium_bytes(self) -> None:
        """A move rewrites only MODEL.2D.X/Y; e.g. Altium's 'NAME= |' stays as it was."""
        original = am.AltiumPcbDoc.from_file(self.source)
        session = PcbSession.open(self.source)
        placement = Placement(session)
        dx, dy = um_to_iu(1000), -um_to_iu(2540)
        for n, p in self.start.items():
            placement.set_pose(
                placement.find(n), Pose(p.x + dx, p.y + dy, p.rotation, p.bottom), False
            )
        placement.finish()
        out = self.folder / "moved.PcbDoc"
        session.save(out)
        doc = am.AltiumPcbDoc.from_file(out)
        blank_names = 0
        for n in self.names:
            i = next(k for k, c in enumerate(original.components) if c.designator == n)
            for family in BODIES:
                for old, new in zip(of(original, family, i), of(doc, family, i), strict=True):
                    old_keys = body_keys(old._properties_raw)
                    new_keys = body_keys(new._properties_raw)
                    self.assertEqual([k for k, _ in new_keys], [k for k, _ in old_keys])
                    expected = {
                        b"MODEL.2D.X": mil_text(old.model_2d_x + dx).encode(),
                        b"MODEL.2D.Y": mil_text(old.model_2d_y + dy).encode(),
                    }
                    for (key, value), (_, was) in zip(new_keys, old_keys, strict=True):
                        self.assertEqual(value, expected.get(key, was), (n, family, key))
                    blank_names += b"|NAME= |" in new._properties_raw
        self.assertGreater(blank_names, 0)  # the case Altium writes is part of the check
        for name in ("ComponentBodies6/Data", "ShapeBasedComponentBodies6/Data"):
            self.assertEqual(  # same length: only the two coordinates changed their text
                len(stream(out, name)) - len(stream(self.source, name)),
                sum(
                    len(new._properties_raw) - len(old._properties_raw)
                    for family in BODIES
                    if name.startswith("Shape") == family.startswith("shape")
                    for old, new in zip(
                        getattr(original, family), getattr(doc, family), strict=True
                    )
                ),
            )


if __name__ == "__main__":
    unittest.main()

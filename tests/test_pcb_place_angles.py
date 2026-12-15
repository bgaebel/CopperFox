"""Tests for zero forms, angle normalisation, rounding and Components6 text of cfx pcb place.

They use the fixture board of test_pcb_place (R1 on top at 0 degrees, R2 on the bottom at 90
degrees, R3 outside the board) and pin what the regression runs on DA08 do not reach: how a
turned angle that comes out zero is stored on the bottom side, arc and round-vertex angle
ranges, exact binary64 handling of fractional Regions6 vertices, rounding of exact halves,
fill centres with negative coordinates and the Components6 text that is (or is not) written.
The DA08 test compares the Components6 records of the PlaceOnPcb runs byte for byte with what
Altium saved; it needs CFX_TESTDATA and is skipped without it.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import altium_monkey as am

from copperfox.io.pcb import PcbSession
from copperfox.pcb.place import Placer
from copperfox.pcb.pose import (
    Motion,
    Placement,
    Pose,
    _point_raw,
    angle_text,
    mil_text,
    pose_of,
    round_iu,
)
from test_pcb_place import (
    ORIGIN_MIL,
    TESTDATA,
    X0,
    Y0,
    history,
    job_text,
    make_board,
    of,
    stream,
    vertices,
)

ZERO = " 0.00000000000000E+0000"  # Components6 ROTATION of a part at 0 degrees
# PLACE coordinates (um, relative to the board origin) that put a part on board point (0, 0):
# near zero a binary64 keeps the float noise that a wrong rotation path would add
AT_ZERO_UM = (-round(ORIGIN_MIL[0] * 25.4), -round(ORIGIN_MIL[1] * 25.4))
HALF_AT_21 = 5133961  # internal units: times cos(21 degrees) it is exactly 4792965.5


class FixtureTest(unittest.TestCase):
    """Common fixture: the test_pcb_place board in a temporary folder."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.pcb = self.folder / "board.PcbDoc"
        make_board(self.pcb)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def open(self) -> tuple[PcbSession, Placement]:
        session = PcbSession.open(self.pcb)
        return session, Placement(session)

    def reopen(self, session: PcbSession) -> am.AltiumPcbDoc:
        out = self.folder / "out.PcbDoc"
        session.save(out)
        return am.AltiumPcbDoc.from_file(out)

    def turn(self, placement: Placement, index: int, rotation: float, bottom: bool) -> None:
        """Turn (and maybe flip) component ``index`` in place."""
        p = pose_of(placement.doc.components[index])
        placement.set_pose(index, Pose(p.x, p.y, rotation, bottom), locked=False)


class ZeroFormTest(FixtureTest):
    """How a turned angle that comes out zero is stored."""

    def test_component_turned_to_zero_is_written_zero(self) -> None:
        # Components6 stores 0, not 360 (DA08: see AltiumComponentRecordTest)
        session, placement = self.open()
        self.turn(placement, 1, 0.0, True)  # R2: BOTTOM 90 -> BOTTOM 0
        self.turn(placement, 0, 90.0, False)  # R1: TOP 0 -> 90 -> 0
        self.assertEqual(session.doc.components[0].raw_record["ROTATION"], angle_text(90))
        self.turn(placement, 0, 0.0, False)
        placement.finish()
        for index in (0, 1):
            self.assertEqual(session.doc.components[index].raw_record["ROTATION"], ZERO)
        doc = self.reopen(session)
        self.assertEqual([c.raw_record["ROTATION"] for c in doc.components[:2]], [ZERO, ZERO])

    def test_component_rotation_is_written_in_0_to_360(self) -> None:
        # a pose given as 450 degrees is 90 degrees; Components6 never holds 360 or more
        session, placement = self.open()
        self.turn(placement, 0, 450.0, False)
        record = session.doc.components[0].raw_record
        self.assertEqual(record["ROTATION"], " 9.00000000000000E+0001")
        self.assertEqual(pose_of(session.doc.components[0]).rotation, 90.0)

    def test_bottom_texts_and_fills_that_turn_to_zero_keep_the_top_form(self) -> None:
        # Assumed (no Altium file shows it): on the bottom side a turned zero is stored as on
        # the top side, where the DA08 history shows 360 for free texts and fills and 0 for
        # manual designator and comment texts
        for rotation, family, kind, zero in (
            (15.0, "fills", "fill", 360.0),  # R2 fill 75 -> 0 at BOTTOM 15
            (30.0, "texts", "free text", 360.0),  # R2 free text 60 -> 0 at BOTTOM 30
            (0.0, "texts", "designator", 0.0),  # manual designator 90 -> 0 at BOTTOM 0 (rigid)
        ):
            with self.subTest(kind=kind):

                def turned(doc: am.AltiumPcbDoc, family=family, kind=kind) -> list[float]:
                    return [
                        p.rotation
                        for p in of(doc, family, 1)
                        if family == "fills" or p.is_designator == (kind == "designator")
                    ]

                session, placement = self.open()
                self.turn(placement, 1, rotation, True)
                self.assertEqual(turned(session.doc), [zero])
                self.assertEqual(turned(self.reopen(session)), [zero])  # saved so

    def test_texture_rotation_after_a_flip_to_zero_is_360(self) -> None:
        # Assumed: TEXTUREROTATION after a flip that leaves it at 0 is stored 360, as after a
        # top turn (hand flips show an extra 180 degrees in some cases; it only orients a texture)
        session, placement = self.open()
        self.turn(placement, 0, 0.0, True)  # R1: TOP 0 -> BOTTOM 0
        bodies = of(session.doc, "component_bodies", 0)
        self.assertEqual([b.texture_rotation for b in bodies], [360.0, 360.0])
        for body in bodies:
            raw = getattr(body, "_raw_properties_bytes", None) or body._properties_raw
            self.assertIn(b"TEXTUREROTATION=" + angle_text(360).encode(), raw)
        doc = self.reopen(session)
        self.assertEqual([b.texture_rotation for b in of(doc, "component_bodies", 0)], [360, 360])


class AngleRangeTest(FixtureTest):
    """Arc and round-vertex angle ranges, and angles given out of range."""

    def test_arc_start_that_comes_out_a_tiny_negative_is_zero(self) -> None:
        # Altium stores an arc start in [0, 360). 90 + (41.3 - 131.3) is -1.42e-14 in binary64,
        # which ``% 360`` would turn into 360.0
        session, placement = self.open()
        component = session.doc.components[0]
        component.raw_record["ROTATION"] = angle_text(131.3)
        (arc,) = of(session.doc, "arcs", 0)
        arc.start_angle, arc.end_angle = 41.3, 131.3
        self.turn(placement, 0, 90.0, False)
        self.assertEqual((arc.start_angle, arc.end_angle), (0.0, 90.0))

    def round_vertices(self, session: PcbSession) -> list:
        """Make vertices 1 to 3 of R1's shape-based region round: a full circle, an arc from
        30 to 120 degrees and one from 270 to 300 degrees."""
        (region,) = of(session.doc, "shapebased_regions", 0)
        outline = region.outline_vertices
        angles = ((0.0, 360.0), (30.0, 120.0), (270.0, 300.0))
        for v, (start, end) in zip(outline[1:4], angles, strict=True):
            v.is_round = True
            v.center_x, v.center_y, v.radius = X0, Y0, 100000
            v.start_angle, v.end_angle = start, end
        return outline[1:4]

    def test_full_circle_round_vertex_keeps_its_angles(self) -> None:
        # full circles keep 0..360, as full arcs do (assumed: no Altium file shows one turned);
        # partial ones turn, both angles in (0, 360] as in the stored state of turned parts
        for case, rotation, bottom, partial in (
            ("turn", 90.0, False, [(120.0, 210.0), (360.0, 30.0)]),
            ("flip", 0.0, True, [(240.0, 330.0), (60.0, 90.0)]),  # mirror: from the old end
        ):
            with self.subTest(case=case):
                session, placement = self.open()
                full, *rest = self.round_vertices(session)
                self.turn(placement, 0, rotation, bottom)
                self.assertEqual((full.start_angle, full.end_angle), (0.0, 360.0))
                self.assertEqual((full.center_x, full.center_y), (X0, Y0))
                self.assertEqual([(v.start_angle, v.end_angle) for v in rest], partial)

    def test_place_rotation_405_is_45(self) -> None:
        # PlaceOnPcb.pas sets Comp.Rotation := 405, the same pose as 45 (assumed: no job on
        # record has an angle of 360 or more; Components6 only holds [0, 360)). It must give the
        # bytes of 45, also for the binary64 of fractional Regions6 vertices (kept unrounded)
        results = []
        for rotation in (45, 405):
            session = PcbSession.open(self.pcb)
            (region,) = of(session.doc, "regions", 0)
            for k, v in enumerate(region.outline_vertices):
                v.x_raw += 0.25 + 0.1 * k
                v.y_raw -= 0.3 + 0.07 * k
            x, y = AT_ZERO_UM
            result = Placer(session).apply([f"PLACE|R1|{x}|{y}|{rotation}|TOP"])
            self.assertEqual(result.problems, 0, result.log)
            record = session.doc.components[0].raw_record
            results.append((vertices(region.outline_vertices), record["ROTATION"]))
        self.assertEqual(results[1], results[0])
        self.assertEqual(results[0][1], " 4.50000000000000E+0001")

    def test_layer_text_in_any_case(self) -> None:
        # a record with LAYER 'Bottom' is on the bottom side: putting it where it is changes
        # nothing (assumed: Altium writes 'BOTTOM' and reads the key without regard to case)
        session, placement = self.open()
        component = session.doc.components[1]
        component.raw_record["LAYER"] = "Bottom"
        self.assertTrue(pose_of(component).bottom)
        pads = [(p.x, p.y, int(p.layer)) for p in of(session.doc, "pads", 1)]
        p = pose_of(component)
        result = placement.set_pose(1, Pose(p.x, p.y, p.rotation, True), locked=False)
        self.assertFalse(result.moved)
        self.assertEqual([(p.x, p.y, int(p.layer)) for p in of(session.doc, "pads", 1)], pads)
        self.assertEqual(component.raw_record["LAYER"], "Bottom")


class RecordTextTest(FixtureTest):
    """Components6 writes X, Y, ROTATION and LAYER only when their value changes."""

    def test_unchanged_values_keep_their_text(self) -> None:
        # Assumed for non-canonical text (every DA08 record is canonical): a value that does not
        # change keeps its bytes, as the docstring promises for a part already in place
        session, placement = self.open()
        record = session.doc.components[0].raw_record
        record["ROTATION"], record["LAYER"] = " 3.60000000000000E+0002", "Top"
        placement.set_pose(0, Pose(X0, Y0 + 10000, 0.0, False), locked=False)  # move in y
        self.assertEqual(
            (record["X"], record["Y"], record["ROTATION"], record["LAYER"]),
            ("1500mil", mil_text(Y0 + 10000), " 3.60000000000000E+0002", "Top"),
        )
        record["X"], record["Y"] = "1500.0mil", "2501.00mil"
        placement.set_pose(0, Pose(X0, Y0 + 10000, 90.0, False), locked=False)  # turn only
        self.assertEqual(
            (record["X"], record["Y"], record["ROTATION"], record["LAYER"]),
            ("1500.0mil", "2501.00mil", " 9.00000000000000E+0001", "Top"),
        )
        saved = self.reopen(session).components[0].raw_record
        self.assertEqual(
            (saved["X"], saved["Y"], saved["LAYER"]), ("1500.0mil", "2501.00mil", "Top")
        )


class ExactVertexTest(FixtureTest):
    """Fractional Regions6 vertices (binary64) and fill centres."""

    def region_at_zero(self, rotation: float) -> tuple[Placement, object]:
        """R1 moved to board point (0, 0) at ``rotation``; its Regions6 outline vertex 1 set to
        (1.25, 0.3), which binary64 cannot hold exactly in y."""
        session, placement = self.open()
        placement.set_pose(0, Pose(0, 0, rotation, False), locked=False)
        (region,) = of(session.doc, "regions", 0)
        vertex = region.outline_vertices[1]
        vertex.x_raw, vertex.y_raw = 1.25, 0.3
        return placement, vertex

    def test_pure_move_of_a_fractional_vertex_is_exact(self) -> None:
        # a pure move adds the offset; it does not go through a 45 degree turn and back
        placement, vertex = self.region_at_zero(45.0)
        placement.set_pose(0, Pose(1000, 0, 45.0, False), locked=False)
        self.assertEqual((vertex.x_raw, vertex.y_raw), (1001.25, 0.3))
        motion = Motion(Pose(0, 0, 45.0, False), Pose(1000, 0, 45.0, False))
        self.assertEqual(_point_raw(motion, 1.25, 0.3), (1001.25, 0.3))

    def test_quarter_turn_of_a_fractional_vertex_is_exact(self) -> None:
        # multiples of 90 degrees swap and negate coordinates; cos(90) in binary64 would add noise
        placement, vertex = self.region_at_zero(0.0)
        placement.set_pose(0, Pose(0, 0, 90.0, False), locked=False)
        self.assertEqual((vertex.x_raw, vertex.y_raw), (-0.3, 1.25))
        motion = Motion(Pose(0, 0, 0.0, False), Pose(0, 0, 270.0, True))
        self.assertEqual(motion.point_float(1.25, 0.3), (-0.3, -1.25))

    def test_fill_centre_with_a_negative_odd_sum_is_floored(self) -> None:
        # Altium floors the fill centre, so a half unit stays on the +x/+y side (8 of 8 DA08
        # turns, all at positive coordinates); floor, not truncation, for negative sums is
        # assumed so that the rule holds there too
        session, placement = self.open()
        placement.set_pose(0, Pose(0, 0, 0.0, False), locked=False)
        (fill,) = of(session.doc, "fills", 0)
        self.assertEqual(
            (fill.pos1_x, fill.pos1_y, fill.pos2_x, fill.pos2_y), (600000, -200000, 800000, 100000)
        )
        fill.pos1_y -= 1  # y sum -100001: centre -50001 (truncation would give -50000)
        placement.set_pose(0, Pose(0, 0, 90.0, False), locked=False)
        # centre (700000, -50001) -> (50001, 700000): both corners shift by (-649999, 750001)
        self.assertEqual(
            (fill.pos1_x, fill.pos1_y, fill.pos2_x, fill.pos2_y), (-49999, 550000, 150001, 850001)
        )


class PadHalfTest(FixtureTest):
    """A pad that a turn puts on an exact half of an internal unit."""

    def test_pad_on_an_exact_half_rounds_away_from_zero(self) -> None:
        # assumed (no Altium file shows an exact half): half away from zero, see pose.py
        session, placement = self.open()
        pad = of(session.doc, "pads", 0)[0]
        pad.x, pad.y = X0 + HALF_AT_21, Y0
        placement.set_pose(0, Pose(X0 + 1, Y0, 21.0, False), locked=False)
        expected = (X0 + 1 + 4792966, Y0 + 1839847)  # x from X0 + 1 + 4792965.5
        self.assertEqual((pad.x, pad.y), expected)
        saved = of(self.reopen(session), "pads", 0)[0]
        self.assertEqual((saved.x, saved.y), expected)


class RoundingTest(unittest.TestCase):
    """Rounding of computed coordinates: half away from zero (assumed, see pose.py)."""

    def test_round_iu_half_away_from_zero(self) -> None:
        values = (2.5, -2.5, 0.5, -0.5, 1.5, -1.5, 2.4999, -2.4999)
        self.assertEqual([round_iu(v) for v in values], [3, -3, 1, -1, 2, -2, 2, -2])

    def test_point_rounds_exact_halves_away_from_zero(self) -> None:
        # integer points can land on an exact half: 5133961 * cos(21 deg) is 4792965.5 in
        # binary64; with the origin moved by 1 unit the half lies above an even number, where
        # rounding to even and rounding half down differ from half away from zero
        for sign in (1, -1):
            with self.subTest(sign=sign):
                motion = Motion(Pose(0, 0, 0.0, False), Pose(sign, 0, 21.0, False))
                fx, _ = motion.point_float(sign * HALF_AT_21, 0)
                self.assertEqual(fx, sign * 4792966.5)  # the premise: an exact half
                self.assertEqual(
                    motion.point(sign * HALF_AT_21, 0), (sign * 4792967, sign * 1839847)
                )


@unittest.skipUnless(TESTDATA, "CFX_TESTDATA not set")
class AltiumComponentRecordTest(unittest.TestCase):
    """Components6 after the PlaceOnPcb runs on DA08, byte for byte against Altium's save."""

    # project, job at a DA08_CPU git commit, history before, after, placed by hand; five of the
    # runs turn parts to 0 degrees, which Altium stores as ZERO
    RUNS = (
        ("DA08_CPU", "7dfc00a:feste_teile.txt", 5, 6, ()),  # P1
        ("DA08_CPU", "6aaf5b7:placement.txt", 12, 13, ("D301",)),
        ("DA08_CPU", "1d5fb7f:feste_teile.txt", 24, 25, ()),
        ("DA08_CPU", "a944c04:placement.txt", 32, 33, ()),
        ("DA08_CPU", "0d11820:placement.txt", 33, 34, ()),
        ("DA08_CPU_Probe", "1d5fb7f:feste_teile.txt", 4, 5, ()),
        ("DA08_CPU_Probe", "0d11820:placement.txt", 5, 6, ()),  # P14
    )

    def setUp(self) -> None:
        self.root = Path(TESTDATA)
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_component_records_match_altium(self) -> None:
        for project, job, before, after, by_hand in self.RUNS:
            with self.subTest(project=project, job=job):
                session = PcbSession.open(history(self.root / project, before, self.folder))
                result = Placer(session).apply(job_text(self.root, job).splitlines())
                self.assertEqual(result.problems, 0, result.log)
                ours = self.folder / "ours.PcbDoc"
                session.save(ours)
                theirs = history(self.root / project, after, self.folder)
                if not by_hand and (
                    stream(ours, "Components6/Data") == stream(theirs, "Components6/Data")
                ):
                    continue  # byte for byte; only a difference needs the records parsed
                mine, altium = am.AltiumPcbDoc.from_file(ours), am.AltiumPcbDoc.from_file(theirs)
                for m, a in zip(mine.components, altium.components, strict=True):
                    if a.designator in by_hand:
                        continue
                    keys = ("X", "Y", "ROTATION", "LAYER", "LOCKED")
                    self.assertEqual(
                        [m.raw_record.get(k) for k in keys],
                        [a.raw_record.get(k) for k in keys],
                        a.designator,
                    )
                if not by_hand:
                    self.fail("Components6/Data differs from Altium's save in other keys")


if __name__ == "__main__":
    unittest.main()

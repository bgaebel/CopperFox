"""Tests for cfx pcb place (copperfox.pcb.place, copperfox.pcb.pose, commands.pcb).

The unit tests build a small PcbDoc with altium-monkey: one footprint with every kind of child
(pads, track, arc, free text, region with a hole, fill, via, an extruded and a model body)
placed three times. They check the rules with hand-computed values, a move there and back, and
that moving one copy onto the pose of another gives the same pads, tracks, regions and fills.
The regression tests replay PlaceOnPcb runs and a hand flip on DA08 boards against the states
Altium saved (History); they need CFX_TESTDATA (the DA08 electronics folder) and are skipped
without it.
"""

from __future__ import annotations

import copy
import io
import math
import os
import re
import subprocess
import tempfile
import time
import unittest
import zipfile
from collections import defaultdict
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import altium_monkey as am
from altium_monkey.altium_ole import AltiumOleFile
from shapely.geometry import Polygon

from copperfox import guard
from copperfox.cli import main
from copperfox.io.pcb import PcbSession, um_to_iu
from copperfox.pcb.place import Placer
from copperfox.pcb.pose import (
    MECH_V7,
    Motion,
    Placement,
    Pose,
    PoseError,
    _norm0,
    _norm360,
    _point_raw,
    _reverse,
    angle_text,
    mil_text,
    pose_of,
)

ORIGIN_MIL = (1000.0, 2000.0)
IU = 10000
X0, Y0 = 15000000, 25000000  # R1
STEP = (  # an empty but well-formed STEP file: the body takes its size from bounds_mils
    b"ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION((''),'2;1');\n"
    b"FILE_NAME('box.step','',(''),(''),'','','');\nFILE_SCHEMA(('AUTOMOTIVE_DESIGN'));\n"
    b"ENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n"
)


def make_board(path: Path) -> None:
    """A 2000 x 1500 mil board (origin at its lower left corner) with R1 on top, R2 on the
    bottom side at 90 degrees and R3 outside the board, all from one footprint."""
    lib = am.AltiumPcbLib()
    fp = lib.add_footprint("PART")
    fp.add_pad(designator="1", position_mils=(-50, 0), width_mils=30, height_mils=40)
    fp.add_pad(
        designator="2", position_mils=(50, 20), width_mils=30, height_mils=40, rotation_degrees=30
    )
    fp.add_pad(
        designator="3",
        position_mils=(0, -60),
        width_mils=50,
        height_mils=50,
        layer=am.PcbLayer.MULTI_LAYER,
        shape="round",
        hole_size_mils=28,
    )
    fp.add_track((80, -40), (-80, -40), width_mils=6)
    fp.add_arc(
        center_mils=(0, 40),
        radius_mils=10,
        start_angle_degrees=0,
        end_angle_degrees=90,
        width_mils=5,
    )
    fp.add_text(text="X", position_mils=(20, 60), height_mils=20, rotation_degrees=30)
    fp.add_region(
        outline_points_mils=[(-30, -30), (30, -30), (30, 30), (-30, 30)],
        hole_points_mils=[[(-10, -10), (10, -10), (10, 10), (-10, 10)]],
        layer=am.PcbLayer.TOP,
    )
    fp.add_fill((60, -20), (80, 10), rotation_degrees=15)
    fp.add_via(  # tented on the top side only
        position_mils=(0, 80),
        diameter_mils=20,
        hole_size_mils=10,
        is_tent_top=True,
        is_tent_bottom=False,
    )
    fp.add_via(  # blind: top to mid 1
        position_mils=(40, 80),
        diameter_mils=20,
        hole_size_mils=10,
        layer_start=am.PcbLayer.TOP,
        layer_end=am.PcbLayer.MID1,
    )
    fp.add_extruded_3d_body(
        outline_points_mils=[(-90, -70), (90, -70), (90, 50), (-90, 50)], overall_height_mils=40
    )
    model = lib.add_embedded_model(
        name="box.step",
        model_data=STEP,
        rotation_x_degrees=0,
        rotation_y_degrees=0,
        rotation_z_degrees=90,
        z_offset_mils=0,
    )
    fp.add_embedded_3d_model(
        model,
        bounds_mils=(-40, -40, 40, 40),
        overall_height_mils=40,
        rotation_z_degrees=90,
        layer=am.PcbLayer.MECHANICAL_1,
    )
    lib_path = path.with_suffix(".PcbLib")  # embedded models are placed from a saved library
    lib.save(lib_path)
    lib = am.AltiumPcbLib.from_file(lib_path)
    (fp,) = lib.footprints
    doc = am.AltiumPcbDoc()
    doc.set_origin_mils(*ORIGIN_MIL)
    doc.set_outline_rectangle_mils(ORIGIN_MIL[0], ORIGIN_MIL[1], 3000, 3500)
    doc.add_component_from_pcblib(
        fp, designator="R1", position_mils=(1500, 2500), source_pcblib=lib
    )
    doc.add_component_from_pcblib(
        fp,
        designator="R2",
        position_mils=(1800, 2700),
        layer="BOTTOM",
        rotation_degrees=90,
        source_pcblib=lib,
    )
    doc.add_component_from_pcblib(  # outside the board
        fp, designator="R3", position_mils=(4000, 2500), source_pcblib=lib
    )
    doc.save(path)
    # altium-monkey saves the built-in classes empty; give them their true members (a start
    # state opposite to every component makes the class update add each where it belongs)
    session = PcbSession.open(path)
    placement = Placement(session)
    for i, component in enumerate(session.doc.components):
        p = pose_of(component)
        placement.start[i] = (not p.bottom, not placement.inside(p.x, p.y))
    placement.finish()
    session.save(path)


def vertices(outline) -> tuple:
    """Outline points; Regions6 vertices hold binary64 internal units."""
    return tuple((v.x_raw, v.y_raw) if hasattr(v, "x_raw") else (v.x, v.y) for v in outline or [])


def of(doc: am.AltiumPcbDoc, family: str, index: int = 0) -> list:
    """The children of one family of component ``index``."""
    return [p for p in getattr(doc, family) if p.component_index == index]


def children(doc: am.AltiumPcbDoc, designator: str, full: bool = False) -> dict[str, list]:
    """A component's children, comparable: pads, tracks (ends in either order), arc centres,
    regions, fills and vias; with ``full`` also arc angles, every text and the bodies."""
    index = next(i for i, c in enumerate(doc.components) if c.designator == designator)
    found: dict[str, list] = defaultdict(list)
    for pad in of(doc, "pads", index):
        found["pads"].append(
            (pad.designator, pad.x, pad.y, round(pad.rotation % 360, 6), int(pad.layer))
        )
    for t in of(doc, "tracks", index):
        ends = sorted([(t.start_x, t.start_y), (t.end_x, t.end_y)])
        found["tracks"].append((*ends, int(t.layer), t.v7_layer_id))
    for a in of(doc, "arcs", index):
        angles = (round(a.start_angle, 6), round(a.end_angle, 6)) if full else ()
        found["arcs"].append((a.center_x, a.center_y, int(a.layer), a.v7_layer_id, *angles))
    for r in of(doc, "regions", index) + of(doc, "shapebased_regions", index):
        holes = tuple(vertices(h) for h in r.hole_vertices or [])
        found["regions"].append(
            (type(r).__name__, int(r.layer), r.v7_layer, vertices(r.outline_vertices), holes)
        )
    for f in of(doc, "fills", index):
        found["fills"].append(
            (
                f.pos1_x,
                f.pos1_y,
                f.pos2_x,
                f.pos2_y,
                round(f.rotation % 360, 6),
                int(f.layer),
                f.v7_layer_id,
            )
        )
    for v in of(doc, "vias", index):
        found["vias"].append(
            (v.x, v.y, int(v.layer_start), int(v.layer_end), v.is_tent_top, v.is_tent_bottom)
        )
    if full:
        for t in of(doc, "texts", index):
            found["texts"].append(
                (
                    t.is_designator,
                    t.is_comment,
                    t.x,
                    t.y,
                    round(t.rotation % 360, 6),  # a turned 0 is stored 360
                    t.is_mirrored,
                    int(t.layer),
                    t.barcode_layer_v7,
                )
            )
        for family in ("component_bodies", "shapebased_component_bodies"):
            for b in of(doc, family, index):
                found["bodies"].append(
                    (
                        family,
                        b.model_2d_x,
                        b.model_2d_y,
                        round(b.model_3d_rotz, 6),
                        round(b.texture_rotation % 360, 6),  # a turned 0 is stored 360
                        int(b.body_projection),
                        int(b.layer),
                        b.v7_layer,
                        vertices(b.outline),
                        tuple(vertices(h) for h in b.holes or []),
                    )
                )
    return {k: sorted(v, key=repr) for k, v in found.items()}


def built_in_classes(doc: am.AltiumPcbDoc) -> dict[str, list[str]]:
    """Members of the built-in side and board classes, in their saved order."""
    doc._ensure_authoring_builder()
    return {
        r.name: list(r.members)
        for r in doc._authoring_builder.classes_data.records
        if r.name.endswith(("Side Components", "Board Components"))
    }


def run_cfx(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class MotionTest(unittest.TestCase):
    def test_points_and_angles(self) -> None:
        top = Motion(Pose(0, 0, 0.0, False), Pose(100, 200, 90.0, False))
        self.assertEqual(top.point(10, 0), (100, 210))
        self.assertEqual(top.direction(30), 120)
        self.assertEqual(top.text_direction(0), 90)
        self.assertEqual(top.stored(0.0), 360.0)  # a turned zero is written 360
        self.assertEqual(top.stored(0.0, by_side=True), 360.0)  # ROTZ on the top side
        flip = Motion(Pose(0, 0, 0.0, False), Pose(0, 0, 0.0, True))
        self.assertEqual(flip.point(10, 5), (10, -5))  # mirror y about the origin
        self.assertEqual(flip.direction(30), 330)
        self.assertEqual(flip.text_direction(0), 180)  # bottom texts read from below
        self.assertEqual(flip.stored(0.0), 360.0)
        self.assertEqual(flip.stored(0.0, by_side=True), 0.0)  # ROTZ on the bottom side
        self.assertEqual(flip.stored(30.0, by_side=True), 30.0)
        self.assertEqual(flip.offset(30, 40), (-30, 40))  # designator: x negated
        # model ROTZ: local - rotation on the bottom (DA08_CPU J202: TOP 90 -> BOTTOM 0)
        self.assertEqual(Motion(Pose(0, 0, 90.0, False), Pose(0, 0, 0.0, True)).model_z(90), 0)
        back = Motion(Pose(0, 0, 90.0, True), Pose(0, 0, 0.0, False))  # bottom to top
        self.assertEqual(back.text_direction(240), 30)  # 180 + 90 - 30 back to 30
        self.assertEqual(back.model_z(0), 90)
        moved = Motion(Pose(5, 5, 90.0, True), Pose(15, 25, 90.0, True))
        self.assertFalse(moved.turned)
        self.assertEqual(moved.point(7, 9), (17, 29))  # a pure move is exact

    def test_arc_angles(self) -> None:
        # Altium: an arc start in [0, 360), an end in (0, 360]; computed from the stored value
        top90 = Motion(Pose(0, 0, 270.0, False), Pose(0, 0, 0.0, False))
        self.assertEqual(_norm0(top90.raw_direction(270.0)), 0.0)  # start: 0
        self.assertEqual(_norm360(top90.raw_direction(270.0)), 360.0)  # end: 360
        self.assertEqual(_norm360(top90.raw_direction(360.0)), 90.0)  # a stored 360 is 0
        self.assertEqual(_norm0(-1e-17), 0.0)  # not 360, as -1e-17 % 360 would give

    def test_rounding_of_odd_angles(self) -> None:
        # a 60 degree turn puts (1, 0) near (0.5, 0.866); cos(60) is 0.5000000000000001 in
        # binary64, so exact halves are tested in test_pcb_place_angles.py
        turn = Motion(Pose(0, 0, 0.0, False), Pose(0, 0, 60.0, False))
        self.assertEqual(turn.point(1, 0), (1, 1))
        self.assertEqual(turn.point(-1, 0), (-1, -1))
        self.assertEqual(turn.point(3, 0), (2, 3))  # 1.5 -> 2
        self.assertEqual(_point_raw(turn, 1.0, 0.0), (1.0, 1.0))  # integer vertex stays integer
        fx, fy = _point_raw(turn, 1.25, 0.0)  # a fractional one keeps its fraction
        self.assertAlmostEqual(fx, 0.625)
        self.assertAlmostEqual(fy, 1.25 * math.sin(math.radians(60)))

    def test_reversed_outline_moves_arcs(self) -> None:
        # after a reversal each vertex holds the arc of the segment that now starts there

        def vertex(x, y, arc):
            return SimpleNamespace(
                x=x,
                y=y,
                _is_round_raw=arc is not None,
                center_x=arc or 0,
                center_y=0,
                radius=arc or 0,
                start_angle=0.0,
                end_angle=0.0,
            )

        # arcs belong to the segment to the next vertex: A->B straight, B->C arc 1, C->A arc 2
        a, b, c = vertex(0, 0, None), vertex(10, 0, 1), vertex(10, 10, 2)
        outline = [a, b, c, copy.copy(a)]
        _reverse(outline)
        self.assertEqual([(v.x, v.y) for v in outline], [(10, 10), (10, 0), (0, 0), (10, 10)])
        # reversed: C->B (old arc 1), B->A (straight), A->C (old arc 2)
        self.assertEqual([v.center_x for v in outline[:3]], [1, 0, 2])

    def test_texts(self) -> None:
        self.assertEqual(mil_text(130150000), "13015mil")
        self.assertEqual(mil_text(27814960), "2781.496mil")
        self.assertEqual(angle_text(90), " 9.00000000000000E+0001")
        self.assertEqual(angle_text(0), " 0.00000000000000E+0000")


class PlacementTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.pcb = self.folder / "board.PcbDoc"
        make_board(self.pcb)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def reopen(self, session: PcbSession) -> am.AltiumPcbDoc:
        out = self.folder / "out.PcbDoc"
        session.save(out)
        return am.AltiumPcbDoc.from_file(out)

    def place(self, target: Pose) -> tuple[am.AltiumPcbDoc, am.AltiumPcbDoc]:
        """R1 at target; the board before and after, saved and read again."""
        before = am.AltiumPcbDoc.from_file(self.pcb)
        session = PcbSession.open(self.pcb)
        placement = Placement(session)
        placement.set_pose(0, target, locked=False)
        placement.finish()
        return before, self.reopen(session)

    def test_moving_onto_another_copy_gives_its_primitives(self) -> None:
        session = PcbSession.open(self.pcb)
        placement = Placement(session)
        r1, r2 = placement.find("R1"), placement.find("R2")
        target = pose_of(session.doc.components[r2])
        result = placement.set_pose(r1, target, locked=True)
        placement.finish()
        self.assertTrue(result.moved and result.lock_changed)
        doc = self.reopen(session)
        mine, theirs = children(doc, "R1"), children(doc, "R2")
        # altium-monkey placed R2 on the bottom without moving its vias' sided fields; the via
        # rules are checked in test_flip_rules
        mine.pop("vias"), theirs.pop("vias")
        self.assertEqual(mine, theirs)
        tracks = of(doc, "tracks", r1)
        self.assertTrue(all((t.start_x, t.start_y) <= (t.end_x, t.end_y) for t in tracks))
        record = doc.components[r1].raw_record
        self.assertEqual(
            (record["X"], record["Y"], record["ROTATION"], record["LAYER"], record["LOCKED"]),
            ("1800mil", "2700mil", " 9.00000000000000E+0001", "BOTTOM", "TRUE"),
        )

    def test_flip_rules(self) -> None:
        """TOP 0 degrees to BOTTOM 0 degrees at the same place: a mirror in y."""
        before, doc = self.place(Pose(X0, Y0, 0.0, True))
        (arc,) = of(doc, "arcs")
        self.assertEqual((arc.start_angle, arc.end_angle), (270.0, 360.0))  # sweep reversed
        for old, new in zip(of(before, "texts"), of(doc, "texts"), strict=True):
            self.assertTrue(new.is_mirrored and not old.is_mirrored)
            self.assertEqual((int(new.layer), new.barcode_layer_v7), (34, 0x01030007))
            # free text and manual designator (no NAMEAUTOPOSITION): mirrored point, 180 - local
            rotation = {0.0: 180.0, 30.0: 150.0}[old.rotation]
            self.assertEqual((new.x, new.y, new.rotation), (old.x, 2 * Y0 - old.y, rotation))
        (fill,) = of(doc, "fills")
        self.assertEqual((fill.rotation, int(fill.layer)), (345.0, 34))
        flip_v7 = dict(doc.board.component_v7_layer_flip_map)
        for family in ("tracks", "arcs", "fills"):  # the v7 id follows the legacy byte
            for old, new in zip(of(before, family), of(doc, family), strict=True):
                self.assertEqual(new.v7_layer_id, flip_v7[old.v7_layer_id], family)
        for old, new in zip(of(before, "vias"), of(doc, "vias"), strict=True):
            self.assertEqual((new.x, new.y), (old.x, 2 * Y0 - old.y))
            self.assertEqual(
                (new.is_tent_top, new.is_tent_bottom), (old.is_tent_bottom, old.is_tent_top)
            )
        spans = sorted((int(v.layer_start), int(v.layer_end)) for v in of(doc, "vias"))
        self.assertEqual(spans, [(1, 32), (2, 32)])  # the blind via now ends on the bottom
        old_regions = of(before, "regions") + of(before, "shapebased_regions")
        regions = of(doc, "regions") + of(doc, "shapebased_regions")
        self.assertEqual(len(regions), 2)
        for old, new in zip(old_regions, regions, strict=True):
            mirrored = tuple((x, 2 * Y0 - y) for x, y in vertices(old.outline_vertices))
            self.assertEqual(vertices(new.outline_vertices), mirrored)  # same order
            self.assertEqual((int(new.layer), new.v7_layer), (32, "BOTTOM"))
            raw = getattr(new, "_raw_properties_bytes", None) or new._properties_raw
            self.assertIn(b"V7_LAYER=BOTTOM", raw)  # saved, not only in memory
        bodies = zip(of(before, "component_bodies"), of(doc, "component_bodies"), strict=True)
        for old, new in bodies:
            self.assertEqual(new.body_projection, 1)
            self.assertEqual(new.model_3d_rotz, old.model_3d_rotz)  # unchanged at 0 degrees
            points = [(x, 2 * Y0 - y) for x, y in vertices(old.outline)]
            closed = points[0] == points[-1]
            body = points[:-1] if closed else points
            body.reverse()
            self.assertEqual(list(vertices(new.outline)), [*body, body[0]] if closed else body)
        classes = built_in_classes(doc)
        self.assertIn("R1", built_in_classes(before)["Top Side Components"])
        self.assertEqual(classes["Top Side Components"], ["R3"])  # R1 left, R2 never there
        self.assertEqual(classes["Bottom Side Components"], ["R1", "R2"])  # component order

    def test_turn_rules(self) -> None:
        """TOP 0 degrees to TOP 90 degrees at the same place."""
        before, doc = self.place(Pose(X0, Y0, 90.0, False))
        (arc,) = of(doc, "arcs")
        self.assertEqual((arc.start_angle, arc.end_angle), (90.0, 180.0))
        self.assertEqual(sorted(p.rotation % 360 for p in of(doc, "pads")), [90.0, 90.0, 120.0])
        for old, new in zip(of(before, "texts"), of(doc, "texts"), strict=True):
            self.assertFalse(new.is_mirrored)
            # free text and manual designator turn with the part
            self.assertEqual((new.x, new.y), (X0 - (old.y - Y0), Y0 + (old.x - X0)))
            self.assertEqual(new.rotation, {0.0: 90.0, 30.0: 120.0}[old.rotation])
        (fill,) = of(doc, "fills")
        self.assertEqual(fill.rotation, 105.0)
        (old_region,), (region,) = of(before, "regions"), of(doc, "regions")
        turned = tuple(
            (X0 - (y - Y0), Y0 + (x - X0)) for x, y in vertices(old_region.outline_vertices)
        )
        self.assertEqual(vertices(region.outline_vertices), turned)
        bodies = {b.model_3d_rotz: b for b in of(doc, "component_bodies")}
        self.assertIn(180.0, bodies)  # the model body: 90 + 90
        self.assertTrue(all(b.texture_rotation == 90.0 for b in bodies.values()))
        doc._ensure_authoring_builder()
        models = sorted(s.model.rotation_z for s in doc._authoring_builder._embedded_models)
        self.assertEqual(models, [0.0, 90.0, 180.0])  # per (id, rotation): R2, R3, R1

    def test_autopositioned_designator_keeps_its_offset(self) -> None:
        session = PcbSession.open(self.pcb)
        placement = Placement(session)
        r1 = placement.find("R1")
        doc = session.doc
        doc.components[r1].raw_record["NAMEAUTOPOSITION"] = "1"  # Altium's autoposition
        (text,) = [t for t in doc.texts if t.component_index == r1 and t.is_designator]
        x0, y0 = pose_of(doc.components[r1]).x, pose_of(doc.components[r1]).y
        dx, dy, rotation, mirrored = text.x - x0, text.y - y0, text.rotation, text.is_mirrored
        placement.set_pose(r1, Pose(x0 + 1000, y0, 90.0, False), locked=False)
        self.assertEqual((text.x - x0 - 1000, text.y - y0, text.rotation), (dx, dy, rotation))
        placement.set_pose(r1, Pose(x0, y0, 90.0, True), locked=False)
        self.assertEqual((text.x - x0, text.y - y0), (-dx, dy))
        self.assertEqual(text.is_mirrored, not mirrored)

    def test_place_back_restores_everything_and_same_pose_changes_nothing(self) -> None:
        original = children(am.AltiumPcbDoc.from_file(self.pcb), "R1", full=True)
        session = PcbSession.open(self.pcb)
        placement = Placement(session)
        r1 = placement.find("R1")
        start = pose_of(session.doc.components[r1])
        placement.set_pose(r1, Pose(start.x + 12345, start.y - 999, 270.0, True), locked=False)
        placement.set_pose(r1, start, locked=False)
        placement.finish()
        doc = self.reopen(session)
        self.assertEqual(children(doc, "R1", full=True), original)
        self.assertNotIn("R1", built_in_classes(doc)["Bottom Side Components"])  # end state
        session = PcbSession.open(self.pcb)
        placement = Placement(session)
        result = placement.set_pose(r1, start, locked=False)
        self.assertFalse(result.moved or result.lock_changed)

    def test_refused_part_stays_as_it_was(self) -> None:
        session = PcbSession.open(self.pcb)
        body = next(b for b in of(session.doc, "component_bodies") if b.model_3d_rotz == 90.0)
        body._properties_raw = re.sub(rb"\|TEXTUREROTATION=[^|]*", b"", body._properties_raw)
        before = children(session.doc, "R1", full=True)
        record = dict(session.doc.components[0].raw_record)
        result = Placer(session).apply(["PLACE|R1|12700|25400|90|BOTTOM"])
        self.assertEqual(result.problems, 1)
        self.assertIn("error at R1: ComponentBody without TEXTUREROTATION", result.log[0])
        self.assertEqual(children(session.doc, "R1", full=True), before)
        self.assertEqual(dict(session.doc.components[0].raw_record), record)

    def test_flip_then_move_again_keeps_the_new_side_class(self) -> None:
        session = PcbSession.open(self.pcb)
        result = Placer(session).apply(
            ["PLACE|R1|12700|12700|0|BOTTOM", "PLACE|R1|15000|12700|0|BOTTOM"]
        )
        self.assertEqual(result.problems, 0, result.log)
        classes = built_in_classes(self.reopen(session))
        self.assertEqual(classes["Bottom Side Components"], ["R1", "R2"])
        self.assertNotIn("R1", classes["Top Side Components"])

    def test_two_runs_on_one_session_keep_both_class_changes(self) -> None:
        session = PcbSession.open(self.pcb)
        placer = Placer(session)
        placer.apply(["PLACE|R1|12700|12700|0|BOTTOM"])
        placer.apply(["PLACE|R3|20000|12700|0|TOP"])  # from outside onto the board
        classes = built_in_classes(self.reopen(session))
        self.assertEqual(classes["Bottom Side Components"], ["R1", "R2"])
        self.assertEqual(classes["Inside Board Components"], ["R1", "R2", "R3"])
        self.assertEqual(classes["Outside Board Components"], [])

    def test_refused_regions_change_nothing(self) -> None:
        for case in ("trailing data", "no V7_LAYER"):
            with self.subTest(case=case):
                session = PcbSession.open(self.pcb)
                (region,) = of(session.doc, "regions")
                if case == "trailing data":  # what an exact arc outline brings along
                    region._trailing_data = b"\x01"
                else:
                    region._properties_raw = re.sub(
                        rb"(^|\|)V7_LAYER=[^|]*", b"", region._properties_raw
                    )
                before = children(session.doc, "R1", full=True)
                with self.assertRaises(PoseError):
                    Placement(session).set_pose(0, Pose(X0, Y0, 0.0, True), locked=False)
                self.assertEqual(children(session.doc, "R1", full=True), before)

    def test_placer_lines(self) -> None:
        session = PcbSession.open(self.pcb)
        result = Placer(session).apply(
            [
                "# PLACE|Designator|x_um|y_um|Drehung|Lage|FEST",
                "",
                "PLACE|R1|12700|25400|90|TOP|FEST",
                "PLACE|R2|5000|5000|0|",  # empty side: stays on the bottom
                "PLACE|R9|0|0|0|TOP",
                "PLACE|R3|x|0|0|TOP",
                "MOVE|R1",
                "KEEPOUT|0|0|50800|0|500",
                "KEEPOUT|50800|0|0|0|500",  # the same track the other way round
                "KEEPOUT|0|0|50800|0|600",  # another width
                "KEEPOUT|2|0|50800|0|500",  # 2 um = 787 units off (tolerance 100): a new one
            ]
        )
        self.assertEqual((result.placed, result.keepouts, result.problems), (2, 3, 3))
        self.assertIn("placed and locked: R1 TOP 90 deg", result.log)
        self.assertIn("placed: R2  0 deg", result.log)  # like the script: empty side, two blanks
        self.assertIn("missing in PcbDoc: R9", result.log)
        self.assertIn("unknown line: MOVE|R1", result.log)
        self.assertIn("keep-out already there: KEEPOUT|50800|0|0|0|500", result.log)
        self.assertEqual(result.log[-1], "Done: 2 components placed, 3 keep-out tracks.")
        doc = self.reopen(session)
        o = (round(ORIGIN_MIL[0] * IU), round(ORIGIN_MIL[1] * IU))
        r1 = doc.components[0].raw_record
        self.assertEqual(
            (r1["X"], r1["Y"], r1["LOCKED"]),
            (mil_text(o[0] + um_to_iu(12700)), mil_text(o[1] + um_to_iu(25400)), "TRUE"),
        )
        self.assertEqual(doc.components[1].raw_record["LAYER"], "BOTTOM")
        keepouts = [t for t in doc.tracks if int(t.layer) == int(am.PcbLayer.KEEPOUT)]
        self.assertEqual(len(keepouts), 3)

    def test_side_and_fest_in_any_case(self) -> None:
        session = PcbSession.open(self.pcb)
        result = Placer(session).apply(["PLACE|R1|12700|25400|0|bottom|fest"])
        self.assertEqual(result.problems, 0, result.log)
        record = session.doc.components[0].raw_record
        self.assertEqual((record["LAYER"], record["LOCKED"]), ("BOTTOM", "TRUE"))

    def test_unlock_without_fest(self) -> None:
        session = PcbSession.open(self.pcb)
        session.doc.components[0].raw_record["LOCKED"] = "TRUE"
        result = Placer(session).apply(["PLACE|R1|12700|25400|0|TOP"])
        self.assertEqual(result.problems, 0)
        self.assertEqual(session.doc.components[0].raw_record["LOCKED"], "FALSE")


class CommandTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.pcb = self.folder / "board.PcbDoc"
        make_board(self.pcb)
        self.job = self.folder / "placement.txt"
        time.sleep(0.02)
        self.job.write_text("PLACE|R1|12700|25400|90|BOTTOM|FEST\r\n", encoding="utf-8")
        patcher = mock.patch.object(guard, "altium_running", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_in_place_with_log_before_pcb(self) -> None:
        code, out, err = run_cfx("pcb", "place", str(self.job))
        self.assertEqual(code, 0, err)
        log = self.job.with_suffix(".log")
        lines = log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], "placed and locked: R1 BOTTOM 90 deg")
        self.assertIn("visible designator or comment", lines[1])  # R1 shows its designator
        self.assertEqual(lines[-1], "Done: 1 components placed, 0 keep-out tracks.")
        self.assertGreaterEqual(self.pcb.stat().st_mtime, log.stat().st_mtime)
        self.assertEqual(
            am.AltiumPcbDoc.from_file(self.pcb).components[0].raw_record["LAYER"], "BOTTOM"
        )
        self.assertIn("Ratsnest", out)

    def test_out_folder_leaves_source(self) -> None:
        before = self.pcb.read_bytes()
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        out = Path(elsewhere.name) / "copy"
        code, _, err = run_cfx("pcb", "place", str(self.job), "--out", str(out))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.pcb.read_bytes(), before)
        self.assertTrue((out / "board.PcbDoc").is_file() and (out / "placement.log").is_file())

    def test_input_checks(self) -> None:
        os.utime(self.job, (time.time() - 3600,) * 2)
        code, _, err = run_cfx("pcb", "place", str(self.job))
        self.assertEqual(code, 2)
        self.assertIn("older than", err)
        empty = self.folder / "notes.txt"
        empty.write_text("# nothing here\n", encoding="utf-8")
        code, _, err = run_cfx("pcb", "place", str(empty))
        self.assertEqual(code, 2)
        self.assertIn("no PLACE or KEEPOUT line", err)
        other = self.folder / "other"
        other.mkdir()
        moved = other / "placement.txt"
        moved.write_text("PLACE|R1|0|0|0|TOP\n", encoding="utf-8")
        code, _, err = run_cfx("pcb", "place", str(moved), "--pcb", str(self.pcb))
        self.assertEqual(code, 2)
        self.assertIn("not in the folder", err)
        code, _, err = run_cfx("pcb", "place", str(moved), "--pcb", str(self.pcb), "--force")
        self.assertEqual(code, 0, err)
        self.assertTrue((other / "placement.log").is_file())
        as_log = self.folder / "placement.log"  # a job named *.log would be its own log
        as_log.write_text("PLACE|R1|0|0|0|TOP\n", encoding="utf-8")
        code, _, err = run_cfx("pcb", "place", str(as_log), "--force")
        self.assertEqual(code, 2)
        self.assertIn("would replace", err)

    def test_line_problems_give_exit_1(self) -> None:
        self.job.write_text("PLACE|R1|0|0|0|TOP\nPLACE|NOPE|0|0|0|TOP\n", encoding="utf-8")
        code, _, _ = run_cfx("pcb", "place", str(self.job))
        self.assertEqual(code, 1)
        self.assertIn("missing in PcbDoc: NOPE", self.job.with_suffix(".log").read_text("utf-8"))

    def test_internal_error_writes_nothing(self) -> None:
        before = self.pcb.read_bytes()
        with mock.patch.object(Placement, "_move_fills", side_effect=KeyError("boom")):
            code, _, err = run_cfx("pcb", "place", str(self.job))
        self.assertEqual(code, 4)
        self.assertIn("internal error, nothing written", err)
        self.assertIn("while placing R1", err)
        self.assertEqual(self.pcb.read_bytes(), before)
        self.assertFalse(self.job.with_suffix(".log").exists())

    def test_altium_running_refuses(self) -> None:
        with mock.patch.object(guard, "altium_running", return_value=True):
            before = self.pcb.read_bytes()
            code, _, err = run_cfx("pcb", "place", str(self.job))
        self.assertEqual(code, 3, err)
        self.assertEqual(self.pcb.read_bytes(), before)
        self.assertFalse(self.job.with_suffix(".log").exists())


TESTDATA = os.environ.get("CFX_TESTDATA")


def history(project: Path, number: int, folder: Path, board: str = "DA08_CPU") -> Path:
    """Extract version ``number`` of a PcbDoc from the project's Altium History folder."""
    base = project / "History" / f"{board}.~({number}).PcbDoc"
    archive = base.with_name(base.name + ".Zip")
    archive = archive if archive.exists() else base
    with zipfile.ZipFile(archive) as z:
        (name,) = [n for n in z.namelist() if n.lower().endswith(".pcbdoc")]
        target = folder / f"{project.name}_{number}.PcbDoc"
        target.write_bytes(z.read(name))
    return target


def job_text(root: Path, job: str) -> str:
    """A job file at a commit of the DA08_CPU repository."""
    text = subprocess.run(
        ["git", "show", job], cwd=root / "DA08_CPU", capture_output=True, check=True
    ).stdout
    try:
        return text.decode("utf-8")
    except UnicodeDecodeError:  # older jobs were written in Windows-1252
        return text.decode("cp1252")


def geometry(doc: am.AltiumPcbDoc, index: int, turned: bool) -> dict[str, list]:
    """Children of a component as compared with Altium, every stored field that the placement
    sets: free texts by snap point; designator and comment by layer and mirror, and by position
    too where Altium does not re-position them (hidden, or the part not turned)."""
    found: dict[str, list] = defaultdict(list)
    record = doc.components[index].raw_record
    for p in of(doc, "pads", index):
        found["pads"].append((p.x, p.y, round(p.rotation, 3), int(p.layer), p.layer_v7_save_id))
    for t in of(doc, "tracks", index):
        found["tracks"].append(
            (t.start_x, t.start_y, t.end_x, t.end_y, int(t.layer), t.v7_layer_id)
        )
    for a in of(doc, "arcs", index):
        found["arcs"].append(
            (
                a.center_x,
                a.center_y,
                round(a.start_angle, 3),
                round(a.end_angle, 3),
                int(a.layer),
                a.v7_layer_id,
            )
        )
    for f in of(doc, "fills", index):
        found["fills"].append(
            (
                f.pos1_x,
                f.pos1_y,
                f.pos2_x,
                f.pos2_y,
                round(f.rotation, 3),
                int(f.layer),
                f.v7_layer_id,
            )
        )
    for v in of(doc, "vias", index):
        found["vias"].append((v.x, v.y, int(v.layer_start), int(v.layer_end)))
    for family in ("regions", "shapebased_regions"):
        for r in of(doc, family, index):
            found[family].append(
                (
                    int(r.layer),
                    r.v7_layer,
                    vertices(r.outline_vertices),
                    tuple(vertices(h) for h in r.hole_vertices or []),
                )
            )
    for t in of(doc, "texts", index):
        if t.is_designator or t.is_comment:
            hidden = record.get("NAMEON" if t.is_designator else "COMMENTON") != "TRUE"
            where = (t.x, t.y) if hidden or not turned else ()
            found["own texts"].append(
                (t.is_designator, int(t.layer), t.is_mirrored, t.barcode_layer_v7, *where)
            )
        else:
            found["texts"].append(
                (
                    t.snap_point_x,
                    t.snap_point_y,
                    round(t.rotation, 3),
                    t.is_mirrored,
                    int(t.layer),
                    t.barcode_layer_v7,
                )
            )
    for family in ("component_bodies", "shapebased_component_bodies"):
        for b in of(doc, family, index):
            found[family].append(
                (
                    b.model_2d_x,
                    b.model_2d_y,
                    round(b.model_3d_rotz, 3),
                    int(b.body_projection),
                    round(b.texture_rotation, 3),
                    int(b.layer),
                    b.v7_layer,
                    vertices(b.outline),
                )
            )
    return {k: sorted(v, key=repr) for k, v in found.items()}


def stream(path: Path, name: str) -> bytes:
    """One stream of a saved PcbDoc, as stored."""
    ole = AltiumOleFile(str(path))
    try:
        return ole.openstream(name)
    finally:
        ole.close()


def model_keys(doc: am.AltiumPcbDoc) -> list[tuple]:
    """The embedded model list in its stored order: (id, ROTX, ROTY, ROTZ, DZ) per entry."""
    doc._ensure_authoring_builder()
    return [
        (
            str(s.model.id).upper(),
            float(s.model.rotation_x),
            float(s.model.rotation_y),
            float(s.model.rotation_z),
            float(s.model.z_offset),
        )
        for s in doc._authoring_builder._embedded_models
    ]


def first_use(doc: am.AltiumPcbDoc) -> list[tuple]:
    """The model list Altium derives from ComponentBodies6: one entry per key, first use."""
    doc._ensure_authoring_builder()
    embedded = {str(s.model.id).upper() for s in doc._authoring_builder._embedded_models}
    keys: list[tuple] = []
    for b in doc.component_bodies:
        key = (
            str(b.model_id).upper(),
            float(b.model_3d_rotx),
            float(b.model_3d_roty),
            float(b.model_3d_rotz),
            float(round(b.model_3d_dz)),
        )
        if key[0] in embedded and key not in keys:
            keys.append(key)
    return keys


def translate(line: str) -> str:
    """A PlaceOnPcb.pas log line (German) in cfx's words."""
    for german, english in (
        ("gesetzt und gesperrt:", "placed and locked:"),
        ("gesetzt:", "placed:"),
        (" Grad", " deg"),
        ("Keepout schon da:", "keep-out already there:"),
        ("Keepout gesetzt:", "keep-out placed:"),
        ("fehlt im PcbDoc:", "missing in PcbDoc:"),
    ):
        line = line.replace(german, english)
    m = re.match(r"Fertig: (\d+) Bauteile gesetzt, (\d+) Keepout-Bahnen\.", line)
    return f"Done: {m[1]} components placed, {m[2]} keep-out tracks." if m else line


def mech_layer(primitive) -> int | None:
    """The mechanical layer number of a child by its v7 id or V7_LAYER text, else None."""
    if isinstance(primitive, am.AltiumPcbComponentBody):
        token = primitive.v7_layer.upper()
        return int(token[10:]) if token.startswith("MECHANICAL") else None
    v7 = (
        getattr(primitive, "layer_v7_save_id", None)
        or getattr(primitive, "v7_layer_id", None)
        or getattr(primitive, "barcode_layer_v7", None)
    )
    if isinstance(v7, int) and 0x01020001 <= v7 <= 0x01020020:
        return v7 - 0x01020000
    return None


@unittest.skipUnless(TESTDATA, "CFX_TESTDATA not set")
class AltiumHistoryTest(unittest.TestCase):
    """Replay PlaceOnPcb runs and compare with what Altium saved (research/m1a.md)."""

    RUNS = (  # project, job at a DA08_CPU git commit, history before, after, parts placed by hand
        ("DA08_CPU", "7dfc00a:feste_teile.txt", 5, 6, ()),  # P1 flip to BOTTOM, lock
        ("DA08_CPU", "6aaf5b7:placement.txt", 12, 13, ("D301",)),  # P4 4 keep-out tracks
        ("DA08_CPU", "1d5fb7f:feste_teile.txt", 24, 25, ()),  # P7 locked parts on the bottom
        ("DA08_CPU", "a944c04:placement.txt", 32, 33, ()),  # P11 unlock without FEST
        ("DA08_CPU", "0d11820:placement.txt", 33, 34, ()),  # P12 19 moved, 3 rotated
        ("DA08_CPU_Probe", "1d5fb7f:feste_teile.txt", 4, 5, ()),  # P13 flip from off the board
        ("DA08_CPU_Probe", "0d11820:placement.txt", 5, 6, ()),  # P14 64 moved, classes
    )

    def setUp(self) -> None:
        self.root = Path(TESTDATA)
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_runs_match_altium(self) -> None:
        for project, job, before, after, by_hand in self.RUNS:
            with self.subTest(project=project, job=job):
                session = PcbSession.open(history(self.root / project, before, self.folder))
                result = Placer(session).apply(job_text(self.root, job).splitlines())
                self.assertEqual(result.problems, 0, result.log)
                ours = self.folder / "ours.PcbDoc"
                session.save(ours)
                mine = am.AltiumPcbDoc.from_file(ours)
                theirs = history(self.root / project, after, self.folder)
                altium = am.AltiumPcbDoc.from_file(theirs)
                start = am.AltiumPcbDoc.from_file(history(self.root / project, before, self.folder))
                for i, (m, a, s) in enumerate(
                    zip(mine.components, altium.components, start.components, strict=True)
                ):
                    if a.designator in by_hand:
                        continue
                    pm, pa, ps = pose_of(m), pose_of(a), pose_of(s)
                    self.assertTrue(pm.same_place(pa), (a.designator, pm, pa))
                    self.assertEqual(m.raw_record["LOCKED"], a.raw_record["LOCKED"], a.designator)
                    turned = (ps.rotation, ps.bottom) != (pa.rotation, pa.bottom)
                    gm, ga = geometry(mine, i, turned), geometry(altium, i, turned)
                    self.assertEqual(gm.keys(), ga.keys(), a.designator)
                    for family in gm:
                        self.assertEqual(gm[family], ga[family], (a.designator, family))

                def keepouts(doc: am.AltiumPcbDoc) -> list[tuple]:
                    return sorted(
                        (t.start_x, t.start_y, t.end_x, t.end_y, t.width)
                        for t in doc.tracks
                        if int(t.layer) == int(am.PcbLayer.KEEPOUT) and t.component_index is None
                    )

                self.assertEqual(keepouts(mine), keepouts(altium))
                self.assertEqual(built_in_classes(mine), built_in_classes(altium))
                self.assertEqual(stream(ours, "Classes6/Data"), stream(theirs, "Classes6/Data"))
                # the same entries as Altium; the order follows ComponentBodies6, which Altium
                # re-orders when parts move by a rule the history does not show
                self.assertEqual(sorted(model_keys(mine)), sorted(model_keys(altium)))
                self.assertEqual(model_keys(mine), first_use(mine))
                self.assertEqual(model_keys(altium), first_use(altium))  # the rule itself

    def test_logs_match_placeonpcb(self) -> None:
        """Our log against PlaceOnPcb.pas's own log, while those files are still the ones of
        the runs (an Altium run later replaces them; the case is then skipped)."""
        cases = (  # project, job, history before, log, time of the run
            ("DA08_CPU", "0d11820:placement.txt", 33, "placement.log", "2026-12-04 18:11"),
            ("DA08_CPU", "1d5fb7f:feste_teile.txt", 24, "feste_teile.log", "2026-12-04 06:55"),
        )
        for project, job, before, log, when in cases:
            with self.subTest(log=log):
                path = self.root / project / log
                if time.strftime("%Y-%m-%d %H:%M", time.localtime(path.stat().st_mtime)) != when:
                    self.skipTest(f"{log} is no longer the log of {job}")
                session = PcbSession.open(history(self.root / project, before, self.folder))
                ours = Placer(session).apply(job_text(self.root, job).splitlines()).log
                ours = [line for line in ours if not line.startswith("visible designator")]
                theirs = [
                    translate(line)
                    for line in path.read_bytes().decode("cp1252").splitlines()
                    if line.strip()
                ]
                self.assertEqual(ours, theirs)

    def test_flip_and_back_in_one_run_keeps_the_classes(self) -> None:
        source = history(self.root / "DA08_CPU", 33, self.folder)
        session = PcbSession.open(source)
        ox, oy = session.origin

        def um(iu: int, origin: int) -> int:
            return round((iu - origin) * 25.4 / IU)

        lines = []
        for name, side_there, dx in (("C202", "BOTTOM", 0), ("C201", "", 200000)):
            p = pose_of(session.doc.components[Placement(session).find(name)])
            side = "BOTTOM" if p.bottom else "TOP"
            x, y, r = um(p.x, ox), um(p.y, oy), int(p.rotation)
            lines += [
                f"PLACE|{name}|{x + dx}|{y}|{r}|{side_there}",
                f"PLACE|{name}|{x}|{y}|{r}|{side}",
            ]
        result = Placer(session).apply(lines)
        self.assertEqual(result.problems, 0, result.log)
        ours = self.folder / "ours.PcbDoc"
        session.save(ours)
        self.assertEqual(stream(ours, "Classes6/Data"), stream(source, "Classes6/Data"))

    def test_mechanical_pairs(self) -> None:
        """Flip parts with children on paired mechanical layers (7-23, 8-21, 9-20) and back."""
        source = self.root / "DA08_CPU" / "DA08_CPU.PcbDoc"
        session = PcbSession.open(source)
        placement = Placement(session)
        names = [n for n in ("D400", "J400", "U400", "F100") if placement.find(n) is not None]
        if not names:
            self.skipTest("the parts are no longer on DA08_CPU")
        indexes = {placement.find(n) for n in names}
        pairs = {a - MECH_V7: b - MECH_V7 for a, b in placement.v7_map.items() if a > MECH_V7}
        pairs = {a: b for a, b in pairs.items() if 1 <= a <= 32 and 1 <= b <= 32}

        def mech_children(doc: am.AltiumPcbDoc) -> list[tuple]:
            return [
                (type(p).__name__, mech_layer(p), int(p.layer))
                for p in doc.pads + doc.tracks + doc.arcs + doc.texts + doc.component_bodies
                if p.component_index in indexes and mech_layer(p) is not None
            ]

        original = am.AltiumPcbDoc.from_file(source)
        start = {n: pose_of(session.doc.components[placement.find(n)]) for n in names}
        before = {n: children(original, n, full=True) for n in names}
        old = mech_children(original)
        self.assertGreater(len([1 for _, n, _ in old if n in pairs]), 10)
        for n, p in start.items():
            target = Pose(p.x, p.y, (p.rotation + 90) % 360, True)
            placement.set_pose(placement.find(n), target, False)
        placement.finish()
        flipped = self.folder / "flipped.PcbDoc"
        session.save(flipped)
        new = mech_children(am.AltiumPcbDoc.from_file(flipped))
        self.assertEqual(len(new), len(old))
        for (kind, n, _), (kind2, m, byte) in zip(old, new, strict=True):
            self.assertEqual((kind2, m), (kind, pairs.get(n, n)))  # moved to its pair
            self.assertEqual(byte, 56 + m if m <= 16 else 72, (kind, m))  # Altium's byte
        session = PcbSession.open(flipped)
        placement = Placement(session)
        for n, p in start.items():
            placement.set_pose(placement.find(n), p, False)
        placement.finish()
        back = self.folder / "back.PcbDoc"
        session.save(back)
        doc = am.AltiumPcbDoc.from_file(back)
        for n in names:
            self.assertEqual(children(doc, n, full=True), before[n], n)

    def test_region_flip_like_altium(self) -> None:
        """The logo N1 that Altium flipped by hand (DA08_PowerSupply ~(21) -> ~(22))."""
        project = self.root / "DA08_PowerSupply"
        session = PcbSession.open(history(project, 21, self.folder, "DA08_PowerSupply"))
        altium = am.AltiumPcbDoc.from_file(history(project, 22, self.folder, "DA08_PowerSupply"))
        placement = Placement(session)
        i = placement.find("N1")
        ia = next(k for k, c in enumerate(altium.components) if c.designator == "N1")
        placement.set_pose(i, pose_of(altium.components[ia]), False)
        placement.finish()
        ours = self.folder / "ours.PcbDoc"
        session.save(ours)
        mine = am.AltiumPcbDoc.from_file(ours)

        def arcs(region) -> list[tuple]:
            return [
                (
                    v.x,
                    v.y,
                    v.is_round,
                    v.center_x,
                    v.center_y,
                    v.radius,
                    v.start_angle,
                    v.end_angle,
                )
                for v in region.outline_vertices
            ]

        for family in ("shapebased_regions", "regions"):

            def by_size(regions: list) -> list:
                return sorted(regions, key=lambda r: len(r.outline_vertices))

            ours_r, alt_r = by_size(of(mine, family, i)), by_size(of(altium, family, ia))
            self.assertEqual(len(ours_r), 6)
            for o, a in zip(ours_r, alt_r, strict=True):
                self.assertEqual((int(o.layer), o.v7_layer), (int(a.layer), a.v7_layer))
                if family == "shapebased_regions":  # exact, arcs included
                    self.assertEqual(arcs(o), arcs(a))
                else:  # Altium flattens this copy anew from the shape: compare as outlines
                    ours_p = Polygon(vertices(o.outline_vertices)).buffer(0)
                    alt_p = Polygon(vertices(a.outline_vertices)).buffer(0)
                    self.assertLessEqual(ours_p.hausdorff_distance(alt_p), 3)  # 0.08 um


if __name__ == "__main__":
    unittest.main()

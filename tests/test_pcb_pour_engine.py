"""Tests for the pour engine (copperfox.pcb.pour.engine).

The unit tests build small boards with altium-monkey and stand-in rules, so no design data
is needed. The acceptance tests pour every regular polygon of reference states of a real
board with its own saved definition and compare with the copper Altium saved; they need
CFX_TESTDATA (the DA08 electronics folder) and are skipped without it. Expectations are
computed from the reference files at test time; nothing from them is stored here.

The acceptance clearance check is independent of the engine's obstacle shapes: it builds
the true shape of every foreign copper object (exact circles and round caps with a fine
buffer, rectangles for rectangular pads) and measures the distance to the poured copper.
"""

from __future__ import annotations

import math
import os
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import altium_monkey as am
import shapely
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from copperfox.pcb.pour import shapes
from copperfox.pcb.pour.engine import (
    PolygonSpec,
    PourError,
    PourResult,
    _polygon_outline,
    pour,
    remove_necks,
)
from copperfox.pcb.pour.rules import PourRules, RuleError, RuleObject

MIL = 10000
GND, VCC = 0, 1


# synthetic boards ---------------------------------------------------------------------------


def rule(kind: str, name: str, priority: int, s1: str = "All", s2: str = "All", **extra):
    """A stand-in rule record with the attributes altium-monkey's rules have."""
    values = dict(
        rule_kind=kind,
        name=name,
        priority=priority,
        enabled=True,
        net_scope="DifferentNets",
        layer_kind="SameLayer",
        scope1_expression=s1,
        scope2_expression=s2,
        gap="",
        generic_clearance="",
        object_clearance_pairs=[],
        connect_settings={},
        minimum_width="",
    )
    values.update(extra)
    return SimpleNamespace(**values)


def relief(style: str = "Relief", entries: str = "4", angle: str = "90 Angle"):
    """PolygonConnect settings: relief 10 mil air gap, 10 mil conductor, 4 entries at 90."""
    return SimpleNamespace(
        connect_style=style,
        air_gap_width="10mil",
        relief_air_gap="",
        relief_conductor_width="10mil",
        relief_entries=entries,
        relief_angle=angle,
    )


def make_rules(
    doc,
    clearance: str | None = "10mil",
    style: str = "Relief",
    outline: str | None = None,
    entries: str = "4",
    angle: str = "90 Angle",
    width: str | None = None,
):
    """PourRules for a synthetic two-layer board (``width``: a Width rule's minimum)."""
    rules = []
    if clearance:
        rules.append(rule("Clearance", "Clearance", 1, gap=clearance))
    rules.append(
        rule(
            "PolygonConnect",
            "PolygonConnect",
            1,
            net_scope="AnyNet",
            connect_settings={"DEFAULT": relief(style, entries, angle)},
        )
    )
    if width:
        rules.append(rule("Width", "Width", 1, minimum_width=width))
    if outline:
        rules.append(rule("BoardOutlineClearance", "Outline", 1, gap=outline))
    names = {"Top Layer": {1}, "Bottom Layer": {32}}
    return PourRules(rules, [str(n.name) for n in doc.nets], {}, names, {}, {1, 32}, set())


def make_board():
    """A 2000 x 1000 mil board with nets GND (0) and VCC (1)."""
    doc = am.AltiumPcbDoc()
    doc.set_outline_rectangle_mils(0, 0, 2000, 1000)
    doc.add_net("GND")
    doc.add_net("VCC")
    return doc


def spec_for(doc, **changes) -> PolygonSpec:
    """A GndFlaechen polygon on Top over the whole board."""
    spec = PolygonSpec.for_new("GND_TOP", 1, GND, None, doc)
    for key, value in changes.items():
        setattr(spec, key, value)
    return spec


def copper(result: PourResult):
    """Union of the poured pieces."""
    return unary_union(result.pieces)


def track_box(doc, x0, y0, x1, y1, net="VCC", width=10):
    """Four tracks forming a closed rectangle (mil)."""
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    for a, b in zip(corners, corners[1:] + corners[:1], strict=True):
        doc.add_track(a, b, width_mils=width, layer="Top Layer", net=net)


class SpecTest(unittest.TestCase):
    """PolygonSpec construction."""

    def test_for_new_defaults(self):
        """E24 point 3 defaults; the outline is the board outline."""
        doc = make_board()
        spec = PolygonSpec.for_new("GND_TOP", 1, GND, None, doc)
        self.assertEqual(spec.arc_resolution, 5000)
        self.assertEqual(spec.neck_width, 50000)
        self.assertEqual(spec.area_threshold, 2.5e11)
        self.assertTrue(spec.remove_necks and spec.remove_islands and spec.remove_dead)
        self.assertTrue(spec.pour_over_same_net)
        self.assertFalse(spec.optimal_void_rotation)
        self.assertTrue(spec.outline.equals(box(0, 0, 2000 * MIL, 1000 * MIL)))

    def test_outline_with_arc_vertex(self):
        """Polygons6 vertices with KIND 1 become a circumscribed arc."""

        def vertex(x, y, kind=0, cx=0.0, cy=0.0, r=0.0, sa=0.0, ea=0.0):
            """A stand-in polygon vertex (mil)."""
            return SimpleNamespace(
                x_mils=x, y_mils=y, kind=kind, center_x_mils=cx, center_y_mils=cy,
                radius_mils=r, start_angle=sa, end_angle=ea,
            )  # fmt: skip

        vertices = [
            vertex(0, 0),
            vertex(400, 0),
            vertex(400, 300, 1, 300, 300, 100, 0, 90),
            vertex(300, 400),
            vertex(0, 400),
        ]
        outline = _polygon_outline(vertices, 5000)
        true = box(0, 0, 400 * MIL, 400 * MIL).difference(
            box(300 * MIL, 300 * MIL, 400 * MIL, 400 * MIL)
        )
        true = true.union(Point(300 * MIL, 300 * MIL).buffer(100 * MIL - 1, quad_segs=256))
        self.assertTrue(outline.contains(true.buffer(-1)))
        self.assertLess(outline.area - true.area, 100 * MIL * 5000 * 2)

    @staticmethod
    def saved_polygon(**changes):
        """A stand-in for altium-monkey's polygon (a Polygons6 record) on Top."""

        def vertex(x, y):
            """A straight outline vertex (mil)."""
            return SimpleNamespace(
                x_mils=x, y_mils=y, kind=0, center_x_mils=0.0, center_y_mils=0.0,
                radius_mils=0.0, start_angle=0.0, end_angle=0.0,
            )  # fmt: skip

        values = dict(
            _raw_record={},
            layer_ref=SimpleNamespace(legacy_layer=1),
            arc_resolution_mils=0.5,
            outline=[vertex(0, 0), vertex(400, 0), vertex(400, 400), vertex(0, 400)],
            neck_width_threshold_mils=5.0,
            name="GND_TOP",
            net=GND,
            remove_necks=True,
            remove_islands_by_area=True,
            area_threshold=2.5e11,
            remove_dead=True,
            pour_over=True,
            pour_over_style=1,
            hatch_style="Solid",
        )
        values.update(changes)
        return SimpleNamespace(**values)

    def test_from_polygon_pour_over_styles(self):
        """Pour Over Same Net only with POUROVER TRUE and POUROVERSTYLE 1 (mutation F9)."""
        doc = make_board()
        rules = make_rules(doc)
        cases = [((True, 1), True), ((True, 2), False), ((False, 1), False), ((False, 2), False)]
        for (pour_over, style), expected in cases:
            polygon = self.saved_polygon(pour_over=pour_over, pour_over_style=style)
            spec = PolygonSpec.from_polygon(polygon, 0, doc, rules)
            self.assertEqual(spec.pour_over_same_net, expected, (pour_over, style))

    def test_from_polygon_neck_width_from_rule(self):
        """NECKWIDTHFROMRULE TRUE takes the Width rule's minimum, else a note (mutation F9)."""
        doc = make_board()
        from_rule = self.saved_polygon(_raw_record={"NECKWIDTHFROMRULE": "TRUE"})
        spec = PolygonSpec.from_polygon(from_rule, 0, doc, make_rules(doc, width="8mil"))
        self.assertEqual(spec.neck_width, 8 * MIL)
        self.assertEqual(spec.notes, [])
        spec = PolygonSpec.from_polygon(from_rule, 0, doc, make_rules(doc))
        self.assertEqual(spec.neck_width, 5 * MIL)
        self.assertTrue(any("no width rule applies" in note for note in spec.notes))
        plain = self.saved_polygon(_raw_record={"NECKWIDTHFROMRULE": "FALSE"})
        spec = PolygonSpec.from_polygon(plain, 0, doc, make_rules(doc, width="8mil"))
        self.assertEqual(spec.neck_width, 5 * MIL)


class ClearanceTest(unittest.TestCase):
    """Foreign objects are cleared at the resolved gap."""

    def test_foreign_track(self):
        """The pour keeps 10 mil from a VCC track (true shape, round caps)."""
        doc = make_board()
        doc.add_track((300, 300), (1700, 600), width_mils=12, layer="Top Layer", net="VCC")
        doc.add_via(position_mils=(100, 100), diameter_mils=30, hole_size_mils=15, net="GND")
        result = pour(doc, spec_for(doc), make_rules(doc))
        true = LineString([(300 * MIL, 300 * MIL), (1700 * MIL, 600 * MIL)]).buffer(
            6 * MIL, quad_segs=64
        )
        self.assertGreaterEqual(copper(result).distance(true), 10 * MIL - 100)
        self.assertLess(copper(result).distance(true), 10 * MIL + 6000)

    def test_foreign_via_and_pad(self):
        """Foreign via (circle) and rotated rectangular pad (rectangle) are cleared."""
        doc = make_board()
        doc.add_via(position_mils=(500, 500), diameter_mils=24, hole_size_mils=12, net="VCC")
        doc.add_pad(
            designator="1", position_mils=(1200, 500), width_mils=60, height_mils=30,
            rotation_degrees=30.0, net="VCC",
        )  # fmt: skip
        doc.add_via(position_mils=(100, 100), diameter_mils=30, hole_size_mils=15, net="GND")
        result = pour(doc, spec_for(doc), make_rules(doc))
        via = Point(500 * MIL, 500 * MIL).buffer(12 * MIL, quad_segs=64)
        pad = affinity.rotate(box(-30 * MIL, -15 * MIL, 30 * MIL, 15 * MIL), 30.0, origin=(0, 0))
        pad = affinity.translate(pad, 1200 * MIL, 500 * MIL)
        self.assertGreaterEqual(copper(result).distance(via), 10 * MIL - 100)
        self.assertGreaterEqual(copper(result).distance(pad), 10 * MIL - 100)

    def test_via_diameter_per_layer(self):
        """A via with a per-layer stack is cleared at the diameter of the poured layer."""
        doc = make_board()
        via = doc.add_via(position_mils=(1000, 500), diameter_mils=24, hole_size_mils=12, net="VCC")
        via.diameter_by_layer = [60 * MIL] + [24 * MIL] * 30 + [40 * MIL]  # Top 60, Bottom 40
        doc.add_via(position_mils=(100, 100), diameter_mils=30, hole_size_mils=15, net="GND")
        centre = Point(1000 * MIL, 500 * MIL)
        top = copper(pour(doc, spec_for(doc), make_rules(doc)))
        self.assertGreaterEqual(top.distance(centre), (30 + 10) * MIL - 100)
        self.assertLess(top.distance(centre), (30 + 10 + 1) * MIL)
        spec = PolygonSpec.for_new("GND_BOTTOM", 32, GND, None, doc)
        bottom = copper(pour(doc, spec, make_rules(doc)))
        self.assertGreaterEqual(bottom.distance(centre), (20 + 10) * MIL - 100)
        self.assertLess(bottom.distance(centre), (20 + 10 + 1) * MIL)

    def test_no_clearance_rule_raises(self):
        """A foreign object without an applicable clearance rule: RuleError."""
        doc = make_board()
        doc.add_track((300, 300), (1700, 600), width_mils=12, layer="Top Layer", net="VCC")
        with self.assertRaises(RuleError):
            pour(doc, spec_for(doc), make_rules(doc, clearance=None))


class ReliefTest(unittest.TestCase):
    """PolygonConnect treatment of same-net vias and pads."""

    def annulus_parts(self, result, cx, cy, inner, outer) -> int:
        """Number of copper parts in the ring between two radii (mil) around (cx, cy)."""
        ring = (
            Point(cx * MIL, cy * MIL)
            .buffer(outer * MIL, quad_segs=64)
            .difference(Point(cx * MIL, cy * MIL).buffer(inner * MIL, quad_segs=64))
        )
        return len(
            [p for p in shapes.polygons_of(copper(result).intersection(ring)) if p.area > 1e6]
        )

    def test_via_relief_four_spokes(self):
        """A GND via in open copper gets four spokes across the 10 mil air gap."""
        doc = make_board()
        doc.add_via(position_mils=(1000, 500), diameter_mils=30, hole_size_mils=15, net="GND")
        result = pour(doc, spec_for(doc), make_rules(doc))
        self.assertEqual(result.spokes, 4)
        self.assertEqual(self.annulus_parts(result, 1000, 500, 17, 23), 4)
        self.assertEqual(len(result.pieces), 1)

    def test_blocked_spoke_dropped(self):
        """A foreign track whose clearance crosses one spoke drops that spoke only."""
        doc = make_board()
        doc.add_via(position_mils=(1000, 500), diameter_mils=30, hole_size_mils=15, net="GND")
        doc.add_track((1040, 400), (1040, 600), width_mils=8, layer="Top Layer", net="VCC")
        result = pour(doc, spec_for(doc), make_rules(doc))
        self.assertEqual(result.spokes, 3)

    def test_direct_connect(self):
        """Direct connect: no air gap, the via is covered."""
        doc = make_board()
        doc.add_via(position_mils=(1000, 500), diameter_mils=30, hole_size_mils=15, net="GND")
        result = pour(doc, spec_for(doc), make_rules(doc, style="Direct"))
        self.assertTrue(copper(result).contains(Point(1000 * MIL + 20 * MIL, 500 * MIL)))
        self.assertEqual(result.spokes, 0)

    def test_two_entries(self):
        """Two relief entries: spokes at 0 and 180 degrees only (mutation F6)."""
        doc = make_board()
        doc.add_via(position_mils=(1000, 500), diameter_mils=30, hole_size_mils=15, net="GND")
        result = pour(doc, spec_for(doc), make_rules(doc, entries="2"))
        self.assertEqual(result.spokes, 2)
        cu = copper(result)
        self.assertTrue(cu.contains(Point(1020 * MIL, 500 * MIL)))
        self.assertTrue(cu.contains(Point(980 * MIL, 500 * MIL)))
        self.assertFalse(cu.contains(Point(1000 * MIL, 520 * MIL)))
        self.assertFalse(cu.contains(Point(1000 * MIL, 480 * MIL)))

    def test_45_degree_spokes_on_a_large_square_pad(self):
        """'45 Angle' spokes of a 60 mil square pad reach past its rounded void corners."""
        doc = make_board()
        doc.add_pad(
            designator="1", position_mils=(1000, 500), width_mils=60, height_mils=60, net="GND"
        )
        result = pour(doc, spec_for(doc), make_rules(doc, angle="45 Angle"))
        self.assertEqual(result.spokes, 4)
        cu = copper(result)
        for sx, sy in ((1, 1), (-1, 1), (-1, -1), (1, -1)):  # in the air gap off each corner
            self.assertTrue(cu.contains(Point((1000 + sx * 35) * MIL, (500 + sy * 35) * MIL)))
        self.assertFalse(cu.contains(Point(1040 * MIL, 500 * MIL)))  # no spoke along the axes

    def test_direct_connect_pad_keeps_enclosed_copper(self):
        """A Direct-connect SMD pad is a connection object: enclosed copper stays alive."""
        doc = make_board()
        track_box(doc, 800, 300, 1200, 700)
        doc.add_pad(
            designator="1", position_mils=(1000, 500), width_mils=40, height_mils=40, net="GND"
        )
        result = pour(doc, spec_for(doc, remove_dead=True), make_rules(doc, style="Direct"))
        self.assertTrue(copper(result).contains(Point(1000 * MIL, 500 * MIL)))
        self.assertTrue(copper(result).contains(Point(1100 * MIL, 600 * MIL)))
        self.assertEqual(result.spokes, 0)

    def test_landing_in_another_void_dropped(self):
        """An arm whose landing reaches into another same-net void is dropped (mutation F3)."""
        doc = make_board()
        doc.add_via(position_mils=(1000, 500), diameter_mils=30, hole_size_mils=15, net="GND")
        doc.add_via(position_mils=(1026, 530), diameter_mils=30, hole_size_mils=15, net="GND")
        result = pour(doc, spec_for(doc), make_rules(doc))
        self.assertEqual(result.spokes, 4)

    def test_landing_fraction(self):
        """Less than 70 % of the landing on copper: no spoke (mutation F5, LANDING_FRACTION).

        A held-back GND track (pour-over style 2) beside the +x arm covers 30 % of its
        landing without blocking it.
        """
        doc = make_board()
        doc.add_via(position_mils=(1000, 500), diameter_mils=30, hole_size_mils=15, net="GND")
        doc.add_track((1020, 517), (1200, 517), width_mils=10, layer="Top Layer", net="GND")
        result = pour(doc, spec_for(doc, pour_over_same_net=False), make_rules(doc))
        self.assertEqual(result.spokes, 3)

    def test_landing_depth(self):
        """The landing is judged 2 mil deep (mutation F5, LANDING_DEPTH).

        A held-back GND track 1 mil past the +x void edge leaves copper at the void edge but
        not over the 2 mil landing (necks kept so the thin strip stays).
        """
        doc = make_board()
        doc.add_via(position_mils=(1000, 500), diameter_mils=30, hole_size_mils=15, net="GND")
        doc.add_track((1041, 470), (1041, 530), width_mils=10, layer="Top Layer", net="GND")
        spec = spec_for(doc, pour_over_same_net=False, remove_necks=False)
        self.assertEqual(pour(doc, spec, make_rules(doc)).spokes, 3)

    def test_block_extension(self):
        """A foreign clearance 3.5 mil past the void edge blocks the arm (fitted: 4.5 mil)."""
        for offset, spokes in ((3.5, 3), (5.5, 4)):
            doc = make_board()
            doc.add_via(position_mils=(1000, 500), diameter_mils=30, hole_size_mils=15, net="GND")
            x = 1000 + 25 + offset + 15  # void edge + offset + clearance + half track width
            doc.add_track((x, 470), (x, 530), width_mils=10, layer="Top Layer", net="VCC")
            spec = spec_for(doc, remove_necks=False)  # the thin strip in front stays
            with self.subTest(offset=offset):
                self.assertEqual(pour(doc, spec, make_rules(doc)).spokes, spokes)

    def test_rotated_pad_spokes_in_pad_frame(self):
        """Spokes of a pad rotated by 30 degrees run along the pad axes."""
        doc = make_board()
        doc.add_pad(
            designator="1", position_mils=(1000, 500), width_mils=60, height_mils=40,
            rotation_degrees=30.0, net="GND",
        )  # fmt: skip
        result = pour(doc, spec_for(doc), make_rules(doc))
        self.assertEqual(result.spokes, 4)
        along = (
            1000 * MIL + 36 * MIL * math.cos(math.radians(30)),
            500 * MIL + 36 * MIL * math.sin(math.radians(30)),
        )
        across = (1000 * MIL + 36 * MIL, 500 * MIL)
        self.assertTrue(copper(result).contains(Point(along)))
        self.assertFalse(copper(result).contains(Point(across)))


class CleanupTest(unittest.TestCase):
    """Necks, islands and dead copper."""

    def test_dead_copper_removed(self):
        """Copper enclosed by a VCC ring with no GND object inside is dead."""
        doc = make_board()
        track_box(doc, 800, 300, 1200, 700)
        doc.add_via(position_mils=(100, 100), diameter_mils=30, hole_size_mils=15, net="GND")
        result = pour(doc, spec_for(doc), make_rules(doc))
        self.assertGreaterEqual(result.dead_removed, 1)
        self.assertFalse(copper(result).contains(Point(1000 * MIL, 500 * MIL)))

    def test_piece_with_spoke_survives(self):
        """The enclosed piece survives when a GND via inside connects to it."""
        doc = make_board()
        track_box(doc, 800, 300, 1200, 700)
        doc.add_via(position_mils=(1000, 500), diameter_mils=30, hole_size_mils=15, net="GND")
        result = pour(doc, spec_for(doc), make_rules(doc))
        self.assertTrue(copper(result).contains(Point(1100 * MIL, 600 * MIL)))

    def test_island_removed_before_dead_check(self):
        """A piece below the area threshold is an island even with a via inside."""
        doc = make_board()
        track_box(doc, 950, 450, 1050, 550)  # about 70 x 70 mil of copper inside
        doc.add_via(position_mils=(1000, 500), diameter_mils=20, hole_size_mils=10, net="GND")
        result = pour(doc, spec_for(doc, area_threshold=1.0e4 * MIL * MIL), make_rules(doc))
        self.assertGreaterEqual(result.islands_removed, 1)
        self.assertFalse(copper(result).contains(Point(1030 * MIL, 530 * MIL)))

    def test_neck_split(self):
        """Two areas joined by a 3 mil strip fall apart with a 5 mil neck width."""
        doc = make_board()
        outline = (
            box(100 * MIL, 100 * MIL, 500 * MIL, 500 * MIL)
            .union(box(503 * MIL, 100 * MIL, 900 * MIL, 500 * MIL))
            .union(box(490 * MIL, 300 * MIL, 515 * MIL, 303 * MIL))
        )
        spec = spec_for(doc, outline=outline, remove_dead=False)
        result = pour(doc, spec, make_rules(doc))
        self.assertEqual(len(result.pieces), 2)
        spec = spec_for(doc, outline=outline, remove_dead=False, remove_necks=False)
        self.assertEqual(len(pour(doc, spec, make_rules(doc)).pieces), 1)

    def test_neck_cut_leaves_a_real_gap(self):
        """Regression G1: a pinched neck is cut by chords; the sides end >= w/2 apart."""
        neck = 5 * MIL
        for joint in (
            box(490 * MIL, 300 * MIL, 515 * MIL, 303 * MIL),  # 3 mil strip
            Polygon(  # two notches leave a 4 mil pinch
                [(495 * MIL, 290 * MIL), (505 * MIL, 290 * MIL), (505 * MIL, 294 * MIL),
                 (495 * MIL, 294 * MIL)]
            ),
        ):  # fmt: skip
            outline = (
                box(100 * MIL, 100 * MIL, 500 * MIL, 500 * MIL)
                .union(box(500 * MIL, 100 * MIL, 900 * MIL, 500 * MIL))
                .difference(box(495 * MIL, 100 * MIL, 505 * MIL, 290 * MIL))
                .difference(box(495 * MIL, 294 * MIL, 505 * MIL, 500 * MIL))
                .union(joint)
            )
            result, _ = remove_necks(outline, neck)
            pieces = shapes.polygons_of(result)
            self.assertEqual(len(pieces), 2)
            self.assertGreaterEqual(pieces[0].distance(pieces[1]), neck / 2 - 2)
            # mutation F1: the chords cut all copper narrower than w across the 10 mil slot
            self.assertGreaterEqual(pieces[0].distance(pieces[1]), 10 * MIL - 100)
            slot = box(495 * MIL, 100 * MIL, 505 * MIL, 500 * MIL)
            self.assertLess(result.intersection(slot).area, MIL * MIL)

    def test_smaller_piece_gives_way(self):
        """At a diagonal cut the smaller piece loses the copper; the gap is >= w/2."""
        neck = 5 * MIL
        big, small = (
            box(0, 0, 400 * MIL, 400 * MIL),
            box(398.5 * MIL, 398.5 * MIL, 498.5 * MIL, 498.5 * MIL),
        )
        result, _ = remove_necks(big.union(small), neck)
        pieces = sorted(shapes.polygons_of(result), key=lambda p: p.area)
        self.assertEqual(len(pieces), 2)
        self.assertGreaterEqual(pieces[0].distance(pieces[1]), neck / 2 - 2)
        lost_small = small.difference(big).area - pieces[0].area
        lost_big = big.area - pieces[1].area
        self.assertLess(lost_big, lost_small)

    def test_sharp_corner_cut_after_a_neck_cut(self):
        """An 88 degree corner gets a chord of length w also when a neck was cut (F4)."""
        neck = 5 * MIL
        tip = (514 * MIL, 500 * MIL)
        right = Polygon(
            [(100 * MIL, 100 * MIL), (500 * MIL, 100 * MIL), tip, (100 * MIL, 500 * MIL)]
        )
        left = box(-300 * MIL, 100 * MIL, 97 * MIL, 500 * MIL)
        strip = box(90 * MIL, 300 * MIL, 107 * MIL, 303 * MIL)  # a 3 mil neck
        result, _ = remove_necks(right.union(left).union(strip), neck)
        self.assertEqual(len(shapes.polygons_of(result)), 2)
        # along the bisector the isosceles chord of length w lies 2.59 mil from the tip
        u = (-14.0, -400.0)
        u = (u[0] / math.hypot(*u), u[1] / math.hypot(*u))
        bisector = (u[0] - 1.0, u[1])
        bisector = (bisector[0] / math.hypot(*bisector), bisector[1] / math.hypot(*bisector))
        for depth, inside in ((1.0, False), (2.4, False), (3.0, True)):
            point = Point(tip[0] + bisector[0] * depth * MIL, tip[1] + bisector[1] * depth * MIL)
            self.assertEqual(result.contains(point), inside, depth)

    def test_pinch_between_two_obstacle_corners(self):
        """Copper narrower than w between two diagonal obstacle corners is cut (code F2).

        The copper is connected around both obstacles, so the erosion does not split it;
        the pinch is still cut and its two sides end at least w/2 apart.
        """
        neck = 5 * MIL
        for g in (0.7, 2.0, 3.5):  # corner gap g * sqrt(2): 0.99, 2.83, 4.95 mil
            a = box(400 * MIL, 400 * MIL, 460 * MIL, 460 * MIL)
            s = 460 + g
            b = box(s * MIL, s * MIL, (s + 60) * MIL, (s + 60) * MIL)
            geom = box(0, 0, 1000 * MIL, 1000 * MIL).difference(a).difference(b)
            result, _ = remove_necks(geom, neck)
            c = 460 + g / 2
            upper_left = result.intersection(box((c - 20) * MIL, c * MIL, c * MIL, (c + 20) * MIL))
            lower_right = result.intersection(box(c * MIL, (c - 20) * MIL, (c + 20) * MIL, c * MIL))
            with self.subTest(g=g):
                self.assertFalse(result.contains(Point(c * MIL, c * MIL)))
                self.assertGreaterEqual(upper_left.distance(lower_right), neck / 2 - 2)
                self.assertLess(geom.area - result.area, 30 * MIL * MIL)  # a local cut only

    def test_pinch_between_a_round_void_and_a_pad_edge(self):
        """A round void 4.6 mil above a pad edge: the pinch is cut along chords of length w."""
        neck = 5 * MIL
        pad = box(400 * MIL, 300 * MIL, 500 * MIL, 400 * MIL)
        via = Point(450 * MIL, 414.6 * MIL).buffer(10 * MIL, quad_segs=16)
        geom = box(0, 0, 1000 * MIL, 1000 * MIL).difference(pad).difference(via)
        result, _ = remove_necks(geom, neck)
        self.assertFalse(result.contains(Point(450 * MIL, 402.3 * MIL)))
        left = result.intersection(box(420 * MIL, 400 * MIL, 450 * MIL, 415 * MIL))
        right = result.intersection(box(450 * MIL, 400 * MIL, 480 * MIL, 415 * MIL))
        self.assertGreaterEqual(left.distance(right), neck / 2)
        # the cut ends at the pad edge where the void is w away: |x - 450| < 3.46 mil
        self.assertTrue(result.contains(Point(446.0 * MIL, 400.2 * MIL)))
        self.assertFalse(result.contains(Point(447.5 * MIL, 400.2 * MIL)))

    def test_diagonal_pinch_is_separated(self):
        """Regression G1: two squares touching corner to corner end >= w/2 apart."""
        neck = 5 * MIL
        outline = box(0, 0, 400 * MIL, 400 * MIL).union(
            box(398 * MIL, 398 * MIL, 800 * MIL, 800 * MIL)
        )
        result, _ = remove_necks(outline, neck)
        pieces = shapes.polygons_of(result)
        self.assertEqual(len(pieces), 2)
        self.assertGreaterEqual(pieces[0].distance(pieces[1]), neck / 2 - 2)

    def test_thin_strips_and_wedges_go(self):
        """Regression G2: a strip as wide as the neck and an acute wedge are removed."""
        neck = 10 * MIL
        body = box(0, 0, 400 * MIL, 400 * MIL)
        strip = box(400 * MIL, 200 * MIL, 450 * MIL, 210 * MIL)  # exactly the neck width
        wedge = Polygon([(400 * MIL, 300 * MIL), (600 * MIL, 300 * MIL), (400 * MIL, 340 * MIL)])
        result, _ = remove_necks(body.union(strip).union(wedge), neck)
        # (the opening keeps a knob of at most w/2 at the root of the strip; known deviation)
        beyond = box(400 * MIL + neck / 2, 200 * MIL, 450 * MIL, 210 * MIL)
        self.assertLess(result.intersection(beyond).area, 1.0)
        # the 11 degree wedge stays only where it is about the neck width wide (x <= 550 mil)
        tip = box(555 * MIL, 300 * MIL, 600 * MIL, 340 * MIL)
        self.assertLess(result.intersection(tip).area, 1.0)
        # a 90 degree corner stays sharp
        self.assertTrue(result.contains(Point(399.9 * MIL, 0.1 * MIL)))
        r = 0.95 * neck / 2
        opened = result.buffer(-r, quad_segs=32).buffer(r, quad_segs=32)
        thin = [
            g
            for g in shapes.polygons_of(result.difference(opened.buffer(1)))
            if g.area > 4 * MIL * MIL and g.length / 2 > 2 * neck
        ]
        self.assertEqual(thin, [])

    def test_remove_necks_never_raises(self):
        """Neck removal of awkward geometry (touching squares, slivers) returns geometry."""
        geom = box(0, 0, 100000, 100000).union(box(100000, 100000, 200000, 200000))
        geom = geom.union(Polygon([(0, 0), (300000, 1), (300000, 0)]))
        result, notes = remove_necks(geom, 50000)
        self.assertTrue(result.is_valid)
        self.assertIsInstance(notes, list)


class SameNetTest(unittest.TestCase):
    """Pour over same net, held-back objects and other polygons."""

    def test_pour_over_same_net_style1(self):
        """Style 1: the pour covers a GND track and the track keeps copper alive."""
        doc = make_board()
        doc.add_track((300, 500), (1700, 500), width_mils=10, layer="Top Layer", net="GND")
        result = pour(doc, spec_for(doc), make_rules(doc))
        self.assertTrue(copper(result).contains(Point(1000 * MIL, 500 * MIL)))

    def test_held_back_style2(self):
        """Style 2 / POUROVER FALSE: the pour keeps the clearance from GND tracks."""
        doc = make_board()
        doc.add_track((300, 500), (1700, 500), width_mils=10, layer="Top Layer", net="GND")
        result = pour(doc, spec_for(doc, pour_over_same_net=False), make_rules(doc))
        true = LineString([(300 * MIL, 500 * MIL), (1700 * MIL, 500 * MIL)]).buffer(
            5 * MIL, quad_segs=64
        )
        self.assertGreaterEqual(copper(result).distance(true), 10 * MIL - 100)
        self.assertEqual(result.dead_removed, 0)

    def test_other_polygon_copper(self):
        """Copper of a VCC polygon poured earlier is an obstacle; GND copper connects."""
        doc = make_board()
        doc.add_via(position_mils=(100, 100), diameter_mils=30, hole_size_mils=15, net="GND")
        vcc = box(800 * MIL, 300 * MIL, 1200 * MIL, 700 * MIL)
        result = pour(doc, spec_for(doc), make_rules(doc), extra_obstacles=[(VCC, 1, vcc)])
        self.assertGreaterEqual(copper(result).distance(vcc), 10 * MIL - 100)
        # GND copper of another polygon keeps an enclosed piece alive
        track_box(doc, 1400, 300, 1800, 700)
        gnd = box(1550 * MIL, 450 * MIL, 1650 * MIL, 550 * MIL)
        spec = spec_for(doc, outline=box(0, 0, 2000 * MIL, 1000 * MIL).difference(gnd))
        result = pour(doc, spec, make_rules(doc), extra_obstacles=[(GND, 1, gnd)])
        self.assertTrue(copper(result).contains(Point(1450 * MIL, 350 * MIL)))

    def test_named_polygon_rule_on_copper_poured_earlier(self):
        """Regression F1: an InNamedPolygon rule matches copper poured earlier in the run."""
        doc = make_board()
        doc.add_via(position_mils=(100, 100), diameter_mils=30, hole_size_mils=15, net="GND")
        rules = make_rules(doc)
        named = rule("Clearance", "VccPour", 0, "InNamedPolygon('VCC_TOP')", gap="20mil")
        rules.clearance_rules.insert(0, named)
        vcc = box(800 * MIL, 300 * MIL, 1200 * MIL, 700 * MIL)
        extra = [(VCC, 1, vcc, None, "VCC_TOP")]
        result = pour(doc, spec_for(doc), rules, extra_obstacles=extra)
        self.assertGreaterEqual(copper(result).distance(vcc), 20 * MIL - 100)


class KeepOutAndEdgeTest(unittest.TestCase):
    """Keep-outs and the board edge."""

    def keepout(self, restrictions: int) -> float:
        """Poured area with a keep-out region of the given restrictions."""
        doc = make_board()
        doc.add_via(position_mils=(100, 100), diameter_mils=30, hole_size_mils=15, net="GND")
        doc.add_region(
            outline_points_mils=[(800, 300), (1200, 300), (1200, 700), (800, 700)],
            layer=am.PcbLayer.KEEPOUT, is_keepout=True, keepout_restrictions=restrictions,
        )  # fmt: skip
        result = pour(doc, spec_for(doc), make_rules(doc))
        return copper(result).intersection(box(800 * MIL, 300 * MIL, 1200 * MIL, 700 * MIL)).area

    def test_keepout_blocking_copper(self):
        """Restrictions 31 (copper included) keep the pour out of the region."""
        self.assertEqual(self.keepout(31), 0.0)

    def test_keepout_not_blocking_copper(self):
        """Restrictions 3 (via and track only) do not affect the pour."""
        self.assertGreater(self.keepout(3), 0.9 * 400 * 400 * MIL * MIL)

    def test_keepout_without_restrictions_blocks(self):
        """Restrictions 0 (none saved): the keep-out blocks everything, copper included."""
        self.assertEqual(self.keepout(0), 0.0)

    def test_keepout_flagged_copper_track(self):
        """A keep-out track on Top Layer is a keep-out, not foreign copper with a clearance."""
        for restrictions, blocked in ((3, False), (31, True)):
            doc = make_board()
            doc.add_via(position_mils=(100, 100), diameter_mils=30, hole_size_mils=15, net="GND")
            track = doc.add_track((800, 500), (1200, 500), width_mils=10, layer="Top Layer")
            track.is_keepout = True
            track.keepout_restrictions = restrictions
            cu = copper(pour(doc, spec_for(doc), make_rules(doc)))
            with self.subTest(restrictions=restrictions):
                self.assertEqual(cu.contains(Point(1000 * MIL, 500 * MIL)), not blocked)
                self.assertEqual(cu.contains(Point(1000 * MIL, 512 * MIL)), not blocked)

    def test_board_edge_note_without_rule(self):
        """Without a BoardOutlineClearance rule the pour reaches the edge and says so."""
        doc = make_board()
        doc.add_via(position_mils=(100, 100), diameter_mils=30, hole_size_mils=15, net="GND")
        result = pour(doc, spec_for(doc), make_rules(doc))
        self.assertTrue(any("reaches the board edge" in n for n in result.notes))

    def test_pour_never_leaves_the_board(self):
        """Regression G3: a polygon outline larger than the board is clipped to Board6."""
        doc = make_board()
        doc.add_via(position_mils=(100, 100), diameter_mils=30, hole_size_mils=15, net="GND")
        outline = box(-100 * MIL, -100 * MIL, 2100 * MIL, 1100 * MIL)
        result = pour(doc, spec_for(doc, outline=outline), make_rules(doc))
        board = box(0, 0, 2000 * MIL, 1000 * MIL)
        self.assertLess(copper(result).difference(board).area, 1.0)
        self.assertGreater(copper(result).area, 0.9 * board.area)

    def test_board_arc_outline_on_the_arc(self):
        """Regression G3: board outline arcs for the clip lie on the arc, not outside it."""
        arc = {"cx": 0.0, "cy": 0.0, "r": 39.37 * MIL, "sa": 0.0, "ea": 90.0}
        r = arc["r"]
        vertices = [
            (r, 0.0, arc),
            (0.0, r, None),
            (-1e6, r, None),
            (-1e6, -1e6, None),
            (r, -1e6, None),
        ]
        clip = shapes.outline_polygon(vertices, 5000, on_arc=True)
        wide = shapes.outline_polygon(vertices, 5000)
        quarter = Point(0, 0).buffer(r, quad_segs=2048).intersection(box(0, 0, r, r))
        inside = clip.intersection(box(0, 0, 2 * r, 2 * r))
        self.assertLess(inside.difference(quarter).area, 1e3)  # at most rounding outside
        # and close to the arc: chords of at most 1 IU sagitta lose about 2/3 x 1 IU x length
        self.assertLess(quarter.difference(clip).area, 1.5 * (2 / 3) * (math.pi / 2) * r)
        self.assertGreater(wide.intersection(box(0, 0, 2 * r, 2 * r)).difference(quarter).area, 1e5)

    def test_board_outline_clearance_rule(self):
        """A BoardOutlineClearance rule holds the pour back from the edge; no note."""
        doc = make_board()
        doc.add_via(position_mils=(100, 100), diameter_mils=30, hole_size_mils=15, net="GND")
        result = pour(doc, spec_for(doc), make_rules(doc, outline="8mil"))
        edge = box(0, 0, 2000 * MIL, 1000 * MIL).boundary
        self.assertGreaterEqual(copper(result).distance(edge), 8 * MIL - 100)
        self.assertFalse(any("reaches the board edge" in n for n in result.notes))


class RefusalTest(unittest.TestCase):
    """Polygons cfx does not pour."""

    def test_hatched(self):
        """A hatched polygon raises PourError."""
        doc = make_board()
        with self.assertRaises(PourError):
            pour(doc, spec_for(doc, hatch_style="90Degree"), make_rules(doc))

    def test_not_signal_layer(self):
        """A polygon on a layer that is not a signal layer raises PourError."""
        doc = make_board()
        with self.assertRaises(PourError):
            pour(doc, spec_for(doc, layer=39), make_rules(doc))


# acceptance against Altium's saved pours --------------------------------------------------

TESTDATA = os.environ.get("CFX_TESTDATA")

# (state, PcbDoc path below CFX_TESTDATA, History number or None, strict, layers whose
# piece count matched in the research and must match here)
STATES = [
    ("CPU current", "DA08_CPU/DA08_CPU.PcbDoc", None, True, {2, 3, 32}),
    ("CPU History 81", "DA08_CPU/History/DA08_CPU.~(81).PcbDoc.Zip", 81, True, set()),
    ("CPU History 86", "DA08_CPU/History/DA08_CPU.~(86).PcbDoc.Zip", 86, True, set()),
    ("CPU_Probe current", "DA08_CPU_Probe/DA08_CPU.PcbDoc", None, True, {2, 3, 32}),
    ("CPU_Probe History 61", "DA08_CPU_Probe/History/DA08_CPU.~(61).PcbDoc.Zip", 61, True, set()),
    (
        "EtherCATModul current",
        "DA08_EtherCATModul/DA08_EtherCATModul.PcbDoc",
        None,
        True,
        {1, 2, 3, 32},
    ),
    (
        "BridgeExcitation2 History 52",
        "DA08_BridgeExcitation/History/DA08_BridgeExcitation2.~(52).PcbDoc.Zip",
        52,
        True,
        set(),
    ),
    (  # hand-made style 2 polygons; known xor up to about 1.8 % (G4): numbers only
        "BridgeExcitation History 19",
        "DA08_BridgeExcitation/History/DA08_BridgeExcitation-Rev10.~(19).PcbDoc.Zip",
        19,
        False,
        set(),
    ),
    ("CPU History 1", "DA08_CPU/History/DA08_CPU.~(1).PcbDoc.Zip", 1, False, set()),
]
XOR_LIMIT = 0.6  # percent of Altium's area
GAP_TOLERANCE = 100  # IU = 0.01 mil
NECK_GAP_FRACTION = 0.5  # pieces split at a neck end at least this x the neck width apart
# Lands where cfx places more spokes than Altium, per state (measured 2026-12-16): the
# landing rule is fitted, not exact (E24, F21). A regression guard; lower it when the rule
# improves.
EXTRA_SPOKES = {
    "BridgeExcitation2 History 52": 0,
    "BridgeExcitation History 19": 9,
    "CPU current": 2,
    "CPU History 1": 2,
    "CPU History 81": 2,
    "CPU History 86": 2,
    "EtherCATModul current": 0,
    "CPU_Probe current": 9,
    "CPU_Probe History 61": 7,
}
THIN_SLACK = 1  # non-strict states: at most this many more thin parts than Altium


def thin_parts(copper, neck: float) -> int:
    """Long parts (>= 4 mil^2, longer than 2 x neck) that a round opening at 0.95 x neck removes.

    Altium's saved pours have none: copper narrower than the neck width is removed.
    """
    if copper.is_empty or neck <= 0:
        return 0
    r = 0.95 * neck / 2
    opened = copper.buffer(-r, quad_segs=32).buffer(r, quad_segs=32)
    rest = copper.difference(opened.buffer(1))
    return sum(
        1
        for part in shapely.get_parts(rest)
        if part.area >= 4 * MIL**2 and part.length / 2 >= 2 * neck
    )


def min_piece_gap(pieces: list) -> float:
    """Smallest distance between two pieces of one polygon (IU; inf for fewer than two)."""
    best = math.inf
    tree = shapely.STRtree(pieces)
    for i, piece in enumerate(pieces):
        for j in tree.query(piece, predicate="dwithin", distance=30 * MIL):
            if j > i:
                best = min(best, piece.distance(pieces[j]))
    return best


def load_state(path: Path, workdir: Path):
    """altium-monkey document of a PcbDoc or a History zip (extracted into ``workdir``)."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            member = next(n for n in archive.namelist() if n.lower().endswith(".pcbdoc"))
            target = workdir / f"{path.stem}.PcbDoc"
            target.write_bytes(archive.read(member))
        path = target
    return am.AltiumPcbDoc.from_file(path)


def true_pad_shape(pad, layer: int):
    """Exact copper of a pad on a layer (independent of the engine's n-gons), or None."""
    land = shapes.pad_land(pad, layer)  # sizes and centre only
    parts = []
    if land is not None:
        cx, cy, w, h, kind, corner = land
        match kind:
            case shapes.PAD_ROUND:
                if w == h:
                    parts.append(Point(cx, cy).buffer(w / 2.0, quad_segs=64))
                else:
                    d = abs(w - h) / 2.0
                    axis = [(cx - d, cy), (cx + d, cy)] if w > h else [(cx, cy - d), (cx, cy + d)]
                    parts.append(LineString(axis).buffer(min(w, h) / 2.0, quad_segs=64))
            case shapes.PAD_RECT:
                parts.append(box(cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0))
            case shapes.PAD_ROUNDED_RECT:
                r = min(corner, w / 2.0, h / 2.0)
                inner = box(cx - w / 2.0 + r, cy - h / 2.0 + r, cx + w / 2.0 - r, cy + h / 2.0 - r)
                parts.append(inner.buffer(r, quad_segs=64) if r > 0 else inner)
            case shapes.PAD_OCTAGON:
                c = min(w, h) / 4.0
                hx, hy = w / 2.0, h / 2.0
                parts.append(
                    Polygon(
                        [
                            (cx + x, cy + y)
                            for x, y in (
                                (hx, -hy + c),
                                (hx, hy - c),
                                (hx - c, hy),
                                (-hx + c, hy),
                                (-hx, hy - c),
                                (-hx, -hy + c),
                                (-hx + c, -hy),
                                (hx - c, -hy),
                            )
                        ]
                    )
                )
            case _:
                parts.append(box(cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0))
        rotation = float(pad.rotation or 0.0)
        if rotation:
            parts[-1] = affinity.rotate(parts[-1], rotation, origin=(cx, cy))
    if pad.hole_size and pad.is_through_hole:
        hole = Point(pad.x, pad.y).buffer(pad.hole_size / 2.0, quad_segs=64)
        if land is None or not parts[0].contains(hole):
            parts.append(hole)
    return unary_union(parts) if parts else None


def true_arc(arc):
    """Exact copper of an arc track (fine polyline buffered round)."""
    sweep = (arc.end_angle - arc.start_angle) % 360.0 or 360.0
    steps = max(16, int(sweep * 4))
    points = [
        (
            arc.center_x + arc.radius * math.cos(math.radians(arc.start_angle + sweep * k / steps)),
            arc.center_y + arc.radius * math.sin(math.radians(arc.start_angle + sweep * k / steps)),
        )
        for k in range(steps + 1)
    ]
    return LineString(points).buffer(arc.width / 2.0, quad_segs=64)


def foreign_objects(doc, spec: PolygonSpec, rules: PourRules, layer_order: dict[int, int]):
    """(true shape, gap, label) of every foreign copper and keep-out object of the layer."""
    layer, net = spec.layer, spec.net_index
    pour_obj = RuleObject("Poly", layer, net, in_polygon=True, polygon=spec.name)

    def foreign(item_net) -> bool:
        """Other net (no-net objects included)."""
        return item_net is None or net is None or int(item_net) != net

    def blocks(obj) -> bool:
        """Keep-out restrictions that block copper (0 or the copper bit 4)."""
        value = int(getattr(obj, "keepout_restrictions", 0) or 0)
        return value == 0 or bool(value & 4)

    found = []
    for t in doc.tracks:
        tl = int(t.layer)
        if t.polygon_index != shapes.NO_POLYGON or tl not in (layer, 56):
            continue
        keep = tl == 56 or t.is_keepout
        if (keep and not blocks(t)) or (not keep and not foreign(t.net_index)):
            continue
        obj = RuleObject("Track", tl, None if keep else t.net_index, keepout=keep)
        shape = LineString([(t.start_x, t.start_y), (t.end_x, t.end_y)]).buffer(
            t.width / 2.0, quad_segs=64
        )
        found.append((shape, rules.clearance(pour_obj, obj), "track"))
    for a in doc.arcs:
        al = int(a.layer)
        if a.polygon_index != shapes.NO_POLYGON or al not in (layer, 56):
            continue
        keep = al == 56 or a.is_keepout
        if (keep and not blocks(a)) or (not keep and not foreign(a.net_index)):
            continue
        obj = RuleObject("Arc", al, None if keep else a.net_index, keepout=keep)
        found.append((true_arc(a), rules.clearance(pour_obj, obj), "arc"))
    for v in doc.vias:
        start, end = layer_order.get(int(v.layer_start), 0), layer_order.get(int(v.layer_end), 0)
        if not min(start, end) <= layer_order.get(layer, -1) <= max(start, end) or not foreign(
            v.net_index
        ):
            continue
        diameters = list(v.diameter_by_layer or [])
        diameter = (
            diameters[layer - 1]
            if 1 <= layer <= len(diameters) and diameters[layer - 1]
            else v.diameter
        )
        obj = RuleObject("Via", 74, v.net_index)
        found.append(
            (
                Point(v.x, v.y).buffer(diameter / 2.0, quad_segs=64),
                rules.clearance(pour_obj, obj),
                "via",
            )
        )
    for p in doc.pads:
        if not foreign(p.net_index):
            continue
        shape = true_pad_shape(p, layer)
        if shape is None or shape.is_empty:
            continue
        pad_type = "TH" if p.is_through_hole else "SMD"
        obj = RuleObject("Pad", int(p.layer), p.net_index, pad_type=pad_type)
        found.append((shape, rules.clearance(pour_obj, obj), "pad"))
    for f in doc.fills:
        fl = int(f.layer)
        if f.polygon_index != shapes.NO_POLYGON or fl not in (layer, 56):
            continue
        keep = fl == 56 or f.is_keepout
        if (keep and not blocks(f)) or (not keep and not foreign(f.net_index)):
            continue
        cx, cy = (f.pos1_x + f.pos2_x) / 2.0, (f.pos1_y + f.pos2_y) / 2.0
        shape = box(
            min(f.pos1_x, f.pos2_x),
            min(f.pos1_y, f.pos2_y),
            max(f.pos1_x, f.pos2_x),
            max(f.pos1_y, f.pos2_y),
        )
        shape = affinity.rotate(shape, float(f.rotation or 0.0), origin=(cx, cy))
        obj = RuleObject("Fill", fl, None if keep else f.net_index, keepout=keep)
        found.append((shape, rules.clearance(pour_obj, obj), "fill"))
    for r in doc.regions:
        rl = int(r.layer)
        if r.polygon_index != shapes.NO_POLYGON or rl not in (layer, 56) or r.is_board_cutout:
            continue
        keep = rl == 56 or r.is_keepout
        copper_region = int(r.kind) == 0 and foreign(r.net_index)
        if (keep and not blocks(r)) or (not keep and not copper_region):
            continue
        shape = Polygon(
            [(v.x_raw, v.y_raw) for v in r.outline_vertices],
            [[(v.x_raw, v.y_raw) for v in hole] for hole in (r.hole_vertices or [])],
        )
        obj = RuleObject("Region", rl, None if keep else r.net_index, keepout=keep)
        found.append((shapely.make_valid(shape), rules.clearance(pour_obj, obj), "region"))
    for j, other in enumerate(doc.polygons):
        ref = other.layer_ref
        if (
            j == spec.index
            or ref is None
            or ref.legacy_layer is None
            or int(ref.legacy_layer) != layer
        ):
            continue
        if str(other.polygon_type).lower() == "cutout" or not foreign(other.net):
            continue
        obj = RuleObject("Poly", layer, other.net, in_polygon=True, polygon=str(other.name))
        gap = rules.clearance(pour_obj, obj)
        for s in doc.shapebased_regions:
            if s.polygon_index == j:
                found.append((shapes.shapebased_polygon(s), gap, "polygon"))
    return found


def connected_thermals(doc, spec: PolygonSpec, rules: PourRules, layer_order):
    """(ring, label) for every same-net relief pad and via on the layer; the ring is the
    middle half of the air gap around the true land, where spokes cross."""
    layer, net = spec.layer, spec.net_index
    pour_obj = RuleObject("Poly", layer, net, in_polygon=True, polygon=spec.name)
    rings = []
    for v in doc.vias:
        if net is None or v.net_index != net:
            continue
        start, end = layer_order.get(int(v.layer_start), 0), layer_order.get(int(v.layer_end), 0)
        if not min(start, end) <= layer_order.get(layer, -1) <= max(start, end):
            continue
        style = rules.polygon_connect(RuleObject("Via", 74, v.net_index), pour_obj)
        if style.style != "Relief":
            continue
        diameters = list(v.diameter_by_layer or [])
        diameter = (
            diameters[layer - 1]
            if 1 <= layer <= len(diameters) and diameters[layer - 1]
            else v.diameter
        )
        land = Point(v.x, v.y).buffer(diameter / 2.0, quad_segs=64)
        rings.append(
            (
                land.buffer(0.75 * style.air_gap).difference(land.buffer(0.25 * style.air_gap)),
                style,
                f"via at ({v.x / MIL:.1f}, {v.y / MIL:.1f})",
            )
        )
    for p in doc.pads:
        if net is None or p.net_index != net:
            continue
        land = true_pad_shape(p, layer)
        if land is None:
            continue
        pad_type = "TH" if p.is_through_hole else "SMD"
        style = rules.polygon_connect(
            RuleObject("Pad", int(p.layer), p.net_index, pad_type=pad_type), pour_obj
        )
        if style.style != "Relief":
            continue
        rings.append(
            (
                land.buffer(0.75 * style.air_gap, join_style="mitre").difference(
                    land.buffer(0.25 * style.air_gap, join_style="mitre")
                ),
                style,
                f"pad {p.designator} at ({p.x / MIL:.1f}, {p.y / MIL:.1f})",
            )
        )
    return rings


def spoke_count(copper_geom, ring, style) -> int:
    """Copper parts crossing a relief ring that are at least a third of a spoke."""
    minimum = style.conductor * 0.5 * style.air_gap / 3.0
    return len([p for p in shapes.polygons_of(copper_geom.intersection(ring)) if p.area >= minimum])


def stack_order(doc) -> dict[int, int]:
    """Physical order of the copper layers (legacy id -> position)."""
    order = {}
    for item in doc.layers().layers:
        legacy = item.ref.legacy_layer
        if legacy is not None and (1 <= int(legacy) <= 32 or 39 <= int(legacy) <= 54):
            order[int(legacy)] = int(item.order)
    return order


@unittest.skipUnless(TESTDATA, "CFX_TESTDATA is not set")
class AcceptanceTest(unittest.TestCase):
    """Pour every regular polygon of the reference states and compare with Altium."""

    rows: ClassVar[list[str]] = []

    @classmethod
    def tearDownClass(cls):
        """Print the per-polygon table."""
        print(
            "\nstate | polygon | layer | pieces cfx/Altium | area cfx/Altium mil^2 | xor % | "
            "min gap margin mil | pads/vias without cfx spoke / Altium-connected | "
            "piece gap cfx/Altium mil | thin parts cfx/Altium | lands with more spokes | time s"
        )
        for row in cls.rows:
            print(row)

    def check_state(self, label: str, rel: str, strict: bool, count_layers: set[int]):
        """Pour and check all polygons of one state."""
        path = Path(TESTDATA) / rel
        if not path.exists():
            self.skipTest(f"{rel} not found")
        with tempfile.TemporaryDirectory() as tmp:
            doc = load_state(path, Path(tmp))
        rules = PourRules.from_doc(doc)
        order = stack_order(doc)
        poured = 0
        extra_spokes = 0
        for index, polygon in enumerate(doc.polygons):
            if str(polygon.polygon_type).lower() == "cutout":
                continue
            spec = PolygonSpec.from_polygon(polygon, index, doc, rules)
            try:
                started = time.perf_counter()
                result = pour(doc, spec, rules)
                seconds = time.perf_counter() - started
            except PourError:
                continue
            poured += 1
            mine = unary_union(result.pieces)
            saved = [
                shapes.shapebased_polygon(s)
                for s in doc.shapebased_regions
                if s.polygon_index == index
            ]
            altium = unary_union(saved)
            xor = (
                100.0 * mine.symmetric_difference(altium).area / altium.area if altium.area else 0.0
            )
            # independent clearance check
            shapely.prepare(mine)
            margin = math.inf
            violations = []
            for shape, gap, kind in foreign_objects(doc, spec, rules, order):
                if not shapely.dwithin(mine, shape, gap + 50 * MIL):
                    continue
                distance = mine.distance(shape)
                margin = min(margin, distance - gap)
                if distance < gap - GAP_TOLERANCE:
                    c = shape.representative_point()
                    violations.append(
                        f"{kind} near ({c.x / MIL:.1f}, {c.y / MIL:.1f}): "
                        f"{distance / MIL:.4f} < {gap / MIL:.4f} mil"
                    )
            # spokes where Altium has spokes; spokes Altium does not place (mutation F3)
            missing, extra = [], []
            checked = 0
            shapely.prepare(altium)
            for ring, style, where in connected_thermals(doc, spec, rules, order):
                theirs = spoke_count(altium, ring, style) if altium.intersects(ring) else 0
                ours = spoke_count(mine, ring, style)
                if theirs:
                    checked += 1
                    if not ours:
                        missing.append(where)
                if ours > theirs:
                    extra.append(f"{where}: {ours} vs {theirs}")
            extra_spokes += len(extra)
            # pieces split at necks really apart; no copper narrower than the neck (G1, G2)
            gaps = (min_piece_gap(result.pieces), min_piece_gap(saved))
            neck = spec.neck_width if spec.remove_necks else 0
            thin = (thin_parts(mine, neck), thin_parts(altium, neck))
            self.rows.append(
                f"{label} | {spec.name} | {spec.layer} | {len(result.pieces)}/{len(saved)} | "
                f"{mine.area / MIL**2:.0f}/{altium.area / MIL**2:.0f} | {xor:.3f} | "
                f"{margin / MIL if margin != math.inf else float('nan'):.4f} | "
                f"{len(missing)}/{checked} | "
                f"{gaps[0] / MIL:.2f}/{gaps[1] / MIL:.2f} | {thin[0]}/{thin[1]} | "
                f"{len(extra)} | {seconds:.1f}"
            )
            for note in result.notes:
                self.rows.append(f"    note: {note}")
            for item in missing:
                self.rows.append(f"    no spoke: {item}")
            for item in extra:
                self.rows.append(f"    more spokes than Altium: {item}")
            with self.subTest(state=label, polygon=spec.name):
                self.assertEqual(violations, [], "clearance violations")
                if strict:
                    self.assertLessEqual(xor, XOR_LIMIT)
                    if spec.layer in count_layers:
                        self.assertEqual(len(result.pieces), len(saved))
                    self.assertEqual(missing, [], "Altium connects these, cfx does not")
                    if neck:
                        self.assertGreaterEqual(
                            gaps[0], NECK_GAP_FRACTION * neck - GAP_TOLERANCE, "hairline gap"
                        )
                        self.assertLessEqual(thin[0], thin[1], "copper narrower than the neck")
                else:
                    self.assertLessEqual(thin[0], thin[1] + THIN_SLACK, "thin parts")
        self.assertGreater(poured, 0)
        self.assertLessEqual(extra_spokes, EXTRA_SPOKES[label], "spokes Altium does not place")

    def test_cpu_current(self):
        """DA08_CPU current file."""
        self.check_state(*self.state("CPU current"))

    def test_cpu_history_81(self):
        """DA08_CPU History 81."""
        self.check_state(*self.state("CPU History 81"))

    def test_cpu_history_86(self):
        """DA08_CPU History 86."""
        self.check_state(*self.state("CPU History 86"))

    def test_probe_current(self):
        """DA08_CPU_Probe current file."""
        self.check_state(*self.state("CPU_Probe current"))

    def test_probe_history_61(self):
        """DA08_CPU_Probe History 61."""
        self.check_state(*self.state("CPU_Probe History 61"))

    def test_ethercat_current(self):
        """DA08_EtherCATModul current file (pour-over style 2)."""
        self.check_state(*self.state("EtherCATModul current"))

    def test_bridge2_history_52(self):
        """DA08_BridgeExcitation2 History 52 (after Altium's repour)."""
        self.check_state(*self.state("BridgeExcitation2 History 52"))

    def test_bridge_history_19(self):
        """DA08_BridgeExcitation Rev10 History 19 (style 2, hand-made): numbers only."""
        self.check_state(*self.state("BridgeExcitation History 19"))

    def test_cpu_history_1(self):
        """DA08_CPU History 1 (GUI polygons): no crash, no clearance violation, numbers only."""
        self.check_state(*self.state("CPU History 1"))

    @staticmethod
    def state(label: str):
        """Arguments of check_state for a state label."""
        for name, rel, _number, strict, layers in STATES:
            if name == label:
                return name, rel, strict, layers
        raise KeyError(label)


if __name__ == "__main__":
    unittest.main()

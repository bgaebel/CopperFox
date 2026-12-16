"""Tests for the pour geometry helpers (copperfox.pcb.pour.shapes).

Synthetic shapes only: no design data is needed.
"""

from __future__ import annotations

import math
import unittest
from types import SimpleNamespace

import altium_monkey as am
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box

from copperfox.pcb.pour import shapes

MIL = shapes.IU_PER_MIL


def max_radius(poly: Polygon, cx: float, cy: float) -> float:
    """Largest distance of an outline vertex from (cx, cy)."""
    return max(math.dist((x, y), (cx, cy)) for x, y in poly.exterior.coords)


class SegmentCountTest(unittest.TestCase):
    """The n-gon rule: smallest multiple of 8 within the arc resolution."""

    def test_multiple_of_eight_within_resolution(self):
        """n is a multiple of 8, meets the resolution, and n - 8 would not."""
        for radius in (1000, 50000, 100000, 300000, 1500000):
            for resolution in (1000, 5000, 10000):
                n = shapes.segment_count(radius, resolution)
                self.assertEqual(n % 8, 0)
                self.assertLessEqual(radius * (1 / math.cos(math.pi / n) - 1), resolution + 1e-6)
                if n > 8:
                    m = n - 8
                    self.assertGreater(radius * (1 / math.cos(math.pi / m) - 1), resolution)

    def test_degenerate_inputs(self):
        """Zero radius or resolution gives an octagon."""
        self.assertEqual(shapes.segment_count(0, 5000), 8)
        self.assertEqual(shapes.segment_count(100000, 0), 8)


class NgonTest(unittest.TestCase):
    """Circumscribed n-gons with integer offsets."""

    def test_circumscribed_contains_circle(self):
        """The n-gon encloses the true circle and deviates at most by the resolution."""
        cx, cy, r, res = 1234567, -765432, 123456, 5000
        poly = shapes.ngon(cx, cy, r, res)
        circle = Point(cx, cy).buffer(r - 1, quad_segs=256)
        self.assertTrue(poly.contains(circle))
        self.assertLessEqual(max_radius(poly, cx, cy), r + res + 1)

    def test_vertices_integer_and_within_one_iu(self):
        """Integer centre gives integer vertices within 1 IU of the exact ones."""
        cx, cy, r, res = 100000, 200000, 77777, 5000
        n = shapes.segment_count(r, res)
        exact_r = r / math.cos(math.pi / n)
        points = shapes.ngon_points(cx, cy, r, res)
        self.assertEqual(len(points), n)
        for k, (x, y) in enumerate(points):
            self.assertEqual(x, int(x))
            self.assertEqual(y, int(y))
            ex = cx + exact_r * math.cos(2 * math.pi * k / n)
            ey = cy + exact_r * math.sin(2 * math.pi * k / n)
            self.assertLessEqual(abs(x - ex), 1.0)
            self.assertLessEqual(abs(y - ey), 1.0)

    def test_exact_values_survive_truncation(self):
        """An offset that is an exact integer in theory stays (epsilon against 0.99999)."""
        points = shapes.ngon_points(0, 0, 100000 * math.cos(math.pi / 8), 1e9)
        self.assertIn((100000, 0), points)
        self.assertIn((0, 100000), points)

    def test_optimal_void_rotation_turns_half_a_step(self):
        """OPTIMALVOIDROTATION: first vertex at pi/n instead of on the x axis."""
        r, res = 100000, 5000
        n = shapes.segment_count(r, res)
        plain = shapes.round_void(0, 0, r, res, optimal_rotation=False)
        turned = shapes.round_void(0, 0, r, res, optimal_rotation=True)
        x0, y0 = plain.exterior.coords[0]
        x1, y1 = turned.exterior.coords[0]
        self.assertAlmostEqual(math.atan2(y0, x0), 0.0, places=4)
        self.assertAlmostEqual(math.atan2(y1, x1), math.pi / n, places=4)


class PrimitiveShapeTest(unittest.TestCase):
    """Tracks, pads and arcs."""

    def test_track_is_hull_of_end_ngons(self):
        """A track covers the true stadium and stays within the resolution."""
        shape = shapes.track_shape(0, 0, 1000000, 300000, 60000, 5000)
        true = LineString([(0, 0), (1000000, 300000)]).buffer(60000 - 1, quad_segs=128)
        self.assertTrue(shape.contains(true))
        outer = LineString([(0, 0), (1000000, 300000)]).buffer(60000 + 5000 + 2, quad_segs=128)
        self.assertTrue(outer.contains(shape))

    def test_rect_pad_sharp_corners(self):
        """A rectangle grown by the gap keeps sharp corners (no rounding)."""
        shape = shapes.rect_shape(0, 0, 400000, 200000, 50000)
        self.assertTrue(shape.equals(box(-250000, -150000, 250000, 150000)))

    def test_rect_pad_quarter_turn_exact(self):
        """A 90 degree rotation swaps the sizes exactly (integer corners)."""
        shape = shapes.rect_shape(0, 0, 400000, 200000, 0, rotation=90.0)
        self.assertTrue(shape.equals(box(-100000, -200000, 100000, 200000)))

    def test_rect_pad_any_angle(self):
        """A pad at 30 degrees is the rotated rectangle."""
        shape = shapes.rect_shape(0, 0, 400000, 200000, 0, rotation=30.0)
        self.assertAlmostEqual(shape.area, 400000 * 200000, delta=1e3)
        corner = (
            200000 * math.cos(math.radians(30)) - 100000 * math.sin(math.radians(30)),
            200000 * math.sin(math.radians(30)) + 100000 * math.cos(math.radians(30)),
        )
        self.assertTrue(any(math.dist(corner, p) < 2 for p in shape.exterior.coords))

    def test_rounded_rect_corners_are_ngons(self):
        """The rounded rectangle lies between the sharp one and the true rounded one."""
        shape = shapes.rounded_rect_shape(0, 0, 400000, 200000, 50000, 0, 5000)
        self.assertTrue(
            box(-200000 - 1, -100000 - 1, 200000 + 1, 100000 + 1).buffer(5001).contains(shape)
        )
        true = box(-150000, -50000, 150000, 50000).buffer(50000 - 1, quad_segs=128)
        self.assertTrue(shape.contains(true))

    def test_octagon(self):
        """Octagonal pad: chamfer of a quarter of the smaller side."""
        shape = shapes.octagon_shape(0, 0, 400000, 400000, 0)
        self.assertEqual(len(shape.exterior.coords) - 1, 8)
        self.assertAlmostEqual(shape.area, 400000**2 - 2 * 100000**2, delta=1)

    def test_oval_pad(self):
        """A round pad with width != height is a stadium."""
        shape = shapes.oval_shape(0, 0, 600000, 200000, 0, 5000)
        true = LineString([(-200000, 0), (200000, 0)]).buffer(100000 - 2, quad_segs=128)
        self.assertTrue(shape.contains(true))

    def test_arc_shape_covers_true_arc(self):
        """An arc track (quarter circle) covers the exact annular sector with round caps."""
        cx, cy, r, grow = 0, 0, 500000, 40000
        shape = shapes.arc_shape(cx, cy, r, 0, 90, grow, 5000)
        pts = [
            (r * math.cos(math.radians(a / 10)), r * math.sin(math.radians(a / 10)))
            for a in range(0, 901)
        ]
        true = LineString(pts).buffer(grow - 1, quad_segs=128)
        self.assertTrue(shape.contains(true))
        self.assertTrue(LineString(pts).buffer(grow + 5000 + 2, quad_segs=128).contains(shape))

    def test_full_ring(self):
        """A 360 degree arc is a ring with a hole."""
        shape = shapes.arc_shape(0, 0, 500000, 0, 360, 40000, 5000)
        self.assertEqual(len(shape.interiors), 1)
        self.assertFalse(shape.contains(Point(0, 0)))

    def test_grow_polygon_minkowski(self):
        """Growing a square by r covers the square buffered round by r."""
        square = box(0, 0, 1000000, 1000000)
        grown = shapes.grow_polygon(square, 60000, 5000)
        self.assertTrue(grown.contains(square.buffer(60000 - 1, quad_segs=128)))
        self.assertTrue(square.buffer(60000 + 5000 + 2, quad_segs=128).contains(grown))


class PadLandTest(unittest.TestCase):
    """Pad lands per layer from an altium-monkey pad."""

    def test_smd_pad_only_on_its_layer(self):
        """An SMD pad on Top has a land on Top only."""
        doc = am.AltiumPcbDoc()
        pad = doc.add_pad(designator="1", position_mils=(100, 200), width_mils=40, height_mils=20)
        land = shapes.pad_land(pad, 1)
        self.assertIsNotNone(land)
        cx, cy, w, h, shape, _ = land
        self.assertEqual((round(cx), round(cy), w, h), (100 * MIL, 200 * MIL, 40 * MIL, 20 * MIL))
        self.assertEqual(shape, shapes.PAD_RECT)
        self.assertIsNone(shapes.pad_land(pad, 32))

    def test_through_pad_per_layer_sizes(self):
        """A through-hole pad uses the size of the layer it is poured on."""
        doc = am.AltiumPcbDoc()
        pad = doc.add_pad(
            designator="1",
            position_mils=(0, 0),
            width_mils=60,
            height_mils=60,
            layer=am.PcbLayer.MULTI_LAYER,
            shape=1,
            hole_size_mils=35,
            plated=True,
            top_width_mils=60,
            top_height_mils=60,
            mid_width_mils=50,
            mid_height_mils=50,
            bottom_width_mils=70,
            bottom_height_mils=70,
        )
        self.assertEqual(shapes.pad_land(pad, 1)[2], 60 * MIL)
        self.assertEqual(shapes.pad_land(pad, 2)[2], 50 * MIL)
        self.assertEqual(shapes.pad_land(pad, 32)[2], 70 * MIL)

    def test_removed_land_on_an_inner_layer(self):
        """A through-hole pad whose copper land is removed on a layer has no land there."""
        doc = am.AltiumPcbDoc()
        pad = doc.add_pad(
            designator="1", position_mils=(0, 0), width_mils=60, height_mils=60,
            layer=am.PcbLayer.MULTI_LAYER, shape=1, hole_size_mils=35, plated=True,
        )  # fmt: skip
        pad.is_copper_land_removed = lambda layer: int(layer) == 2  # stand-in for the map
        self.assertIsNone(shapes.pad_land(pad, 2))
        self.assertIsNotNone(shapes.pad_land(pad, 1))
        self.assertIsNotNone(shapes.pad_land(pad, 32))


class FillTextTest(unittest.TestCase):
    """Fills and copper texts."""

    def test_rotated_fill(self):
        """A fill turned by 30 degrees is the rectangle turned about its centre."""
        fill = SimpleNamespace(
            pos1_x=0, pos1_y=0, pos2_x=400 * MIL, pos2_y=100 * MIL, rotation=30.0
        )
        shape = shapes.fill_shape(fill, 0)
        turned = affinity.rotate(box(0, 0, 400 * MIL, 100 * MIL), 30.0, origin="center")
        self.assertLess(shape.symmetric_difference(turned).area, 1.0)
        self.assertGreater(shape.symmetric_difference(box(0, 0, 400 * MIL, 100 * MIL)).area, 1e9)

    def test_mirrored_text(self):
        """A mirrored text's rectangle is the plain one mirrored about the text origin."""

        def text(mirrored: bool):
            """A stand-in copper text (no measurement session: the generous estimate)."""
            return SimpleNamespace(
                x=1000 * MIL, y=500 * MIL, rotation=0.0, height=60 * MIL, stroke_width=10 * MIL,
                text_content="ABC", is_mirrored=mirrored,
            )  # fmt: skip

        plain = shapes.text_box(text(False), None)
        mirrored = shapes.text_box(text(True), None)
        expected = affinity.scale(plain, -1.0, 1.0, origin=(1000 * MIL, 500 * MIL))
        self.assertLess(mirrored.symmetric_difference(expected).area, 1.0)
        self.assertGreater(mirrored.symmetric_difference(plain).area, 1e9)


class OutlineTest(unittest.TestCase):
    """Polygon and board outlines with arcs."""

    def test_outline_arc_circumscribed(self):
        """A rounded corner: the outline encloses the true quarter circle."""
        r = 1000000
        vertices = [
            (0, 0, None),
            (4000000, 0, None),
            (4000000, 3000000, {"cx": 3000000, "cy": 3000000, "r": r, "sa": 0.0, "ea": 90.0}),
            (3000000, 4000000, None),
            (0, 4000000, None),
        ]
        poly = shapes.outline_polygon(vertices, 5000)
        self.assertTrue(poly.is_valid)
        quarter = (
            Point(3000000, 3000000)
            .buffer(r - 1, quad_segs=256)
            .intersection(box(3000000, 3000000, 4000000, 4000000))
        )
        self.assertTrue(poly.contains(quarter))
        self.assertFalse(poly.contains(Point(3990000, 3990000)))

    def test_outline_arc_walked_backwards(self):
        """An arc stored counter-clockwise but walked clockwise gives the same area."""
        r = 1000000
        arc = {"cx": 3000000, "cy": 3000000, "r": r, "sa": 0.0, "ea": 90.0}
        forward = shapes.outline_polygon(
            [
                (0, 0, None),
                (4000000, 0, None),
                (4000000, 3000000, arc),
                (3000000, 4000000, None),
                (0, 4000000, None),
            ],
            5000,
        )
        backward = shapes.outline_polygon(
            [
                (0, 4000000, None),
                (3000000, 4000000, arc),
                (4000000, 3000000, None),
                (4000000, 0, None),
                (0, 0, None),
            ],
            5000,
        )
        self.assertAlmostEqual(forward.area, backward.area, delta=1e3)

    def test_board_outline_rectangle(self):
        """Board6 rectangle in IU."""
        doc = am.AltiumPcbDoc()
        doc.set_outline_rectangle_mils(0, 0, 1000, 500)
        outline = shapes.board_outline(doc)
        self.assertTrue(outline.equals(box(0, 0, 1000 * MIL, 500 * MIL)))


class HelperTest(unittest.TestCase):
    """Robustness helpers."""

    def test_union_all_empty(self):
        """No shapes: an empty polygon."""
        self.assertTrue(shapes.union_all([]).is_empty)

    def test_snap_to_grid(self):
        """Snapping puts vertices on integers."""
        poly = Polygon([(0.4, 0.4), (10.6, 0.2), (10.2, 10.7)])
        snapped = shapes.snap(poly)
        for x, y in snapped.exterior.coords:
            self.assertEqual(x, round(x))
            self.assertEqual(y, round(y))

    def test_polygons_of_flattens(self):
        """Collections are flattened into their polygons."""
        geom = box(0, 0, 1, 1).union(box(5, 5, 6, 6))
        self.assertEqual(len(shapes.polygons_of(geom)), 2)


if __name__ == "__main__":
    unittest.main()

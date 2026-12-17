"""Tests for tools/compare_gerber.py: aperture blocks (%AB, used in plane files, L16) and
self-crossing region contours (cut-in regions after rounding to 4.5)."""

from __future__ import annotations

import importlib
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
gerber = importlib.import_module("compare_gerber")

HEAD = "%FSLAX46Y46*%\n%MOMM*%\nG75*\n"
# a 2 x 2 mm square with a clear 1 x 1 mm square in its middle, as block D11
BLOCK = """%ABD11*%
G36*
X-1000000Y-1000000D02*
X1000000Y-1000000D01*
X1000000Y1000000D01*
X-1000000Y1000000D01*
X-1000000Y-1000000D01*
G37*
%LPC*%
G36*
X-500000Y-500000D02*
X500000Y-500000D01*
X500000Y500000D01*
X-500000Y500000D01*
X-500000Y-500000D01*
G37*
%AB*%
"""


def image(text: str):
    """The image a Gerber text draws."""
    reader = gerber.GerberReader()
    reader.read(text)
    return reader.image()


class ApertureBlockTest(unittest.TestCase):
    def test_block_flashed_twice_keeps_its_hole(self) -> None:
        text = HEAD + BLOCK + "%LPD*%\nD11*\nX0Y0D03*\nX5000000Y0D03*\nM02*\n"
        shape = image(text)
        self.assertAlmostEqual(shape.area, 2 * (4 - 1), places=6)
        self.assertFalse(shape.contains(gerber.Point(0, 0)))
        self.assertTrue(shape.contains(gerber.Point(5.75, 0)))

    def test_block_polarity_does_not_leak_into_the_file(self) -> None:
        # after the block the file is dark again, even though the block ended with LPC
        text = HEAD + BLOCK + "%ADD10C,1.0*%\nD10*\nX9000000Y0D03*\nM02*\n"
        shape = image(text)
        self.assertTrue(shape.contains(gerber.Point(9, 0)))

    def test_flash_with_clear_polarity_removes_the_block_shape(self) -> None:
        text = (
            HEAD
            + BLOCK
            + "%ADD10R,4.0X4.0*%\n%LPD*%\nD10*\nX0Y0D03*\n%LPC*%\nD11*\nX0Y0D03*\nM02*\n"
        )
        shape = image(text)
        # 16 mm² square minus the block's 3 mm² ring; the block's hole stays copper
        self.assertAlmostEqual(shape.area, 16 - 3, places=6)
        self.assertTrue(shape.contains(gerber.Point(0, 0)))


class CrossingContourTest(unittest.TestCase):
    """A contour that winds twice around an area is filled there (nonzero), not left open."""

    def test_doubly_wound_area_stays_dark(self) -> None:
        # around the 10 x 10 mm square, then once more inside it: the 8 x 8 mm middle is
        # wound twice (parity filling, make_valid, would leave it open); the 1 x 1 mm corner
        # where the path leaves and returns is wound zero times
        points = [(0, 0), (10, 0), (10, 10), (0, 10), (0, 1), (9, 1), (9, 9), (1, 9), (1, 0)]
        contour = "".join(f"X{x * 1000000}Y{y * 1000000}D01*\n" for x, y in points[1:])
        text = HEAD + "G36*\nX0Y0D02*\n" + contour + "X0Y0D01*\nG37*\nM02*\n"
        shape = image(text)
        self.assertAlmostEqual(shape.area, 99, places=6)
        self.assertTrue(shape.contains(gerber.Point(5, 5)))
        self.assertFalse(shape.contains(gerber.Point(0.5, 0.5)))

    def test_valid_contour_is_its_polygon(self) -> None:
        self.assertAlmostEqual(gerber.filled([(0, 0), (2, 0), (2, 2), (0, 2)]).area, 4)


class DrillSlotTest(unittest.TestCase):
    """A slot flashed as an obround in a Gerber drill file is a slot hit (Altium's drill X2)."""

    def test_obround_flash_is_a_slot(self) -> None:
        text = (
            "%FSLAX45Y45*%\n%MOMM*%\n%TF.FileFunction,Plated,1,4,PTH,Drill*%\n"
            "%ADD10O,0.60000X1.70000*%\nD10*\nX2832000Y6620500D03*\nM02*\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.gbr"
            path.write_text(text, encoding="utf-8")
            layer = gerber.read_layer(path)
        (hit,) = layer.hits
        self.assertAlmostEqual(hit.diameter, 0.6)
        self.assertEqual(
            [tuple(round(v, 6) for v in p) for p in (hit.start, hit.end)],
            [(28.32, 65.655), (28.32, 66.755)],
        )
        self.assertAlmostEqual(layer.geometry.area, 0.6 * 1.1 + 3.14159 * 0.09, places=3)


if __name__ == "__main__":
    unittest.main()

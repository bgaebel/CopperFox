"""Tests for tools/compare_gerber.py: aperture blocks (%AB, used in plane files, L16)."""

from __future__ import annotations

import importlib
import sys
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


if __name__ == "__main__":
    unittest.main()

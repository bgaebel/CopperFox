"""Tests for cfx pcb millpath (copperfox.pcb.millpath): replaces FraesKontur.pas."""

from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import altium_monkey as am

from copperfox import guard
from copperfox.cli import main
from copperfox.io.pcb import nm_to_iu

# A 10 x 10 mm square with one rounded corner, 1 mm tool, as fraeskontur.py writes it.
CONTOUR = """\
# Fraeskontur fuer FraesKontur.pas (nm, Mikrograd, relativ zum Board-Ursprung)
LAGE|{layer}
TRACK|-500000|-500000|10500000|-500000|1000000
TRACK|10500000|-500000|10500000|9500000|1000000
ARC|9500000|9500000|1000000|0|90000000|1000000
TRACK|9500000|10500000|-500000|10500000|1000000
TRACK|-500000|10500000|-500000|-500000|1000000
"""


def run_cfx(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


def on(doc: am.AltiumPcbDoc, number: int) -> tuple[list, list]:
    layer = am.PcbLayerRef.mechanical(number).v7_saved_layer_id
    return (
        [t for t in doc.tracks if t.v7_layer_id == layer],
        [a for a in doc.arcs if a.v7_layer_id == layer],
    )


class MillPathTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.pcb = self.folder / "board.PcbDoc"
        doc = am.AltiumPcbDoc()
        doc.set_origin_mils(1000, 1000)
        doc.add_track((0, 0), (50, 0), width_mils=5, layer=am.PcbLayerRef.mechanical(1))
        doc.save(self.pcb)
        self.contour = self.folder / "board_fraeskontur.txt"
        self.contour.write_text(CONTOUR.format(layer=20), encoding="ascii", newline="\r\n")
        patcher = mock.patch.object(guard, "altium_running", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_places_contour_on_mechanical_20_once(self) -> None:
        code, out, err = run_cfx("pcb", "millpath", str(self.contour))
        self.assertEqual(code, 0, err)
        self.assertIn("4 tracks, 1 arcs placed, 0 already there", out)
        doc = am.AltiumPcbDoc.from_file(self.pcb)
        tracks, arcs = on(doc, 20)
        self.assertEqual((len(tracks), len(arcs)), (4, 1))
        self.assertEqual(on(doc, 16), ([], []))  # 17+ share a legacy id; v7 ids keep them apart
        (arc,) = arcs
        origin = 1000 * 10000
        self.assertEqual(
            (arc.center_x, arc.center_y, arc.radius, arc.start_angle, arc.end_angle),
            (origin + nm_to_iu(9500000), origin + nm_to_iu(9500000), nm_to_iu(1000000), 0, 90),
        )
        log = self.contour.with_suffix(".log")
        self.assertLessEqual(log.stat().st_mtime_ns, self.pcb.stat().st_mtime_ns)
        code, out, _ = run_cfx("pcb", "millpath", str(self.contour))
        self.assertEqual(code, 0)
        self.assertIn("0 tracks, 0 arcs placed, 5 already there", out)
        self.assertEqual(len(on(am.AltiumPcbDoc.from_file(self.pcb), 20)[0]), 4)

    def test_layer_with_other_objects_is_refused(self) -> None:
        code, _, err = run_cfx("pcb", "millpath", str(self.contour), "--layer", "1")
        self.assertEqual(code, 2)
        self.assertIn("already holds 1 other", err)
        code, _, err = run_cfx("pcb", "millpath", str(self.contour), "--layer", "1", "--force")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(on(am.AltiumPcbDoc.from_file(self.pcb), 1)[0]), 5)

    def test_layer_checks(self) -> None:
        for layer in ("0", "33"):
            code, _, err = run_cfx("pcb", "millpath", str(self.contour), "--layer", layer)
            self.assertEqual(code, 2)
            self.assertIn("1..32", err)
        self.contour.write_text("TRACK|0|0|1|1|1\n", encoding="ascii")
        code, _, err = run_cfx("pcb", "millpath", str(self.contour))
        self.assertEqual(code, 2)
        self.assertIn("LAGE", err)

    def test_bad_lines_and_out_copy(self) -> None:
        self.contour.write_text(
            CONTOUR.format(layer=6) + "ARC|1|2\nFOO|1\n", encoding="ascii", newline="\r\n"
        )
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        out = Path(elsewhere.name)
        before = self.pcb.read_bytes()
        code, _, _ = run_cfx("pcb", "millpath", str(self.contour), "--out", str(out))
        self.assertEqual(code, 1)
        self.assertEqual(self.pcb.read_bytes(), before)
        log = (out / "board_fraeskontur.log").read_text(encoding="utf-8")
        self.assertIn("bad line", log)
        self.assertIn("unknown line: FOO|1", log)
        self.assertEqual(len(on(am.AltiumPcbDoc.from_file(out / "board.PcbDoc"), 6)[0]), 4)


if __name__ == "__main__":
    unittest.main()

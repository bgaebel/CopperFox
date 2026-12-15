"""Tests for cfx pcb route (copperfox.pcb.route, copperfox.io.pcb, commands.pcb).

The unit tests build a small PcbDoc with altium-monkey, so no design data is needed. The
regression test replays two RouteOnPcb runs of a real board against the states Altium saved
(History); it needs CFX_TESTDATA (the DA08 electronics folder) and is skipped without it.
"""

from __future__ import annotations

import io
import os
import subprocess
import tempfile
import time
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import altium_monkey as am

from copperfox import guard
from copperfox.cli import main
from copperfox.io.pcb import PcbSession, um_to_iu
from copperfox.pcb.route import Router

ORIGIN_MIL = (1000.0, 2000.0)


def make_board(path: Path) -> None:
    """A board with origin (1000, 2000) mil, nets GND and VCC and one track on GND."""
    doc = am.AltiumPcbDoc()
    doc.set_origin_mils(*ORIGIN_MIL)
    gnd = doc.add_net("GND")
    doc.add_net("VCC")
    doc.add_track((1000, 2000), (1100, 2000), width_mils=10, layer=am.PcbLayer.TOP, net=gnd)
    doc.save(path)


def track_set(doc: am.AltiumPcbDoc) -> set[tuple]:
    names = {i: n.name for i, n in enumerate(doc.nets)}
    return {
        (int(t.layer), t.start_x, t.start_y, t.end_x, t.end_y, t.width, names.get(t.net_index))
        for t in doc.tracks
    }


def via_set(doc: am.AltiumPcbDoc) -> set[tuple]:
    names = {i: n.name for i, n in enumerate(doc.nets)}
    return {(v.x, v.y, v.diameter, v.hole_size, names.get(v.net_index)) for v in doc.vias}


def run_cfx(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class RouterTest(unittest.TestCase):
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

    def test_tracks_vias_duplicates_and_nets(self) -> None:
        session = PcbSession.open(self.pcb)
        result = Router(session).apply(
            [
                "TRACK|TOP|0|0|2540|0|254|GND",  # already there (reversed direction is fine)
                "TRACK|MID1|5000|1000|1000|1000|200|VCC",  # stored lower end first
                "TRACK|BOTTOM|0|0|0|5000|200|NOPE",  # unknown net: placed without net
                "TRACK|BOTTOM|0|0|5000|5000|200|",  # empty net: no net, no complaint
                "VIA|1000|1000|600|300|GND",
                "VIA|1000|1000|600|300|GND",  # duplicate
            ]
        )
        self.assertEqual((result.tracks, result.vias, result.skipped), (3, 1, 2))
        self.assertEqual(result.problems, 1)
        self.assertIn("net missing in PcbDoc: NOPE", result.log)
        doc = self.reopen(session)
        o = (round(ORIGIN_MIL[0] * 10000), round(ORIGIN_MIL[1] * 10000))
        self.assertIn(
            (
                int(am.PcbLayer.MID1),
                o[0] + um_to_iu(1000),
                o[1] + um_to_iu(1000),
                o[0] + um_to_iu(5000),
                o[1] + um_to_iu(1000),
                um_to_iu(200),
                "VCC",
            ),
            track_set(doc),
        )
        self.assertEqual(len(doc.tracks), 4)
        (via,) = doc.vias
        self.assertEqual((via.x, via.y), (o[0] + um_to_iu(1000), o[1] + um_to_iu(1000)))
        self.assertEqual(via.thermal_relief_conductorcount, 4)  # Altium's defaults

    def test_delete_lines_run_first_and_guid_table_follows(self) -> None:
        session = PcbSession.open(self.pcb)
        result = Router(session).apply(
            ["TRACK|TOP|0|0|2540|0|254|GND", "DELTRACK|TOP|2540|0|0|0", "DELVIA|1|1"]
        )
        self.assertEqual((result.removed, result.tracks), (1, 1))  # removed, then placed again
        self.assertIn("not found: DELVIA|1|1", result.log)
        session = PcbSession.open(self.pcb)
        result = Router(session).apply(["DELTRACK|TOP|0|0|2540|0"])
        doc = self.reopen(session)
        self.assertEqual(len(doc.tracks), 0)
        self.assertEqual(
            result.summary(), "Done: 1 removed, 0 tracks and 0 vias placed, 0 already there."
        )

    def test_bad_lines_are_logged(self) -> None:
        result = Router(PcbSession.open(self.pcb)).apply(
            ["TRACK|TOP|x|0|1|1|1|GND", "TRACK|INNER9|0|0|10|10|100|GND", "VIA|1"]
        )
        self.assertEqual(result.problems, 3)
        self.assertEqual(result.tracks, 1)  # the unknown layer falls back to TOP


class CommandTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.pcb = self.folder / "board.PcbDoc"
        make_board(self.pcb)
        self.routing = self.folder / "routing_kurz.txt"
        time.sleep(0.02)
        self.routing.write_text("# comment\r\nTRACK|TOP|0|0|0|2540|254|GND\r\n", encoding="utf-8")
        patcher = mock.patch.object(guard, "altium_running", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_in_place_with_log_before_pcb(self) -> None:
        code, out, _ = run_cfx("pcb", "route", str(self.routing))
        self.assertEqual(code, 0, out)
        log = self.routing.with_suffix(".log")
        self.assertEqual(
            log.read_text(encoding="utf-8").strip(),
            "Done: 0 removed, 1 tracks and 0 vias placed, 0 already there.",
        )
        # the template's schritt.py: loaded = log newer than txt and PcbDoc not older than log
        self.assertGreater(log.stat().st_mtime, self.routing.stat().st_mtime)
        self.assertGreaterEqual(self.pcb.stat().st_mtime, log.stat().st_mtime)
        self.assertEqual(len(am.AltiumPcbDoc.from_file(self.pcb).tracks), 2)
        self.assertTrue((self.folder / ".cfx" / "History").is_dir())  # not a git folder

    def test_out_folder_leaves_source(self) -> None:
        before = self.pcb.read_bytes()
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        out = Path(elsewhere.name) / "copy"
        code, _, _ = run_cfx("pcb", "route", str(self.routing), "--out", str(out))
        self.assertEqual(code, 0)
        self.assertEqual(self.pcb.read_bytes(), before)
        self.assertTrue((out / "board.PcbDoc").is_file() and (out / "routing_kurz.log").is_file())

    def test_input_checks(self) -> None:
        report = self.folder / "gnd_flaechen.txt"
        report.write_text("TRACK|TOP|0|0|0|2540|254|GND\n", encoding="utf-8")
        code, _, err = run_cfx("pcb", "route", str(report))
        self.assertEqual(code, 2)
        self.assertIn("not a routing file", err)
        os.utime(self.routing, (time.time() - 3600,) * 2)
        code, _, err = run_cfx("pcb", "route", str(self.routing))
        self.assertEqual(code, 2)
        self.assertIn("older than", err)
        code, _, _ = run_cfx("pcb", "route", str(self.routing), "--force")
        self.assertEqual(code, 0)

    def test_out_inside_source_folder_is_refused(self) -> None:
        before = self.pcb.read_bytes()
        for out in (self.folder, self.folder / "sub"):
            code, _, err = run_cfx("pcb", "route", str(self.routing), "--out", str(out))
            self.assertEqual(code, 2)
            self.assertIn("inside the source folder", err)
        self.assertEqual(self.pcb.read_bytes(), before)

    def test_name_and_encoding_checks(self) -> None:
        for name in ("notes_routing_x.txt", "routing_x.md"):
            other = self.folder / name
            other.write_text("TRACK|TOP|0|0|0|2540|254|GND\n", encoding="utf-8")
            code, _, err = run_cfx("pcb", "route", str(other))
            self.assertEqual(code, 2, name)
        binary = self.folder / "routing_bin.txt"
        binary.write_bytes(b"\x89PNG\x8d\x00\x00")
        code, _, err = run_cfx("pcb", "route", str(binary))
        self.assertEqual(code, 2)
        self.assertIn("not a text file", err)
        self.routing.write_text("TRACK|TOP|0|0|0|2540|254|GND\nPAD|1|2\n", encoding="utf-16")
        code, _, _ = run_cfx("pcb", "route", str(self.routing))
        self.assertEqual(code, 1)  # the track is placed, the unknown line is a problem
        log = self.routing.with_suffix(".log").read_text(encoding="utf-8")
        self.assertIn("unknown line: PAD|1|2", log)
        self.assertIn("1 tracks", log)

    def test_forced_input_from_other_folder_logs_there(self) -> None:
        other = self.folder / "other"
        other.mkdir()
        routing = other / "routing_x.txt"
        routing.write_text("TRACK|TOP|0|0|0|2540|254|GND\n", encoding="utf-8")
        code, _, err = run_cfx("pcb", "route", str(routing), "--pcb", str(self.pcb))
        self.assertEqual(code, 2)
        code, _, err = run_cfx("pcb", "route", str(routing), "--pcb", str(self.pcb), "--force")
        self.assertEqual(code, 0, err)
        self.assertTrue((other / "routing_x.log").is_file())

    def test_out_alias_of_source_folder_is_refused(self) -> None:
        before = self.pcb.read_bytes()
        alias = "\\\\?\\" + str(self.folder.resolve())
        code, _, err = run_cfx("pcb", "route", str(self.routing), "--out", alias)
        self.assertEqual(code, 2, err)
        self.assertEqual(self.pcb.read_bytes(), before)

    def test_odd_inputs_are_refused(self) -> None:
        self.routing.write_bytes(b"\xff\xfeT\x00R\x00A")  # BOM, odd length: not UTF-16
        code, _, err = run_cfx("pcb", "route", str(self.routing))
        self.assertEqual(code, 2, err)  # no crash: refused as not a text file
        self.routing.write_bytes("ÿþ notes\n".encode("cp1252"))  # cp1252 starting like a BOM
        code, _, err = run_cfx("pcb", "route", str(self.routing), "--force")
        self.assertEqual(code, 1, err)  # read as text: one unknown line
        self.routing.write_bytes(b"TRACK|TOP|0|0|0|2540|254|GND\nVIA\x00|1|1\n")
        code, _, err = run_cfx("pcb", "route", str(self.routing))
        self.assertEqual(code, 2)
        self.assertIn("NUL", err)
        self.routing.write_text("TRACK|TOP|0|0|0|2540|254|GND\n", encoding="utf-8")
        code, _, err = run_cfx("pcb", "route", str(self.routing), str(self.routing))
        self.assertEqual(code, 2)
        self.assertIn("twice", err)
        as_log = self.folder / "routing_x.log"
        as_log.write_text("TRACK|TOP|0|0|0|2540|254|GND\n", encoding="utf-8")
        code, _, err = run_cfx("pcb", "route", str(as_log), "--force")
        self.assertEqual(code, 2)
        self.assertIn("would replace", err)

    def test_stream_and_trailing_dot_names_are_refused(self) -> None:
        """routing_x.log:stream would get the log routing_x.log, replacing the host file;
        routing_kurz.txt. would get its log under another name than schritt.py looks for."""
        board = self.pcb.read_bytes()
        host = self.folder / "routing_x.log"
        host.write_text("host\n", encoding="utf-8")
        stream = Path(f"{host}:job")
        stream.write_text("TRACK|TOP|0|0|0|2540|254|GND\n", encoding="utf-8")
        for given in (stream, Path(f"{self.routing}.")):
            with self.subTest(given=given.name):
                code, _, err = run_cfx("pcb", "route", str(given), "--force")
                self.assertEqual(code, 2, err)
        code, _, err = run_cfx("pcb", "millpath", str(stream), "--layer", "1", "--force")
        self.assertEqual(code, 2, err)
        self.assertEqual(host.read_text(encoding="utf-8"), "host\n")
        self.assertEqual(self.pcb.read_bytes(), board)

    def test_unreadable_pcb(self) -> None:
        self.pcb.write_bytes(b"not an OLE file")
        os.utime(self.routing, (time.time() + 5,) * 2)
        code, _, err = run_cfx("pcb", "route", str(self.routing))
        self.assertEqual(code, 2)
        self.assertIn("cannot read", err)

    def test_altium_running_refuses(self) -> None:
        with mock.patch.object(guard, "altium_running", return_value=True):
            before = self.pcb.read_bytes()
            code, _, err = run_cfx("pcb", "route", str(self.routing))
        self.assertEqual(code, 3)
        self.assertIn("Altium Designer is running", err)
        self.assertEqual(self.pcb.read_bytes(), before)
        self.assertFalse(self.routing.with_suffix(".log").exists())


TESTDATA = os.environ.get("CFX_TESTDATA")


@unittest.skipUnless(TESTDATA, "CFX_TESTDATA not set")
class AltiumHistoryTest(unittest.TestCase):
    """Replay RouteOnPcb runs on DA08_CPU and compare with what Altium saved (M0 point 4)."""

    RUNS = (  # routing file at the git commit before the run, history before, history after
        ("routing_kurz.txt", "131cae7", 40, 41),
        ("routing_vias.txt", "2eebaaf", 43, 44),
    )

    def setUp(self) -> None:
        self.project = Path(TESTDATA) / "DA08_CPU"
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def history(self, number: int) -> Path:
        archive = self.project / "History" / f"DA08_CPU.~({number}).PcbDoc.Zip"
        with zipfile.ZipFile(archive) as z:
            (name,) = [n for n in z.namelist() if n.lower().endswith(".pcbdoc")]
            target = self.folder / f"v{number}.PcbDoc"
            target.write_bytes(z.read(name))
        return target

    def test_runs_match_altium(self) -> None:
        for routing, commit, before, after in self.RUNS:
            with self.subTest(routing=routing):
                text = subprocess.run(
                    ["git", "show", f"{commit}:{routing}"],
                    cwd=self.project,
                    capture_output=True,
                    check=True,
                ).stdout
                lines = [ln.strip() for ln in text.decode("utf-8").splitlines()]
                lines = [ln for ln in lines if ln and not ln.startswith("#")]
                session = PcbSession.open(self.history(before))
                result = Router(session).apply(lines)
                self.assertEqual(result.problems, 0, result.log)
                ours = self.folder / f"ours{after}.PcbDoc"
                session.save(ours)
                mine, altium = (
                    am.AltiumPcbDoc.from_file(ours),
                    am.AltiumPcbDoc.from_file(self.history(after)),
                )
                self.assertEqual(track_set(mine), track_set(altium))
                self.assertEqual(via_set(mine), via_set(altium))


if __name__ == "__main__":
    unittest.main()

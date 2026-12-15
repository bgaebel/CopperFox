"""Tests for the refusals, classes, flags and line rules of cfx pcb place, and its command.

They use the fixture board of test_pcb_place (R1 on top, R2 on the bottom at 90 degrees, R3
outside the board) and cover what the regression runs on DA08 do not reach: parts that
``Placement.check`` must refuse before anything moves, the built-in classes after repeated
updates, the flags ``set_pose`` reports, the PLACE/KEEPOUT rules of PlaceOnPcb.pas and the
input and output branches of ``run_place``. No DA08 data is needed.
"""

from __future__ import annotations

import copy
import os
import re
import struct
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import altium_monkey as am
from altium_monkey.altium_pcbdoc_builder import PcbDocClassesData

from copperfox import guard
from copperfox.io.pcb import PcbSession, um_to_iu
from copperfox.pcb.place import KEEPOUT_TOLERANCE, Placer, has_work
from copperfox.pcb.pose import Placement, Pose, _class_chunk, pose_of
from test_pcb_place import X0, Y0, built_in_classes, children, make_board, of, run_cfx, stream

PLACE_R1 = "PLACE|R1|12700|25400|90|BOTTOM"  # a turn and a flip


def pads(doc: am.AltiumPcbDoc, index: int = 0) -> list[tuple[int, int]]:
    """Pad positions of component ``index``."""
    return [(p.x, p.y) for p in of(doc, "pads", index)]


def class_records(data: bytes) -> list[bytes]:
    """The payloads of a Classes6/Data stream (each record: 4-byte length, then the payload)."""
    records, at = [], 0
    while at < len(data):
        (size,) = struct.unpack_from("<I", data, at)
        records.append(data[at + 4 : at + 4 + size])
        at += 4 + size
    return records


def class_stream(records: list[bytes]) -> bytes:
    """A Classes6/Data stream from record payloads."""
    return b"".join(struct.pack("<I", len(r)) + r for r in records)


def without_saved_bytes(session: PcbSession, name: str) -> None:
    """Make the class record ``name`` one that altium-monkey encodes itself (no saved payload)."""
    session.doc._ensure_authoring_builder()
    builder = session.doc._authoring_builder
    records = list(builder.classes_data.records)
    k = next(i for i, r in enumerate(records) if r.name == name)
    records[k] = copy.copy(records[k])
    records[k]._source_payload = None
    builder.classes_data = PcbDocClassesData(records=tuple(records))


class RefusalTest(unittest.TestCase):
    """Parts ``check`` refuses: an error line and the part exactly as it was (pads first).

    ``Placer`` takes any PoseError as raised before anything changed and saves the board, so a
    refusal that only comes half-way through the move would write a half-moved part.
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.pcb = Path(self.tmp.name) / "board.PcbDoc"
        make_board(self.pcb)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def assert_refused(self, line: str, prepare, message: str) -> None:
        session = PcbSession.open(self.pcb)
        placer = Placer(session)
        prepare(session.doc, placer.placement)
        pads_before = pads(session.doc)
        before = children(session.doc, "R1", full=True)
        record = dict(session.doc.components[0].raw_record)
        result = placer.apply([line])
        self.assertEqual((result.placed, result.problems), (0, 1), result.log)
        self.assertTrue(result.log[0].startswith("error at R1: "), result.log)
        self.assertIn(message, result.log[0])
        self.assertEqual(pads(session.doc), pads_before)  # the pads move first
        self.assertEqual(children(session.doc, "R1", full=True), before)
        self.assertEqual(dict(session.doc.components[0].raw_record), record)

    def test_body_without_bodyprojection_is_refused_on_a_flip(self) -> None:
        def prepare(doc, placement):
            for body in of(doc, "component_bodies"):
                body._properties_raw = re.sub(rb"\|BODYPROJECTION=[^|]*", b"", body._properties_raw)

        self.assert_refused(PLACE_R1, prepare, "ComponentBody without BODYPROJECTION")

    def test_body_without_model_2d_x_is_refused_on_a_pure_move(self) -> None:
        def prepare(doc, placement):
            for body in of(doc, "component_bodies"):
                body._properties_raw = re.sub(rb"\|MODEL\.2D\.X=[^|]*", b"", body._properties_raw)

        self.assert_refused(
            "PLACE|R1|12700|25400|0|TOP", prepare, "ComponentBody without MODEL.2D.X"
        )

    def test_a_key_counts_only_at_a_key_boundary(self) -> None:
        # XBODYPROJECTION= is not BODYPROJECTION=: _patch_properties would not find the key
        def prepare(doc, placement):
            body = of(doc, "component_bodies")[0]
            body._properties_raw = body._properties_raw.replace(
                b"|BODYPROJECTION=", b"|XBODYPROJECTION=", 1
            )

        self.assert_refused(PLACE_R1, prepare, "ComponentBody without BODYPROJECTION")

    def test_shape_based_region_without_outline_is_refused(self) -> None:
        # a shape-based region kind altium-monkey reads without outline vertices
        def prepare(doc, placement):
            stub = SimpleNamespace(component_index=0, properties={})
            placement.children[0].append(("shapebased_regions", stub))

        self.assert_refused(
            "PLACE|R1|12700|25400|0|TOP", prepare, "a shape-based region of this kind"
        )

    def test_region_with_an_inline_outline_is_refused(self) -> None:
        # an exact (arc) outline in the properties, without trailing data: it would stay put
        # while the flattened contour moves
        def prepare(doc, placement):
            (region,) = of(doc, "regions")
            for k in range(3):
                for key, value in (
                    ("KIND", "0"),
                    ("VX", f"{k}mil"),
                    ("VY", "0mil"),
                    ("CX", "0mil"),
                    ("CY", "0mil"),
                    ("SA", "0"),
                    ("EA", "0"),
                    ("R", "0mil"),
                ):
                    region.properties[f"{key}{k}"] = value
            region.properties["MAINCONTOURVERTEXCOUNT"] = "3"
            self.assertFalse(getattr(region, "_trailing_data", b""))

        self.assert_refused("PLACE|R1|12700|25400|0|TOP", prepare, "exact arc outline")

    def test_region_without_v7_layer_moves_without_a_flip(self) -> None:
        # V7_LAYER is only rewritten on a flip; a move or turn does not need the key
        session = PcbSession.open(self.pcb)
        (region,) = of(session.doc, "regions")
        region._properties_raw = re.sub(rb"(^|\|)V7_LAYER=[^|]*", b"", region._properties_raw)
        outline = [(v.x_raw, v.y_raw) for v in region.outline_vertices]
        result = Placement(session).set_pose(0, Pose(X0 + 10000, Y0, 0.0, False), locked=False)
        self.assertTrue(result.moved)
        self.assertEqual(
            [(v.x_raw, v.y_raw) for v in region.outline_vertices],
            [(x + 10000, y) for x, y in outline],
        )


class ClassesTest(unittest.TestCase):
    """The built-in side and board classes after repeated or unusual updates."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.pcb = self.folder / "board.PcbDoc"
        make_board(self.pcb)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def saved_classes(self, session: PcbSession, name: str) -> bytes:
        out = self.folder / name
        session.save(out)
        return stream(out, "Classes6/Data")

    def test_two_updates_of_one_record_end_with_one_nul(self) -> None:
        session = PcbSession.open(self.pcb)
        placer = Placer(session)
        placer.apply(["PLACE|R1|12700|12700|0|BOTTOM"])
        placer.apply(["PLACE|R3|20000|12700|0|BOTTOM"])  # the same class record again
        data = self.saved_classes(session, "two.PcbDoc")
        for payload in class_records(data):  # every Classes6 record in DA08 ends with one NUL
            self.assertTrue(payload.endswith(b"\x00") and not payload.endswith(b"\x00\x00"))
        once = PcbSession.open(self.pcb)  # only the state after the runs counts
        Placer(once).apply(["PLACE|R1|12700|12700|0|BOTTOM", "PLACE|R3|20000|12700|0|BOTTOM"])
        self.assertEqual(data, self.saved_classes(once, "once.PcbDoc"))
        doc = am.AltiumPcbDoc.from_file(self.folder / "two.PcbDoc")
        self.assertEqual(built_in_classes(doc)["Bottom Side Components"], ["R1", "R2", "R3"])

    def test_second_run_that_flips_back_restores_the_side_classes(self) -> None:
        # the first run moves R1 into Bottom Side Components; the second run starts from that
        # state, so flipping R1 back puts it into Top Side Components again
        session = PcbSession.open(self.pcb)
        placer = Placer(session)
        placer.apply(["PLACE|R1|12700|12700|0|BOTTOM"])
        placer.apply(["PLACE|R1|12700|12700|0|TOP"])
        self.saved_classes(session, "back.PcbDoc")
        classes = built_in_classes(am.AltiumPcbDoc.from_file(self.folder / "back.PcbDoc"))
        self.assertEqual(classes["Top Side Components"], ["R1", "R3"])
        self.assertEqual(classes["Bottom Side Components"], ["R2"])

    def test_membercount_follows_the_members(self) -> None:
        # assumed: no DA08 board has MEMBERCOUNT in Classes6; a count that is kept must match
        source = b"|NAME=Bottom Side Components|KIND=1|M0=R2|MEMBERCOUNT=1|SELECTED=FALSE"
        record = SimpleNamespace(_source_payload=source)
        payload = b"|NAME=Bottom Side Components|KIND=1|M0=R1|M1=R2|MEMBERCOUNT=2|SELECTED=FALSE\0"
        self.assertEqual(
            _class_chunk(record, ["R1", "R2"]), struct.pack("<I", len(payload)) + payload
        )

    def test_record_without_saved_bytes_gets_its_new_member_count(self) -> None:
        # a record altium-monkey encodes itself (no saved payload) writes member_count
        session = PcbSession.open(self.pcb)
        without_saved_bytes(session, "Top Side Components")
        builder = session.doc._authoring_builder
        Placer(session).apply(["PLACE|R1|12700|12700|0|BOTTOM", "PLACE|R3|20000|12700|0|BOTTOM"])
        (top,) = [r for r in builder.classes_data.records if r.name == "Top Side Components"]
        self.assertEqual((list(top.members), top.member_count), ([], 0))
        data = self.saved_classes(session, "o.PcbDoc")
        (saved,) = [p for p in class_records(data) if b"NAME=Top Side Components|" in p]
        self.assertNotIn(b"MEMBERCOUNT=2", saved)
        self.assertIsNone(re.search(rb"\|M\d+=", saved))

    def test_record_without_saved_bytes_refilled_in_a_second_run_is_written_as_one_run(
        self,
    ) -> None:
        # only the state after the runs counts: the first run empties the record, the second
        # fills it again (R2 to the top); the bytes must not depend on how the runs were split
        def run(*jobs: list[str]) -> bytes:
            session = PcbSession.open(self.pcb)
            without_saved_bytes(session, "Top Side Components")
            placer = Placer(session)
            for job in jobs:
                placer.apply(job)
            return self.saved_classes(session, f"run{len(jobs)}.PcbDoc")

        first = ["PLACE|R1|12700|12700|0|BOTTOM", "PLACE|R3|20000|12700|0|BOTTOM"]
        second = ["PLACE|R2|12700|12700|0|TOP"]
        self.assertEqual(run(first, second), run(first + second))
        doc = am.AltiumPcbDoc.from_file(self.folder / "run2.PcbDoc")
        self.assertEqual(built_in_classes(doc)["Top Side Components"], ["R2"])

    def test_a_run_that_changes_no_class_record_keeps_the_classes_stream(self) -> None:
        # untouched records keep their bytes. Not from Altium, so that the rule shows: R1 is on
        # top but listed only in Bottom Side Components (stale lists), and the last record has
        # no NUL (altium-monkey reads it as it stands). Flipping R1 changes no class record.
        records = class_records(stream(self.pcb, "Classes6/Data"))
        for k, payload in enumerate(records):
            for name, old, new in (
                (b"Top Side Components", b"|M0=R1|M1=R3|", b"|M0=R3|"),
                (b"Bottom Side Components", b"|M0=R2|", b"|M0=R1|M1=R2|"),
            ):
                if b"|NAME=" + name + b"|" in payload:
                    self.assertEqual(payload.count(old), 1, payload)
                    records[k] = payload.replace(old, new)
        self.assertTrue(records[-1].endswith(b"\x00"))
        records[-1] = records[-1][:-1]
        data = class_stream(records)
        session = PcbSession.open(self.pcb)
        session.doc._ensure_authoring_builder()
        session.doc._authoring_builder._streams["Classes6/Data"] = data  # saved as it stands
        stale = self.folder / "stale.PcbDoc"
        session.save(stale)
        self.assertEqual(stream(stale, "Classes6/Data"), data)
        session = PcbSession.open(stale)
        result = Placer(session).apply(["PLACE|R1|12700|12700|0|BOTTOM"])
        self.assertEqual((result.placed, result.problems), (1, 0), result.log)
        self.assertEqual(self.saved_classes(session, "kept.PcbDoc"), data)

    def test_duplicate_designator_sorts_by_its_first_component(self) -> None:
        # assumed: Altium lists members in component order; a name that occurs twice takes the
        # place of its first component (no DA08 board has duplicate designators)
        session = PcbSession.open(self.pcb)
        session.doc.components[2].designator = "R1"
        placement = Placement(session)
        r3 = pose_of(session.doc.components[2])
        placement.set_pose(2, Pose(r3.x, r3.y, 0.0, True), locked=False)
        placement.finish()
        self.assertEqual(built_in_classes(session.doc)["Bottom Side Components"], ["R1", "R2"])


class FlagsTest(unittest.TestCase):
    """What ``set_pose`` reports and marks besides the geometry."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.pcb = Path(self.tmp.name) / "board.PcbDoc"
        make_board(self.pcb)
        self.session = PcbSession.open(self.pcb)
        self.placement = Placement(self.session)
        self.record = self.session.doc.components[0].raw_record
        self.r1 = pose_of(self.session.doc.components[0])

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_visible_comment_on_a_turned_part_is_reported(self) -> None:
        # Altium positions a visible designator or comment anew when the part turns
        self.record["NAMEON"], self.record["COMMENTON"] = "FALSE", "TRUE"
        r1 = self.r1
        moved = self.placement.set_pose(0, Pose(r1.x, r1.y, 90.0, False), locked=False)
        self.assertTrue(moved.visible_text_turned)

    def test_visible_designator_on_a_pure_move_is_not_reported(self) -> None:
        self.record["NAMEON"], self.record["COMMENTON"] = "TRUE", "TRUE"
        r1 = self.r1
        moved = self.placement.set_pose(0, Pose(r1.x + 10000, r1.y, r1.rotation, False), False)
        self.assertTrue(moved.moved)
        self.assertFalse(moved.visible_text_turned)

    def test_hidden_texts_on_a_turned_part_are_not_reported(self) -> None:
        self.record["NAMEON"], self.record["COMMENTON"] = "FALSE", "FALSE"
        r1 = self.r1
        moved = self.placement.set_pose(0, Pose(r1.x, r1.y, 90.0, False), locked=False)
        self.assertFalse(moved.visible_text_turned)

    def test_a_change_marks_the_document_modified(self) -> None:
        # views on the same document (FabView, SVG) drop their caches by this token
        doc, r1 = self.session.doc, self.r1
        token = doc._modification_token
        self.placement.set_pose(0, r1, locked=self.record.get("LOCKED") == "TRUE")
        self.assertEqual(doc._modification_token, token)  # nothing changed
        self.placement.set_pose(0, Pose(r1.x + 10000, r1.y, r1.rotation, False), False)
        self.assertNotEqual(doc._modification_token, token)
        token = doc._modification_token
        self.placement.set_pose(0, Pose(r1.x + 10000, r1.y, r1.rotation, False), True)  # lock
        self.assertNotEqual(doc._modification_token, token)

    def test_outline_boundary_is_half_open(self) -> None:
        # assumed (no Altium part on the outline): ray casting counts the lower edge as inside
        # and the upper one as outside, so a point on a shared edge belongs to one side only
        xs = sorted({x for x, _ in self.placement._outline})
        ys = sorted({y for _, y in self.placement._outline})
        middle = (xs[0] + xs[-1]) // 2
        self.assertTrue(self.placement.inside(middle, ys[0]))
        self.assertFalse(self.placement.inside(middle, ys[-1]))
        self.assertTrue(self.placement.inside(middle, ys[0] + 1))
        self.assertFalse(self.placement.inside(middle, ys[0] - 1))


class PlaceLinesTest(unittest.TestCase):
    """PLACE and KEEPOUT rules as PlaceOnPcb.pas (template tools/PlaceOnPcb.pas) has them."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.pcb = Path(self.tmp.name) / "board.PcbDoc"
        make_board(self.pcb)
        self.session = PcbSession.open(self.pcb)
        self.placer = Placer(self.session)
        self.p = self.placer.point("0", "0")
        self.q = self.placer.point("50800", "0")
        self.width = um_to_iu(500)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_keepout_only_counts_tracks_on_the_keepout_layer(self) -> None:
        # KeepoutDa filters eKeepOutLayer
        self.session.add_track(self.p, self.q, self.width, am.PcbLayer.TOP)
        self.assertIsNone(self.placer.find_keepout(self.p, self.q, self.width))
        result = self.placer.apply(["KEEPOUT|0|0|50800|0|500"])
        self.assertEqual(result.keepouts, 1, result.log)
        self.assertIn("keep-out placed: KEEPOUT|0|0|50800|0|500", result.log)

    def test_keepout_ends_match_within_less_than_100_units(self) -> None:
        # KeepoutDa: Abs(Obj.X1 - X1) < 100
        off = (self.p[0] + KEEPOUT_TOLERANCE, self.p[1])
        self.session.add_track(off, self.q, self.width, am.PcbLayer.KEEPOUT)
        self.assertIsNone(self.placer.find_keepout(self.p, self.q, self.width))
        near = (self.p[0], self.p[1] + KEEPOUT_TOLERANCE - 1)
        self.session.add_track(self.q, near, self.width, am.PcbLayer.KEEPOUT)
        self.assertIsNotNone(self.placer.find_keepout(self.p, self.q, self.width))

    def test_keepout_width_matches_within_less_than_100_units(self) -> None:
        # KeepoutDa: Abs(Obj.Width - W) < 100
        self.session.add_track(self.p, self.q, self.width + KEEPOUT_TOLERANCE, am.PcbLayer.KEEPOUT)
        self.assertIsNone(self.placer.find_keepout(self.p, self.q, self.width))
        self.session.add_track(
            self.p, self.q, self.width - KEEPOUT_TOLERANCE + 1, am.PcbLayer.KEEPOUT
        )
        self.assertIsNotNone(self.placer.find_keepout(self.p, self.q, self.width))

    def test_a_keepout_line_is_work(self) -> None:
        self.assertTrue(has_work(["KEEPOUT|0|0|50800|0|500"]))
        self.assertTrue(has_work(["# notes", "PLACE|R1|0|0|0|TOP"]))
        self.assertFalse(has_work(["# notes", "MOVE|R1"]))

    def test_kind_is_read_without_surrounding_blanks(self) -> None:
        # the command strips every line (read_lines); Placer.apply gives the same result
        result = self.placer.apply([" PLACE|R1|12700|25400|0|TOP", "\tKEEPOUT|0|0|50800|0|500"])
        self.assertEqual((result.placed, result.keepouts, result.problems), (1, 1, 0), result.log)

    def test_only_fest_locks(self) -> None:
        # Fest := UpperCase(Fld(Line, 6)) = 'FEST'; without it the part is made movable
        result = self.placer.apply(["PLACE|R2|12700|12700|0|BOTTOM|X"])
        self.assertEqual(result.problems, 0, result.log)
        self.assertEqual(self.session.doc.components[1].raw_record["LOCKED"], "FALSE")
        self.assertIn("placed: R2 BOTTOM 0 deg", result.log)


class PlaceCommandTest(unittest.TestCase):
    """Input and output branches of ``cfx pcb place`` (board in its own folder)."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.board_dir = root / "board"
        self.board_dir.mkdir()
        self.pcb = self.board_dir / "board.PcbDoc"
        make_board(self.pcb)
        self.sibling = root / "jobs"
        self.sibling.mkdir()
        time.sleep(0.02)
        self.job = self.board_dir / "placement.txt"
        self.job.write_text("PLACE|R1|12700|25400|90|BOTTOM|FEST\r\n", encoding="utf-8")
        patcher = mock.patch.object(guard, "altium_running", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def r1_layer(self, path: Path) -> str:
        return am.AltiumPcbDoc.from_file(path).components[0].raw_record["LAYER"]

    def test_force_applies_a_job_from_a_sibling_folder(self) -> None:
        job = self.sibling / "placement.txt"
        job.write_text("PLACE|R1|12700|25400|90|BOTTOM\n", encoding="utf-8")
        code, _, err = run_cfx("pcb", "place", str(job), "--pcb", str(self.pcb), "--force")
        self.assertEqual(code, 0, err)
        log = (self.sibling / "placement.log").read_text(encoding="utf-8")
        self.assertIn("placed: R1 BOTTOM 90 deg", log)
        self.assertEqual(self.r1_layer(self.pcb), "BOTTOM")

    def test_out_inside_the_job_folder_is_refused(self) -> None:
        job = self.sibling / "placement.txt"
        job.write_text("PLACE|R1|12700|25400|90|BOTTOM\n", encoding="utf-8")
        before = self.pcb.read_bytes()
        out = self.sibling / "copy"
        code, _, err = run_cfx(
            "pcb", "place", str(job), "--pcb", str(self.pcb), "--force", "--out", str(out)
        )
        self.assertEqual(code, 2)
        self.assertIn("lies inside the source folder", err)
        self.assertFalse(out.exists())
        self.assertEqual(self.pcb.read_bytes(), before)

    def test_out_log_has_windows_line_ends_and_written_names_the_pcbdoc(self) -> None:
        out = self.sibling / "copy"
        code, stdout, err = run_cfx("pcb", "place", str(self.job), "--out", str(out))
        self.assertEqual(code, 0, err)
        data = (out / "placement.log").read_bytes()  # as in place (WriteSession.write_text)
        self.assertIn(b"\r\n", data)
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))
        written = [line for line in stdout.splitlines() if line.startswith("written: ")]
        self.assertEqual(len(written), 1, stdout)
        self.assertEqual(
            Path(written[0].removeprefix("written: ")), (out / "board.PcbDoc").resolve()
        )
        self.assertEqual(self.r1_layer(out / "board.PcbDoc"), "BOTTOM")

    def test_job_as_old_as_the_board_is_accepted(self) -> None:
        # PlaceOnPcb.pas asks only if FileAge(placement) < FileAge(board)
        stamp = self.pcb.stat().st_mtime_ns
        os.utime(self.job, ns=(stamp, stamp))
        code, _, err = run_cfx("pcb", "place", str(self.job))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.r1_layer(self.pcb), "BOTTOM")

    def test_keepout_only_job_needs_no_force(self) -> None:
        self.job.write_text("KEEPOUT|0|0|50800|0|500\n", encoding="utf-8")
        code, _, err = run_cfx("pcb", "place", str(self.job))
        self.assertEqual(code, 0, err)
        doc = am.AltiumPcbDoc.from_file(self.pcb)
        keepouts = [t for t in doc.tracks if int(t.layer) == int(am.PcbLayer.KEEPOUT)]
        self.assertEqual(len(keepouts), 1)

    def test_unreadable_pcbdoc_is_an_input_error(self) -> None:
        self.pcb.write_bytes(b"not a pcbdoc")
        os.utime(self.job)  # newer than the board again
        code, _, err = run_cfx("pcb", "place", str(self.job))
        self.assertEqual(code, 2, err)
        self.assertIn("cannot read board.PcbDoc", err)
        self.assertEqual(self.pcb.read_bytes(), b"not a pcbdoc")
        self.assertFalse(self.job.with_suffix(".log").exists())

    def test_pcbdoc_at_the_log_path_is_refused(self) -> None:
        log = self.job.with_suffix(".log")
        log.write_bytes(self.pcb.read_bytes())
        code, _, err = run_cfx("pcb", "place", str(self.job), "--pcb", str(log), "--force")
        self.assertEqual(code, 2, err)
        self.assertIn("would replace placement.log", err)
        self.assertEqual(log.read_bytes(), self.pcb.read_bytes())


if __name__ == "__main__":
    unittest.main()

"""Tests for the embedded model list that cfx pcb place keeps (rule 4 in research/m1a.md).

Altium keeps one Models/Data entry per (model id, ROTX, ROTY, ROTZ with 3 decimals, DZ) of an
embedded model body, in the order of first use in ComponentBodies6 (493 of 493 DA08 states),
and writes MODEL.3D.ROTZ with 3 decimals. The fixture tests use the board of test_pcb_place
(R1 on top at 0 degrees, R2 on the bottom at 90 degrees, R3 outside the board, all with one
embedded model; altium-monkey stores a single entry for it) and give single bodies values the
DA08 data never shows: fractional ROTZ, ROTX, ROTY, DZ and a lower-case model id. The DA08
test replays a PlaceOnPcb run and checks that every model keeps its own STEP payload; it needs
CFX_TESTDATA and is skipped without it.
"""

from __future__ import annotations

import hashlib
import re
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

import altium_monkey as am
from altium_monkey.altium_pcbdoc import _component_body_uses_model_placement

from copperfox.io.pcb import PcbSession
from copperfox.pcb.place import Placer
from copperfox.pcb.pose import Placement, Pose, _patch_properties, pose_of
from test_pcb_place import TESTDATA, first_use, history, job_text, make_board, model_keys, of


def model_body(doc: am.AltiumPcbDoc, index: int):
    """The embedded model body of component ``index`` (the other body is extruded)."""
    (body,) = [
        b for b in of(doc, "component_bodies", index) if _component_body_uses_model_placement(b)
    ]
    return body


def rotz_text(body) -> str:
    """MODEL.3D.ROTZ as stored in the body's property text."""
    return re.search(rb"MODEL\.3D\.ROTZ=([^|\x00]*)", body._properties_raw)[1].decode()


class ModelListTest(unittest.TestCase):
    """The model key, the ROTZ rounding and the order of the rebuilt list on the fixture."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.pcb = self.folder / "board.PcbDoc"
        make_board(self.pcb)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def patch_board(self, index: int, values: dict[str, str]) -> None:
        """Rewrite keys of a model body's property text in the saved board, so that the
        placement reads them from a file as it reads Altium's."""
        session = PcbSession.open(self.pcb)
        _patch_properties(model_body(session.doc, index), values)
        session.save(self.pcb)

    def turn(self, session: PcbSession, poses: dict[int, float]) -> None:
        """Turn components in place (same side) to the given rotations, then finish."""
        placement = Placement(session)
        for index, rotation in poses.items():
            p = pose_of(session.doc.components[index])
            placement.set_pose(index, Pose(p.x, p.y, rotation, p.bottom), locked=False)
        placement.finish()

    def reopen(self, session: PcbSession) -> am.AltiumPcbDoc:
        out = self.folder / "out.PcbDoc"
        session.save(out)
        return am.AltiumPcbDoc.from_file(out)

    def test_turned_rotz_is_kept_with_three_decimals(self) -> None:
        # Altium writes MODEL.3D.ROTZ and the Models/Data ROTZ with 3 decimals; a fractional
        # ROTZ is assumed (every DA08 body has a whole-degree one). 2.058 + 90 is
        # 92.05799999999999 in binary64, 12.345 + 90 is exactly the nearest double to 102.345.
        for start, end in (("2.058", 92.058), ("12.345", 102.345)):
            with self.subTest(rotz=start):
                make_board(self.pcb)
                self.patch_board(0, {"MODEL.3D.ROTZ": start})
                session = PcbSession.open(self.pcb)
                self.turn(session, {0: 90.0})
                body = model_body(session.doc, 0)
                # in memory the value that is saved, not the unrounded sum; for 2.058 only this
                # check sees round(rotz, 3): the saved text is formatted with 3 decimals and the
                # model key rounds to 6, so the saved bytes are the same without it
                self.assertEqual(body.model_3d_rotz, end)
                self.assertEqual(rotz_text(body), f"{end:.3f}")
                doc = self.reopen(session)
                self.assertEqual(model_body(doc, 0).model_3d_rotz, end)
                self.assertEqual(model_keys(doc), first_use(doc))  # the entry has 3 decimals
                self.assertIn(end, [key[3] for key in model_keys(doc)])

    def test_entries_differ_in_roty(self) -> None:
        # R1 and R3 both end at ROTZ 180; R3's body has ROTY 45 (assumed: no DA08 body has a
        # ROTY that differs between copies of one model), so they need two entries
        self.patch_board(2, {"MODEL.3D.ROTY": "45.000"})
        session = PcbSession.open(self.pcb)
        self.turn(session, {0: 90.0, 2: 90.0})
        doc = self.reopen(session)
        self.assertEqual(model_keys(doc), first_use(doc))
        at_180 = sorted(key[2] for key in model_keys(doc) if key[3] == 180.0)
        self.assertEqual(at_180, [0.0, 45.0])

    def test_new_entry_takes_rotx_roty_and_dz_of_its_body(self) -> None:
        # assumed values, as above: no DA08 body of an embedded model has ROTX 30 or DZ 10 mil
        self.patch_board(
            2, {"MODEL.3D.ROTX": "30.000", "MODEL.3D.ROTY": "45.000", "MODEL.3D.DZ": "10mil"}
        )
        session = PcbSession.open(self.pcb)
        self.turn(session, {2: 90.0})
        doc = self.reopen(session)
        self.assertEqual(model_keys(doc), first_use(doc))
        (model_id, *_), *_ = model_keys(doc)
        self.assertIn((model_id, 30.0, 45.0, 180.0, 100000.0), model_keys(doc))  # DZ in units

    def test_model_id_compares_without_case(self) -> None:
        # Altium writes model ids as upper-case GUIDs; a lower-case one in a body is assumed
        # to name the same model (GUIDs compare without case)
        model_id = str(model_body(am.AltiumPcbDoc.from_file(self.pcb), 0).model_id)
        self.patch_board(0, {"MODELID": model_id.lower()})
        session = PcbSession.open(self.pcb)
        self.turn(session, {0: 90.0})
        doc = self.reopen(session)
        self.assertEqual(model_keys(doc), first_use(doc))  # R1's entry at 180 is there
        self.assertIn(180.0, [key[3] for key in model_keys(doc)])

    def test_noise_below_three_decimals_makes_no_entry(self) -> None:
        # float noise far below the 3 decimals Altium writes must not split an entry
        # (research/m1a.md: duplicate entries through an unrounded ROTZ). The noise is set in
        # memory: every DA08 value has at most 3 decimals. The key rounds to 6 decimals, so a
        # value with 4 to 6 decimals would still get its own entry; no file Altium writes has one.
        session = PcbSession.open(self.pcb)
        model_body(session.doc, 2).model_3d_rotz = 90.0 + 1e-9  # R3; R1 stays at 90
        self.turn(session, {1: 180.0})  # R2 turns, so the list is rebuilt
        doc = self.reopen(session)
        self.assertEqual(model_keys(doc), first_use(doc))  # one entry for ROTZ 90
        self.assertEqual([key[3] for key in model_keys(doc)].count(90.0), 1)

    def test_same_entries_in_a_new_order(self) -> None:
        # the set of keys stays, the first use changes: the list must follow first use
        session = PcbSession.open(self.pcb)
        self.turn(session, {0: 270.0})  # R1's body 90 -> 360 (a turned top zero)
        self.assertEqual([key[3] for key in model_keys(session.doc)], [360.0, 0.0, 90.0])
        self.turn(session, {0: 0.0, 2: 270.0})  # R1 back to 90, R3's body 90 -> 360
        doc = self.reopen(session)
        self.assertEqual([key[3] for key in model_keys(doc)], [90.0, 0.0, 360.0])
        self.assertEqual(model_keys(doc), first_use(doc))


@unittest.skipUnless(TESTDATA, "CFX_TESTDATA not set")
class AltiumPayloadTest(unittest.TestCase):
    """Each model id keeps its STEP payload (Models/<i>) when the list is rebuilt."""

    RUNS = (  # project, job at a DA08_CPU git commit, history before, after
        ("DA08_CPU", "0d11820:placement.txt", 33, 34),  # P12 19 moved, 3 rotated
        ("DA08_CPU_Probe", "0d11820:placement.txt", 5, 6),  # P14 64 moved
    )

    def setUp(self) -> None:
        self.root = Path(TESTDATA)
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    @staticmethod
    def payloads(doc: am.AltiumPcbDoc) -> dict[str, set[str]]:
        """Model id -> hashes of the payloads stored with its entries."""
        doc._ensure_authoring_builder()
        found: dict[str, set[str]] = defaultdict(set)
        for spec in doc._authoring_builder._embedded_models:
            digest = hashlib.sha256(spec.embedded_payload).hexdigest()
            found[str(spec.model.id).upper()].add(digest)
        return dict(found)

    def test_payloads_match_altium(self) -> None:
        for project, job, before, after in self.RUNS:
            with self.subTest(project=project, job=job):
                session = PcbSession.open(history(self.root / project, before, self.folder))
                result = Placer(session).apply(job_text(self.root, job).splitlines())
                self.assertEqual(result.problems, 0, result.log)
                ours = self.folder / "ours.PcbDoc"
                session.save(ours)
                mine = am.AltiumPcbDoc.from_file(ours)
                altium = am.AltiumPcbDoc.from_file(history(self.root / project, after, self.folder))
                self.assertNotEqual(model_keys(mine), [])
                self.assertEqual(self.payloads(mine), self.payloads(altium))
                for ids in self.payloads(mine).values():  # one STEP file per model
                    self.assertEqual(len(ids), 1)


if __name__ == "__main__":
    unittest.main()

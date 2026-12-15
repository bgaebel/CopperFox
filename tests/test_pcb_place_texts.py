"""Tests for the designator and comment texts of a placed component (copperfox.pcb.pose).

Altium keeps an autopositioned designator or comment (a non-zero NAMEAUTOPOSITION or
COMMENTAUTOPOSITION in the Components6 record) at its offset from the component origin, x
negated on a flip, rotation unchanged. A manual one (no key, or the key 0) turns with the part
like a free text: anchor and snap point by the point rule, the rotation turned. The fixture tests
use the board of test_pcb_place with a hidden comment added to every component. The regression
tests replay two pose changes Altium saved in the DA08 History (Mainboard ~(28)->~(29), manual
texts only; PowerSupply ~(13)->~(14), manual and autopositioned) and compare the hidden
designator and comment texts; they need CFX_TESTDATA and are skipped without it.
"""

from __future__ import annotations

import copy
import tempfile
import unittest
import zipfile
from pathlib import Path

import altium_monkey as am

from copperfox.io.pcb import PcbSession
from copperfox.pcb.pose import Placement, Pose, pose_of
from test_pcb_place import IU, TESTDATA, X0, Y0, make_board, of

NAME, COMMENT = "NAMEAUTOPOSITION", "COMMENTAUTOPOSITION"
DX, DY = 1230000, -470000  # the move that comes with every turn below
TOP_OVERLAY, BOTTOM_OVERLAY = 33, 34


def own_text(doc: am.AltiumPcbDoc, index: int, kind: str):
    """The designator (``kind`` 'des') or comment ('cmt') text of component ``index``."""
    (text,) = [
        t for t in of(doc, "texts", index) if (t.is_designator if kind == "des" else t.is_comment)
    ]
    return text


def free_text(doc: am.AltiumPcbDoc, index: int):
    """The free text 'X' of component ``index``."""
    (text,) = [t for t in of(doc, "texts", index) if not (t.is_designator or t.is_comment)]
    return text


def fields(text) -> tuple:
    """What the placement sets on a text: anchor, snap point, rotation, mirror and layer."""
    return (
        (text.x, text.y),
        (text.snap_point_x, text.snap_point_y),
        text.rotation,
        text.is_mirrored,
        int(text.layer),
    )


def quarter(dx: int, dy: int, quarters: int) -> tuple[int, int]:
    """(dx, dy) turned counter-clockwise by ``quarters`` times 90 degrees (exact)."""
    return [(dx, dy), (-dy, dx), (-dx, -dy), (dy, -dx)][quarters % 4]


def rigid(point: tuple[int, int], before: Pose, after: Pose) -> tuple[int, int]:
    """Point rule for poses at multiples of 90 degrees: to footprint space and back."""
    lx, ly = quarter(point[0] - before.x, point[1] - before.y, -round(before.rotation / 90))
    if before.bottom != after.bottom:
        ly = -ly
    bx, by = quarter(lx, ly, round(after.rotation / 90))
    return after.x + bx, after.y + by


def offset(point: tuple[int, int], before: Pose, after: Pose) -> tuple[int, int]:
    """Autoposition rule: the offset from the origin stays, x negated on a flip."""
    dx, dy = point[0] - before.x, point[1] - before.y
    return after.x + (-dx if before.bottom != after.bottom else dx), after.y + dy


class OwnTextFixtureTest(unittest.TestCase):
    """Designator and comment on the fixture board: autoposition keys against manual texts."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.pcb = self.folder / "board.PcbDoc"
        make_board(self.pcb)
        # every component gets a hidden comment (rotation: designator + 90) and both texts a
        # snap point apart from the anchor, as Altium's own texts have
        session = PcbSession.open(self.pcb)
        doc = session.doc
        for index in range(len(doc.components)):
            designator = own_text(doc, index, "des")
            designator.snap_point_x += 20 * IU
            designator.snap_point_y += 5 * IU
            comment = copy.deepcopy(designator)
            comment.is_designator, comment.is_comment = False, True
            comment.text_content, comment.widestring_index = "10k", None
            comment.x, comment.y = designator.x + 40 * IU, designator.y - 110 * IU
            comment.snap_point_x, comment.snap_point_y = comment.x + 30 * IU, comment.y + 10 * IU
            comment.rotation = (designator.rotation + 90) % 360
            doc.texts.append(comment)
        session.save(self.pcb)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def place(
        self, keys: dict[str, dict[str, str]], moves: list[tuple[str, Pose]]
    ) -> tuple[am.AltiumPcbDoc, am.AltiumPcbDoc]:
        """Set Components6 keys, apply the poses in order in one Placement; the board before
        and after, saved and read again."""
        session = PcbSession.open(self.pcb)
        placement = Placement(session)
        for designator, values in keys.items():
            session.doc.components[placement.find(designator)].raw_record.update(values)
        before = am.AltiumPcbDoc.from_file(self.pcb)
        for designator, target in moves:
            placement.set_pose(placement.find(designator), target, locked=False)
        placement.finish()
        out = self.folder / "out.PcbDoc"
        session.save(out)
        return before, am.AltiumPcbDoc.from_file(out)

    def assert_offset(self, old, new, before: Pose, after: Pose) -> None:
        """``new`` is ``old`` moved by the autoposition rule."""
        (anchor, snap, rotation, mirrored, _), got = fields(old), fields(new)
        flipped = before.bottom != after.bottom
        self.assertEqual(got[0], offset(anchor, before, after), "anchor")
        self.assertEqual(got[1], offset(snap, before, after), "snap point")
        self.assertEqual(got[2], rotation, "rotation")  # the offset rule never turns it
        self.assertEqual(got[3], mirrored != flipped, "mirror")
        self.assertEqual(got[4], BOTTOM_OVERLAY if after.bottom else TOP_OVERLAY, "layer")

    def assert_rigid(self, old, new, before: Pose, after: Pose, rotation: float) -> None:
        """``new`` is ``old`` turned with the part, ending at ``rotation``."""
        (anchor, snap, _, mirrored, _), got = fields(old), fields(new)
        flipped = before.bottom != after.bottom
        self.assertEqual(got[0], rigid(anchor, before, after), "anchor")
        self.assertEqual(got[1], rigid(snap, before, after), "snap point")
        self.assertEqual(got[2], rotation, "rotation")
        self.assertEqual(got[3], mirrored != flipped, "mirror")
        self.assertEqual(got[4], BOTTOM_OVERLAY if after.bottom else TOP_OVERLAY, "layer")

    def test_autopositioned_designator_keeps_its_offset_on_a_turn(self) -> None:
        # Altium: hidden designators with NAMEAUTOPOSITION=1 on turns without a flip keep their
        # rotation (299 of 299) and the offset of their snap point in 179 of them; the other 120
        # sit neither at the offset nor at the turned point (Altium places them anew; cfx keeps
        # the documented offset rule). Research own_texts.txt. The comment of the same part has
        # no key and turns with it (113 of 113 hidden manual comments)
        start = Pose(X0, Y0, 0.0, False)
        target = Pose(X0 + DX, Y0 + DY, 90.0, False)
        before, after = self.place({"R1": {NAME: "1"}}, [("R1", target)])
        self.assert_offset(own_text(before, 0, "des"), own_text(after, 0, "des"), start, target)
        self.assert_rigid(
            own_text(before, 0, "cmt"), own_text(after, 0, "cmt"), start, target, 180.0
        )

    def test_autopositioned_designator_keeps_its_offset_on_a_flip(self) -> None:
        # Altium: hidden autopositioned comments on flips keep their rotation and toggle the
        # mirror (24 of 24); 18 of them keep the offset with x negated (AnalogBoard ~(5)->~(6)
        # J3, J5, J6), the other 6 are placed anew. The manual comment is mirrored
        # like a free text: assumed, no Altium flip of a manual designator or comment on record
        start = Pose(X0, Y0, 0.0, False)
        target = Pose(X0 + DX, Y0 + DY, 90.0, True)
        before, after = self.place({"R1": {NAME: "1"}}, [("R1", target)])
        self.assert_offset(own_text(before, 0, "des"), own_text(after, 0, "des"), start, target)
        # comment at 90 on the top side: local 90, at BOTTOM 90 it reads 90 + 180 - 90
        self.assert_rigid(
            own_text(before, 0, "cmt"), own_text(after, 0, "cmt"), start, target, 180.0
        )

    def test_manual_texts_turn_with_the_part(self) -> None:
        # Altium: hidden manual designators (49 of 49) and comments (113 of 113) on clean turns
        # follow the point rule for anchor and snap point and turn by the angle the part turns
        cases = (
            ("R1", Pose(X0, Y0, 0.0, False), Pose(X0 + DX, Y0 + DY, 90.0, False), 90.0, 180.0),
            # the bottom side: R2 at 90 degrees, its designator mirrored at 90, comment at 180
            (
                "R2",
                Pose(18000000, 27000000, 90.0, True),
                Pose(18000000 + DX, 27000000 + DY, 180.0, True),
                180.0,
                270.0,
            ),
        )
        for name, start, target, designator_rotation, comment_rotation in cases:
            with self.subTest(component=name):
                before, after = self.place({}, [(name, target)])
                index = int(name[1:]) - 1
                self.assertEqual(pose_of(before.components[index]), start)
                self.assert_rigid(
                    own_text(before, index, "des"),
                    own_text(after, index, "des"),
                    start,
                    target,
                    designator_rotation,
                )
                self.assert_rigid(
                    own_text(before, index, "cmt"),
                    own_text(after, index, "cmt"),
                    start,
                    target,
                    comment_rotation,
                )

    def test_manual_texts_flip_like_free_texts(self) -> None:
        # Assumed (no Altium flip of a manual designator or comment on record): a flip at the
        # same place mirrors y about the origin, the rotation reads 180 - local, mirror toggled
        start = Pose(X0, Y0, 0.0, False)
        target = Pose(X0, Y0, 0.0, True)
        before, after = self.place({}, [("R1", target)])
        designator, comment = own_text(after, 0, "des"), own_text(after, 0, "cmt")
        old_designator, old_comment = own_text(before, 0, "des"), own_text(before, 0, "cmt")
        self.assertEqual(
            (designator.x, designator.y), (old_designator.x, 2 * Y0 - old_designator.y)
        )
        self.assert_rigid(old_designator, designator, start, target, 180.0)
        self.assert_rigid(old_comment, comment, start, target, 90.0)
        self.assertTrue(designator.is_mirrored and comment.is_mirrored)

    def test_manual_text_turned_to_zero_points_to_zero(self) -> None:
        # R1 comment at 90 degrees, part TOP 0 -> TOP 270: 90 + 270 is a direction of 0 (the
        # stored form, 0 or 360, is checked by the expected failure below)
        start, target = Pose(X0, Y0, 0.0, False), Pose(X0 + DX, Y0 + DY, 270.0, False)
        before, after = self.place({}, [("R1", target)])
        old, new = own_text(before, 0, "cmt"), own_text(after, 0, "cmt")
        self.assertIn(new.rotation, (0.0, 360.0))
        self.assert_rigid(old, new, start, target, new.rotation)

    def test_manual_text_turned_to_zero_is_stored_0(self) -> None:
        """A manual designator or comment whose turned rotation is 0 is stored 0, as Altium
        writes it: 30 of 30 such texts on clean top
        turns in the DA08 history (24 hidden, 6 visible: BridgeExcitation-Rev10 ~(5)->~(6) R311
        to R316, PowerSupply ~(14)->~(15) C203, Mainboard ~(32)->~(33) LA203), while free texts
        on the same turns are stored 360 (107 of 107)."""
        _, after = self.place({}, [("R1", Pose(X0 + DX, Y0 + DY, 270.0, False))])
        self.assertEqual(own_text(after, 0, "cmt").rotation, 0.0)

    def test_comment_follows_its_own_key(self) -> None:
        # each text reads its own key: Altium's records carry them apart (PowerSupply C231 to
        # C233: COMMENTAUTOPOSITION=3 without NAMEAUTOPOSITION; the regression test below)
        start = Pose(X0, Y0, 0.0, False)
        target = Pose(X0 + DX, Y0 + DY, 90.0, False)
        for keys, auto in (({COMMENT: "3"}, "cmt"), ({NAME: "1"}, "des")):
            with self.subTest(keys=keys):
                before, after = self.place({"R1": keys}, [("R1", target)])
                for kind, rotation in (("des", 90.0), ("cmt", 180.0)):
                    old, new = own_text(before, 0, kind), own_text(after, 0, kind)
                    if kind == auto:
                        self.assert_offset(old, new, start, target)
                    else:
                        self.assert_rigid(old, new, start, target, rotation)

    def test_key_0_counts_as_manual(self) -> None:
        # the documented rule is "non-zero"; assumed, the DA08 boards only hold the values 1
        # (NAMEAUTOPOSITION) and 3 (COMMENTAUTOPOSITION)
        start = Pose(X0, Y0, 0.0, False)
        target = Pose(X0 + DX, Y0 + DY, 90.0, False)
        before, after = self.place({"R1": {NAME: "0", COMMENT: "0"}}, [("R1", target)])
        for kind, rotation in (("des", 90.0), ("cmt", 180.0)):
            with self.subTest(kind=kind):
                self.assert_rigid(
                    own_text(before, 0, kind), own_text(after, 0, kind), start, target, rotation
                )

    def test_keys_are_read_per_component(self) -> None:
        # R1 autopositioned, R3 manual, moved in one Placement in either order
        r1 = (Pose(X0, Y0, 0.0, False), Pose(X0 + DX, Y0 + DY, 90.0, False))
        r3 = (Pose(40000000, Y0, 0.0, False), Pose(40000000 + DX, Y0 + DY, 90.0, False))
        keys = {"R1": {NAME: "1", COMMENT: "3"}}
        for order in ((("R1", r1), ("R3", r3)), (("R3", r3), ("R1", r1))):
            with self.subTest(first=order[0][0]):
                before, after = self.place(keys, [(name, poses[1]) for name, poses in order])
                for kind, rotation in (("des", 90.0), ("cmt", 180.0)):
                    self.assert_offset(own_text(before, 0, kind), own_text(after, 0, kind), *r1)
                    self.assert_rigid(
                        own_text(before, 2, kind), own_text(after, 2, kind), *r3, rotation
                    )

    def test_free_text_turns_with_an_autopositioned_part(self) -> None:
        # the keys belong to the designator and comment only
        start = Pose(X0, Y0, 0.0, False)
        target = Pose(X0 + DX, Y0 + DY, 90.0, False)
        before, after = self.place({"R1": {NAME: "1", COMMENT: "3"}}, [("R1", target)])
        self.assert_rigid(free_text(before, 0), free_text(after, 0), start, target, 120.0)


def state(project: Path, board: str, number: int, folder: Path) -> Path:
    """Copy History version ``number`` of a PcbDoc into ``folder`` (read-only on the source;
    some History zips lack the .Zip suffix)."""
    base = project / "History" / f"{board}.~({number}).PcbDoc"
    source = next(p for p in (base.with_name(base.name + ".Zip"), base) if p.exists())
    target = folder / f"{board}_{number}.PcbDoc"
    if zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as z:
            (name,) = [n for n in z.namelist() if n.lower().endswith(".pcbdoc")]
            target.write_bytes(z.read(name))
    else:
        target.write_bytes(source.read_bytes())
    return target


@unittest.skipUnless(TESTDATA, "CFX_TESTDATA not set")
class OwnTextHistoryTest(unittest.TestCase):
    """Replay pose changes Altium saved and compare the hidden designator and comment texts."""

    def setUp(self) -> None:
        self.root = Path(TESTDATA)
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def replay(self, project: str, board: str, before: int, after: int, anchor_tolerance: int):
        """Apply every changed pose of ``after`` to ``before``, save, and compare each hidden
        designator and comment of the changed parts with Altium's; the compared names."""
        source = state(self.root / project, board, before, self.folder)
        altium = am.AltiumPcbDoc.from_file(state(self.root / project, board, after, self.folder))
        session = PcbSession.open(source)
        placement = Placement(session)
        changed = []
        for i, (mine, theirs) in enumerate(
            zip(session.doc.components, altium.components, strict=True)
        ):
            ra = theirs.raw_record
            self.assertEqual(mine.raw_record["UNIQUEID"], ra["UNIQUEID"])
            if any(mine.raw_record.get(k) != ra.get(k) for k in ("X", "Y", "ROTATION", "LAYER")):
                placement.set_pose(i, pose_of(theirs), ra.get("LOCKED") == "TRUE")
                changed.append(i)
        placement.finish()
        ours = self.folder / "ours.PcbDoc"
        session.save(ours)
        doc = am.AltiumPcbDoc.from_file(ours)
        compared = []
        for i in changed:
            record = altium.components[i].raw_record
            for kind, shown in (("des", "NAMEON"), ("cmt", "COMMENTON")):
                if record.get(shown) == "TRUE":
                    continue  # Altium positions a visible one anew on a turn
                name = f"{altium.components[i].designator} {kind}"
                with self.subTest(text=name):
                    (anchor, snap, *rest), (anchor_a, snap_a, *rest_a) = (
                        fields(own_text(doc, i, kind)),
                        fields(own_text(altium, i, kind)),
                    )
                    self.assertEqual(snap, snap_a)
                    self.assertEqual(rest, rest_a)  # rotation, mirror, layer
                    for ours_c, theirs_c in zip(anchor, anchor_a, strict=True):
                        self.assertLessEqual(abs(ours_c - theirs_c), anchor_tolerance, anchor)
                compared.append(name)
        return compared

    def test_mainboard_manual_texts_turn_with_the_parts(self) -> None:
        """Mainboard ~(28)->~(29): R209 to R227 turn 0 -> 90 or 270 (R225, R226, R227: 0 -> 270)
        and SW100 moves; no record has an autoposition key, every text is hidden. Altium's
        anchors, snap points and rotations equal the point rule and the turned angle exactly."""
        compared = self.replay("DA08_Mainboard", "DA08_Mainboard", 28, 29, anchor_tolerance=0)
        for name in ("R225", "R226", "R227"):
            self.assertIn(f"{name} des", compared)
            self.assertIn(f"{name} cmt", compared)
        self.assertEqual(len(compared), 40)

    def test_powersupply_manual_and_autopositioned_texts(self) -> None:
        """PowerSupply ~(13)->~(14): C203 turns 90 -> 180 without keys (hidden comment rigid,
        90 -> 180); U210 (keys 1 and 3) turns 180 -> 0, C231 and C233 (COMMENTAUTOPOSITION=3
        only) turn, J101 moves on the bottom side: their hidden texts keep the offset."""
        # Altium's snap points match exactly; the anchors of C203's comment and U200's texts
        # are 1 unit off the point rule in Altium's file (anchor and snap point are stored
        # apart; Altium's rounding of the anchor is not established), so the anchor gets 1 unit
        compared = self.replay("DA08_PowerSupply", "DA08_PowerSupply", 13, 14, anchor_tolerance=1)
        for name in ("C203 cmt", "U210 cmt", "C231 cmt", "C233 cmt", "J101 des", "U200 des"):
            self.assertIn(name, compared)
        self.assertEqual(len(compared), 17)


if __name__ == "__main__":
    unittest.main()

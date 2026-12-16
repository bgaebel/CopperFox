"""Tests for the pour write path (copperfox.io.pour_records, PcbSession.save).

The unit tests build small boards with altium-monkey, so no design data is needed. The
regression tests replay polygon edits against the states Altium saved (History) and compare the
written files stream by stream; they need CFX_TESTDATA (the DA08 electronics folder) and are
skipped without it. Every expectation is computed from the reference files at test time.
"""

from __future__ import annotations

import itertools
import os
import re
import struct
import tempfile
import unittest
import uuid
import zipfile
from dataclasses import replace
from pathlib import Path

import altium_monkey as am
from altium_monkey.altium_ole import AltiumOleFile
from altium_monkey.altium_pcb_text_codec import decode_pcb_text_records
from altium_monkey.altium_pcbdoc_builder import PcbDocPrimitiveGuidRecord, PcbDocPrimitiveGuidsData
from shapely.geometry import Polygon, box

from copperfox.io.pcb import PcbSession
from copperfox.io.pour_records import (
    GUID_POLYGON,
    GUID_REGION,
    GUID_SHAPEBASED_REGION,
    GUID_SPLIT_PLANE,
    PourRecords,
    PourRecordsRefusal,
    delphi_float,
    gndflaechen_payload,
    layer_id,
    layer_text,
    mil_text,
    name_codes,
    piece_records,
    piece_rings,
    record_pairs,
    region_polygon,
)

TESTDATA = os.environ.get("CFX_TESTDATA")
GND_LAYERS = (("GND_TOP", 1), ("GND_MID1", 2), ("GND_MID2", 3), ("GND_BOTTOM", 32))
POUR_STREAMS = {
    "Polygons6/Data",
    "Polygons6/Header",
    "PrimitiveGuids/Data",
    "PrimitiveGuids/Header",
    "Regions6/Data",
    "Regions6/Header",
    "ShapeBasedRegions6/Data",
    "ShapeBasedRegions6/Header",
    "ExtendedPrimitiveInformation/Data",
}


# helpers -----------------------------------------------------------------------------------------


def streams(path: Path) -> dict[str, bytes]:
    """All OLE streams of a compound file by name."""
    ole = AltiumOleFile(str(path))
    try:
        return {"/".join(entry): ole.openstream(entry) for entry in ole.listdir()}
    finally:
        ole.close()


def differing(a: Path, b: Path) -> set[str]:
    """Names of the streams that differ (or exist in one file only)."""
    sa, sb = streams(a), streams(b)
    return {name for name in sa.keys() | sb.keys() if sa.get(name) != sb.get(name)}


def guid_rows(path: Path) -> list:
    """PrimitiveGuids rows of a saved file in table order."""
    return list(PcbDocPrimitiveGuidsData.from_bytes(streams(path)["PrimitiveGuids/Data"]).records)


def polygon_payloads(path: Path) -> list[bytes]:
    """Polygons6 record payloads of a saved file."""
    return decode_pcb_text_records(streams(path)["Polygons6/Data"], "Polygons6/Data")[1]


def save(session: PcbSession, folder: Path, name: str) -> Path:
    """Save the session into folder and check that altium-monkey reopens the file."""
    target = folder / name
    session.save(target)
    am.AltiumPcbDoc.from_file(target)
    return target


def state(project: Path, board: str, number: int, folder: Path) -> Path | None:
    """Copy History version ``number`` of a PcbDoc into folder; None if it is gone."""
    base = project / "History" / f"{board}.~({number}).PcbDoc"
    source = next((p for p in (base.with_name(base.name + ".Zip"), base) if p.exists()), None)
    if source is None:
        return None
    target = folder / f"{board}_{number}.PcbDoc"
    if zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as z:
            (name,) = [n for n in z.namelist() if n.lower().endswith(".pcbdoc")]
            target.write_bytes(z.read(name))
    else:
        target.write_bytes(source.read_bytes())
    return target


def states(project: Path, board: str) -> list[int]:
    """Numbers of the History versions of a PcbDoc, highest first."""
    pattern = re.compile(re.escape(board) + r"\.~\((\d+)\)\.PcbDoc", re.IGNORECASE)
    found = {
        int(m.group(1)) for p in (project / "History").iterdir() if (m := pattern.match(p.name))
    }
    return sorted(found, reverse=True)


def net_index(session: PcbSession, name: str) -> int:
    """Position of a net in Nets6."""
    return next(i for i, net in enumerate(session.doc.nets) if net.name == name)


def regions_of(session: PcbSession, index: int) -> list:
    """The Regions poured for polygon ``index``, in Regions6 order."""
    return [r for r in session.doc._authoring_builder.regions if r.polygon_index == index]


def assert_table_consistent(test: unittest.TestCase, path: Path) -> None:
    """Rows of polygons and pieces cover 0..n-1 in order; twins share their GUID."""
    doc = am.AltiumPcbDoc.from_file(path)
    rows = guid_rows(path)
    for type_id, count in (
        (GUID_REGION, len(doc.regions)),
        (GUID_SHAPEBASED_REGION, len(doc.shapebased_regions)),
    ):
        test.assertEqual([r.index for r in rows if r.type_id == type_id], list(range(count)))
    polygon_rows = [r.index for r in rows if r.type_id == GUID_POLYGON]
    test.assertEqual(polygon_rows, sorted(polygon_rows))
    test.assertLessEqual(len(polygon_rows), len(doc.polygons))
    region_guid = {r.index: r.guid for r in rows if r.type_id == GUID_REGION}
    shape_guid = {r.index: r.guid for r in rows if r.type_id == GUID_SHAPEBASED_REGION}
    for i, (region, shape) in enumerate(zip(doc.regions, doc.shapebased_regions, strict=True)):
        test.assertEqual(region.polygon_index, shape.polygon_index)
        if region.polygon_index != 0xFFFF:
            test.assertEqual(region_guid[i], shape_guid[i])
            test.assertLess(region.polygon_index, len(doc.polygons))


# unit tests --------------------------------------------------------------------------------------


class FormatTest(unittest.TestCase):
    def test_texts(self) -> None:
        """mil texts, Delphi floats, NAME codes and layer names as Altium writes them."""
        self.assertEqual(mil_text(80000), "8mil")
        self.assertEqual(mil_text(5000), "0.5mil")
        self.assertEqual(mil_text(40157480), "4015.748mil")
        self.assertEqual(mil_text(0), "0mil")
        self.assertEqual(mil_text(-5), "-0.0005mil")
        self.assertEqual(delphi_float(0.0), " 0.00000000000000E+0000")
        self.assertEqual(delphi_float(-90.0), "-9.00000000000000E+0001")
        self.assertEqual(name_codes("GND_TOP"), "71,78,68,95,84,79,80")
        self.assertEqual([layer_id(t) for t in ("TOP", "MID1", "MID30", "BOTTOM")], [1, 2, 31, 32])
        self.assertEqual(layer_id("PLANE2"), 40)
        self.assertIsNone(layer_id("MECHANICAL1"))
        self.assertEqual(
            [layer_text(i) for i in (1, 2, 31, 32)], ["TOP", "MID1", "MID30", "BOTTOM"]
        )
        with self.assertRaises(ValueError):
            layer_text(39)

    def test_gndflaechen_record_has_69_keys_for_five_vertices(self) -> None:
        """The GndFlaechen record: 69 keys for a five-vertex outline, in Altium's order."""
        vertex = [("KIND", "0"), ("VX", "1mil"), ("VY", "2mil"), ("CX", "0mil"), ("CY", "0mil")]
        vertex += [("SA", delphi_float(0)), ("EA", delphi_float(0)), ("R", "0mil")]
        payload = gndflaechen_payload(
            name="GND_TOP", layer=1, net_index=7, outline=[vertex] * 5, pour_index=3
        )
        pairs = record_pairs(payload)
        self.assertEqual(len(pairs), 69)
        self.assertEqual(pairs[0], ("SELECTION", "FALSE"))
        self.assertEqual(pairs[-1], ("NET", "7"))
        self.assertIn(("POURINDEX", "3"), pairs)
        self.assertIn(("AREATHRESHOLD", "250000000000.000000"), pairs)
        self.assertTrue(payload.startswith(b"|SELECTION=FALSE|LAYER=TOP|"))

    def test_piece_records(self) -> None:
        """A Region + ShapeBasedRegion pair: layer, rounding, holes, property text."""
        outline = [(0.0, 0.0), (0.0, 100.4), (100.6, 100.0), (100.0, 0.0)]  # clockwise
        hole = [(10.0, 10.0), (20.0, 10.0), (20.0, 20.0)]  # counter-clockwise
        region, shape = piece_records(
            layer=3,
            polygon_index=2,
            subpoly_index=5,
            arc_resolution="0.5mil",
            outline=outline,
            holes=[hole],
        )
        self.assertEqual(region.layer, 3)
        self.assertEqual((region.polygon_index, shape.polygon_index), (2, 2))
        self.assertIsNone(region.net_index)
        self.assertEqual(shape.net_index, 0xFFFF)
        self.assertEqual([(v.x_raw, v.y_raw) for v in region.outline_vertices], outline)
        self.assertEqual(
            [(v.x, v.y) for v in shape.outline], [(0, 0), (0, 100), (101, 100), (100, 0), (0, 0)]
        )
        self.assertEqual([(v.x, v.y) for v in shape.holes[0]], hole)
        self.assertEqual(
            region._properties_raw,
            b"V7_LAYER=MID2|NAME= |KIND=0|SUBPOLYINDEX=5|UNIONINDEX=0|ARCRESOLUTION=0.5mil|"
            b"ISSHAPEBASED=FALSE|CAVITYHEIGHT=0mil\x00",
        )
        self.assertEqual(region.serialize_to_binary()[19:21], b"\x01\x00")  # hole count
        # layer, flags 0x0C (as Altium writes pour pieces), then NET/POLYGON/COMPONENT
        self.assertEqual(region.serialize_to_binary()[5:14], bytes((3, 0x0C, 0x00)) + struct.pack(
            "<HHH", 0xFFFF, 2, 0xFFFF
        ))  # fmt: skip

    def test_piece_rings_clockwise_outline(self) -> None:
        """Outline clockwise, holes counter-clockwise, first vertex kept first (F5)."""
        piece = Polygon(
            [(0, 0), (100, 0), (100, 100), (0, 100)], [[(10, 10), (10, 20), (20, 20), (20, 10)]]
        )  # counter-clockwise outline, clockwise hole
        outline, holes = piece_rings(piece)
        self.assertEqual(outline, [(0, 0), (0, 100), (100, 100), (100, 0)])
        self.assertEqual(holes, [[(10, 10), (20, 10), (20, 20), (10, 20)]])
        outline, _ = piece_rings(Polygon(outline))  # already clockwise: unchanged
        self.assertEqual(outline, [(0, 0), (0, 100), (100, 100), (100, 0)])


def make_board(path: Path) -> None:
    """A 2000 x 1000 mil board with nets GND and VCC, one free region and a track."""
    doc = am.AltiumPcbDoc()
    doc.set_outline_rectangle_mils(0, 0, 2000, 1000)
    gnd = doc.add_net("GND")
    doc.add_net("VCC")
    doc.add_track((100, 100), (500, 100), width_mils=10, layer=am.PcbLayer.TOP, net=gnd)
    doc.add_region(outline_points_mils=[(10, 10), (10, 50), (50, 50), (50, 10)])
    doc.save(path)


def square(x: float, y: float, size: float, hole: float = 0) -> Polygon:
    """A square piece in iu with an optional square hole in its middle."""
    piece = box(x, y, x + size, y + size)
    if hole:
        c = size / 2
        piece = piece.difference(box(x + c - hole, y + c - hole, x + c + hole, y + c + hole))
    return piece


class SyntheticBoardTest(unittest.TestCase):
    def setUp(self) -> None:
        """A synthetic board in a temp folder."""
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.pcb = self.folder / "board.PcbDoc"
        make_board(self.pcb)

    def tearDown(self) -> None:
        """Remove the temp folder."""
        self.tmp.cleanup()

    def test_add_pour_delete(self) -> None:
        """Add two polygons, write pieces, delete one: records, GUID rows, positions."""
        session = PcbSession.open(self.pcb)
        pour = PourRecords(session)
        gnd = net_index(session, "GND")
        guid_top, guid_bottom = uuid.uuid4(), uuid.uuid4()
        top = pour.add_polygon_gndflaechen("GND_TOP", 1, gnd, guid=guid_top)
        bottom = pour.add_polygon_gndflaechen("GND_BOTTOM", 32, gnd, guid=guid_bottom)
        self.assertEqual((top, bottom), (0, 1))
        small, large = square(1e6, 1e6, 2e6), square(5e6, 1e6, 8e6, hole=1e6)
        pour.set_pieces(top, [large, small])
        pour.set_pieces(bottom, [square(1e6, 5e6, 3e6)])
        first = save(session, self.folder, "first.PcbDoc")
        assert_table_consistent(self, first)

        doc = am.AltiumPcbDoc.from_file(first)
        self.assertEqual([p.name for p in doc.polygons], ["GND_TOP", "GND_BOTTOM"])
        payloads = polygon_payloads(first)
        self.assertIn(("POURINDEX", "1"), record_pairs(payloads[1]))
        outline = [v for k, v in record_pairs(payloads[0]) if k.startswith(("VX", "VY"))]
        self.assertEqual(outline[:2], outline[-2:])  # closed like the board outline
        self.assertEqual(len(outline), 10)
        rows = guid_rows(first)
        self.assertEqual(
            [r.guid for r in rows if r.type_id == GUID_POLYGON], [guid_top, guid_bottom]
        )
        pieces = [(r.polygon_index, r) for r in doc.regions if r.polygon_index != 0xFFFF]
        self.assertEqual([p for p, _ in pieces], [0, 0, 1])
        self.assertEqual(pieces[0][1].properties["SUBPOLYINDEX"], "1")  # larger piece
        self.assertEqual(pieces[1][1].properties["SUBPOLYINDEX"], "0")
        self.assertAlmostEqual(region_polygon(pieces[0][1]).symmetric_difference(large).area, 0)
        self.assertEqual(doc.regions[0].polygon_index, 0xFFFF)  # the free region stays first

        session = PcbSession.open(first)
        pour = PourRecords(session)
        pour.delete_polygon(0)
        second = save(session, self.folder, "second.PcbDoc")
        assert_table_consistent(self, second)
        doc = am.AltiumPcbDoc.from_file(second)
        self.assertEqual([p.name for p in doc.polygons], ["GND_BOTTOM"])
        self.assertEqual([r.polygon_index for r in doc.regions], [0xFFFF, 0])
        self.assertEqual(
            [r.guid for r in guid_rows(second) if r.type_id == GUID_POLYGON], [guid_bottom]
        )
        self.assertEqual(polygon_payloads(second), payloads[1:])
        self.assertEqual(differing(first, second) - POUR_STREAMS, set())

    def test_rows_of_a_new_type_follow_the_lower_types(self) -> None:
        # Altium's order: core types ascending, an unsorted 0x09xx block, no 0x0807 rows (the
        # case the probe's GuidTable got wrong: 0x040A must follow 0x0309, not the 0x09xx block)
        """New 0x040A rows follow 0x0309, not the unsorted 0x09xx block."""
        session = PcbSession.open(self.pcb)
        builder = session.doc._authoring_builder
        types = [0x0053, 0x0116, 0x0208, 0x0309, 0x0309, 0x0922, 0x0919, 0x0D01, 0x1004, 0x2016]
        rows = [
            PcbDocPrimitiveGuidRecord(type_id=t, index=types[:i].count(t), guid=uuid.uuid4())
            for i, t in enumerate(types)
        ]
        builder.primitive_guids_data = replace(builder.primitive_guids_data, records=tuple(rows))
        pour = PourRecords(session)
        pour.add_polygon_gndflaechen("GND_TOP", 1, 0)
        pour.set_pieces(0, [square(1e6, 1e6, 1e6)])
        got = [r.type_id for r in builder.primitive_guids_data.records]
        self.assertEqual(got[:6], [0x0053, 0x0116, 0x0208, 0x0309, 0x0309, GUID_POLYGON])
        self.assertEqual(got[-4:], [0x1004, GUID_REGION, GUID_SHAPEBASED_REGION, 0x2016])

    def test_clear_copper_invalidate(self) -> None:
        """COPPERINVALIDATE is removed once, leaving the record otherwise unchanged."""
        session = PcbSession.open(self.pcb)
        pour = PourRecords(session)
        index = pour.add_polygon_gndflaechen("GND_TOP", 1, 0)
        payload = pour.payload(index)
        flagged = payload.replace(b"|NET=0", b"|COPPERINVALIDATE=TRUE|NET=0")
        pour.delete_polygon(index)
        index = pour.insert_polygon_record(flagged)
        self.assertTrue(pour.clear_copper_invalidate(index))
        self.assertFalse(pour.clear_copper_invalidate(index))
        self.assertEqual(pour.payload(index), payload)
        out = save(session, self.folder, "cleared.PcbDoc")
        self.assertEqual(polygon_payloads(out), [payload])

    def test_pieces_go_before_custom_pad_bodies(self) -> None:
        """Pieces go before custom-pad body regions; a free region behind a body is refused."""
        session = PcbSession.open(self.pcb)
        pour = PourRecords(session)
        index = pour.add_polygon_gndflaechen("GND_TOP", 1, 0)
        body = piece_records(
            layer=1,
            polygon_index=0xFFFF,
            subpoly_index=0,
            arc_resolution="0.5mil",
            outline=[(0.0, 0.0), (0.0, 1e5), (1e5, 1e5), (1e5, 0.0)],
            holes=[],
        )
        for record in body:
            record.properties["PADINDEX"] = "1"
        builder = session.doc._authoring_builder
        pour._insert_piece(len(builder.regions), *body, uuid.uuid4())
        pour.set_pieces(index, [square(1e6, 1e6, 1e6)])
        self.assertEqual([r.polygon_index for r in builder.regions], [0xFFFF, 0, 0xFFFF])
        self.assertIs(builder.regions[-1], body[0])
        session.save(self.folder / "bodies.PcbDoc")  # bodies last: written as they are

        builder.regions.append(builder.regions.pop(0))  # a free region after the body
        builder.shapebased_regions.append(builder.shapebased_regions.pop(0))
        with self.assertRaises(RuntimeError):
            pour.set_pieces(index, [square(1e6, 1e6, 1e6)])
        with self.assertRaises(RuntimeError):
            session.save(self.folder / "refused.PcbDoc")

    def test_pieces_are_snapped_to_whole_iu(self) -> None:
        """Regression G5/RF2/RF3: integer doubles, no repeated or crossing SBR vertices."""
        session = PcbSession.open(self.pcb)
        pour = PourRecords(session)
        index = pour.add_polygon_gndflaechen("GND_TOP", 1, 0)
        # x.5 coordinates, two vertices 0.3 IU apart and two 1.1 IU apart that could cross
        piece = Polygon(
            [(1e6 + 0.5, 1e6 + 0.5), (1e6 + 0.8, 1e6 + 0.5), (3e6, 1e6 + 1.1), (3e6 + 1.1, 1e6),
             (3e6, 3e6 + 0.5), (1e6 + 0.5, 3e6 - 0.5)]
        )  # fmt: skip
        self.assertTrue(piece.is_valid)
        pour.set_pieces(index, [piece])
        out = save(session, self.folder, "snapped.PcbDoc")
        doc = am.AltiumPcbDoc.from_file(out)
        (region,) = [r for r in doc.regions if r.polygon_index == 0]
        (shape,) = [r for r in doc.shapebased_regions if r.polygon_index == 0]
        doubles = [(v.x_raw, v.y_raw) for v in region.outline_vertices]
        self.assertTrue(all(float(c).is_integer() for xy in doubles for c in xy))
        ring = [(v.x, v.y) for v in shape.outline]
        self.assertEqual(ring[:-1], [(int(x), int(y)) for x, y in doubles])
        self.assertTrue(all(a != b for a, b in itertools.pairwise(ring)))
        self.assertTrue(Polygon(ring).is_valid)
        self.assertLess(region_polygon(region).symmetric_difference(piece).area, piece.length)

    def test_repour_keeps_piece_position_and_violations(self) -> None:
        """Regression RF1: new pieces where the old ones were; violation indexes follow."""
        session = PcbSession.open(self.pcb)
        pour = PourRecords(session)
        index = pour.add_polygon_gndflaechen("GND_TOP", 1, 0)
        pour.set_pieces(index, [square(1e6, 1e6, 1e6), square(3e6, 1e6, 2e6)])
        free = piece_records(
            layer=1,
            polygon_index=0xFFFF,
            subpoly_index=0,
            arc_resolution="0.5mil",
            outline=[(0.0, 0.0), (0.0, 1e5), (1e5, 1e5), (1e5, 0.0)],
            holes=[],
        )
        builder = session.doc._authoring_builder
        free_guid = uuid.uuid4()
        pour._insert_piece(len(builder.regions), *free, free_guid)  # free region behind: 3
        self.assertEqual([r.polygon_index for r in builder.regions], [0xFFFF, 0, 0, 0xFFFF])
        builder.add_mask_record("Region", 3, solder_mask_expansion="Rule")  # its own mask row
        records = [
            b"|NAME=Clearance Constraint|PRIM1ID=Track|PRIM1INDEX=0|PRIM2ID=PolyRegion"
            b"|PRIM2INDEX=3\x00",
            b"|NAME=Clearance Constraint|PRIM1ID=PolyRegion|PRIM1INDEX=1|PRIM2ID=Track"
            b"|PRIM2INDEX=0\x00",
            b"|NAME=Clearance Constraint|PRIM1ID=PolyRegion|PRIM1INDEX=0|PRIM2ID=Track"
            b"|PRIM2INDEX=0\x00",
        ]
        builder._streams["TClearanceViolation/Data"] = b"".join(
            struct.pack("<I", len(r)) + r for r in records
        )
        builder._streams["TClearanceViolation/Header"] = struct.pack("<I", len(records))
        pour.set_pieces(
            index, [square(1e6, 1e6, 1e6), square(3e6, 1e6, 1e6), square(5e6, 1e6, 1e6)]
        )
        self.assertEqual([r.polygon_index for r in builder.regions], [0xFFFF, 0, 0, 0, 0xFFFF])
        self.assertIs(builder.regions[-1], free[0])
        out = save(session, self.folder, "kept.PcbDoc")
        assert_table_consistent(self, out)
        rows = {(r.type_id, r.index): r.guid for r in guid_rows(out)}
        self.assertEqual(rows[(GUID_REGION, 4)], free_guid)
        saved = streams(out)
        self.assertEqual(
            saved["TClearanceViolation/Data"],
            b"".join(struct.pack("<I", len(r)) + r for r in (
                records[0].replace(b"PRIM2INDEX=3", b"PRIM2INDEX=4"), records[2]
            )),
        )  # fmt: skip
        self.assertEqual(saved["TClearanceViolation/Header"], struct.pack("<I", 2))
        # regression mutation F2: the free region's ExtendedPrimitiveInformation row follows it
        rows = [
            (e.primitive_object_id.upper(), e.primitive_index)
            for e in am.AltiumPcbDoc.from_file(out).extended_primitive_information
        ]
        self.assertEqual(rows, [("REGION", 4)])

    def test_split_planes_are_not_moved(self) -> None:
        """Regression RF4/F7: no polygon is added or deleted on a board with split planes.

        How Altium indexes 0x040A rows next to 0x0457 rows is unknown, so appending is refused
        as well; writing the pieces of an existing polygon stays allowed.
        """
        session = PcbSession.open(self.pcb)
        pour = PourRecords(session)
        first = pour.add_polygon_gndflaechen("GND_TOP", 1, 0)
        payload = pour.payload(first).replace(b"POLYGONTYPE=Polygon", b"POLYGONTYPE=Split Plane")
        self.assertIn(b"Split Plane", payload)
        pour.insert_polygon_record(payload)
        builder = session.doc._authoring_builder
        rows = list(builder.primitive_guids_data.records)
        rows = [r for r in rows if not (r.type_id == GUID_POLYGON and r.index == 1)]
        rows.append(PcbDocPrimitiveGuidRecord(type_id=GUID_SPLIT_PLANE, index=0, guid=uuid.uuid4()))
        builder.primitive_guids_data = replace(builder.primitive_guids_data, records=tuple(rows))
        with self.assertRaises(PourRecordsRefusal):
            pour.delete_polygon(first)
        with self.assertRaises(PourRecordsRefusal):
            pour.insert_polygon_record(pour.payload(first), at=0)
        with self.assertRaisesRegex(PourRecordsRefusal, "split planes"):
            pour.add_polygon_gndflaechen("GND_BOTTOM", 32, 0)
        self.assertEqual(len(builder.polygons), 2)
        pour.set_pieces(first, [square(1e6, 1e6, 1e6)])  # repour of an existing polygon
        self.assertEqual([r.polygon_index for r in builder.regions], [0xFFFF, 0])

    def test_board_content_refusals_are_refusals(self) -> None:
        """Regression F3: board content cfx cannot write raises PourRecordsRefusal (exit 2)."""
        session = PcbSession.open(self.pcb)
        pour = PourRecords(session)
        index = pour.add_polygon_gndflaechen("GND_TOP", 1, 0)
        builder = session.doc._authoring_builder
        builder.regions[0].properties["PADINDEX"] = "1"  # a body without its twin
        with self.assertRaisesRegex(PourRecordsRefusal, "do not pair up"):
            pour.set_pieces(index, [square(1e6, 1e6, 1e6)])
        builder.regions[0].properties.pop("PADINDEX")
        session.doc.add_via(position_mils=(900, 900), diameter_mils=30, hole_size_mils=15)
        builder.vias[-1].polygon_index = index  # a via naming the polygon (never seen)
        polygons = list(builder.polygons)
        with self.assertRaisesRegex(PourRecordsRefusal, "names polygon 0"):
            pour.delete_polygon(index)
        with self.assertRaisesRegex(PourRecordsRefusal, "names polygon 0"):
            pour.insert_polygon_record(pour.payload(index), at=0)
        self.assertEqual(builder.polygons, polygons)  # nothing changed

    def test_invalid_pieces_are_refused(self) -> None:
        """Self-crossing and empty pieces are refused with ValueError."""
        session = PcbSession.open(self.pcb)
        pour = PourRecords(session)
        index = pour.add_polygon_gndflaechen("GND_TOP", 1, 0)
        bowtie = Polygon([(0, 0), (10, 10), (10, 0), (0, 10)])
        with self.assertRaises(ValueError):
            pour.set_pieces(index, [bowtie])
        with self.assertRaises(ValueError):
            pour.set_pieces(index, [Polygon()])


# regression tests on Altium's own files -----------------------------------------------------------


@unittest.skipUnless(TESTDATA, "CFX_TESTDATA not set")
class AltiumPourTest(unittest.TestCase):
    """Replay polygon edits Altium saved and compare the streams."""

    def setUp(self) -> None:
        """A synthetic board in a temp folder."""
        self.root = Path(TESTDATA)
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self) -> None:
        """Remove the temp folder."""
        self.tmp.cleanup()

    def copy_current(self, project: str, board: str) -> Path:
        """A copy of the current PcbDoc of a project."""
        source = self.root / project / f"{board}.PcbDoc"
        if not source.exists():
            self.skipTest(f"{source.name} not found")
        target = self.folder / f"{board}.PcbDoc"
        target.write_bytes(source.read_bytes())
        return target

    def history(self, project: str, number: int, board: str = "DA08_CPU") -> Path:
        """A copy of a History state; skips the test when it is gone."""
        path = state(self.root / project, board, number, self.folder)
        if path is None:
            self.skipTest(f"{project} History state {number} not found")
        return path

    def regenerate(self, source: Path, name: str) -> Path:
        """Run the GndFlaechen sequence (delete if present, add) on the four GND layers."""
        session = PcbSession.open(source)
        pour = PourRecords(session)
        gnd = net_index(session, "GND")
        for polygon, layer in GND_LAYERS:
            index = pour.find(polygon)
            if index is not None:
                pour.delete_polygon(index)
            pour.add_polygon_gndflaechen(polygon, layer, gnd)
        return save(session, self.folder, name)

    # 1
    def test_open_save_is_byte_identical(self) -> None:
        """Opening and saving an Altium state changes no stream."""
        source = self.copy_current("DA08_CPU", "DA08_CPU")
        session = PcbSession.open(source)
        PourRecords(session)
        out = save(session, self.folder, "noop.PcbDoc")
        self.assertEqual(differing(source, out), set())

    # 2
    def test_rebuild_from_altium_geometry(self) -> None:
        """Deleting and re-adding the polygons with Altium's own pieces gives Altium's streams."""
        source = self.copy_current("DA08_CPU", "DA08_CPU")
        session = PcbSession.open(source)
        pour = PourRecords(session)
        regions = session.doc._authoring_builder.regions
        trailing = None  # a polygon whose pieces are the last block of Regions6
        for info in pour.polygons():
            positions = pour.children(info.index)["regions"]
            if positions and positions == list(range(len(regions) - len(positions), len(regions))):
                if trailing is None or info.name == "GND_TOP":
                    trailing = info
        if trailing is None:
            self.skipTest("no polygon whose pieces end Regions6")
        index = trailing.index
        positions = pour.children(index)["regions"]
        payload = pour.payload(index)
        pieces = [region_polygon(regions[i]) for i in positions]
        guids = [pour.guid(GUID_REGION, i) for i in positions]
        subpoly = [regions[i].subpoly_index for i in positions]

        for at, name in ((index, "at_index.PcbDoc"), (None, "appended.PcbDoc")):
            session = PcbSession.open(source)
            pour = PourRecords(session)
            pour.delete_polygon(index)
            new = pour.insert_polygon_record(payload, at=at, guid=trailing.guid)
            pour.set_pieces(new, pieces, guids=guids, subpoly_indexes=subpoly, snap=False)
            out = save(session, self.folder, name)
            changed = differing(source, out)
            if at is not None or new == index:
                self.assertEqual(changed, set(), name)
            else:
                self.assertLessEqual(
                    changed,
                    {
                        "Polygons6/Data",
                        "PrimitiveGuids/Data",
                        "Regions6/Data",
                        "ShapeBasedRegions6/Data",
                    },
                )
                assert_table_consistent(self, out)

    # 3
    def test_regenerate_matches_altium_polygons(self) -> None:
        """GndFlaechen records built by cfx equal the ones Altium saved."""
        for project, before, after in (
            ("DA08_CPU", 80, 81),
            ("DA08_CPU_Probe", 51, 52),
            ("DA08_CPU_Probe", 103, 104),
        ):
            with self.subTest(project=project, state=before):
                source = self.history(project, before)
                reference = self.history(project, after)
                out = self.regenerate(source, f"{project}_{before}_gnd.PcbDoc")
                ours, theirs = streams(out), streams(reference)
                self.assertEqual(ours["Polygons6/Data"], theirs["Polygons6/Data"])
                self.assertEqual(ours["Polygons6/Header"], theirs["Polygons6/Header"])
                self.assertLessEqual(differing(source, out), POUR_STREAMS)
                # polygon rows: the same table positions as Altium's (right after 0x0309)
                self.assertEqual(
                    [i for i, r in enumerate(guid_rows(out)) if r.type_id == GUID_POLYGON],
                    [i for i, r in enumerate(guid_rows(reference)) if r.type_id == GUID_POLYGON],
                )

    # 4
    def test_rerun_continues_pour_index(self) -> None:
        """A second GndFlaechen run continues POURINDEX after the highest one."""
        source = self.history("DA08_CPU", 81)
        out = self.regenerate(source, "cpu_81_rerun.PcbDoc")
        pairs = [dict(record_pairs(p)) for p in polygon_payloads(out)]
        self.assertEqual(
            [(p["NAME"], p["POURINDEX"]) for p in pairs],
            [(name_codes(name), str(4 + k)) for k, (name, _) in enumerate(GND_LAYERS)],
        )
        before = {r.guid for r in guid_rows(source) if r.type_id == GUID_POLYGON}
        after = {r.guid for r in guid_rows(out) if r.type_id == GUID_POLYGON}
        self.assertEqual(len(after), 4)
        self.assertFalse(before & after)  # new GUIDs, as Altium's reruns
        self.assertEqual(am.AltiumPcbDoc.from_file(out).regions, [])
        # the same rerun on DA08_CPU_Probe 52 gives Altium's Polygons6 of state 53
        probe = self.regenerate(self.history("DA08_CPU_Probe", 52), "probe_52_rerun.PcbDoc")
        reference = self.history("DA08_CPU_Probe", 53)
        self.assertEqual(polygon_payloads(probe), polygon_payloads(reference))

    # 5
    def test_delete_keeps_free_regions_and_renumbers_extended_information(self) -> None:
        """Deleting a polygon keeps free regions and renumbers ExtendedPrimitiveInformation."""
        project = self.root / "DA08_BridgeExcitation"
        board = "DA08_BridgeExcitation2"
        if not (project / "History").is_dir():
            self.skipTest("DA08_BridgeExcitation History not found")
        for number in states(project, board):
            source = state(project, board, number, self.folder)
            doc = am.AltiumPcbDoc.from_file(source)
            owners = [r.polygon_index for r in doc.regions]
            info = [
                e.primitive_index
                for e in doc.extended_primitive_information
                if e.primitive_object_id.upper() == "REGION"
            ]
            pieces = [i for i, p in enumerate(owners) if p == 0]
            if pieces and info and min(info) > max(pieces) and 0xFFFF in owners[max(pieces) :]:
                break
        else:
            self.skipTest("no BridgeExcitation2 state with free regions after the pieces")
        free_before = [r._raw_binary for r in doc.regions if r.polygon_index == 0xFFFF]
        session = PcbSession.open(source)
        pour = PourRecords(session)
        kept_payloads = [pour.payload(i) for i in range(1, len(doc.polygons))]
        pour.delete_polygon(0)
        out = save(session, self.folder, "bridge_deleted.PcbDoc")
        after = am.AltiumPcbDoc.from_file(out)
        self.assertEqual(
            [r._raw_binary for r in after.regions if r.polygon_index == 0xFFFF], free_before
        )
        self.assertEqual(
            [
                e.primitive_index
                for e in after.extended_primitive_information
                if e.primitive_object_id.upper() == "REGION"
            ],
            [i - len(pieces) for i in info],
        )
        self.assertEqual(polygon_payloads(out), kept_payloads)
        assert_table_consistent(self, out)
        self.assertLessEqual(differing(source, out), POUR_STREAMS)

    # 6
    def test_set_pieces_with_altium_pieces(self) -> None:
        """set_pieces with Altium's pieces (snapped) keeps the copper within rounding."""
        source = self.copy_current("DA08_CPU", "DA08_CPU")
        session = PcbSession.open(source)
        pour = PourRecords(session)
        originals = {p.name: pour.saved_pieces(p.index) for p in pour.polygons()}
        for info in pour.polygons():
            pour.set_pieces(info.index, originals[info.name])
        out = save(session, self.folder, "repoured.PcbDoc")
        assert_table_consistent(self, out)
        original = PcbSession.open(source)
        session = PcbSession.open(out)
        pour = PourRecords(session)
        for info in pour.polygons():
            written = pour.saved_pieces(info.index)
            self.assertEqual(len(written), len(originals[info.name]), info.name)
            for ours, theirs in zip(written, originals[info.name], strict=True):
                self.assertTrue(ours.is_valid)
                # snapped to whole IU: at most half an IU along the outline
                self.assertLess(ours.symmetric_difference(theirs).area, theirs.length)
            # SUBPOLYINDEX in the order of Altium's own numbers (without their gaps)
            ranks = [r.subpoly_index for r in regions_of(session, info.index)]
            altium = [r.subpoly_index for r in regions_of(original, info.index)]
            self.assertEqual(ranks, [sorted(altium).index(n) for n in altium], info.name)
        builder = session.doc._authoring_builder
        for region, shape in zip(builder.regions, builder.shapebased_regions, strict=True):
            if region.polygon_index == 0xFFFF:
                continue
            self.assertEqual(region._properties_raw, shape._raw_properties_bytes)
            self.assertEqual(
                [(v.x, v.y) for v in shape.outline[:-1]],
                [(round(v.x_raw), round(v.y_raw)) for v in region.outline_vertices],
            )
            self.assertEqual(
                region.layer, layer_id(pour.polygons()[region.polygon_index].record["LAYER"])
            )
        self.assertLessEqual(differing(source, out), POUR_STREAMS)

    # 7
    def test_clear_copper_invalidate_on_altium_state(self) -> None:
        """COPPERINVALIDATE removal on an Altium state gives Altium's later record."""
        for number in range(105, 111):
            source = state(self.root / "DA08_CPU_Probe", "DA08_CPU", number, self.folder)
            if source is None:
                continue
            session = PcbSession.open(source)
            pour = PourRecords(session)
            flagged = [p.index for p in pour.polygons() if "COPPERINVALIDATE" in p.record]
            if flagged:
                break
        else:
            self.skipTest("no DA08_CPU_Probe state 105..110 with COPPERINVALIDATE")
        before = polygon_payloads(source)
        index = flagged[0]
        self.assertTrue(pour.clear_copper_invalidate(index))
        out = save(session, self.folder, "cleared.PcbDoc")
        after = polygon_payloads(out)
        expected = [k for k in record_pairs(before[index]) if k[0] != "COPPERINVALIDATE"]
        self.assertEqual(record_pairs(after[index]), expected)
        self.assertEqual(len(after[index]), len(before[index]) - len(b"|COPPERINVALIDATE=TRUE"))
        self.assertEqual(after[:index] + after[index + 1 :], before[:index] + before[index + 1 :])
        self.assertEqual(differing(source, out), {"Polygons6/Data"})


if __name__ == "__main__":
    unittest.main()

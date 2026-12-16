"""Write polygon pours in the form Altium saves them (E24 point 4).

A polygon is a text record in Polygons6; its poured copper is one pair of records per connected
piece, a Region (Regions6, float64 vertices) and its ShapeBasedRegion twin (ShapeBasedRegions6,
integer vertices), both at the same position and saved under one GUID. Every piece names its
polygon by position in Polygons6 (its POLYGON field). PrimitiveGuids holds one row per polygon
(type 0x040A, index = position) and one row per piece record.

altium-monkey 2026.11.26 reformats every polygon record when the Polygons6 section is written,
adds keys and rounds coordinates when it authors regions, and has no PrimitiveGuids type for
polygons (gaps L4, L13, L35). This module therefore keeps every polygon as its record bytes,
builds new records as bytes in Altium's key order and number format, encodes the piece records
byte by byte and edits the PrimitiveGuids rows itself. The private altium-monkey hooks it uses
are named where they are used; they stay in ``copperfox.io``.

Coordinates are internal units (iu, 1/10000 mil). Layers are legacy layer ids (TOP 1,
MID1..MID30 2..31, BOTTOM 32).

Rounding: a ShapeBasedRegion stores each outline vertex of its Region rounded to whole iu.
``set_pieces`` snaps every piece to the 1 iu grid first (``shapely.set_precision``), so the
Region doubles are whole numbers, the ShapeBasedRegion integers equal them, and the rounded
outline can neither cross itself nor repeat a vertex; the rounding mode of .5 values (unknown
for Altium) never matters.
"""

from __future__ import annotations

import re
import struct
import uuid
from dataclasses import dataclass, replace

import shapely
from altium_monkey.altium_pcb_text_codec import decode_pcb_record, decode_pcb_text_records
from altium_monkey.altium_pcbdoc_builder import (  # not exported by the package
    PcbDocPrimitiveGuidRecord,
)
from altium_monkey.altium_record_pcb__polygon import AltiumPcbPolygon
from altium_monkey.altium_record_pcb__region import AltiumPcbRegion
from altium_monkey.altium_record_pcb__shapebased_region import AltiumPcbShapeBasedRegion
from shapely.geometry import LinearRing, Polygon

from copperfox.io.pcb import PcbSession, SaveRefusal

# PrimitiveGuids row types (PcbGuidType has no polygon type, F9)
GUID_POLYGON = 0x040A
GUID_SPLIT_PLANE = 0x0457  # one row per Split Plane record (DA08_AnalogBoard)
GUID_ARC = 0x0D01
GUID_TRACK = 0x1004
GUID_FILL = 0x1206
GUID_REGION = 0x1359
GUID_SHAPEBASED_REGION = 0x1459

FREE = 0xFFFF  # POLYGON / NET / COMPONENT field of a record that belongs to none
CHILD_FAMILIES = {  # builder list -> PrimitiveGuids type of the records a polygon pours
    "regions": GUID_REGION,
    "shapebased_regions": GUID_SHAPEBASED_REGION,
    "tracks": GUID_TRACK,
    "arcs": GUID_ARC,
    "fills": GUID_FILL,
}
OTHER_FAMILIES = (  # lists whose records carry a POLYGON field but are never poured copper
    "pads",
    "vias",
    "texts",
    "component_bodies",
    "shapebased_component_bodies",
)
EXTENDED_INFO_FAMILIES = {"REGION": "regions", "TRACK": "tracks", "ARC": "arcs", "FILL": "fills"}
# PRIMnID of the stored DRC violation records (T*Violation streams) per builder list; the
# record names its primitive by position in that list (PolyRegion = Regions6 position, seen on
# DA08_EtherCATModul; the others assumed alike)
VIOLATION_IDS = {"regions": b"POLYREGION", "tracks": b"TRACK", "arcs": b"ARC", "fills": b"FILL"}


class PourRecordsRefusal(SaveRefusal):
    """The board has records cfx cannot keep consistent through this edit; nothing changed.

    A refusal of the board's content (exit code 2 in the commands), raised before anything
    changes in the session.
    """


_VERTEX_KEY = re.compile(r"^(KIND|VX|VY|CX|CY|SA|EA|R)(\d+)$")
_VERTEX_FIELDS = ("KIND", "VX", "VY", "CX", "CY", "SA", "EA", "R")


# text formats --------------------------------------------------------------------------------


def layer_id(text: str) -> int | None:
    """Legacy layer id of a Polygons6 LAYER text (TOP, MID1, BOTTOM, PLANE1 …), or None."""
    text = text.strip().upper()
    if text == "TOP":
        return 1
    if text == "BOTTOM":
        return 32
    if text.startswith("MID") and text[3:].isdigit() and 1 <= int(text[3:]) <= 30:
        return 1 + int(text[3:])
    if text.startswith("PLANE") and text[5:].isdigit() and 1 <= int(text[5:]) <= 16:
        return 38 + int(text[5:])
    return None


def layer_text(layer: int) -> str:
    """Altium's LAYER / V7_LAYER text of a copper layer (legacy id 1..32)."""
    layer = int(layer)
    if layer == 1:
        return "TOP"
    if layer == 32:
        return "BOTTOM"
    if 2 <= layer <= 31:
        return f"MID{layer - 1}"
    raise ValueError(f"layer {layer} is not a signal layer")


def mil_text(iu: int) -> str:
    """Altium's mil text of a length: iu / 10000 with trailing zeros dropped ('8mil', '0.5mil')."""
    text = f"{iu / 10000:.4f}".rstrip("0").rstrip(".")
    return ("0" if text == "-0" else text) + "mil"


def delphi_float(value: float) -> str:
    """A float as Altium writes angles: ' 0.00000000000000E+0000' (15 digits, 4-digit exponent)."""
    mantissa, exponent = f"{value:.14E}".split("E")
    sign = "-" if mantissa.startswith("-") else " "
    power = int(exponent)
    return f"{sign}{mantissa.lstrip('-')}E{'+' if power >= 0 else '-'}{abs(power):04d}"


def name_codes(name: str) -> str:
    """NAME as Altium writes it: the UTF-16 code units as comma-separated decimal numbers."""
    units = name.encode("utf-16-le")
    return ",".join(
        str(int.from_bytes(units[i : i + 2], "little")) for i in range(0, len(units), 2)
    )


def record_pairs(payload: bytes) -> list[tuple[str, str]]:
    """The KEY=VALUE pairs of a text record payload in their order (values as written)."""
    text = payload.partition(b"\x00")[0].decode("latin-1")
    pairs = []
    for part in text.split("|"):
        if part:
            key, _, value = part.partition("=")
            pairs.append((key, value))
    return pairs


def outline_vertices(pairs: list[tuple[str, str]]) -> list[list[tuple[str, str]]]:
    """Group the KINDi … Ri pairs of a record into vertices (value texts kept as written)."""
    vertices: dict[int, dict[str, str]] = {}
    for key, value in pairs:
        match = _VERTEX_KEY.match(key)
        if match:
            vertices.setdefault(int(match.group(2)), {})[match.group(1)] = value
    result = []
    for number in range(len(vertices)):
        if number not in vertices or not all(f in vertices[number] for f in ("VX", "VY")):
            raise ValueError(f"outline vertex {number} is incomplete")
        fields = vertices[number]
        result.append([(f, fields.get(f, "0")) for f in _VERTEX_FIELDS])
    return result


def gndflaechen_payload(
    *,
    name: str,
    layer: int,
    net_index: int | None,
    outline: list[list[tuple[str, str]]],
    pour_index: int,
) -> bytes:
    """Polygons6 record of a polygon as GndFlaechen.pas creates it (F1, F2; E24 point 3).

    69 keys for a five-vertex outline, in Altium's order, with the values of
    ``PCBObjectFactory(ePolyObject, eNoDimension, eCreate_Default)``: track width 8 mil,
    grid 20 mil, arc resolution 0.5 mil, neck 5 mil, area threshold 2500 mil², Pour Over Same
    Net (POUROVERSTYLE 1), Remove Dead Copper. ``outline`` is a list of vertices, each the
    (field, text) pairs KIND, VX, VY, CX, CY, SA, EA, R as the Board6 record writes them.
    Returns the payload without its NUL.
    """
    fields = [
        ("SELECTION", "FALSE"),
        ("LAYER", layer_text(layer)),
        ("LOCKED", "FALSE"),
        ("POLYGONOUTLINE", "FALSE"),
        ("USERROUTED", "TRUE"),
        ("KEEPOUT", "FALSE"),
        ("UNIONINDEX", "0"),
        ("PRIMITIVELOCK", "TRUE"),
        ("POLYGONTYPE", "Polygon"),
        ("POUROVER", "TRUE"),
        ("REMOVEDEAD", "TRUE"),
        ("GRIDSIZE", "20mil"),
        ("TRACKWIDTH", "8mil"),
        ("HATCHSTYLE", "Solid"),
        ("USEOCTAGONS", "FALSE"),
        ("MINPRIMLENGTH", "3mil"),
    ]
    for number, vertex in enumerate(outline):
        fields += [(f"{field}{number}", value) for field, value in vertex]
    fields += [
        ("SHELVED", "FALSE"),
        ("RESTORELAYER", "UNKNOWN"),
        ("RESTORENET", ""),
        ("REMOVEISLANDSBYAREA", "TRUE"),
        ("REMOVENECKS", "TRUE"),
        ("AREATHRESHOLD", "250000000000.000000"),
        ("ARCRESOLUTION", "0.5mil"),
        ("NECKWIDTHTHRESHOLD", "5mil"),
        ("POUROVERSTYLE", "1"),
        ("NAME", name_codes(name)),
        ("POURINDEX", str(pour_index)),
        ("IGNOREVIOLATIONS", "FALSE"),
    ]
    if net_index is not None:
        fields.append(("NET", str(net_index)))
    return ("|" + "|".join(f"{key}={value}" for key, value in fields)).encode("latin-1")


# polygon records kept as bytes ----------------------------------------------------------------


class KeptPolygon(AltiumPcbPolygon):
    """A polygon written from its record bytes as they are.

    HOOK: altium-monkey writes ``to_record()`` and keeps the source bytes only when the fields
    still read as they did; returning the decoded source makes the section write it unchanged.
    """

    def to_record(self):
        """The fields of the source payload, so the encoder writes the payload unchanged."""
        return dict(decode_pcb_record(self._source_payload))


def kept_polygon(payload: bytes) -> KeptPolygon:
    """A KeptPolygon for a Polygons6 record payload (without its NUL)."""
    base = AltiumPcbPolygon.from_record(dict(decode_pcb_record(payload)), payload)
    return KeptPolygon(**{f: getattr(base, f) for f in AltiumPcbPolygon.__dataclass_fields__})


# piece records ---------------------------------------------------------------------------------


def snap_piece(piece: Polygon, number: int = 0, snap: bool = True) -> Polygon:
    """A pour piece on the 1 iu grid, still one valid polygon with area (else ValueError).

    ``snap`` False only checks the piece and returns it unchanged.
    """
    if not isinstance(piece, Polygon) or piece.is_empty or piece.area <= 0:
        raise ValueError(f"piece {number} is not a polygon with area")
    if not piece.is_valid:
        raise ValueError(f"piece {number} is not a valid polygon")
    if not snap:
        return piece
    snapped = shapely.set_precision(piece, 1.0)
    if not isinstance(snapped, Polygon) or snapped.is_empty or not snapped.is_valid:
        raise ValueError(f"piece {number} does not stay one polygon on the 1 iu grid")
    return snapped


def _length_records(data: bytes) -> list[bytes]:
    """The payloads of a stream of length-prefixed records (u32 length, then the bytes)."""
    records, pos = [], 0
    while pos + 4 <= len(data):
        size = struct.unpack_from("<I", data, pos)[0]
        records.append(data[pos + 4 : pos + 4 + size])
        pos += 4 + size
    if pos != len(data):
        raise PourRecordsRefusal("a violation stream does not parse; cannot renumber it")
    return records


def piece_rings(
    piece: Polygon,
) -> tuple[list[tuple[float, float]], list[list[tuple[float, float]]]]:
    """Outline (clockwise) and holes (counter-clockwise) of a piece, without closing vertices.

    The first vertex of every ring stays first; a ring in the other direction is reversed
    behind it. Coordinates are kept as they are (no rounding).
    """

    def ring(coords, clockwise: bool) -> list[tuple[float, float]]:
        """The ring without its closing vertex, in the wanted direction."""
        points = [(float(x), float(y)) for x, y in coords[:-1]]
        if LinearRing(coords).is_ccw == clockwise:
            points = points[:1] + points[1:][::-1]
        return points

    return ring(list(piece.exterior.coords), True), [
        ring(list(hole.coords), False) for hole in piece.interiors
    ]


def piece_properties(layer: int, subpoly_index: int, arc_resolution: str) -> bytes:
    """Property text of a pour piece as Altium writes it, with its NUL (F5)."""
    return (
        f"V7_LAYER={layer_text(layer)}|NAME= |KIND=0|SUBPOLYINDEX={subpoly_index}|UNIONINDEX=0|"
        f"ARCRESOLUTION={arc_resolution}|ISSHAPEBASED=FALSE|CAVITYHEIGHT=0mil"
    ).encode("latin-1") + b"\x00"


def _piece_header(layer: int, polygon_index: int, holes: int, properties: bytes) -> bytes:
    """Common head of both piece records: layer, flags, net/polygon/component, hole count."""
    return (
        bytes((layer, 0x0C, 0x00))
        + struct.pack("<HHH", FREE, polygon_index, FREE)
        + b"\xff\xff\xff\xff\x00"
        + struct.pack("<H", holes)
        + b"\x00\x00"
        + struct.pack("<I", len(properties))
        + properties
    )


def piece_record_bytes(
    *,
    layer: int,
    polygon_index: int,
    subpoly_index: int,
    arc_resolution: str,
    outline: list[tuple[float, float]],
    holes: list[list[tuple[float, float]]],
) -> tuple[bytes, bytes]:
    """Regions6 and ShapeBasedRegions6 record of one pour piece, as Altium writes them (F5).

    Region: the outline as float64 pairs without a closing vertex, then each hole as float64
    pairs. ShapeBasedRegion: the outline count without the closing vertex, the outline as
    37-byte straight vertices with integer coordinates (the doubles rounded) plus the closing
    vertex, then the holes as float64 pairs like the Region (no closing vertex in either).
    """
    properties = piece_properties(layer, subpoly_index, arc_resolution)
    head = _piece_header(layer, polygon_index, len(holes), properties)
    hole_bytes = b"".join(
        struct.pack("<I", len(hole)) + b"".join(struct.pack("<dd", x, y) for x, y in hole)
        for hole in holes
    )
    region = (
        head
        + struct.pack("<I", len(outline))
        + b"".join(struct.pack("<dd", x, y) for x, y in outline)
        + hole_bytes
    )
    shape = bytearray(head + struct.pack("<I", len(outline)))
    for x, y in [*outline, outline[0]]:
        shape += b"\x00" + struct.pack("<iiiii", round(x), round(y), 0, 0, 0)
        shape += struct.pack("<dd", 0.0, 0.0)
    shape += hole_bytes
    return (
        b"\x0b" + struct.pack("<I", len(region)) + region,
        b"\x0b" + struct.pack("<I", len(shape)) + bytes(shape),
    )


def piece_records(**kwargs) -> tuple[AltiumPcbRegion, AltiumPcbShapeBasedRegion]:
    """The two records of ``piece_record_bytes`` as altium-monkey objects (written unchanged)."""
    region_bytes, shape_bytes = piece_record_bytes(**kwargs)
    region = AltiumPcbRegion()
    region.parse_from_binary(region_bytes)
    shape = AltiumPcbShapeBasedRegion()
    shape.parse_from_binary(shape_bytes)
    return region, shape


def region_polygon(region: AltiumPcbRegion) -> Polygon:
    """The saved copper of a Region as a shapely polygon (doubles as stored)."""
    return Polygon(
        [(v.x_raw, v.y_raw) for v in region.outline_vertices],
        [[(v.x_raw, v.y_raw) for v in hole] for hole in region.hole_vertices],
    )


# the editor ------------------------------------------------------------------------------------


@dataclass
class PolygonInfo:
    """One Polygons6 record as PourRecords sees it."""

    index: int  # position in Polygons6
    name: str
    layer: int | None  # legacy layer id
    net_index: int | None
    pour_index: int | None
    guid: uuid.UUID | None  # PrimitiveGuids row 0x040A (Split Planes have none)
    kind: str  # POLYGONTYPE: Polygon, Split Plane …
    record: dict  # all fields as read


class PourRecords:
    """Polygon and pour-piece edits on an opened PcbDoc, saved in Altium's form.

    Every polygon read is replaced by a KeptPolygon, so polygons that are not edited are saved
    byte for byte. Save through the session (``PcbSession.save`` / ``to_bytes``).
    """

    def __init__(self, session: PcbSession):
        """Take over the session's polygons (each kept as its record bytes)."""
        self.session = session
        self.doc = session.doc
        self.builder = session.doc._authoring_builder  # HOOK, adopted by PcbSession
        polygons = self.builder.polygons
        for i, polygon in enumerate(polygons):
            if not isinstance(polygon, KeptPolygon):
                if polygon._source_payload is None:
                    raise RuntimeError(f"polygon {i} has no source record; cannot keep its bytes")
                polygons[i] = kept_polygon(polygon._source_payload)

    # reading ---------------------------------------------------------------------------------

    def payload(self, index: int) -> bytes:
        """The record bytes of polygon ``index`` (without NUL)."""
        return self.builder.polygons[index]._source_payload

    def guid(self, type_id: int, index: int) -> uuid.UUID | None:
        """The PrimitiveGuids GUID of record ``index`` of a type, or None."""
        for row in self.builder.primitive_guids_data.records:
            if int(row.type_id) == type_id and int(row.index) == index:
                return row.guid
        return None

    def polygons(self) -> list[PolygonInfo]:
        """All Polygons6 records in their order."""
        result = []
        for i, polygon in enumerate(self.builder.polygons):
            record = dict(decode_pcb_record(polygon._source_payload))
            net = str(record.get("NET", "")).strip()
            pour = str(record.get("POURINDEX", "")).strip()
            result.append(
                PolygonInfo(
                    index=i,
                    name=polygon.name,
                    layer=layer_id(str(record.get("LAYER", ""))),
                    net_index=int(net) if net.lstrip("-").isdigit() else None,
                    pour_index=int(pour) if pour.lstrip("-").isdigit() else None,
                    guid=self.guid(GUID_POLYGON, i),
                    kind=str(record.get("POLYGONTYPE", "Polygon")),
                    record=record,
                )
            )
        return result

    def find(self, name: str) -> int | None:
        """Position of the polygon with this name (case-insensitive), or None."""
        wanted = name.upper()
        return next(
            (i for i, p in enumerate(self.builder.polygons) if str(p.name).upper() == wanted),
            None,
        )

    def children(self, index: int) -> dict[str, list[int]]:
        """Positions of the records poured for polygon ``index``, per builder list."""
        return {
            family: [
                i
                for i, item in enumerate(getattr(self.builder, family))
                if getattr(item, "polygon_index", FREE) == index
            ]
            for family in CHILD_FAMILIES
        }

    def saved_pieces(self, index: int) -> list[Polygon]:
        """The poured copper saved for polygon ``index`` (its Regions, in Regions6 order)."""
        return [region_polygon(self.builder.regions[i]) for i in self.children(index)["regions"]]

    # editing ---------------------------------------------------------------------------------

    def delete_polygon(self, index: int) -> None:
        """Remove polygon ``index`` with its poured records; later polygons move down one (L1).

        Children are removed from the highest position down with their PrimitiveGuids rows
        (F14); pieces need not be contiguous. ExtendedPrimitiveInformation rows follow their
        records, the 0x040A row goes, and every POLYGON field above ``index`` drops by one.
        """
        count = len(self.builder.polygons)
        if not 0 <= index < count:
            raise IndexError(f"no polygon {index}")
        self._check_other_families(count)
        self._check_split_planes()
        self._check_extended_info_children(index)
        self._remove_children(index)
        self.builder._drop_record_guid_rows((GUID_POLYGON,), index, count)  # HOOK
        del self.builder.polygons[index]
        for family in CHILD_FAMILIES:
            for item in getattr(self.builder, family):
                value = getattr(item, "polygon_index", FREE)
                if index < value < count:
                    item.polygon_index = value - 1
        self._edited(polygons=True, regions=True)

    def insert_polygon_record(
        self, payload: bytes, at: int | None = None, guid: uuid.UUID | None = None
    ) -> int:
        """Insert a polygon from its record bytes at ``at`` (default: last); returns its position.

        Later polygons and the POLYGON fields that name them move up one. ``guid`` is its
        PrimitiveGuids row (new random GUID when None).
        """
        polygons = self.builder.polygons
        count = len(polygons)
        at = count if at is None else at
        if not 0 <= at <= count:
            raise IndexError(f"cannot insert a polygon at {at}")
        self._check_other_families(count)
        self._check_split_planes()
        for family in CHILD_FAMILIES:
            for item in getattr(self.builder, family):
                value = getattr(item, "polygon_index", FREE)
                if at <= value < count:
                    item.polygon_index = value + 1
        polygons.insert(at, kept_polygon(payload))
        self._insert_guid_row(GUID_POLYGON, at, guid or uuid.uuid4())
        self._edited(polygons=True, regions=True)
        return at

    def board_outline(self) -> list[list[tuple[str, str]]]:
        """Board outline vertices as the Board6 record writes them, closed (first vertex last)."""
        data = self.builder.board_data.build_stream()
        _, sources = decode_pcb_text_records(data, "Board6/Data")
        if not sources:
            raise PourRecordsRefusal("Board6 has no record; the board has no outline to pour")
        try:
            vertices = outline_vertices(record_pairs(sources[0]))
        except ValueError as exc:
            raise PourRecordsRefusal(f"the board outline cannot be read: {exc}") from exc
        if len(vertices) < 3:
            raise PourRecordsRefusal("the board outline has fewer than 3 vertices")
        first, last = dict(vertices[0]), dict(vertices[-1])
        if (first["VX"], first["VY"]) != (last["VX"], last["VY"]):
            vertices.append(list(vertices[0]))
        return vertices

    def next_pour_index(self) -> int:
        """Highest POURINDEX of all polygons + 1 (0 on a board without polygons), F4."""
        indexes = [p.pour_index for p in self.polygons() if p.pour_index is not None]
        return max(indexes) + 1 if indexes else 0

    def add_polygon_gndflaechen(
        self, name: str, layer: int, net_index: int | None, guid: uuid.UUID | None = None
    ) -> int:
        """Append a polygon as GndFlaechen.pas creates it; returns its position.

        Outline = the Board6 outline (closed), POURINDEX = highest + 1, new GUID (or ``guid``).
        The polygon has no poured copper until ``set_pieces``.
        """
        payload = gndflaechen_payload(
            name=name,
            layer=int(layer),
            net_index=net_index,
            outline=self.board_outline(),
            pour_index=self.next_pour_index(),
        )
        return self.insert_polygon_record(payload, guid=guid)

    def set_pieces(
        self,
        index: int,
        pieces: list[Polygon],
        *,
        guids: list[uuid.UUID] | None = None,
        subpoly_indexes: list[int] | None = None,
        snap: bool = True,
    ) -> None:
        """Replace the poured copper of polygon ``index`` by one Region + ShapeBasedRegion each.

        Each piece is snapped to the 1 iu grid (see the module docstring; ``snap`` False keeps
        the coordinates, for replaying Altium's own pieces); a piece that does not stay one
        valid polygon is refused (ValueError). Pieces are written in the given order
        where the polygon's first old piece was, or for a polygon without pieces before any
        custom-pad body regions (which Altium keeps last). The position is a cfx choice: free
        regions behind the pieces and the DRC violation records that name them keep their
        positions. It is not Altium's rule: Altium's repour of DA08_CPU 85 -> 86 kept the
        pieces in place, its repour of DA08_CPU_Probe 60 -> 61 moved one polygon's pieces to
        the end of Regions6, and neither explains the other (F21). SUBPOLYINDEX runs 0..n-1 by
        increasing area of the piece's outer ring (holes not subtracted; Altium's numbers
        follow that order in 61 of 61 saved polygons, the area with holes subtracted only in
        53) unless ``subpoly_indexes`` gives them; Altium's own numbers have gaps that are not
        reproduced. Each pair gets a new GUID unless ``guids`` gives them (both for replaying
        Altium's own pour).
        """
        if not 0 <= index < len(self.builder.polygons):
            raise IndexError(f"no polygon {index}")
        record = dict(decode_pcb_record(self.payload(index)))
        layer = layer_id(str(record.get("LAYER", "")))
        if layer is None or not 1 <= layer <= 32:
            raise ValueError(f"polygon {index} is not on a signal layer")
        arc_resolution = str(record.get("ARCRESOLUTION", "0.5mil"))
        pieces = [snap_piece(piece, number, snap) for number, piece in enumerate(pieces)]
        if guids is not None and len(guids) != len(pieces):
            raise ValueError("one GUID per piece is needed")
        if subpoly_indexes is None:
            outer = [Polygon(piece.exterior).area for piece in pieces]
            by_area = sorted(range(len(pieces)), key=lambda k: (outer[k], k))
            subpoly_indexes = [0] * len(pieces)
            for rank, k in enumerate(by_area):
                subpoly_indexes[k] = rank
        elif len(subpoly_indexes) != len(pieces):
            raise ValueError("one SUBPOLYINDEX per piece is needed")
        self._check_not_authored(GUID_REGION, GUID_SHAPEBASED_REGION)
        end = self._piece_position()  # refuses a board it cannot write before anything changes
        self._check_extended_info_children(index)
        old = self.children(index)["regions"]
        self._remove_children(index)
        # where the old pieces began, as Altium's repour keeps them; new polygons append
        at = min(old) if old and min(old) < end else self._piece_position()
        for k, piece in enumerate(pieces):
            outline, holes = piece_rings(piece)
            region, shape = piece_records(
                layer=layer,
                polygon_index=index,
                subpoly_index=subpoly_indexes[k],
                arc_resolution=arc_resolution,
                outline=outline,
                holes=holes,
            )
            self._insert_piece(at + k, region, shape, guids[k] if guids else uuid.uuid4())
        self._edited(regions=True)

    def clear_copper_invalidate(self, index: int) -> bool:
        """Remove the COPPERINVALIDATE key from polygon ``index``; True if it was there."""
        payload = self.payload(index)
        parts = payload.split(b"|")
        kept = [p for p in parts if p.split(b"=", 1)[0].upper() != b"COPPERINVALIDATE"]
        if len(kept) == len(parts):
            return False
        self.builder.polygons[index] = kept_polygon(b"|".join(kept))
        self._edited(polygons=True)
        return True

    # internals -------------------------------------------------------------------------------

    def _edited(self, *, polygons: bool = False, regions: bool = False) -> None:
        """Mark the sections written from their records on save (HOOK: builder flags)."""
        if polygons:
            self.builder._polygons_dirty = True
        if regions:
            self.builder._regions_dirty = True
        self.session.guids_edited = True
        self.doc.mark_modified()

    def _check_other_families(self, count: int) -> None:
        """Refuse records that are not pour copper but name a polygon (not seen in any file)."""
        for family in OTHER_FAMILIES:
            for item in getattr(self.builder, family, []):
                value = getattr(item, "polygon_index", FREE)
                if value is not None and 0 <= value < count:
                    raise PourRecordsRefusal(
                        f"a record in {family} names polygon {value}; "
                        "cfx cannot renumber it (not seen in Altium files)"
                    )

    def _check_split_planes(self) -> None:
        """Refuse adding or deleting a polygon record on a board with Split Plane GUID rows.

        Split planes have 0x0457 PrimitiveGuids rows instead of 0x040A. No Altium file shows
        how the rows are indexed in a table that mixes both types (by position in Polygons6,
        or counted per type), so the index of an added or remaining 0x040A row would be a
        guess (open, F21). Repouring existing polygons does not touch these rows and stays
        allowed.
        """
        rows = [
            r
            for r in self.builder.primitive_guids_data.records  # HOOK
            if int(r.type_id) == GUID_SPLIT_PLANE
        ]
        kinds = [
            str(dict(decode_pcb_record(p._source_payload)).get("POLYGONTYPE", "Polygon"))
            for p in self.builder.polygons
        ]
        if rows or any(kind.strip().casefold() == "split plane" for kind in kinds):
            raise PourRecordsRefusal(
                "the board has split planes; how Altium indexes polygon GUID rows next to "
                "theirs is not known, so cfx neither adds nor deletes polygons on this board "
                "(repour of existing polygons works)"
            )

    def _shift_violations(self, family: str, position: int, delta: int) -> None:
        """Renumber stored DRC violation records behind a removed/inserted record of a family.

        A violation that names a removed record is dropped (Altium checks the board again on
        the next DRC); the stream's record count follows.
        """
        ident = VIOLATION_IDS.get(family)
        if ident is None:  # ShapeBasedRegions6 has no violation id: its twin carries it
            return
        streams = self.builder._streams  # HOOK, raw streams written as they are
        for name in [n for n in streams if n.startswith("T") and n.endswith("Violation/Data")]:
            data = streams[name]
            records = _length_records(data)
            changed = False
            kept = []
            for payload in records:
                parts = payload.rstrip(b"\x00").split(b"|")
                drop = False
                for n in (b"1", b"2"):
                    kind = next(
                        (p for p in parts if p.upper() == b"PRIM" + n + b"ID=" + ident), None
                    )
                    key = b"PRIM" + n + b"INDEX="
                    at = next((k for k, p in enumerate(parts) if p.upper().startswith(key)), None)
                    if kind is None or at is None:
                        continue
                    value = int(parts[at][len(key) :])
                    if delta < 0 and value == position:
                        drop = True
                    elif value >= position + (1 if delta < 0 else 0):
                        parts[at] = parts[at][: len(key)] + str(value + delta).encode("ascii")
                        changed = True
                if drop:
                    changed = True
                    continue
                kept.append(b"|".join(parts) + b"\x00")
            if changed:
                streams[name] = b"".join(struct.pack("<I", len(r)) + r for r in kept)
                header = name[: -len("/Data")] + "/Header"
                if header in streams:
                    streams[header] = struct.pack("<I", len(kept))

    def _check_unique_ids(self) -> None:
        """Refuse UniqueIDPrimitiveInformation rows for anything but pads (they index records)."""
        data = self.builder._streams.get("UniqueIDPrimitiveInformation/Data", b"")  # HOOK
        if not data:
            return
        records, _ = decode_pcb_text_records(data, "UniqueIDPrimitiveInformation/Data")
        for record in records:
            if str(record.get("PRIMITIVEOBJECTID", "Pad")).upper() != "PAD":
                raise PourRecordsRefusal(
                    "UniqueIDPrimitiveInformation has rows for "
                    f"{record.get('PRIMITIVEOBJECTID')}; cfx cannot renumber them"
                )

    def _shift_extended_info(self, family: str, position: int, delta: int) -> None:
        """Move ExtendedPrimitiveInformation rows of a family behind a removed/inserted record."""
        for item in self.builder.extended_primitive_information:  # HOOK, builder list
            target = EXTENDED_INFO_FAMILIES.get(item.primitive_object_id.upper())
            if target != family or item.primitive_index is None:
                continue
            if item.primitive_index >= position + (1 if delta < 0 else 0):
                item.primitive_index += delta
                self.builder._extended_primitive_information_dirty = True

    def _check_extended_info_children(self, index: int) -> None:
        """Refuse a polygon whose poured records have ExtendedPrimitiveInformation rows."""
        for family, positions in self.children(index).items():
            if not positions:
                continue
            for item in self.builder.extended_primitive_information:  # HOOK, builder list
                target = EXTENDED_INFO_FAMILIES.get(item.primitive_object_id.upper())
                if target == family and item.primitive_index in positions:
                    raise PourRecordsRefusal(
                        f"a poured {family[:-1]} of polygon {index} has an "
                        "ExtendedPrimitiveInformation row (not seen in Altium files)"
                    )

    def _remove_children(self, index: int) -> None:
        """Remove every record poured for polygon ``index``, highest position first."""
        kids = self.children(index)
        if any(kids.values()):
            self._check_unique_ids()
        for family, positions in kids.items():
            items = getattr(self.builder, family)
            for position in sorted(positions, reverse=True):
                self.builder._drop_record_guid_rows(  # HOOK
                    (CHILD_FAMILIES[family],), position, len(items)
                )
                del items[position]
                self._shift_extended_info(family, position, -1)
                self._shift_violations(family, position, -1)
            if positions and family == "fills":
                self.builder._fills_dirty = True  # HOOK (tracks and arcs are always written)

    def _piece_position(self) -> int:
        """Where new pieces go: before the first custom-pad body (Altium saves those last)."""
        positions = []
        for family in ("regions", "shapebased_regions"):
            items = getattr(self.builder, family)
            bodies = [i for i, r in enumerate(items) if _pad_body(r)]
            if bodies and bodies != list(range(bodies[0], len(items))):
                raise PourRecordsRefusal(
                    f"custom-pad body regions are not last in {family}; "
                    "cfx cannot write a pour on this board"
                )
            positions.append(bodies[0] if bodies else len(items))
        if positions[0] != positions[1]:
            raise PourRecordsRefusal("Regions6 and ShapeBasedRegions6 do not pair up; cannot pour")
        return positions[0]

    def _insert_piece(
        self,
        at: int,
        region: AltiumPcbRegion,
        shape: AltiumPcbShapeBasedRegion,
        guid: uuid.UUID,
    ) -> None:
        """Insert one piece pair at position ``at`` of both region lists, one GUID for both."""
        if at < len(self.builder.regions):
            self._check_unique_ids()
        self.builder.regions.insert(at, region)
        self.builder.shapebased_regions.insert(at, shape)
        self._shift_extended_info("regions", at, +1)
        self._shift_violations("regions", at, +1)
        # the inserted record is at `at`; rows from `at` on (the old ones) moved up one
        self._insert_guid_row(GUID_REGION, at, guid)
        self._insert_guid_row(GUID_SHAPEBASED_REGION, at, guid)

    def _check_not_authored(self, *type_ids: int) -> None:
        """Refuse to insert rows of a type altium-monkey holds authored rows for (appended last)."""
        for held, _ in self.builder._authored_primitive_guids:  # HOOK
            if int(held) in type_ids:
                raise PourRecordsRefusal(
                    f"records of PrimitiveGuids type 0x{int(held):04X} were added through "
                    "altium-monkey in this session; cfx cannot insert rows among them"
                )

    def _insert_guid_row(self, type_id: int, index: int, guid: uuid.UUID) -> None:
        """Add the PrimitiveGuids row of a record inserted at ``index``, in Altium's type order.

        Later rows of the type move up one. A type with rows goes after its last row with a
        lower index; a type with none goes after the last row of a lower core type, skipping
        the unsorted 0x09xx block (so 0x040A lands right after 0x0309, as Altium saves it).
        """
        builder = self.builder
        self._check_not_authored(type_id)
        table = builder.primitive_guids_data  # HOOK
        rows = [
            replace(r, index=int(r.index) + 1)
            if int(r.type_id) == type_id and int(r.index) >= index
            else r
            for r in table.records
        ]
        same = [i for i, r in enumerate(rows) if int(r.type_id) == type_id]
        if same:
            lower = [i for i in same if int(rows[i].index) < index]
            at = lower[-1] + 1 if lower else same[0]
        else:
            at = 0
            for i, r in enumerate(rows):
                if int(r.type_id) < type_id and not 0x0900 <= int(r.type_id) <= 0x09FF:
                    at = i + 1
        rows.insert(at, PcbDocPrimitiveGuidRecord(type_id=type_id, index=index, guid=guid))
        builder.primitive_guids_data = replace(table, records=tuple(rows))


def _pad_body(region) -> bool:
    """True for the body of a custom pad (a Region naming its pad by PADINDEX)."""
    value = str((getattr(region, "properties", {}) or {}).get("PADINDEX", "")).strip()
    return value.isdigit() and int(value) > 0

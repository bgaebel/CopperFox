"""Edit a PcbDoc: the adapter around altium-monkey's AltiumPcbDoc.

All coordinates are Altium internal units (1/10000 mil, "iu") in board space. The session
adopts altium-monkey's authoring builder once when it opens the document; from then on edits
of primitives and raw records persist when the document is saved.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import altium_monkey as am
from altium_monkey.altium_pcbdoc_builder import PcbGuidType  # not exported by the package

IU_PER_MIL = 10000
COPPER_LAYERS = {
    "TOP": am.PcbLayer.TOP,
    "MID1": am.PcbLayer.MID1,
    "MID2": am.PcbLayer.MID2,
    "BOTTOM": am.PcbLayer.BOTTOM,
}
# Values a via created in Altium by a DelphiScript (PCBObjectFactory with eCreate_Default)
# carries, read from the vias Altium saved in DA08_CPU (history version 44); add_via of
# altium-monkey 2026.11.26 leaves them at 0 (gap L13).
ALTIUM_VIA_DEFAULTS = {
    "solder_mask_expansion_mode": 1,  # from the design rule
    "soldermask_expansion_front": 40000,  # 4 mil
    "soldermask_expansion_back": 40000,
    "power_plane_clearance": 200000,  # 20 mil
    "power_plane_relief_expansion": 200000,
    "thermal_relief_airgap": 100000,  # 10 mil
    "thermal_relief_conductorwidth": 100000,
    "thermal_relief_conductorcount": 4,
}

Point = tuple[int, int]


def um_to_iu(um: float) -> int:
    """Micrometres to internal units, rounded like Altium's MMsToCoord."""
    return round(um / 1000 * IU_PER_MIL / 0.0254)


def nm_to_iu(nm: float) -> int:
    """Nanometres to internal units, rounded like Altium's MMsToCoord."""
    return round(nm / 1_000_000 * IU_PER_MIL / 0.0254)


def mechanical(number: int) -> am.PcbLayerRef:
    """Mechanical layer 1..32 (layers 17 and up share one legacy id; compare v7 ids)."""
    return am.PcbLayerRef.mechanical(number)


def on_layer(primitive, layer: am.PcbLayerRef) -> bool:
    """True if a track or arc lies on this layer (by its v7 layer id)."""
    return primitive.v7_layer_id == layer.v7_saved_layer_id


def iu_to_mil(iu: int) -> float:
    """Internal units to mil, the unit altium-monkey's authoring calls take."""
    return iu / IU_PER_MIL


class PcbSession:
    """One opened PcbDoc with the edit operations CopperFox needs."""

    def __init__(self, doc: am.AltiumPcbDoc, path: Path | None = None):
        self.doc = doc
        self.path = path
        self.removed = 0
        doc._ensure_authoring_builder()  # primitive lists belong to the builder from here

    @classmethod
    def open(cls, path: Path) -> PcbSession:
        """Read a PcbDoc."""
        return cls(am.AltiumPcbDoc.from_file(Path(path)), Path(path))

    # reading ----------------------------------------------------------------------------------

    @property
    def origin(self) -> Point:
        """Board origin in internal units."""
        board = self.doc.board
        return round(board.origin_x * IU_PER_MIL), round(board.origin_y * IU_PER_MIL)

    def net(self, name: str):
        """The net with this name, or None."""
        return next((net for net in self.doc.nets if net.name == name), None)

    def find_track(self, layer: am.PcbLayer, p: Point, q: Point, tolerance: int):
        """First track on the layer with end points p and q (either direction), or None."""

        def near(a: Point, b: Point) -> bool:
            return abs(a[0] - b[0]) < tolerance and abs(a[1] - b[1]) < tolerance

        for track in self.doc.tracks:
            if int(track.layer) != int(layer):
                continue
            a, b = (track.start_x, track.start_y), (track.end_x, track.end_y)
            if (near(a, p) and near(b, q)) or (near(a, q) and near(b, p)):
                return track
        return None

    def find_track_on(self, layer: am.PcbLayerRef, p: Point, q: Point, tolerance: int):
        """Like find_track, for any layer reference (e.g. mechanical layers 17 and up)."""

        def near(a: Point, b: Point) -> bool:
            return abs(a[0] - b[0]) < tolerance and abs(a[1] - b[1]) < tolerance

        for track in self.doc.tracks:
            if not on_layer(track, layer):
                continue
            a, b = (track.start_x, track.start_y), (track.end_x, track.end_y)
            if (near(a, p) and near(b, q)) or (near(a, q) and near(b, p)):
                return track
        return None

    def find_arc(
        self,
        layer: am.PcbLayerRef,
        center: Point,
        radius: int,
        start: float,
        end: float,
        tolerance: int,
        angle_tolerance: float,
    ):
        """First arc on the layer with this centre, radius and angles (degrees), or None."""
        for arc in self.doc.arcs:
            if (
                on_layer(arc, layer)
                and abs(arc.center_x - center[0]) < tolerance
                and abs(arc.center_y - center[1]) < tolerance
                and abs(arc.radius - radius) < tolerance
                and abs(arc.start_angle - start) < angle_tolerance
                and abs(arc.end_angle - end) < angle_tolerance
            ):
                return arc
        return None

    def count_on(self, layer: am.PcbLayerRef) -> int:
        """Number of tracks and arcs on the layer."""
        return sum(on_layer(o, layer) for o in (*self.doc.tracks, *self.doc.arcs))

    def find_via(self, p: Point, tolerance: int):
        """First via at point p, or None."""
        for via in self.doc.vias:
            if abs(via.x - p[0]) < tolerance and abs(via.y - p[1]) < tolerance:
                return via
        return None

    # adding -----------------------------------------------------------------------------------

    def add_track(self, p: Point, q: Point, width: int, layer: am.PcbLayer, net=None):
        """Add a track; like Altium it is stored with the lower (x, y) end first."""
        p, q = sorted((p, q))
        return self.doc.add_track(
            (iu_to_mil(p[0]), iu_to_mil(p[1])),
            (iu_to_mil(q[0]), iu_to_mil(q[1])),
            width_mils=iu_to_mil(width),
            layer=layer,
            net=net,
        )

    def add_arc(self, center: Point, radius: int, start: float, end: float, width: int, layer):
        """Add an arc (counter-clockwise from start to end angle, degrees)."""
        return self.doc.add_arc(
            center_mils=(iu_to_mil(center[0]), iu_to_mil(center[1])),
            radius_mils=iu_to_mil(radius),
            start_angle_degrees=start,
            end_angle_degrees=end,
            width_mils=iu_to_mil(width),
            layer=layer,
        )

    def add_via(self, p: Point, diameter: int, hole: int, net=None):
        """Add a through via (top to bottom) with the defaults Altium gives a new via."""
        via = self.doc.add_via(
            position_mils=(iu_to_mil(p[0]), iu_to_mil(p[1])),
            diameter_mils=iu_to_mil(diameter),
            hole_size_mils=iu_to_mil(hole),
            layer_start=am.PcbLayer.TOP,
            layer_end=am.PcbLayer.BOTTOM,
            net=net,
        )
        for name, value in ALTIUM_VIA_DEFAULTS.items():
            setattr(via, name, value)
        return via

    # deleting (gap L1: tracks and vias so far) ------------------------------------------------

    def delete(self, obj) -> None:
        """Remove a track or via together with its PrimitiveGuids row."""
        for family, guid_type in (
            (self.doc.tracks, PcbGuidType.TRACK),
            (self.doc.vias, PcbGuidType.VIA),
        ):
            index = next((i for i, item in enumerate(family) if item is obj), None)
            if index is None:
                continue
            self.doc._authoring_builder._drop_record_guid_rows((guid_type,), index, len(family))
            del family[index]
            self.doc.mark_modified()
            self.removed += 1
            return
        raise NotImplementedError(f"deleting {type(obj).__name__} is not supported yet")

    # saving -----------------------------------------------------------------------------------

    def save(self, target: Path) -> None:
        """Write the PcbDoc to target.

        altium-monkey 2026.11.26 writes the source PrimitiveGuids table back unchanged when no
        primitive was added, which keeps the rows of removed primitives and shifts the GUIDs of
        the others; after removals only, the corrected table is put in its place.
        """
        builder = self.doc._authoring_builder
        if self.removed and not builder._authored_primitive_guids:
            table = builder.primitive_guids_data
            builder._streams["PrimitiveGuids/Header"] = table.build_header()
            builder._streams["PrimitiveGuids/Data"] = table.build_stream()
        self.doc.save(Path(target))

    def to_bytes(self) -> bytes:
        """The saved file as bytes (for writing through the guard)."""
        with tempfile.TemporaryDirectory(prefix="cfx-") as folder:
            target = Path(folder) / (self.path.name if self.path else "board.PcbDoc")
            self.save(target)
            return target.read_bytes()

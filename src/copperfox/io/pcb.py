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

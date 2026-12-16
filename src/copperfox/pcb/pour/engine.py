"""The pour core of ``cfx pcb pour-gnd`` and ``cfx pcb repour`` (E24 point 5).

``pour(doc, spec, rules)`` computes the copper of one solid polygon the way Altium's saved
pours show it (geometry and rules findings of ``m1a-pour-understand`` with the verifier's
corrections; ``research/m1a.md``). Order of operations:

1. Area = polygon outline (arcs as circumscribed n-gons), always clipped to the board outline
   (its arcs approximated on the arc, so no copper leaves the board), minus the
   BoardOutlineClearance gap if such a rule applies (no rule: keep-outs and the outline alone
   limit the pour; a note says so when the pour then reaches the board edge; whether Altium
   applies a Clearance rule to the board-outline layer there is open, F21).
2. Minus the clearance of every foreign object on the layer (``shapes``; gap from
   ``rules.PourRules.clearance``): tracks, arcs, pads (per-layer land of the pad stack; the
   hole too where it is not inside the land), vias by layer span, fills, free copper
   regions, copper texts (bounding rectangle, noted), copper of other polygons on the layer
   (their saved pieces, or ``extra_obstacles`` poured earlier in this run), keep-outs (Keep-Out
   layer objects and keep-out flagged primitives on the layer whose restrictions block
   copper), polygon cutouts (no gap) and board cutouts. Mechanical-layer objects and 3D
   bodies are no obstacles.
3. Minus the relief voids of same-net pads and vias (land + air gap, PolygonConnect Relief).
   Direct connect: no void, the land is a connection object. No connect: held back at the
   clearance.
4. Same-net tracks, arcs, fills and regions: with Pour Over Same Net (POUROVER TRUE and
   POUROVERSTYLE 1) clearance 0, the pour covers them and they keep pieces alive; otherwise
   (style 2, POUROVER FALSE) the pour is held back from them at the clearance.
5. Neck removal (``remove_necks``), then islands below the area threshold (IU^2, measured
   before spokes), then spokes, then dead copper: a piece survives only if it touches a
   same-net object on its layer (connection object) or receives a spoke.

Spokes (fitted to Altium's pours, likely, not exact): rectangles of conductor width from the
pad centre outward in the pad frame at the relief angle (0/90/180/270, or 45/135/... for
'45 Angle'; 2 entries: 0 and 180). An arm is dropped when a foreign clearance touches it
from the centre to 4.5 mil beyond the void edge (``BLOCK_EXTENSION``), when its landing (the
arm from the void edge to 2 mil past it, ``LANDING_DEPTH``) lies in another same-net void, or
when less than 70 % of the landing (``LANDING_FRACTION``) is on one surviving piece. Same-net
objects the pour is held back from (style 2) do not block arms. The landing depth and
fraction were fitted on five reference states (0.03 mil / 50 % in the prototype kept a large
piece Altium had dropped on one reference board; 2 mil / 70 % keeps every other result).

Neck removal (likely, not exact): the round opening (erosion by w/2, round regrowth) marks
copper narrower than the neck width w. Shallow convex corners it rounds off come back (corners
of about 90 degrees and more stay sharp); wedges, spikes and strips of at most w and thin
islands go. Where the erosion splits the copper (a neck), the copper crossed by a chord
shorter than w along the boundary normals is cut, so the cut edges are straight chords of
width w as in Altium's saved pours (DA08 references: 1.9-17 mil between the two sides, neck
5 mil). Where two separate stretches of the boundary come closer than w but the copper is
connected around the obstacles (two diagonal clearance corners, a round void over a pad
edge), the erosion does not split the copper and the opening misses or rounds the pinch;
such pinches are found from the boundary vertices and the copper crossed by a chord shorter
than w between the two stretches is cut (likely: at three such pinches of one DA08 reference
state, between a via clearance and a pad or track clearance, Altium's cut edges are chords of
about w; two square corners were not checked against Altium, and elsewhere Altium keeps a
passage slightly narrower than w, so the rule is not exact). Pieces split there, and the two
sides of such a pinch, end at least w/2 apart (cfx choice; a diagonal neck can otherwise
leave two corners a fraction of a mil apart, which no fabricator can etch). Convex corners
sharper than 90 degrees get an isosceles chord of length w. Where GEOS reports a topology
error the geometry is snapped to a 1 IU grid and the step is repeated; it never crashes the
pour. The finished pieces are snapped to the 1 IU grid, as they are written.

Private altium-monkey use (documented): ``polygon._raw_record`` for NECKWIDTHFROMRULE and
OPTIMALVOIDROTATION, which the polygon object does not expose.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.strtree import STRtree

from copperfox.pcb.pour import shapes
from copperfox.pcb.pour.rules import ConnectStyle, PourRules, RuleError, RuleObject
from copperfox.pcb.pour.shapes import IU_PER_MIL, NO_POLYGON, polygons_of, union_all

KEEPOUT_LAYER = 56
MULTI_LAYER = 74
COPPER_RESTRICTION = 4  # likely: Altium's order Via 1, Track 2, Copper 4, SMD pad 8, TH pad 16
BLOCK_EXTENSION = 45000  # 4.5 mil past the void edge (fitted: between 2.5 and 5 mil)
LANDING_FRACTION = 0.7
LANDING_DEPTH = 20000  # 2 mil: depth past the void edge in which the landing is judged
SPOKE_OVERLAP = 20  # spokes run this far past the void edge so they join the piece
CORNER_DEPTH = 0.45  # x w/2: deepest corner the neck removal gives back (90 degrees: 0.414)
NECK_MARGIN = 1e-4  # copper exactly as wide as the neck width counts as a neck
NECK_CUT_GROW = 3.0  # IU: removed neck parts are grown by this so no hairline bridge stays
NECK_RAY_STEP = 0.05  # x w: spacing of the chord rays across a neck
NECK_WINDOW = 2.0  # x w: chord rays are cast from the boundary this close to a neck
PINCH_STEP = 0.05  # x w: spacing of the chord ends sampled across a pinch (0.1 kept one
# piece of a DA08 reference that Altium and 0.05 drop)
NECK_MIN_GAP = 0.5  # x w: pieces split by a neck cut end at least this far apart (cfx choice)
SEPARATE_ROUNDS = 8  # bites per pair of pieces when moving them apart
TOUCH = 2  # IU: a piece touches a connection object within this distance

__all__ = ["PolygonSpec", "PourError", "PourResult", "RuleError", "pour"]


class PourError(Exception):
    """The polygon cannot be poured by cfx (hatched, not on a signal layer, ...)."""


@dataclass
class PolygonSpec:
    """Definition of one polygon to pour (lengths in IU, areas in IU^2)."""

    name: str
    layer: int
    net_index: int | None
    outline: Polygon
    arc_resolution: int = 5000
    remove_necks: bool = True
    neck_width: int = 50000
    remove_islands: bool = True
    area_threshold: float = 2.5e11
    remove_dead: bool = True
    pour_over_same_net: bool = True
    optimal_void_rotation: bool = False
    index: int | None = None
    hatch_style: str = "Solid"
    notes: list[str] = field(default_factory=list)

    @classmethod
    def from_polygon(cls, polygon, index: int, doc, rules: PourRules) -> PolygonSpec:
        """The saved definition of altium-monkey's polygon ``polygon`` at Polygons6 ``index``.

        Outline arcs (vertex KIND 1 with CX/CY/R/SA/EA) become circumscribed n-gons at the
        polygon's arc resolution (Altium's rule for round shapes; for outlines assumed).
        NECKWIDTHFROMRULE TRUE takes the neck width from the Width rule's minimum.
        """
        raw = polygon._raw_record
        ref = polygon.layer_ref
        layer = int(ref.legacy_layer) if ref is not None and ref.legacy_layer is not None else 0
        arc_resolution = round(polygon.arc_resolution_mils * IU_PER_MIL)
        outline = _polygon_outline(polygon.outline, arc_resolution)
        notes: list[str] = []
        neck = round(polygon.neck_width_threshold_mils * IU_PER_MIL)
        if str(raw.get("NECKWIDTHFROMRULE", "FALSE")).upper() == "TRUE":
            pour_obj = RuleObject("Poly", layer, polygon.net, in_polygon=True, polygon=polygon.name)
            from_rule = rules.width_minimum(pour_obj)
            if from_rule is None:
                notes.append(
                    f"{polygon.name}: no width rule applies; neck width {neck / IU_PER_MIL:g} mil "
                    "from the polygon"
                )
            else:
                neck = from_rule
        return cls(
            name=str(polygon.name),
            layer=layer,
            net_index=polygon.net,
            outline=outline,
            arc_resolution=arc_resolution,
            remove_necks=bool(polygon.remove_necks),
            neck_width=neck,
            remove_islands=bool(polygon.remove_islands_by_area),
            area_threshold=float(polygon.area_threshold),
            remove_dead=bool(polygon.remove_dead),
            pour_over_same_net=bool(polygon.pour_over) and int(polygon.pour_over_style) == 1,
            optimal_void_rotation=str(raw.get("OPTIMALVOIDROTATION", "FALSE")).upper() == "TRUE",
            index=index,
            hatch_style=str(polygon.hatch_style or "Solid"),
            notes=notes,
        )

    @classmethod
    def for_new(
        cls, name: str, layer: int, net_index: int | None, outline: Polygon | None, doc
    ) -> PolygonSpec:
        """A new polygon with the GndFlaechen defaults of E24 point 3.

        Arc resolution 0.5 mil, neck 5 mil (necks removed), islands below 2500 mil^2
        removed, dead copper removed, Pour Over Same Net (style 1), no optimal void
        rotation. ``outline`` None takes the Board6 outline.
        """
        if outline is None:
            outline = shapes.board_outline(doc, 5000)
        return cls(name=name, layer=int(layer), net_index=net_index, outline=outline)


@dataclass
class PourResult:
    """Poured copper of one polygon (IU) and what was removed."""

    pieces: list[Polygon] = field(default_factory=list)
    islands_removed: int = 0
    island_area: float = 0.0
    dead_removed: int = 0
    dead_area: float = 0.0
    notes: list[str] = field(default_factory=list)
    seconds: float = 0.0
    spokes: int = 0


@dataclass
class _Thermal:
    """A same-net pad or via with a relief: void and spoke parameters."""

    cx: float
    cy: float
    rotation: float
    void: BaseGeometry
    reach: float
    style: ConnectStyle


@dataclass
class _Collected:
    """Everything the pour needs from the board for one polygon."""

    obstacles: list[BaseGeometry] = field(default_factory=list)  # foreign: block spokes
    held_back: list[BaseGeometry] = field(default_factory=list)  # same net: do not block
    connections: list[BaseGeometry] = field(default_factory=list)
    thermals: list[_Thermal] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    texts: int = 0
    custom_pads: int = 0


def _polygon_outline(vertices, arc_resolution: int) -> Polygon:
    """Outline polygon of Polygons6 vertices (mil) with arc segments approximated."""
    pts = [(round(v.x_mils * IU_PER_MIL), round(v.y_mils * IU_PER_MIL)) for v in vertices]
    entries: list[tuple[float, float, dict | None]] = [(x, y, None) for x, y in pts]
    count = len(pts)
    for i, v in enumerate(vertices):
        if int(v.kind) != 1 or v.radius_mils <= 0 or count < 2:
            continue
        arc = {
            "cx": v.center_x_mils * IU_PER_MIL,
            "cy": v.center_y_mils * IU_PER_MIL,
            "r": v.radius_mils * IU_PER_MIL,
            "sa": float(v.start_angle),
            "ea": float(v.end_angle),
        }
        ends = []
        for angle in (arc["sa"], arc["ea"]):
            a = math.radians(angle)
            ends.append((arc["cx"] + arc["r"] * math.cos(a), arc["cy"] + arc["r"] * math.sin(a)))

        def misfit(j: int, ends=ends) -> float:
            """How badly the arc's end points fit the segment from vertex j to j + 1."""
            p, q = pts[j % count], pts[(j + 1) % count]
            return min(
                math.dist(ends[0], p) + math.dist(ends[1], q),
                math.dist(ends[0], q) + math.dist(ends[1], p),
            )

        segment = i if misfit(i) <= misfit(i - 1) else (i - 1) % count
        x, y, _ = entries[segment]
        entries[segment] = (x, y, arc)
    return shapes.outline_polygon(entries, arc_resolution)


def _keepout_blocks_copper(obj) -> bool:
    """Whether a keep-out object's restrictions block copper (assumed: bit 4; 0 means all)."""
    restrictions = int(getattr(obj, "keepout_restrictions", 0) or 0)
    return restrictions == 0 or bool(restrictions & COPPER_RESTRICTION)


def _layer_name(doc, layer: int) -> str:
    """Display name of a legacy layer (or 'layer N')."""
    try:
        for item in doc.layers().layers:
            if item.ref.legacy_layer is not None and int(item.ref.legacy_layer) == layer:
                return str(item.name)
    except Exception:
        pass
    return f"layer {layer}"


def _stack_order(doc) -> dict[int, int]:
    """Physical order of the copper layers (legacy id -> position from the top)."""
    order: dict[int, int] = {}
    try:
        for item in doc.layers().layers:
            legacy = item.ref.legacy_layer
            if legacy is None:
                continue
            lid = int(legacy)
            if 1 <= lid <= 32 or 39 <= lid <= 54:
                order[lid] = int(item.order)
    except Exception:
        pass
    for lid in range(1, 33):
        order.setdefault(lid, lid if lid != 32 else 1000)
    return order


def _signal_layers(doc) -> set[int]:
    """Legacy ids of the signal layers of the stack."""
    found: set[int] = set()
    for item in doc.layers().layers:
        legacy = item.ref.legacy_layer
        kind = str(getattr(item.kind, "value", item.kind))
        if legacy is not None and kind == "copper" and 1 <= int(legacy) <= 32:
            found.add(int(legacy))
    return found


class _Box:
    """Axis-aligned window around the polygon outline for cheap rejection."""

    def __init__(self, geom: BaseGeometry, margin: float):
        x0, y0, x1, y1 = geom.bounds
        self.x0, self.y0, self.x1, self.y1 = x0 - margin, y0 - margin, x1 + margin, y1 + margin

    def near(self, x0: float, y0: float, x1: float, y1: float) -> bool:
        """True if the box (x0, y0, x1, y1) overlaps the window."""
        return not (x1 < self.x0 or x0 > self.x1 or y1 < self.y0 or y0 > self.y1)

    def near_point(self, x: float, y: float, r: float) -> bool:
        """True if a disc of radius r around (x, y) may overlap the window."""
        return self.near(x - r, y - r, x + r, y + r)


def _collect(doc, spec: PolygonSpec, rules: PourRules, extra_obstacles) -> _Collected:
    """Obstacles, connection objects and thermals of one polygon (see module docstring)."""
    out = _Collected()
    layer = spec.layer
    net = spec.net_index
    ar = spec.arc_resolution
    ovr = spec.optimal_void_rotation
    pour_obj = RuleObject("Poly", layer, net, in_polygon=True, polygon=spec.name)
    window = _Box(spec.outline, 10 * BLOCK_EXTENSION)
    order = _stack_order(doc)

    def same(item_net) -> bool:
        """Same net as the polygon (no-net objects never are)."""
        return net is not None and item_net is not None and int(item_net) == net

    def gap(obj: RuleObject, ignore_net: bool = False) -> int:
        """Resolved clearance against the pour."""
        return rules.clearance(pour_obj, obj, ignore_net=ignore_net)

    def held_back(shape_for, obj: RuleObject) -> None:
        """A same-net object the pour keeps clear of (pour-over style 2).

        Its clearance shape is an obstacle and also a connection object: a piece that ends
        at it counts as connected (Altium keeps such pieces on the style-2 reference board).
        """
        grown = shape_for(gap(obj, ignore_net=True))
        out.held_back.append(grown)
        out.connections.append(grown)

    # tracks and arcs -------------------------------------------------------------------------
    for track in doc.tracks:
        if track.polygon_index != NO_POLYGON:
            continue
        tl = int(track.layer)
        if tl not in (layer, KEEPOUT_LAYER):
            continue
        ax, ay, bx, by, half = (
            track.start_x,
            track.start_y,
            track.end_x,
            track.end_y,
            track.width / 2.0,
        )
        if not window.near(
            min(ax, bx) - half, min(ay, by) - half, max(ax, bx) + half, max(ay, by) + half
        ):
            continue

        def shape(grow: float, ax=ax, ay=ay, bx=bx, by=by, half=half) -> BaseGeometry:
            """Track grown by ``grow``."""
            return shapes.track_shape(ax, ay, bx, by, half + grow, ar)

        if tl == KEEPOUT_LAYER or track.is_keepout:
            if _keepout_blocks_copper(track):
                out.obstacles.append(shape(gap(RuleObject("Track", tl, None, keepout=True))))
            continue
        obj = RuleObject("Track", tl, track.net_index)
        if same(track.net_index):
            if spec.pour_over_same_net:
                out.connections.append(shape(0))
            else:
                held_back(shape, obj)
        else:
            out.obstacles.append(shape(gap(obj)))

    for arc in doc.arcs:  # same structure as the tracks
        if arc.polygon_index != NO_POLYGON:
            continue
        al = int(arc.layer)
        if al not in (layer, KEEPOUT_LAYER):
            continue
        reach = arc.radius + arc.width
        if not window.near_point(arc.center_x, arc.center_y, reach):
            continue

        def shape(grow: float, arc=arc) -> BaseGeometry:
            """Arc grown by ``grow``."""
            return shapes.arc_shape(
                arc.center_x, arc.center_y, arc.radius, arc.start_angle, arc.end_angle,
                arc.width / 2.0 + grow, ar,
            )  # fmt: skip

        if al == KEEPOUT_LAYER or arc.is_keepout:
            if _keepout_blocks_copper(arc):
                out.obstacles.append(shape(gap(RuleObject("Arc", al, None, keepout=True))))
            continue
        obj = RuleObject("Arc", al, arc.net_index)
        if same(arc.net_index):
            if spec.pour_over_same_net:
                out.connections.append(shape(0))
            else:
                held_back(shape, obj)
        else:
            out.obstacles.append(shape(gap(obj)))

    # fills -----------------------------------------------------------------------------------
    for fill in doc.fills:
        if fill.polygon_index != NO_POLYGON:
            continue
        fl = int(fill.layer)
        if fl not in (layer, KEEPOUT_LAYER):
            continue
        if not window.near(
            min(fill.pos1_x, fill.pos2_x) - 1e6, min(fill.pos1_y, fill.pos2_y) - 1e6,
            max(fill.pos1_x, fill.pos2_x) + 1e6, max(fill.pos1_y, fill.pos2_y) + 1e6,
        ):  # fmt: skip
            continue

        def shape(grow: float, fill=fill) -> BaseGeometry:
            """Fill grown by ``grow``."""
            return shapes.fill_shape(fill, grow)

        if fl == KEEPOUT_LAYER or fill.is_keepout:
            if _keepout_blocks_copper(fill):
                out.obstacles.append(shape(gap(RuleObject("Fill", fl, None, keepout=True))))
            continue
        obj = RuleObject("Fill", fl, fill.net_index)
        if same(fill.net_index):
            if spec.pour_over_same_net:
                out.connections.append(shape(0))
            else:
                held_back(shape, obj)
        else:
            out.obstacles.append(shape(gap(obj)))

    # free regions, keep-out regions, cutouts ---------------------------------------------------
    outline_gap = rules.board_outline_clearance(pour_obj)
    for region in doc.regions:
        if region.polygon_index != NO_POLYGON:
            continue
        rl = int(region.layer)
        native = int(region.kind)
        if region.is_board_cutout:
            area = shapes.region_polygon(region)
            if not area.is_empty:
                out.obstacles.append(
                    shapes.grow_polygon(area, outline_gap, ar) if outline_gap else area
                )
            continue
        if rl not in (layer, KEEPOUT_LAYER):
            continue
        area = shapes.region_polygon(region)
        if area.is_empty or not window.near(*area.bounds):
            continue
        if region.is_keepout or rl == KEEPOUT_LAYER:
            if _keepout_blocks_copper(region):
                obj = RuleObject("Region", rl, None, keepout=True)
                out.obstacles.append(shapes.grow_polygon(area, gap(obj), ar))
            continue
        if native == 1:  # polygon cutout: removes copper along its outline, no gap
            out.obstacles.append(area)
            continue
        if native != 0:
            continue
        obj = RuleObject("Region", rl, region.net_index)

        def shape(grow: float, area=area) -> BaseGeometry:
            """Region grown by ``grow``."""
            return shapes.grow_polygon(area, grow, ar)

        if same(region.net_index):
            if spec.pour_over_same_net:
                out.connections.append(area)
            else:
                held_back(shape, obj)
        else:
            out.obstacles.append(shape(gap(obj)))

    # copper texts ----------------------------------------------------------------------------
    session = None
    for text in doc.texts:
        if int(text.layer) != layer or text.polygon_index != NO_POLYGON:
            continue
        if session is None:
            try:
                from altium_monkey.altium_pcb_text_geometry import PcbTextGeometrySession

                session = PcbTextGeometrySession(doc)
            except Exception:
                session = False
        rect = shapes.text_box(text, doc, session or None)
        if not window.near(*rect.bounds):
            continue
        out.texts += 1
        text_net = getattr(text, "net_index", None)
        obj = RuleObject("Text", layer, text_net)

        def shape(grow: float, rect=rect) -> BaseGeometry:
            """Text rectangle grown with sharp corners."""
            return rect.buffer(grow, join_style="mitre", mitre_limit=10.0) if grow else rect

        if same(text_net):
            if spec.pour_over_same_net:
                out.connections.append(rect)
            else:
                held_back(shape, obj)
        else:
            out.obstacles.append(shape(gap(obj)))

    # vias ------------------------------------------------------------------------------------
    for via in doc.vias:
        start, end = order.get(int(via.layer_start), 0), order.get(int(via.layer_end), 0)
        here = order.get(layer, -1)
        if not min(start, end) <= here <= max(start, end):
            continue
        diameters = list(getattr(via, "diameter_by_layer", None) or [])
        diameter = diameters[layer - 1] if 1 <= layer <= len(diameters) else via.diameter
        if not diameter:
            diameter = via.hole_size
        radius = diameter / 2.0
        if not window.near_point(via.x, via.y, radius + 1e6):
            continue
        obj = RuleObject("Via", MULTI_LAYER, via.net_index, keepout=bool(via.is_keepout))
        if same(via.net_index):
            style = rules.polygon_connect(obj, pour_obj)
            if style.style == "Relief":
                void = shapes.round_void(via.x, via.y, radius + style.air_gap, ar, ovr)
                reach = radius + style.air_gap + BLOCK_EXTENSION + 2 * LANDING_DEPTH
                out.thermals.append(_Thermal(via.x, via.y, 0.0, void, reach, style))
            elif style.style == "Direct":
                out.connections.append(shapes.round_void(via.x, via.y, radius, ar, ovr))
            else:
                out.obstacles.append(
                    shapes.round_void(via.x, via.y, radius + gap(obj, ignore_net=True), ar, ovr)
                )
        else:
            out.obstacles.append(shapes.round_void(via.x, via.y, radius + gap(obj), ar, ovr))

    # pads ------------------------------------------------------------------------------------
    for pad in doc.pads:
        if not window.near_point(pad.x, pad.y, max(pad.width, pad.height, pad.hole_size) + 1e6):
            continue
        land = shapes.pad_land(pad, layer)
        big_hole = shapes.hole_exceeds_land(pad, land)
        if land is None and not big_hole:
            continue
        pad_type = "TH" if pad.is_through_hole else "SMD"
        obj = RuleObject(
            "Pad", int(pad.layer), pad.net_index, keepout=bool(pad.is_keepout), pad_type=pad_type
        )
        rotation = float(pad.rotation or 0.0)
        if land is not None and land[4] not in (1, 2, 3, 4):
            out.custom_pads += 1
        if same(pad.net_index):
            style = rules.polygon_connect(obj, pour_obj)
            if style.style == "Relief":
                parts = []
                if land is not None:
                    parts.append(shapes.land_shape(land, rotation, style.air_gap, ar, ovr))
                if big_hole:
                    parts.append(shapes.hole_shape(pad, style.air_gap, ar, ovr))
                void = union_all(parts)
                size = (
                    max(land[2], land[3]) if land is not None else max(pad.hole_size, pad.slot_size)
                )
                cx, cy = (land[0], land[1]) if land is not None else (float(pad.x), float(pad.y))
                reach = size * 0.75 + style.air_gap + BLOCK_EXTENSION + 2 * LANDING_DEPTH
                out.thermals.append(_Thermal(cx, cy, rotation, void, reach, style))
            elif style.style == "Direct":
                if land is not None:
                    out.connections.append(shapes.land_shape(land, rotation, 0, ar, ovr))
            else:
                grown = gap(obj, ignore_net=True)
                if land is not None:
                    out.obstacles.append(shapes.land_shape(land, rotation, grown, ar, ovr))
                if big_hole:
                    out.obstacles.append(shapes.hole_shape(pad, grown, ar, ovr))
            continue
        grown = gap(obj)
        if land is not None:
            out.obstacles.append(shapes.land_shape(land, rotation, grown, ar, ovr))
        if big_hole:
            out.obstacles.append(shapes.hole_shape(pad, grown, ar, ovr))

    # other polygons on the layer --------------------------------------------------------------
    replaced_index: set[int] = set()
    replaced_net: set[int | None] = set()
    extras = []
    for entry in extra_obstacles or []:
        if int(entry[1]) != layer:
            continue
        extras.append(entry)
        if len(entry) > 3 and entry[3] is not None:
            replaced_index.add(int(entry[3]))
        else:
            replaced_net.add(entry[0])
    for j, other in enumerate(doc.polygons):
        if j == spec.index:
            continue  # its own saved copper is never an obstacle
        ref = other.layer_ref
        if ref is None or ref.legacy_layer is None or int(ref.legacy_layer) != layer:
            continue
        if str(other.polygon_type).lower() == "cutout":
            cut = _polygon_outline(other.outline, ar)
            if not cut.is_empty:
                out.obstacles.append(cut)
            continue
        if j in replaced_index or other.net in replaced_net:
            continue
        copper = [
            shapes.region_polygon(r)
            for r in doc.regions
            if r.polygon_index == j and int(r.kind) == 0 and not r.is_keepout
        ]
        copper += [
            shapes.track_shape(t.start_x, t.start_y, t.end_x, t.end_y, t.width / 2.0, ar)
            for t in doc.tracks
            if t.polygon_index == j and int(t.layer) == layer
        ]
        _add_polygon_copper(out, copper, other.net, str(other.name), spec, pour_obj, rules)
    for entry in extras:
        name = str(entry[4]) if len(entry) > 4 and entry[4] is not None else None
        _add_polygon_copper(out, [entry[2]], entry[0], name, spec, pour_obj, rules)

    if out.texts:
        out.notes.append(
            f"{spec.name}: {out.texts} copper text(s) on the layer cleared by their "
            "bounding rectangle"
        )
    if out.custom_pads:
        out.notes.append(
            f"{spec.name}: {out.custom_pads} custom pad shape(s) cleared by their "
            "bounding rectangle"
        )
    return out


def _add_polygon_copper(out, copper, other_net, name, spec, pour_obj, rules) -> None:
    """Copper of another polygon: a connection object if same net, else an obstacle."""
    copper = [c for c in copper if c is not None and not c.is_empty]
    if not copper:
        return
    if spec.net_index is not None and other_net is not None and int(other_net) == spec.net_index:
        out.connections.extend(copper)
        return
    obj = RuleObject("Poly", spec.layer, other_net, in_polygon=True, polygon=name)
    grow = rules.clearance(pour_obj, obj)
    out.obstacles.extend(shapes.grow_polygon(c, grow, spec.arc_resolution) for c in copper)


# geometry steps --------------------------------------------------------------------------------


def _robust(operation, *geoms: BaseGeometry) -> BaseGeometry:
    """Run a binary shapely operation; on a GEOS topology error retry on a 1 IU grid."""
    try:
        return operation(*geoms)
    except shapely.errors.GEOSException:
        snapped = [shapes.snap(g) for g in geoms]
        return operation(*snapped, grid_size=1.0)


def _clean(geom: BaseGeometry, min_area: float = 1.0) -> BaseGeometry:
    """Valid polygons only, without parts below ``min_area``."""
    if not geom.is_valid:
        geom = shapely.make_valid(geom)
    parts = [p for p in polygons_of(geom) if p.area > min_area]
    if not parts:
        return Polygon()
    return parts[0] if len(parts) == 1 else shapely.MultiPolygon(parts)


def chord_cut(geom: BaseGeometry, width: float, max_angle: float = 90.0 - 1e-3) -> BaseGeometry:
    """Cut convex copper corners sharper than ``max_angle`` with an isosceles chord of ``width``."""
    r = width / 2.0
    triangles = []
    for poly in polygons_of(geom):
        rings = [(poly.exterior, True)] + [(hole, False) for hole in poly.interiors]
        for ring, is_exterior in rings:
            pts = list(ring.coords)[:-1]
            n = len(pts)
            if n < 3:
                continue
            ccw = ring.is_ccw
            copper_left = ccw if is_exterior else not ccw
            for i in range(n):
                p0, a, p1 = pts[i - 1], pts[i], pts[(i + 1) % n]
                u = (p0[0] - a[0], p0[1] - a[1])
                v = (p1[0] - a[0], p1[1] - a[1])
                lu, lv = math.hypot(*u), math.hypot(*v)
                if lu == 0 or lv == 0:
                    continue
                cross = u[0] * v[1] - u[1] * v[0]
                dot = u[0] * v[0] + u[1] * v[1]
                angle = math.degrees(math.atan2(abs(cross), dot))
                turn_left = (a[0] - p0[0]) * (p1[1] - a[1]) - (a[1] - p0[1]) * (p1[0] - a[0]) > 0
                if turn_left != copper_left or angle >= max_angle or angle <= 0:
                    continue
                s = r / math.sin(math.radians(angle) / 2.0)
                # never reach past the corner's own edges (a thin spike would otherwise give
                # a long triangle that cuts copper elsewhere)
                su, sv = min(s, lu), min(s, lv)
                q1 = (a[0] + u[0] / lu * su, a[1] + u[1] / lu * su)
                q2 = (a[0] + v[0] / lv * sv, a[1] + v[1] / lv * sv)
                triangles.append(Polygon([a, q1, q2]))
    if not triangles:
        return geom
    return _robust(lambda g, t, **k: g.difference(t, **k), geom, union_all(triangles))


def _depth(part: BaseGeometry, body: BaseGeometry, step: float) -> float:
    """Largest distance of the outline of ``part`` from ``body`` (outline sampled at ``step``).

    ``body`` is clipped to the neighbourhood of ``part`` first, so a large piece is cheap.
    """
    x0, y0, x1, y1 = part.bounds
    reach = max(x1 - x0, y1 - y0) + 10.0
    local = shapely.clip_by_rect(body, x0 - reach, y0 - reach, x1 + reach, y1 + reach)
    if local.is_empty:
        return math.inf
    points = shapely.points(shapely.get_coordinates(shapely.segmentize(part.exterior, step)))
    return float(shapely.distance(points, local).max())


def _neck_chords(
    geom: BaseGeometry, necks: BaseGeometry, width: float, window: float
) -> list[BaseGeometry]:
    """Copper of the necks crossed by a chord shorter than ``width`` (Altium's neck cut).

    Altium cuts a neck where the copper is narrower than the neck width, between the two
    chords of that width (DA08 reference pours: the cut edges are straight chords of length
    w, not arcs). Near each neck found by the opening, rays run from the boundary along its
    inward normal; a ray that leaves the copper before ``width`` is such a chord, and the
    copper it crosses is removed (each ray as a strip ``NECK_RAY_STEP`` x w wide).
    """
    if necks.is_empty:
        return []
    step = width * NECK_RAY_STEP
    probe = 2.0  # IU: rays start this far inside, clear of their own boundary edge
    chords: list[BaseGeometry] = []
    for neck in polygons_of(necks.buffer(window * width, join_style="mitre")):
        x0, y0, x1, y1 = neck.bounds
        local = shapely.clip_by_rect(geom, x0 - width, y0 - width, x1 + width, y1 + width)
        if local.is_empty:
            continue
        if not local.is_valid:
            local = shapely.make_valid(local)
        boundary = local.boundary
        edge = boundary.intersection(neck)  # the clip edges lie outside the neck
        mids, normals, halves = [], [], []
        for line in shapely.get_parts(shapely.line_merge(edge)):
            if line.geom_type != "LineString" or line.length <= 0:
                continue
            pts = shapely.get_coordinates(shapely.segmentize(line, step))
            d = np.diff(pts, axis=0)
            length = np.hypot(d[:, 0], d[:, 1])
            ok = length > 0
            if not ok.any():
                continue
            d, length = d[ok], length[ok]
            mids.append((pts[:-1][ok] + pts[1:][ok]) / 2.0)
            normals.append(np.column_stack((-d[:, 1], d[:, 0])) / length[:, None])
            halves.append(np.maximum(length, step) / 2.0 + 1.0)
        if not mids:
            continue
        mid, normal, half = np.vstack(mids), np.vstack(normals), np.concatenate(halves)
        inward = shapely.contains_xy(local, *(mid + normal * probe).T)
        normal[~inward] *= -1.0
        start = mid + normal * (probe / 2.0)
        end = mid + normal * width
        rays = shapely.linestrings(np.stack((start, end), axis=1))
        exit_at = shapely.distance(shapely.points(start), shapely.intersection(rays, boundary))
        thin = np.isfinite(exit_at) & (exit_at < width - probe / 2.0 - 1.0)
        if not thin.any():
            continue
        far = start[thin] + normal[thin] * exit_at[thin, None]
        lines = shapely.linestrings(np.stack((mid[thin], far), axis=1))
        chords.append(shapely.union_all(shapely.buffer(lines, half[thin], cap_style="flat")))
    return chords


def _boundary_segments(geom: BaseGeometry):
    """Boundary segments of ``geom``: start and end points, ring number, position along it."""
    starts, ends, rings, along, lengths = [], [], [], [], []
    number = 0
    for poly in polygons_of(geom):
        for ring in (poly.exterior, *poly.interiors):
            pts = np.asarray(ring.coords)
            if len(pts) < 4:
                continue
            seg = np.diff(pts, axis=0)
            length = np.hypot(seg[:, 0], seg[:, 1])
            starts.append(pts[:-1])
            ends.append(pts[1:])
            rings.append(np.full(len(length), number))
            along.append(np.concatenate(([0.0], np.cumsum(length)[:-1])))
            lengths.append(np.full(len(length), length.sum()))
            number += 1
    if not starts:
        return None
    return (
        np.vstack(starts),
        np.vstack(ends),
        np.concatenate(rings),
        np.concatenate(along),
        np.concatenate(lengths),
    )


def _pinches(geom: BaseGeometry, width: float) -> list[tuple[np.ndarray, np.ndarray]]:
    """Places where two separate stretches of the copper boundary come closer than ``width``.

    The round opening misses a pinch between two obstacle corners (or a corner and a round
    void) when the copper is wide on both sides of it: a disk of width w fits on either
    side and together they cover the pinch. Found here from the boundary vertices: the
    nearest point of another ring, or of the same ring farther than ``2 * width`` along it,
    closer than ``width``, with the chord between them inside the copper and its middle away
    from the boundary (stretches meeting along the boundary are no pinch). Returns the
    chord end points, one per pinch (pinches within ``width`` of each other merged).
    """
    segs = _boundary_segments(geom)
    if segs is None:
        return []
    start, end, ring, along, ring_length = segs
    lines = shapely.linestrings(np.stack((start, end), axis=1))
    tree = STRtree(lines)
    limit = width * (1.0 - NECK_MARGIN)
    verts = shapely.points(start)
    vi, si = tree.query(verts, predicate="dwithin", distance=limit)
    if not len(vi):
        return []
    other = ring[vi] != ring[si]
    gap = np.abs(along[vi] - along[si])
    gap = np.minimum(gap, ring_length[vi] - gap)
    keep = other | (gap > 2.0 * width)
    vi, si = vi[keep], si[keep]
    if not len(vi):
        return []
    # nearest point on the segment
    a, b, p = start[si], end[si], start[vi]
    ab = b - a
    denom = np.maximum((ab * ab).sum(axis=1), 1e-12)
    s = np.clip(((p - a) * ab).sum(axis=1) / denom, 0.0, 1.0)
    q = a + ab * s[:, None]
    d = np.hypot(*(q - p).T)
    ok = (d < limit) & (d > 2.0)
    p, q, d = p[ok], q[ok], d[ok]
    if not len(d):
        return []
    order = np.argsort(d)
    p, q, d = p[order], q[order], d[order]
    mid = (p + q) / 2.0
    inside = geom.buffer(1.0)
    shapely.prepare(inside)
    chords = shapely.linestrings(np.stack((p, q), axis=1))
    ok = shapely.contains(inside, chords)
    boundary = geom.boundary
    clear = shapely.distance(shapely.points(mid), boundary) > d / 4.0
    found: list[tuple[np.ndarray, np.ndarray]] = []
    cells: dict[tuple[int, int], list[np.ndarray]] = {}
    for k in np.flatnonzero(ok & clear):  # narrowest first; others within w merged into it
        cx, cy = int(mid[k][0] // width), int(mid[k][1] // width)
        near = [
            m for dx in (-1, 0, 1) for dy in (-1, 0, 1) for m in cells.get((cx + dx, cy + dy), [])
        ]
        if all(np.hypot(*(mid[k] - m)) > width for m in near):
            found.append((p[k], q[k]))
            cells.setdefault((cx, cy), []).append(mid[k])
    return found


def _pinch_cut(geom: BaseGeometry, pinch: tuple[np.ndarray, np.ndarray], width: float):
    """Copper crossed by a chord shorter than ``width`` between the two sides of a pinch.

    The boundary within 1.5 w of the pinch falls into stretches; the two through the chord
    ends are sampled at ``PINCH_STEP`` x w. Every chord between them shorter than w that
    stays in the copper is cut, with the copper between neighbouring chords, as at a neck
    (the cut edges are chords of about length w).
    """
    p, q = pinch
    mid = (p + q) / 2.0
    disk = shapely.Point(mid).buffer(width * 1.5, quad_segs=16)
    stretches = [
        line
        for line in shapely.get_parts(shapely.line_merge(geom.boundary.intersection(disk)))
        if line.length > 0
    ]
    side_p = min(stretches, key=lambda line: line.distance(shapely.Point(p)), default=None)
    side_q = min(stretches, key=lambda line: line.distance(shapely.Point(q)), default=None)
    if side_p is None or side_q is None or side_p.equals(side_q):
        return Polygon()
    step = width * PINCH_STEP
    a = shapely.get_coordinates(shapely.segmentize(side_p, step))
    b = shapely.get_coordinates(shapely.segmentize(side_q, step))
    length = np.hypot(a[:, None, 0] - b[None, :, 0], a[:, None, 1] - b[None, :, 1])
    short = length < width * (1.0 - NECK_MARGIN)
    if not short.any():
        return Polygon()
    x0, y0, x1, y1 = disk.bounds
    inside = shapely.clip_by_rect(geom, x0, y0, x1, y1).buffer(1.0)
    shapely.prepare(inside)
    ia, ib = np.nonzero(short)
    good = np.zeros_like(short)
    chords = shapely.linestrings(np.stack((a[ia], b[ib]), axis=1))
    good[ia, ib] = shapely.contains(inside, chords)
    # the chords from one sample point to a run of neighbouring points on the other side
    # span a fan of copper crossed by short chords
    pieces: list[BaseGeometry] = []
    for apex, others, mask in ((a, b, good), (b, a, good.T)):
        for i in np.flatnonzero(mask.any(axis=1)):
            row = np.concatenate(([False], mask[i], [False]))
            edges = np.flatnonzero(row[1:] != row[:-1])
            for j0, j1 in zip(edges[::2], edges[1::2], strict=True):
                if j1 - j0 > 1:
                    fan = Polygon([apex[i], *others[j0:j1]])
                    pieces.append(fan if fan.is_valid else shapely.make_valid(fan))
                else:  # a single chord
                    chord = shapely.LineString([apex[i], others[j0]])
                    pieces.append(chord.buffer(1.0, cap_style="flat"))
    return union_all(pieces)


def _separate(geom: BaseGeometry, cut: BaseGeometry, gap: float) -> BaseGeometry:
    """Move pieces split by a neck cut at least ``gap`` apart.

    Where two pieces end closer than ``gap`` at a cut (a diagonal neck can leave two
    corners a fraction of a mil apart), the smaller piece loses the copper within ``gap``
    of the larger one around their closest points. Pieces that are close elsewhere (not at
    a cut) are left alone.
    """
    parts = polygons_of(geom)
    if len(parts) < 2 or cut.is_empty or gap <= 0:
        return geom
    cut_parts = polygons_of(cut)
    cut_tree = STRtree(cut_parts)
    tree = STRtree(parts)
    left, right = tree.query(parts, predicate="dwithin", distance=gap)
    changed = False
    for i, j in zip(left.tolist(), right.tolist(), strict=True):
        if j <= i:
            continue
        for _ in range(SEPARATE_ROUNDS):
            a, b = parts[i], parts[j]
            if a.is_empty or b.is_empty or a.distance(b) >= gap - 1.0:
                break
            line = shapely.shortest_line(a, b)
            middle = line.interpolate(0.5, normalized=True)
            if not cut_tree.query(middle, predicate="dwithin", distance=gap).size:
                break
            small, big = (i, j) if a.area <= b.area else (j, i)
            h = 4.0 * gap
            local = shapely.clip_by_rect(
                parts[big], middle.x - h, middle.y - h, middle.x + h, middle.y + h
            )
            # the buffer polygon lies inside the true circle, and GEOS simplifies a curved
            # input by up to 1 % of the distance first: grown to reach at least ``gap``
            bite = local.buffer(gap / math.cos(math.pi / 32) * 1.02 + 1.0, quad_segs=8)
            parts[small] = _clean(
                _robust(lambda g, t, **k: g.difference(t, **k), parts[small], bite)
            )
            changed = True
    if not changed:
        return geom
    return _clean(union_all(parts))


def _separate_at(geom: BaseGeometry, cut: BaseGeometry, gap: float, reach: float) -> BaseGeometry:
    """``_separate`` around one cut, for copper that stays connected elsewhere.

    The copper within ``reach`` of the cut is split into its local parts; parts that end
    closer than ``gap`` at the cut are moved apart as in ``_separate`` (the smaller part
    locally gives way), and the copper they lose is removed from ``geom``.
    """
    x0, y0, x1, y1 = cut.bounds
    local = shapely.clip_by_rect(geom, x0 - reach, y0 - reach, x1 + reach, y1 + reach)
    if local.is_empty:
        return geom
    moved = _separate(_clean(local), cut, gap)
    lost = _robust(lambda a, b, **k: a.difference(b, **k), local, moved)
    if lost.area <= 1.0:
        return geom
    return _clean(_robust(lambda a, b, **k: a.difference(b, **k), geom, lost.buffer(0.5)))


def _remove_necks_once(geom: BaseGeometry, width: float) -> BaseGeometry:
    """One pass of the neck removal (see module docstring).

    The round opening (erosion by w/2, round regrowth by w/2) marks everything narrower than
    the neck width. Of the copper the opening removes, only shallow convex corners touching
    a single regrown part come back (depth at most ``CORNER_DEPTH`` x w/2, which keeps corners
    of about 90 degrees and more sharp). Removed for good are: parts that touch two regrown
    parts or none (necks, thin islands), deeper parts (wedges, spikes and strips of at most
    the neck width), and the overlap of the round regrowths of two parts (the middle of a
    short neck). The two sides of a cut neck are therefore at least the cut length apart.
    Pinches outside the necks (``_pinches``, copper connected around the obstacles) are cut
    along chords shorter than w (``_pinch_cut``), and their two sides moved w/2 apart.
    """
    r = width / 2.0
    eroded = geom.buffer(-r * (1.0 + NECK_MARGIN), quad_segs=16)
    comps = [c for c in polygons_of(eroded) if not c.is_empty and c.area > 0]
    if not comps:
        return Polygon()
    regrown = [c.buffer(r * (1.0 + NECK_MARGIN), quad_segs=16) for c in comps]
    drop: list[BaseGeometry] = []
    necks: list[BaseGeometry] = []
    wedges: list[BaseGeometry] = []
    # overlaps of the regrowths of two different parts: the middle of a neck
    tree = STRtree(regrown)
    left, right = tree.query(regrown, predicate="intersects")
    for i, j in zip(left.tolist(), right.tolist(), strict=True):
        if j <= i:
            continue
        lens = regrown[i].intersection(regrown[j])
        if not lens.is_empty and lens.area > 1.0:
            necks.append(lens)
    # what the opening removes: corners, necks, slivers
    opened = union_all(regrown)
    removed = _robust(
        lambda a, b, **k: a.difference(b, **k), geom, opened.buffer(1.0, join_style="mitre")
    )
    parts = [p for p in polygons_of(removed) if p.area > 1.0]
    if parts:
        touch_left, touch_right = tree.query(parts, predicate="dwithin", distance=3.0)
        touching: list[set[int]] = [set() for _ in parts]
        for k, i in zip(touch_left.tolist(), touch_right.tolist(), strict=True):
            touching[k].add(i)
        for k, part in enumerate(parts):
            if len(touching[k]) > 1:
                necks.append(part)
                continue
            if not touching[k]:
                drop.append(part)
                continue
            x0, y0, x1, y1 = part.bounds
            if math.hypot(x1 - x0, y1 - y0) <= CORNER_DEPTH * r:
                continue  # too small to be deeper than a corner
            body = regrown[next(iter(touching[k]))]
            if _depth(part, body, CORNER_DEPTH * r / 4.0) > CORNER_DEPTH * r:
                wedges.append(part)
    neck_area = union_all(necks)
    drop.extend(necks)
    drop.extend(_neck_chords(geom, neck_area, width, NECK_WINDOW))
    drop.extend(wedges)
    # pinches where the copper is connected around the obstacles: the erosion does not split
    # it there, so the opening misses the pinch or treats it as a wedge or corner
    pinch_cuts = []
    for pinch in _pinches(geom, width):
        middle = shapely.Point((pinch[0] + pinch[1]) / 2.0)
        if neck_area.is_empty or neck_area.distance(middle) > NECK_CUT_GROW:
            pinch_cut = _pinch_cut(geom, pinch, width)
            if pinch_cut.area:
                pinch_cuts.append(pinch_cut)
    drop.extend(pinch_cuts)
    if not drop:
        return chord_cut(geom, width)
    # grown a little: the 1 IU band around the opening must not leave a hairline bridge
    cut = union_all([d.buffer(NECK_CUT_GROW, join_style="mitre") for d in drop])
    result = _clean(_robust(lambda a, b, **k: a.difference(b, **k), geom, cut))
    result = _separate(result, cut, NECK_MIN_GAP * width)
    for pinch_cut in pinch_cuts:  # the two sides of a pinch may stay one piece
        result = _separate_at(result, pinch_cut, NECK_MIN_GAP * width, 2.0 * width)
    return chord_cut(result, width)


def remove_necks(geom: BaseGeometry, width: float) -> tuple[BaseGeometry, list[str]]:
    """Neck removal with GEOS robustness: snapped retry, then a plain round opening."""
    notes: list[str] = []
    if geom.is_empty or width <= 0:
        return geom, notes
    try:
        return _clean(_remove_necks_once(geom, width)), notes
    except shapely.errors.GEOSException:
        pass
    try:
        result = _clean(_remove_necks_once(shapes.snap(geom), width))
        notes.append("neck removal needed a 1 IU grid (GEOS topology error)")
        return result, notes
    except shapely.errors.GEOSException:
        pass
    snapped = shapes.snap(geom)
    r = width / 2.0
    opened = snapped.buffer(-r, quad_segs=16).buffer(r, quad_segs=16)
    result = _clean(_robust(lambda a, b, **k: a.intersection(b, **k), opened, snapped))
    notes.append("neck removal fell back to a round opening (GEOS topology error)")
    return result, notes


def _arm(thermal: _Thermal, angle: float) -> Polygon:
    """Spoke rectangle from the centre outward at ``angle`` (degrees, board frame)."""
    h = thermal.style.conductor / 2.0
    arm = box(0.0, -h, thermal.reach, h)
    arm = affinity.rotate(arm, angle, origin=(0.0, 0.0))
    return affinity.translate(arm, thermal.cx, thermal.cy)


def _arm_angles(thermal: _Thermal) -> list[float]:
    """Spoke directions in the board frame (pad rotation + relief angle)."""
    base = thermal.rotation + thermal.style.angle
    if thermal.style.entries == 2:
        return [base, base + 180.0]
    return [base + 90.0 * k for k in range(max(0, min(4, thermal.style.entries)))]


def pour(doc, spec: PolygonSpec, rules: PourRules, extra_obstacles=None) -> PourResult:
    """Pour one polygon (see module docstring).

    ``extra_obstacles``: pieces of polygons poured earlier in this run as (net_index, layer,
    Polygon), (net_index, layer, Polygon, polygon_index) or (net_index, layer, Polygon,
    polygon_index, polygon_name); they replace the saved copper of that polygon (with an
    index) or of the polygons of that net on that layer (without). The name lets
    InNamedPolygon / IsNamedPolygon rule scopes match that copper as they match saved copper.
    Raises ``RuleError`` when the rules cannot be resolved and ``PourError`` for polygons
    cfx does not pour (not solid, not on a signal layer, empty outline).
    """
    started = time.perf_counter()
    if str(spec.hatch_style).lower() not in ("solid", ""):
        raise PourError(f"{spec.name}: hatch style {spec.hatch_style!r} is not poured by cfx")
    if spec.layer not in _signal_layers(doc):
        raise PourError(
            f"{spec.name}: layer {spec.layer} is not a signal layer (planes are not poured)"
        )
    if spec.outline is None or spec.outline.is_empty:
        raise PourError(f"{spec.name}: empty outline")
    result = PourResult(notes=list(spec.notes))
    layer_name = _layer_name(doc, spec.layer)
    pour_obj = RuleObject("Poly", spec.layer, spec.net_index, in_polygon=True, polygon=spec.name)

    collected = _collect(doc, spec, rules, extra_obstacles)
    result.notes.extend(collected.notes)

    # 1. area
    area: BaseGeometry = spec.outline
    # board outline arcs on the arc itself: the pour never leaves the board (an outline
    # arc as a circumscribed n-gon would reach past a rounded board corner)
    board = shapes.board_outline(doc, spec.arc_resolution, on_arc=True)
    outline_gap = rules.board_outline_clearance(pour_obj)
    if not board.is_empty:
        inner = board
        if outline_gap:
            inner = board.buffer(-outline_gap, join_style="mitre", mitre_limit=10.0)
        area = _robust(lambda a, b, **k: a.intersection(b, **k), area, inner)

    # 2./3. obstacles and relief voids
    cut = union_all(collected.obstacles)
    voids = union_all([t.void for t in collected.thermals] + collected.held_back)
    base = _robust(lambda a, b, **k: a.difference(b, **k), area, cut)
    base = _clean(_robust(lambda a, b, **k: a.difference(b, **k), base, voids))

    # 5. necks, islands
    if spec.remove_necks and spec.neck_width > 0:
        base, notes = remove_necks(base, spec.neck_width)
        result.notes.extend(f"{spec.name}: {n}" for n in notes)
    pieces = [p for p in polygons_of(base) if p.area > 0]
    if spec.remove_islands:
        kept = []
        for piece in pieces:
            if piece.area < spec.area_threshold:
                result.islands_removed += 1
                result.island_area += piece.area
            else:
                kept.append(piece)
        pieces = kept

    # spokes
    piece_tree = STRtree(pieces) if pieces else None
    obstacle_parts = polygons_of(cut)
    cut_tree = STRtree(obstacle_parts) if obstacle_parts else None
    void_tree = STRtree([t.void for t in collected.thermals]) if collected.thermals else None
    alive = [False] * len(pieces)
    spokes: list[list[BaseGeometry]] = [[] for _ in pieces]
    for ti, thermal in enumerate(collected.thermals):
        if piece_tree is None:
            break
        void = thermal.void
        near_void = void.buffer(LANDING_DEPTH, join_style="mitre")
        block_zone = void.buffer(BLOCK_EXTENSION, join_style="mitre")
        overlap_zone = void.buffer(SPOKE_OVERLAP, join_style="mitre")
        if not piece_tree.query(block_zone, predicate="intersects").size:
            continue
        for angle in _arm_angles(thermal):
            arm = _arm(thermal, angle)
            blocked_part = arm.intersection(block_zone)
            if cut_tree is not None:
                hits = cut_tree.query(blocked_part, predicate="intersects")
                if any(blocked_part.intersection(obstacle_parts[i]).area > 1 for i in hits):
                    continue
            landing = arm.intersection(near_void).difference(void)
            if landing.is_empty or landing.area < 1:
                continue
            if void_tree is not None:
                others = [j for j in void_tree.query(landing, predicate="intersects") if j != ti]
                if any(collected.thermals[j].void.intersection(landing).area > 1 for j in others):
                    continue
            threshold = LANDING_FRACTION * landing.area
            hit = [
                i
                for i in piece_tree.query(landing, predicate="intersects")
                if pieces[i].intersection(landing).area > threshold
            ]
            if not hit:
                continue
            spoke = arm.intersection(overlap_zone)
            for i in hit:
                alive[i] = True
                spokes[i].append(spoke)
                result.spokes += 1

    # dead copper
    if collected.connections and piece_tree is not None:
        for conn in collected.connections:
            probe = conn.buffer(TOUCH, join_style="mitre") if TOUCH else conn
            for i in piece_tree.query(probe, predicate="intersects"):
                alive[i] = True
    kept_parts: list[BaseGeometry] = []
    for i, piece in enumerate(pieces):
        if spec.remove_dead and not alive[i]:
            result.dead_removed += 1
            result.dead_area += piece.area
            continue
        kept_parts.append(piece)
        kept_parts.extend(spokes[i])
    poured = _clean(union_all(kept_parts))
    # on the 1 IU grid, as written: Region doubles and ShapeBasedRegion integers then agree
    # and the rounded outlines stay simple (moves a vertex by at most 0.71 IU)
    poured = _clean(shapely.set_precision(poured, 1.0))
    result.pieces = [p for p in polygons_of(poured) if p.area > 1]

    # board edge note
    if result.pieces and outline_gap is None and not board.is_empty:
        edge = spec.outline.boundary.intersection(board.boundary.buffer(TOUCH))
        if not edge.is_empty and edge.length > 0:
            reach = union_all(result.pieces).boundary.intersection(edge.buffer(TOUCH))
            if not reach.is_empty and reach.length > IU_PER_MIL:
                result.notes.append(
                    f"pour reaches the board edge on {layer_name}; no keep-out or board "
                    "outline clearance"
                )
    result.seconds = time.perf_counter() - started
    return result

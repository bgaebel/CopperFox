"""Connectivity of one net across all copper layers, including its poured copper (gap L30, E24).

Altium's Remove Dead Copper is local (a piece stays if it touches any same-net object on its
own layer); whether the net really hangs together is a global question. This module answers it
the way the template's ``guss_pruefen`` does and the way Altium's ratsnest counts it: a
union-find over every copper object of the net.

Objects (nodes) and the layers they occupy:

- pads: their land on each copper layer they have; Multi-Layer and through-hole pads are one
  node over all copper layers (the barrel joins them, also where a land is removed);
- vias: one node over the copper layers of their span;
- tracks, arcs, fills and free copper regions of the net on their layer;
- pour copper: the pieces (Regions6 children) and any polygon-owned tracks, arcs and fills of
  the net's polygons, or the pieces handed in by the caller for a layer (they replace the
  saved pour copper of the net on that layer).

Two nodes are joined when their copper on a common layer is at most ``TOUCH`` (1 IU) apart.
Round shapes are polygonised slightly outside the true outline (at most ``ROUND_ERROR`` IU),
so copper that touches the true outline always touches the polygon.

Result: the groups, the main group (most pads, then largest copper area), the open connections
(groups holding a pad, minus one; this equals the number of Connections6 lines Altium saves for
the net after a fresh pour, chain finding F7), and the pads and pieces outside the main group.
All coordinates and areas are in internal units (IU, 1/10000 mil) unless a name says otherwise.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import NamedTuple

import numpy as np
import shapely
from altium_monkey import PcbLayer
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.base import BaseGeometry

IU_PER_MIL = 10_000
MM2_PER_IU2 = (0.0254 / IU_PER_MIL) ** 2
TOUCH = 1.0  # IU: copper at most this far apart counts as connected
ROUND_ERROR = 50.0  # IU: largest outward error of polygonised round outlines
NO_INDEX = 65535  # Altium's "none" for net, polygon and component indexes
TOP, BOTTOM, MULTI_LAYER = 1, 32, 74
SIGNAL_LAYERS = range(TOP, BOTTOM + 1)  # legacy ids of signal copper layers
PAD_CIRCLE, PAD_RECTANGLE, PAD_OCTAGONAL, PAD_ROUNDED_RECTANGLE = 1, 2, 3, 4
LIST_CAP = 12  # pads or pieces named per report line


class PieceInfo(NamedTuple):
    """One piece of copper: layer (legacy id), area (IU^2) and a point inside it (IU)."""

    layer: int
    area: float
    point: tuple[int, int]


class PadInfo(NamedTuple):
    """One pad: name like ``U1.5``, its copper layers and its centre (IU)."""

    name: str
    layers: tuple[int, ...]
    point: tuple[int, int]


@dataclass
class Group:
    """One connected group of the net's copper."""

    pads: list[str] = field(default_factory=list)
    vias: list[tuple[int, int]] = field(default_factory=list)
    pieces: list[PieceInfo] = field(default_factory=list)
    area: float = 0.0  # sum of the members' copper areas (IU^2, overlaps counted twice)


@dataclass
class Connectivity:
    """Result of analyse(): the groups of one net and what lies outside the main group."""

    net: str
    net_index: int
    origin: tuple[int, int]  # board origin (IU), for coordinates in reports
    groups: list[Group]  # main group first, then by pad count and area
    main: int  # index of the main group in groups, -1 if the net has no copper
    open_connections: int  # groups holding at least one pad, minus 1 (never below 0)
    isolated_pads: list[PadInfo]
    isolated_pieces: list[PieceInfo]
    pad_count: int = 0
    via_count: int = 0
    piece_count: int = 0
    notes: list[str] = field(default_factory=list)


class _Kind:
    """Node kinds (plain strings keep the node table small and readable)."""

    PAD = "pad"
    VIA = "via"
    PIECE = "piece"
    COPPER = "copper"  # tracks, arcs, fills, free regions, polygon-owned strokes


@dataclass
class _Node:
    """One copper object: its kind, label and geometry per layer."""

    kind: str
    shapes: dict[int, BaseGeometry]
    label: str = ""
    layers: tuple[int, ...] = ()
    point: tuple[int, int] = (0, 0)
    area: float = 0.0


# geometry -------------------------------------------------------------------------------------


def _round_buffer(geometry: BaseGeometry, radius: float) -> BaseGeometry:
    """Grow a point or line by radius, polygonised so that the true outline lies inside."""
    if radius <= 0:
        return geometry
    grown = radius + ROUND_ERROR
    step = math.acos(max(-1.0, 1.0 - ROUND_ERROR / grown))
    quad_segs = min(64, max(2, math.ceil(math.pi / (4 * step))))
    return geometry.buffer(grown, quad_segs=quad_segs)


def segment_shape(ax: float, ay: float, bx: float, by: float, width: float) -> BaseGeometry:
    """Copper of a track from (ax, ay) to (bx, by) with round ends."""
    if (ax, ay) == (bx, by):
        return _round_buffer(Point(ax, ay), width / 2)
    return _round_buffer(LineString([(ax, ay), (bx, by)]), width / 2)


def arc_shape(
    cx: float, cy: float, radius: float, start: float, end: float, width: float
) -> BaseGeometry:
    """Copper of an arc track (angles in degrees, counter-clockwise; equal angles: full circle)."""
    if end <= start:
        end += 360.0
    if radius <= 0:
        return _round_buffer(Point(cx, cy), width / 2)
    step = 2 * math.degrees(math.acos(max(-1.0, 1.0 - ROUND_ERROR / radius)))
    count = max(4, math.ceil((end - start) / max(step, 1e-3)))
    points = [
        (
            cx + radius * math.cos(math.radians(start + (end - start) * k / count)),
            cy + radius * math.sin(math.radians(start + (end - start) * k / count)),
        )
        for k in range(count + 1)
    ]
    # The chords lie up to ROUND_ERROR inside the centre line: grow by that much more.
    return _round_buffer(LineString(points), width / 2 + ROUND_ERROR)


def land_shape(
    shape: int, width: float, height: float, corner_radius: float = 0.0
) -> BaseGeometry | None:
    """A pad land centred on (0, 0), unrotated; None if it has no size."""
    if width <= 0 or height <= 0:
        return None
    half_w, half_h = width / 2, height / 2
    if shape == PAD_CIRCLE or (
        shape == PAD_ROUNDED_RECTANGLE and corner_radius >= min(half_w, half_h) - 1e-6
    ):
        if abs(width - height) < 1e-6:
            return _round_buffer(Point(0, 0), half_w)
        if width > height:
            axis = LineString([(-(half_w - half_h), 0), (half_w - half_h, 0)])
            return _round_buffer(axis, half_h)
        axis = LineString([(0, -(half_h - half_w)), (0, half_h - half_w)])
        return _round_buffer(axis, half_w)
    if shape == PAD_ROUNDED_RECTANGLE and corner_radius > 0:
        core = box(
            -half_w + corner_radius,
            -half_h + corner_radius,
            half_w - corner_radius,
            half_h - corner_radius,
        )
        return _round_buffer(core, corner_radius)
    if shape == PAD_OCTAGONAL:
        c = min(width, height) / 4
        return Polygon(
            [
                (half_w, -half_h + c),
                (half_w, half_h - c),
                (half_w - c, half_h),
                (-half_w + c, half_h),
                (-half_w, half_h - c),
                (-half_w, -half_h + c),
                (-half_w + c, -half_h),
                (half_w - c, -half_h),
            ]
        )
    return box(-half_w, -half_h, half_w, half_h)  # rectangle, also the fallback for custom


def _pad_land(pad, layer: int) -> tuple[int, int, int, float]:
    """Width, height, shape and corner radius (IU) of a pad's land on a copper layer.

    Uses altium-monkey's per-layer resolution (local stacks, inner lanes, alternate shapes),
    which it keeps private in 2026.11.26; falls back to the public top/mid/bottom fields.
    """
    ref = PcbLayer(layer)
    size = getattr(pad, "_layer_size", None)
    kind = getattr(pad, "_layer_shape", None)
    if size is not None and kind is not None:
        width, height = size(ref)
        shape = int(kind(ref))
    elif layer == TOP:
        width, height, shape = pad.top_width, pad.top_height, pad.effective_top_shape
    elif layer == BOTTOM:
        width, height, shape = pad.bot_width, pad.bot_height, pad.bot_shape
    else:
        width, height, shape = pad.mid_width, pad.mid_height, pad.mid_shape
    corner = 0.0
    if shape == PAD_ROUNDED_RECTANGLE:
        corner = pad.corner_radius_mils_on_layer(ref) * IU_PER_MIL
    return int(width), int(height), int(shape), corner


def pad_shape(pad, layer: int) -> BaseGeometry | None:
    """A pad's copper on one layer in board coordinates, or None (no land there)."""
    if pad.is_copper_land_removed(PcbLayer(layer)):
        return None
    width, height, shape, corner = _pad_land(pad, layer)
    land = land_shape(shape, width, height, corner)
    if land is None:
        return None
    rotation = float(pad.rotation or 0.0) % 360.0
    if rotation:
        land = affinity.rotate(land, rotation, origin=(0, 0))
    cx, cy = pad.pad_center_internal_units(PcbLayer(layer))
    return affinity.translate(land, cx, cy)


def _ring(vertices, x: str, y: str) -> list[tuple[float, float]]:
    """Coordinates of a vertex list (attribute names of the vertex type)."""
    return [(float(getattr(v, x)), float(getattr(v, y))) for v in vertices]


def _valid(geometry: BaseGeometry) -> BaseGeometry:
    """The geometry made valid (self-touching region outlines happen in Altium files)."""
    return geometry if geometry.is_valid else geometry.buffer(0)


def region_shape(region) -> BaseGeometry | None:
    """Outline minus holes of a Regions6 record, or None if degenerate."""
    outline = _ring(region.outline_vertices, "x_raw", "y_raw")
    if len(outline) < 3:
        return None
    holes = [_ring(h, "x_raw", "y_raw") for h in (region.hole_vertices or [])]
    shape = _valid(Polygon(outline, [h for h in holes if len(h) > 2]))
    return None if shape.is_empty else shape


def shapebased_shape(region) -> BaseGeometry | None:
    """Outline minus holes of a ShapeBasedRegions6 record (vertices only), or None."""
    outline = _ring(region.outline, "x", "y")
    if len(outline) < 3:
        return None
    holes = [_ring(h, "x", "y") for h in (region.holes or [])]
    shape = _valid(Polygon(outline, [h for h in holes if len(h) > 2]))
    return None if shape.is_empty else shape


def fill_shape(fill) -> BaseGeometry:
    """Copper of a fill: its rectangle turned by its rotation about the centre."""
    rect = box(
        min(fill.pos1_x, fill.pos2_x),
        min(fill.pos1_y, fill.pos2_y),
        max(fill.pos1_x, fill.pos2_x),
        max(fill.pos1_y, fill.pos2_y),
    )
    rotation = float(fill.rotation or 0.0) % 360.0
    return affinity.rotate(rect, rotation, origin="center") if rotation else rect


# naming ---------------------------------------------------------------------------------------


def layer_name(layer: int) -> str:
    """Short English name of a legacy copper layer id (Top, Mid1 … Mid30, Bottom)."""
    if layer == TOP:
        return "Top"
    if layer == BOTTOM:
        return "Bottom"
    if TOP < layer < BOTTOM:
        return f"Mid{layer - 1}"
    return f"L{layer}"


def pad_name(doc, pad) -> str:
    """``<designator>.<pad>`` (``U1.5``), or ``free.<pad>`` for a pad without component."""
    index = pad.component_index
    components = doc.components
    if index is not None and index != NO_INDEX and 0 <= index < len(components):
        owner = components[index].designator or "?"
    else:
        owner = "free"
    return f"{owner}.{pad.designator or '?'}"


# collecting the net's copper ------------------------------------------------------------------


def _document(doc):
    """The AltiumPcbDoc behind a PcbSession, or doc itself."""
    return doc.doc if hasattr(doc, "doc") and not hasattr(doc, "pads") else doc


def _polygon_layer(polygon) -> int | None:
    """Legacy layer id of a polygon (from its layer reference or its layer name)."""
    ref = getattr(polygon, "layer_ref", None)
    legacy = getattr(ref, "legacy_layer", None)
    if legacy is not None:
        return int(legacy)
    name = str(polygon.layer).upper()
    if name == "TOP":
        return TOP
    if name == "BOTTOM":
        return BOTTOM
    if name.startswith("MID") and name[3:].isdigit():
        return int(name[3:]) + 1
    return None


def _is_copper(layer) -> bool:
    """True for a signal copper layer (legacy ids 1..32)."""
    return layer is not None and int(layer) in SIGNAL_LAYERS


def _collect(doc, net_index: int, pieces_by_layer: dict[int, list] | None) -> list[_Node]:
    """All copper nodes of the net (pads, vias, strokes, free regions, pour copper)."""
    replaced = set(pieces_by_layer or {})
    polygons = list(doc.polygons)
    pour_layer: dict[int, int] = {}  # polygon index -> layer, for the net's polygons
    for index, polygon in enumerate(polygons):
        layer = _polygon_layer(polygon)
        if polygon.net == net_index and _is_copper(layer) and not polygon.keepout:
            pour_layer[index] = layer

    def owned(item) -> int | None:
        """The net's polygon that owns a primitive and still counts, else None."""
        index = item.polygon_index
        if index is None or index == NO_INDEX or index not in pour_layer:
            return None
        return index

    nodes: list[_Node] = []

    def add(kind: str, layer: int, shape: BaseGeometry | None, **extra) -> None:
        """Add a one-layer node unless its shape is missing or empty."""
        if shape is None or shape.is_empty:
            return
        nodes.append(_Node(kind, {layer: shape}, layers=(layer,), **extra))

    # pour copper saved in the file (unless replaced on that layer)
    regions_of: dict[int, int] = defaultdict(int)
    for region in doc.regions:
        index = owned(region)
        if index is None:
            continue
        regions_of[index] += 1
        layer = pour_layer[index]
        if layer in replaced:
            continue
        add(_Kind.PIECE, layer, region_shape(region))
    for region in doc.shapebased_regions:  # only for polygons saved without Regions6 children
        index = owned(region)
        if index is None or regions_of[index] or pour_layer[index] in replaced:
            continue
        add(_Kind.PIECE, pour_layer[index], shapebased_shape(region))
    for layer, pieces in (pieces_by_layer or {}).items():
        for piece in pieces:
            add(_Kind.PIECE, int(layer), _valid(piece))

    # tracks, arcs and fills: free ones of the net, polygon-owned ones of the net's polygons
    for track in doc.tracks:
        index = owned(track)
        if index is not None:
            layer = pour_layer[index]
            if layer in replaced:
                continue
        elif track.net_index != net_index or track.is_keepout or not _is_copper(track.layer):
            continue
        else:
            layer = int(track.layer)
        shape = segment_shape(track.start_x, track.start_y, track.end_x, track.end_y, track.width)
        add(_Kind.COPPER, layer, shape)
    for arc in doc.arcs:
        index = owned(arc)
        if index is not None:
            layer = pour_layer[index]
            if layer in replaced:
                continue
        elif arc.net_index != net_index or arc.is_keepout or not _is_copper(arc.layer):
            continue
        else:
            layer = int(arc.layer)
        shape = arc_shape(
            arc.center_x, arc.center_y, arc.radius, arc.start_angle, arc.end_angle, arc.width
        )
        add(_Kind.COPPER, layer, shape)
    for fill in doc.fills:
        index = owned(fill)
        if index is not None:
            layer = pour_layer[index]
            if layer in replaced:
                continue
        elif fill.net_index != net_index or fill.is_keepout or not _is_copper(fill.layer):
            continue
        else:
            layer = int(fill.layer)
        add(_Kind.COPPER, layer, fill_shape(fill))
    for region in doc.regions:  # free copper regions of the net
        if region.polygon_index not in (None, NO_INDEX) or region.net_index != net_index:
            continue
        if region.is_keepout or region.is_board_cutout or int(region.kind or 0) != 0:
            continue
        if _is_copper(region.layer):
            add(_Kind.COPPER, int(region.layer), region_shape(region))

    # the layers that carry any copper of the net: pads and vias need no others
    used = {layer for node in nodes for layer in node.shapes}
    for pad in doc.pads:
        if pad.net_index != net_index or pad.layer is None:
            continue
        layer = int(pad.layer)
        if layer == MULTI_LAYER or (pad.is_through_hole and _is_copper(layer)):
            layers = tuple(sorted(used | {TOP, BOTTOM}))
        elif _is_copper(layer):
            layers = (layer,)
        else:
            continue
        shapes = {}
        for each in layers:
            shape = pad_shape(pad, each)
            if shape is not None and not shape.is_empty:
                shapes[each] = shape
        nodes.append(
            _Node(
                _Kind.PAD,
                shapes,
                label=pad_name(doc, pad),
                layers=layers,
                point=(int(pad.x), int(pad.y)),
            )
        )
    for via in doc.vias:
        if via.net_index != net_index:
            continue
        low, high = sorted((int(via.layer_start), int(via.layer_end)))
        layers = tuple(sorted(each for each in used | {low, high} if low <= each <= high))
        shapes = {}
        for each in layers:
            if 0 <= each - 1 < len(via.is_pad_removed) and via.is_pad_removed[each - 1]:
                continue
            diameter = via.diameter
            if via.via_mode and 0 <= each - 1 < len(via.diameter_by_layer):
                diameter = via.diameter_by_layer[each - 1] or diameter
            shapes[each] = _round_buffer(Point(via.x, via.y), diameter / 2)
        nodes.append(_Node(_Kind.VIA, shapes, layers=layers, point=(int(via.x), int(via.y))))

    for node in nodes:
        if node.kind == _Kind.PIECE:
            shape = next(iter(node.shapes.values()))
            node.area = shape.area
            rep = shape.representative_point()
            node.point = (round(rep.x), round(rep.y))
        else:
            node.area = sum(shape.area for shape in node.shapes.values())
    return nodes


# union-find -----------------------------------------------------------------------------------


def _join(nodes: list[_Node]) -> np.ndarray:
    """Root index of every node after joining copper that touches on a common layer."""
    parent = np.arange(len(nodes))

    def find(i: int) -> int:
        """Root of i, with path halving."""
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    by_layer: dict[int, tuple[list[int], list[BaseGeometry]]] = defaultdict(lambda: ([], []))
    for index, node in enumerate(nodes):
        for layer, shape in node.shapes.items():
            owners, shapes = by_layer[layer]
            owners.append(index)
            shapes.append(shape)
    for owners, shapes in by_layer.values():
        tree = shapely.STRtree(shapes)
        left, right = tree.query(shapes, predicate="dwithin", distance=TOUCH)
        owner = np.asarray(owners)
        for a, b in zip(owner[left].tolist(), owner[right].tolist(), strict=True):
            if a != b:
                ra, rb = find(a), find(b)
                if ra != rb:
                    parent[ra] = rb
    return np.array([find(i) for i in range(len(nodes))], dtype=int)


# public API -----------------------------------------------------------------------------------


def analyse(doc, net_index: int, pieces_by_layer: dict[int, list] | None = None) -> Connectivity:
    """Connectivity of one net across all copper layers.

    doc: an AltiumPcbDoc or a PcbSession. pieces_by_layer: None to use the poured copper saved
    in the file; otherwise {legacy layer id: [shapely Polygon in IU]} whose pieces replace the
    saved pour copper (pieces and polygon-owned strokes) of the net's polygons on those layers.
    """
    doc = _document(doc)
    nets = list(doc.nets)
    net = nets[net_index].name if 0 <= net_index < len(nets) else f"net {net_index}"
    board = doc.board
    origin = (round(board.origin_x * IU_PER_MIL), round(board.origin_y * IU_PER_MIL))
    nodes = _collect(doc, net_index, pieces_by_layer)
    roots = _join(nodes)

    members: dict[int, list[int]] = defaultdict(list)
    for index, root in enumerate(roots.tolist()):
        members[root].append(index)
    groups_by_root: dict[int, Group] = {}
    pad_count: dict[int, int] = {}
    for root, indexes in members.items():
        group = Group()
        for i in indexes:
            node = nodes[i]
            group.area += node.area
            if node.kind == _Kind.PAD:
                group.pads.append(node.label)
            elif node.kind == _Kind.VIA:
                group.vias.append(node.point)
            elif node.kind == _Kind.PIECE:
                group.pieces.append(PieceInfo(node.layers[0], node.area, node.point))
        groups_by_root[root] = group
        pad_count[root] = len(group.pads)
    order = sorted(groups_by_root, key=lambda r: (-pad_count[r], -groups_by_root[r].area, r))
    groups = [groups_by_root[r] for r in order]
    main_root = order[0] if order else None
    with_pads = sum(1 for r in order if pad_count[r])

    isolated_pads = [
        PadInfo(node.label, node.layers, node.point)
        for i, node in enumerate(nodes)
        if node.kind == _Kind.PAD and roots[i] != main_root
    ]
    isolated_pieces = [
        PieceInfo(node.layers[0], node.area, node.point)
        for i, node in enumerate(nodes)
        if node.kind == _Kind.PIECE and roots[i] != main_root
    ]
    notes = []
    plane_nets = getattr(board, "plane_net_names_by_index", None) or {}
    if callable(plane_nets):
        plane_nets = plane_nets()
    if net in set(plane_nets.values()):
        notes.append(f"{net} is assigned to a plane layer; plane connections are not checked")
    return Connectivity(
        net=net,
        net_index=net_index,
        origin=origin,
        groups=groups,
        main=0 if groups else -1,
        open_connections=max(0, with_pads - 1),
        isolated_pads=isolated_pads,
        isolated_pieces=isolated_pieces,
        pad_count=sum(1 for n in nodes if n.kind == _Kind.PAD),
        via_count=sum(1 for n in nodes if n.kind == _Kind.VIA),
        piece_count=sum(1 for n in nodes if n.kind == _Kind.PIECE),
        notes=notes,
    )


def _mil(c: Connectivity, point: tuple[int, int]) -> str:
    """A point as ``x/y mil (x/y mm)`` relative to the board origin.

    Both units: the template's ``gnd_flaechen.txt`` names positions in mm.
    """
    x = (point[0] - c.origin[0]) / IU_PER_MIL
    y = (point[1] - c.origin[1]) / IU_PER_MIL
    return f"{x:.1f}/{y:.1f} mil ({x * 0.0254:.2f}/{y * 0.0254:.2f} mm)"


def _capped(items: list[str]) -> str:
    """Items joined by commas, at most LIST_CAP of them, with the number left out."""
    text = ", ".join(items[:LIST_CAP])
    if len(items) > LIST_CAP:
        text += f", ... and {len(items) - LIST_CAP} more"
    return text


def report_lines(c: Connectivity, min_piece_area: float) -> list[str]:
    """English log lines for a Connectivity; min_piece_area (IU^2) limits the pieces named.

    Coordinates are in mil and mm relative to the board origin.
    """
    lines = [f"{c.net}: {c.pad_count} pads, {c.via_count} vias, {c.piece_count} pour pieces"]
    padless = sum(1 for g in c.groups[1:] if not g.pads)
    extra = f" (and {padless} groups without pads)" if padless else ""
    if c.open_connections == 0:
        lines.append(
            f"{c.net} across layers: all pads in the main group -> 0 open connections{extra}"
        )
    else:
        k = c.open_connections
        lines.append(
            f"{c.net} across layers: main group plus {k} isolated groups -> "
            f"{k} open connections{extra}"
        )
    if c.isolated_pads:
        names = [f"{p.name} at {_mil(c, p.point)}" for p in c.isolated_pads]
        lines.append(f"isolated pads (from the board origin): {_capped(names)}")
    if c.isolated_pieces:
        big = sorted(
            (p for p in c.isolated_pieces if p.area >= min_piece_area),
            key=lambda p: -p.area,
        )
        small = len(c.isolated_pieces) - len(big)
        limit = min_piece_area * MM2_PER_IU2
        names = [
            f"{layer_name(p.layer)} {p.area * MM2_PER_IU2:.2f} mm2 at {_mil(c, p.point)}"
            for p in big
        ]
        text = _capped(names) if names else "none"
        if small:
            text += f" (plus {small} smaller)"
        lines.append(
            f"isolated pieces >= {limit:.2f} mm2 (the polygons' smallest island area; from "
            f"the board origin): {text}"
        )
    lines.extend(c.notes)
    return lines

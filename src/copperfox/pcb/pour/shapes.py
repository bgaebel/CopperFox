"""Altium-like polygonisation of pour obstacles, relief voids and outlines (E24 point 5).

All coordinates are Altium internal units (IU, 1/10000 mil) in board space. The rules follow
what Altium's saved pours show (``research/m1a.md``, geometry and rules findings of the
workflow ``m1a-pour-understand``, with the verifier's corrections):

- A round outline of radius R (via, round pad, track cap, rounded-rect corner, arc) becomes a
  regular n-gon circumscribed about the circle: vertex radius R/cos(pi/n), first vertex at
  angle 0 in board coordinates, n the smallest multiple of 8 with R*(1/cos(pi/n) - 1) <= the
  polygon's arc resolution. ``OPTIMALVOIDROTATION=TRUE`` turns via and round-pad n-gons by
  pi/n; track caps and rounded-rect corners keep phase 0.
- Vertex = integer centre + offset, the offset truncated toward zero after a small epsilon
  away from zero. Truncation alone is exact for vias on the GndFlaechen boards only; with
  phase pi/n the projection R*cos(pi/n)/cos(pi/n) equals R and float error decides the last
  unit. Every vertex lies within 1 IU of the ideal n-gon; byte equality is not a goal.
- A track grows into the convex hull of the n-gons at both ends (Minkowski sum of segment
  and n-gon), so its long sides lie R/cos(pi/n) - R beyond the nominal clearance at 0/45/90
  degrees, as Altium's do.
- Rectangular pads grow by a square: sharp corners at centre +- (w // 2 + e). Rounded
  rectangles: convex hull of four corner n-gons of radius corner radius + e. Octagons:
  the octagon offset with mitred corners (assumed; not present in the reference data, the
  mitre offset contains the exact one). Any pad rotation: built in the pad frame, then
  turned about the pad centre (multiples of 90 degrees swap width and height exactly).
- Regions grow by the Minkowski sum with the same n-gon (edges at 0/45/90 degrees end up at
  R/cos(pi/n), as the saved pours of the reference boards show).

Shapes produced here are on the safe side of the true shape (never inside it by more than
the 1 IU of integer rounding) unless a docstring says otherwise.

Private altium-monkey use (documented, may change with the package): the pad helpers
``_should_render_on_layer``, ``_layer_size``, ``_layer_shape`` and
``_layer_corner_radius_mils`` (per-layer land of a pad stack), and the text measurement
module ``altium_monkey.altium_pcb_text_geometry`` (not exported by the package).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable, Sequence

import shapely
from shapely import affinity
from shapely.geometry import MultiPoint, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

IU_PER_MIL = 10000
NO_POLYGON = 65535  # polygon_index of a primitive that belongs to no polygon
ON_ARC_SAGITTA = 1.0  # IU: largest chord sagitta of an outline arc approximated on the arc
_EPSILON = 1e-6  # added away from zero before truncating an n-gon offset

# Altium pad shapes (PadShape in altium-monkey)
PAD_ROUND = 1
PAD_RECT = 2
PAD_OCTAGON = 3
PAD_ROUNDED_RECT = 4


def segment_count(radius: float, arc_resolution: float) -> int:
    """Number of n-gon vertices Altium uses for a circle of this radius (multiple of 8)."""
    n = 8
    if radius <= 0 or arc_resolution <= 0:
        return n
    while radius * (1.0 / math.cos(math.pi / n) - 1.0) > arc_resolution + 1e-9:
        n += 8
    return n


def _trunc(value: float) -> int:
    """Truncate toward zero after a small step away from zero (see module docstring)."""
    return math.trunc(value + math.copysign(_EPSILON, value))


def ngon_points(
    cx: float,
    cy: float,
    radius: float,
    arc_resolution: float,
    phase: float = 0.0,
    ox: float = 0.0,
    oy: float = 0.0,
) -> list[tuple[float, float]]:
    """Vertices of the circumscribed n-gon of a circle around (cx + ox, cy + oy).

    The offset from (cx, cy) is truncated toward zero, so an integer centre gives integer
    vertices.
    """
    n = segment_count(radius, arc_resolution)
    vertex_radius = radius / math.cos(math.pi / n)
    step = 2.0 * math.pi / n
    return [
        (
            cx + _trunc(ox + vertex_radius * math.cos(k * step + phase)),
            cy + _trunc(oy + vertex_radius * math.sin(k * step + phase)),
        )
        for k in range(n)
    ]


def ngon(cx: float, cy: float, radius: float, arc_resolution: float, phase: float = 0.0) -> Polygon:
    """Circumscribed n-gon of a circle."""
    return Polygon(ngon_points(cx, cy, radius, arc_resolution, phase))


def round_void(
    cx: float, cy: float, radius: float, arc_resolution: float, optimal_rotation: bool
) -> Polygon:
    """Via or round-pad outline; OPTIMALVOIDROTATION turns the n-gon by half a step."""
    phase = math.pi / segment_count(radius, arc_resolution) if optimal_rotation else 0.0
    return ngon(cx, cy, radius, arc_resolution, phase)


def track_shape(
    ax: float, ay: float, bx: float, by: float, radius: float, arc_resolution: float
) -> Polygon:
    """A straight track of half width ``radius`` (gap included): hull of the end n-gons."""
    if (ax, ay) == (bx, by):
        return ngon(ax, ay, radius, arc_resolution)
    points = ngon_points(ax, ay, radius, arc_resolution) + ngon_points(
        bx, by, radius, arc_resolution
    )
    return MultiPoint(points).convex_hull


def arc_shape(
    cx: float,
    cy: float,
    radius: float,
    start_angle: float,
    end_angle: float,
    grow: float,
    arc_resolution: float,
) -> BaseGeometry:
    """An arc track (centre line radius ``radius``) grown by ``grow`` (half width + gap).

    The outer edge is the circumscribed n-gon of radius + grow (vertices at k*360/n, as Altium
    saves the outer edge of a fiducial ring), the inner edge a polyline through points at
    radius - grow (its chords lie inside that circle, i.e. on the safe side), and both ends
    get the n-gon of a track cap. Angles in degrees, counter-clockwise from start to end; a
    sweep of 360 degrees is a full ring.
    """
    sweep = (end_angle - start_angle) % 360.0
    if sweep == 0.0:
        sweep = 360.0
    outer = radius + grow
    inner = radius - grow
    n = segment_count(outer, arc_resolution)
    step = 360.0 / n
    vertex_radius = outer / math.cos(math.pi / n)

    def angles(resolution_step: float) -> list[float]:
        """Start angle, the k*step angles strictly inside the sweep, end angle (degrees)."""
        first = math.floor(start_angle / resolution_step) + 1
        values = [start_angle]
        k = first
        while k * resolution_step < start_angle + sweep - 1e-9:
            values.append(k * resolution_step)
            k += 1
        values.append(start_angle + sweep)
        return values

    def point(angle: float, r: float) -> tuple[float, float]:
        """Point on a circle around the arc centre."""
        a = math.radians(angle)
        return cx + r * math.cos(a), cy + r * math.sin(a)

    outer_angles = angles(step)
    # the end vertices sit on the true outer circle's tangent polygon: use the vertex radius
    # for every vertex (the end ones lie a little outside, which the caps cover anyway)
    outer_ring = [point(a, vertex_radius) for a in outer_angles]
    if sweep >= 360.0 - 1e-9:
        ring = Polygon(outer_ring[:-1])
        if inner > 0:
            hole = [point(a, inner) for a in angles(step)][:-1]
            ring = ring.difference(Polygon(hole))
        return ring if ring.is_valid else shapely.make_valid(ring)
    if inner > 0:
        inner_ring = [point(a, inner) for a in reversed(angles(step))]
    else:
        inner_ring = [(cx, cy)]
    body = Polygon(outer_ring + inner_ring)
    if not body.is_valid:
        body = shapely.make_valid(body)
    sx, sy = point(start_angle, radius)
    ex, ey = point(start_angle + sweep, radius)
    caps = [
        ngon(round(sx), round(sy), grow, arc_resolution),
        ngon(round(ex), round(ey), grow, arc_resolution),
    ]
    return unary_union([body, *caps])


def rect_shape(
    cx: float, cy: float, width: int, height: int, grow: float, rotation: float = 0.0
) -> Polygon:
    """A rectangle grown with sharp corners; half sizes truncated to integers like Altium."""
    width, height, rotation = _quarter_turn(int(width), int(height), rotation)
    hx = int(width // 2 + grow)
    hy = int(height // 2 + grow)
    shape = Polygon(
        [(cx + hx, cy + hy), (cx - hx, cy + hy), (cx - hx, cy - hy), (cx + hx, cy - hy)]
    )
    return _rotated(shape, rotation, cx, cy)


def oval_shape(
    cx: float,
    cy: float,
    width: int,
    height: int,
    grow: float,
    arc_resolution: float,
    rotation: float = 0.0,
) -> Polygon:
    """A round pad with width != height (stadium): hull of two n-gons."""
    width, height, rotation = _quarter_turn(int(width), int(height), rotation)
    d = abs(width - height) / 2.0
    radius = min(width, height) / 2.0 + grow
    if width > height:
        points = ngon_points(cx, cy, radius, arc_resolution, ox=d) + ngon_points(
            cx, cy, radius, arc_resolution, ox=-d
        )
    else:
        points = ngon_points(cx, cy, radius, arc_resolution, oy=d) + ngon_points(
            cx, cy, radius, arc_resolution, oy=-d
        )
    return _rotated(MultiPoint(points).convex_hull, rotation, cx, cy)


def rounded_rect_shape(
    cx: float,
    cy: float,
    width: int,
    height: int,
    corner_radius: float,
    grow: float,
    arc_resolution: float,
    rotation: float = 0.0,
) -> Polygon:
    """A rounded rectangle grown by ``grow``: hull of four corner n-gons (phase 0)."""
    width, height, rotation = _quarter_turn(int(width), int(height), rotation)
    radius = corner_radius + grow
    points: list[tuple[float, float]] = []
    for sx in (1, -1):
        for sy in (1, -1):
            points += ngon_points(
                cx,
                cy,
                radius,
                arc_resolution,
                ox=sx * (width / 2.0 - corner_radius),
                oy=sy * (height / 2.0 - corner_radius),
            )
    return _rotated(MultiPoint(points).convex_hull, rotation, cx, cy)


def octagon_shape(
    cx: float, cy: float, width: int, height: int, grow: float, rotation: float = 0.0
) -> Polygon:
    """An octagonal pad (chamfer = min(w, h) / 4) offset by ``grow`` with mitred corners."""
    width, height, rotation = _quarter_turn(int(width), int(height), rotation)
    hx, hy = width / 2.0, height / 2.0
    c = min(width, height) / 4.0
    octagon = Polygon(
        [
            (hx, -hy + c),
            (hx, hy - c),
            (hx - c, hy),
            (-hx + c, hy),
            (-hx, hy - c),
            (-hx, -hy + c),
            (-hx + c, -hy),
            (hx - c, -hy),
        ]
    )
    if grow:
        octagon = octagon.buffer(grow, join_style="mitre", mitre_limit=10.0)
    return _rotated(affinity.translate(octagon, cx, cy), rotation, cx, cy)


def _quarter_turn(width: int, height: int, rotation: float) -> tuple[int, int, float]:
    """Fold a rotation by a multiple of 90 degrees into the size (exact integers)."""
    rot = rotation % 360.0
    quarter = round(rot / 90.0)
    if abs(rot - 90.0 * quarter) < 1e-9:
        if quarter % 2 == 1:
            width, height = height, width
        return width, height, 0.0
    return width, height, rot


def _rotated(shape: BaseGeometry, rotation: float, cx: float, cy: float) -> BaseGeometry:
    """Turn a shape by ``rotation`` degrees about (cx, cy)."""
    if not rotation:
        return shape
    return affinity.rotate(shape, rotation, origin=(cx, cy))


# pads -----------------------------------------------------------------------------------------


def _legacy(layer: int):
    """The altium-monkey PcbLayer of a legacy layer id."""
    from altium_monkey import PcbLayer

    return PcbLayer(layer)


def pad_land(pad, layer: int) -> tuple[float, float, int, int, int, float] | None:
    """The pad's copper on a copper layer: (cx, cy, width, height, shape, corner radius).

    None if the pad has no copper land on that layer (not on the layer, land removed, or a
    0 x 0 body as a local stack saves for no copper).
    """
    pad_layer = int(pad.layer)
    multi = pad_layer == 74 or pad.is_through_hole
    if not multi and pad_layer != layer:
        return None
    legacy = _legacy(layer)
    # private helpers of altium-monkey: per-layer stack sizes, shapes and render gate
    if not pad._should_render_on_layer(legacy):
        return None
    if multi:
        try:
            if pad.is_copper_land_removed(legacy):
                return None
        except (ValueError, TypeError, IndexError):
            pass
    width, height = pad._layer_size(legacy)
    if width <= 0 or height <= 0:
        return None
    shape = int(pad._layer_shape(legacy))
    corner = 0.0
    if shape == PAD_ROUNDED_RECT:
        corner = (
            pad._layer_corner_radius_mils(legacy, width / IU_PER_MIL, height / IU_PER_MIL)
            * IU_PER_MIL
        )
    cx, cy = pad.pad_center_internal_units(legacy)
    return float(cx), float(cy), int(width), int(height), shape, corner


def land_shape(
    land: tuple[float, float, int, int, int, float],
    rotation: float,
    grow: float,
    arc_resolution: float,
    optimal_rotation: bool = False,
) -> Polygon:
    """Polygon of a pad land (from ``pad_land``) grown by ``grow``.

    Shapes Altium has no rule for here (custom pads) fall back to the bounding rectangle;
    the caller notes it.
    """
    cx, cy, width, height, shape, corner = land
    if shape == PAD_ROUNDED_RECT and corner >= min(width, height) / 2.0 - 1e-6:
        shape = PAD_ROUND
    if shape == PAD_ROUNDED_RECT and corner <= 0:
        shape = PAD_RECT
    if shape == PAD_ROUND:
        if width == height:
            return round_void(cx, cy, width / 2.0 + grow, arc_resolution, optimal_rotation)
        return oval_shape(cx, cy, width, height, grow, arc_resolution, rotation)
    if shape == PAD_ROUNDED_RECT:
        return rounded_rect_shape(cx, cy, width, height, corner, grow, arc_resolution, rotation)
    if shape == PAD_OCTAGON:
        return octagon_shape(cx, cy, width, height, grow, rotation)
    return rect_shape(cx, cy, width, height, grow, rotation)


def hole_shape(
    pad, grow: float, arc_resolution: float, optimal_rotation: bool = False
) -> Polygon | None:
    """The drilled hole of a pad (round, or a slot as a stadium) grown by ``grow``."""
    size = int(pad.hole_size or 0)
    if size <= 0:
        return None
    cx, cy = float(pad.x), float(pad.y)
    slot = int(getattr(pad, "slot_size", 0) or 0)
    if int(getattr(pad, "hole_shape", 0) or 0) == 2 and slot > size:
        angle = float(pad.rotation or 0.0) + float(getattr(pad, "slot_rotation", 0.0) or 0.0)
        half = (slot - size) / 2.0
        dx, dy = half * math.cos(math.radians(angle)), half * math.sin(math.radians(angle))
        return track_shape(
            round(cx - dx),
            round(cy - dy),
            round(cx + dx),
            round(cy + dy),
            size / 2.0 + grow,
            arc_resolution,
        )
    return round_void(cx, cy, size / 2.0 + grow, arc_resolution, optimal_rotation)


def hole_exceeds_land(pad, land: tuple[float, float, int, int, int, float] | None) -> bool:
    """True if the hole is not inside the land (mounting holes, NPTH, removed lands)."""
    size = int(pad.hole_size or 0)
    if size <= 0:
        return False
    if land is None:
        return True
    slot = int(getattr(pad, "slot_size", 0) or 0)
    length = max(size, slot) if int(getattr(pad, "hole_shape", 0) or 0) == 2 else size
    return size >= min(land[2], land[3]) or length > max(land[2], land[3])


# fills, regions, texts --------------------------------------------------------------------------


def fill_shape(fill, grow: float) -> Polygon:
    """A fill (two corners, turned about its centre) grown with sharp corners."""
    rect = box(
        min(fill.pos1_x, fill.pos2_x),
        min(fill.pos1_y, fill.pos2_y),
        max(fill.pos1_x, fill.pos2_x),
        max(fill.pos1_y, fill.pos2_y),
    )
    rotation = float(fill.rotation or 0.0) % 360.0
    if rotation:
        rect = affinity.rotate(rect, rotation, origin="center")
    if grow:
        rect = rect.buffer(grow, join_style="mitre", mitre_limit=10.0)
    return rect


def region_polygon(region) -> BaseGeometry:
    """Outline with holes of a Regions6 record (double vertices), made valid."""
    outline = [(v.x_raw, v.y_raw) for v in region.outline_vertices]
    holes = [[(v.x_raw, v.y_raw) for v in hole] for hole in (region.hole_vertices or [])]
    if len(outline) < 3:
        return Polygon()
    shape = Polygon(outline, [h for h in holes if len(h) >= 3])
    if not shape.is_valid:
        shape = shapely.make_valid(shape)
    return shape


def shapebased_polygon(region) -> BaseGeometry:
    """Outline with holes of a ShapeBasedRegions6 record (integer vertices), made valid."""
    outline = [(v.x, v.y) for v in region.outline]
    holes = [[(v.x, v.y) for v in hole] for hole in (region.holes or [])]
    if len(outline) < 3:
        return Polygon()
    shape = Polygon(outline, [h for h in holes if len(h) >= 3])
    if not shape.is_valid:
        shape = shapely.make_valid(shape)
    return shape


def grow_polygon(shape: BaseGeometry, grow: float, arc_resolution: float) -> BaseGeometry:
    """Minkowski sum of a polygonal area with the circumscribed n-gon of radius ``grow``.

    Every edge (outline and holes) is swept by the n-gon: union of the area and the hulls of
    the n-gons at both ends of each edge.
    """
    if grow <= 0 or shape.is_empty:
        return shape
    n = segment_count(grow, arc_resolution)
    vertex_radius = grow / math.cos(math.pi / n)
    offsets = [
        (
            vertex_radius * math.cos(2 * math.pi * k / n),
            vertex_radius * math.sin(2 * math.pi * k / n),
        )
        for k in range(n)
    ]
    parts: list[BaseGeometry] = [shape]
    for poly in polygons_of(shape):
        for ring in (poly.exterior, *poly.interiors):
            coords = list(ring.coords)
            for (ax, ay), (bx, by) in itertools.pairwise(coords):
                points = [(ax + dx, ay + dy) for dx, dy in offsets]
                points += [(bx + dx, by + dy) for dx, dy in offsets]
                parts.append(MultiPoint(points).convex_hull)
    return unary_union(parts)


def text_box(text, doc, session=None) -> Polygon:
    """Bounding rectangle of a copper text, turned and mirrored like the text (safe side).

    Uses altium-monkey's text measurement (``pcb_single_line_text_box_units`` with a
    ``PcbTextGeometrySession``); if that fails, a generous estimate: one text height per
    character wide, the height plus stroke width high, grown by one height on every side.
    """
    x, y = float(text.x), float(text.y)
    rotation = float(text.rotation or 0.0)
    left = bottom = width = height = None
    try:
        from altium_monkey.altium_pcb_text_geometry import (
            PcbTextGeometrySession,
            pcb_single_line_text_box_units,
        )

        session = session or PcbTextGeometrySession(doc)
        measured = pcb_single_line_text_box_units(text, session.render_text)
        if measured is not None:
            left, bottom, width, height = measured
    except Exception:
        left = None
    if left is None:
        h = float(text.height or 0) or 600000.0
        stroke = float(getattr(text, "stroke_width", 0) or 0)
        content = str(getattr(text, "text_content", "") or "")
        width = max(1, len(content)) * h + 2 * h + stroke
        height = h + 2 * h + stroke
        left, bottom = -h - stroke / 2.0, -h - stroke / 2.0
    rect = box(x + left, y + bottom, x + left + width, y + bottom + height)
    if getattr(text, "is_mirrored", False):
        rect = affinity.scale(rect, -1.0, 1.0, origin=(x, y))
    if rotation % 360.0:
        rect = affinity.rotate(rect, rotation, origin=(x, y))
    return rect


# outlines ---------------------------------------------------------------------------------------


def _arc_points(
    start: tuple[float, float],
    end: tuple[float, float],
    center: tuple[float, float],
    radius: float,
    start_angle: float,
    end_angle: float,
    arc_resolution: float,
    on_arc: bool = False,
) -> list[tuple[float, float]]:
    """Intermediate points of an outline arc from ``start`` to ``end`` (circumscribed).

    The stored angles run counter-clockwise from start_angle to end_angle; if the outline
    walks the arc the other way (its start lies at end_angle), the points are reversed.
    The sweep is split into m equal steps no larger than the n-gon step of the radius; the
    points are the corners of the tangent polyline (at the step middles, radius
    r / cos(half step)), so the approximated outline encloses the true arc and deviates at
    most by the arc resolution. Altium's own approximation of outline arcs is not known.

    ``on_arc``: the points lie on the arc itself, so close (chord sagitta at most
    ``ON_ARC_SAGITTA``) that the polyline stays within a rounding error of the true arc on
    either side; used to clip the pour to the board.
    """
    if radius <= 0:
        return []
    sweep = (end_angle - start_angle) % 360.0 or 360.0
    if on_arc:
        half = math.acos(max(-1.0, 1.0 - ON_ARC_SAGITTA / radius)) if radius > ON_ARC_SAGITTA else 1
        m = max(1, math.ceil(math.radians(sweep) / (2.0 * half)))
        step = sweep / m
        vertex_radius = radius
        offsets = [k for k in range(1, m)]
    else:
        n = segment_count(radius, arc_resolution)
        m = max(1, math.ceil(sweep / (360.0 / n) - 1e-9))
        step = sweep / m
        vertex_radius = radius / math.cos(math.radians(step / 2.0))
        offsets = [k + 0.5 for k in range(m)]
    cx, cy = center

    def at(angle: float) -> tuple[float, float]:
        """Point at an angle on the vertex radius."""
        return (
            cx + vertex_radius * math.cos(math.radians(angle)),
            cy + vertex_radius * math.sin(math.radians(angle)),
        )

    sa = math.radians(start_angle)
    start_on_arc = (cx + radius * math.cos(sa), cy + radius * math.sin(sa))
    forward = math.dist(start_on_arc, start) <= math.dist(start_on_arc, end)
    points = [at(start_angle + k * step) for k in offsets]
    return points if forward else list(reversed(points))


def outline_polygon(
    vertices: Sequence[tuple[float, float, dict | None]],
    arc_resolution: float,
    on_arc: bool = False,
) -> Polygon:
    """Polygon from outline vertices (IU) where an entry's dict describes an arc to the next.

    Arc dict keys: ``cx``, ``cy``, ``r`` (IU), ``sa``, ``ea`` (degrees). A closing vertex equal
    to the first is dropped. The result is made valid (largest part if it falls apart).
    """
    pts = list(vertices)
    if len(pts) > 1 and (pts[0][0], pts[0][1]) == (pts[-1][0], pts[-1][1]):
        pts = pts[:-1]
    ring: list[tuple[float, float]] = []
    for i, (x, y, arc) in enumerate(pts):
        ring.append((x, y))
        if arc:
            nx, ny, _ = pts[(i + 1) % len(pts)]
            ring += _arc_points(
                (x, y),
                (nx, ny),
                (arc["cx"], arc["cy"]),
                arc["r"],
                arc["sa"],
                arc["ea"],
                arc_resolution,
                on_arc,
            )
    shape = Polygon(ring)
    if not shape.is_valid:
        fixed = shapely.make_valid(shape)
        parts = polygons_of(fixed)
        shape = max(parts, key=lambda p: p.area) if parts else Polygon()
    return shape


def board_outline(doc, arc_resolution: float = 5000.0, on_arc: bool = False) -> Polygon:
    """The Board6 outline (arcs as circumscribed n-gons, or ``on_arc`` as in ``_arc_points``)."""
    outline = doc.board.outline
    vertices = []
    for v in outline.vertices:
        arc = None
        if getattr(v, "is_arc", False) and v.radius_mils:
            arc = {
                "cx": v.center_x_mils * IU_PER_MIL,
                "cy": v.center_y_mils * IU_PER_MIL,
                "r": v.radius_mils * IU_PER_MIL,
                "sa": float(v.start_angle_deg or 0.0),
                "ea": float(v.end_angle_deg or 0.0),
            }
        vertices.append((round(v.x_mils * IU_PER_MIL), round(v.y_mils * IU_PER_MIL), arc))
    return outline_polygon(vertices, arc_resolution, on_arc)


# helpers ----------------------------------------------------------------------------------------


def polygons_of(geom: BaseGeometry | None) -> list[Polygon]:
    """The non-empty polygons of any geometry (collections flattened)."""
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    result: list[Polygon] = []
    for part in getattr(geom, "geoms", []):
        result.extend(polygons_of(part))
    return result


def snap(geom: BaseGeometry, grid: float = 1.0) -> BaseGeometry:
    """Snap to a grid of ``grid`` IU (GEOS robustness against non-noded intersections)."""
    return shapely.set_precision(shapely.make_valid(geom), grid)


def union_all(shapes: Iterable[BaseGeometry]) -> BaseGeometry:
    """Union of shapes; retried on a 1 IU grid if GEOS reports a topology error."""
    shapes = [s for s in shapes if s is not None and not s.is_empty]
    if not shapes:
        return Polygon()
    try:
        return unary_union(shapes)
    except shapely.errors.GEOSException:
        return shapely.union_all([snap(s) for s in shapes], grid_size=1.0)

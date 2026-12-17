"""Compare Gerber and drill files geometrically (milestone M0).

Reads the Gerber (RS-274X, X2) and Excellon files of two fabrication outputs, turns every
layer into the area it covers (shapely) and compares the areas: the symmetric difference of
both, less slivers thinner than twice the tolerance, is what really differs. Layers are paired
by their X2 file function (%TF.FileFunction), drill files by plated / non-plated; drill hits
are also matched one by one.

Usage:
    python tools/compare_gerber.py REFERENCE_DIR TEST_DIR [--tolerance-um 2.5] [--report FILE]

REFERENCE_DIR holds the files Altium wrote (OutJob), TEST_DIR those to check. Files that are
neither Gerber nor Excellon are ignored. Exit code 0 if every reference layer has a partner
without differences beyond the tolerance, otherwise 1.
"""

import argparse
import math
import re
import sys
from dataclasses import dataclass, field
from enum import Enum
from itertools import groupby, pairwise
from pathlib import Path

import shapely
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box

ARC_TOLERANCE_MM = 0.0002  # chord error when arcs and circles become polygons
MIN_STROKE_MM = 0.01  # zero-width outline strokes get this width so they have an area
EMPTY = shapely.Polygon()


class Interpolation(Enum):
    """Gerber interpolation state (G01, G02, G03)."""

    LINEAR = 1
    CLOCKWISE = 2
    COUNTERCLOCKWISE = 3


@dataclass
class Hit:
    """One drill hit, or a slot / rout segment when it has an end."""

    diameter: float
    start: tuple[float, float]
    end: tuple[float, float] | None = None


@dataclass
class Layer:
    """One fabrication file read into geometry."""

    path: Path
    key: str
    function: str
    geometry: object
    hits: list[Hit] = field(default_factory=list)
    is_drill: bool = False


@dataclass
class Aperture:
    """A Gerber aperture: its shape at the origin and, for circles, its diameter."""

    shape: object
    diameter: float | None = None
    size: tuple[float, float] | None = None  # rectangle width and height
    slot: tuple[float, float, float] | None = None  # obround: width, half end-centre offset


def circle(cx: float, cy: float, radius: float):
    """Circle as a polygon with a chord error below ARC_TOLERANCE_MM."""
    if radius <= 0:
        return EMPTY
    step = 2 * math.acos(max(-1.0, 1 - ARC_TOLERANCE_MM / radius))
    quad_segs = max(4, min(64, math.ceil((math.pi / 2) / step)))
    return Point(cx, cy).buffer(radius, quad_segs=quad_segs)


def arc_points(start, end, center, clockwise: bool) -> list[tuple[float, float]]:
    """Points along an arc from start to end around center, start excluded."""
    radius = (math.dist(start, center) + math.dist(end, center)) / 2
    a0 = math.atan2(start[1] - center[1], start[0] - center[0])
    a1 = math.atan2(end[1] - center[1], end[0] - center[0])
    if clockwise:
        if a1 >= a0 - 1e-12:
            a1 -= 2 * math.pi
    elif a1 <= a0 + 1e-12:
        a1 += 2 * math.pi
    if radius <= 0:
        return [end]
    step = 2 * math.acos(max(-1.0, 1 - ARC_TOLERANCE_MM / radius))
    count = max(1, math.ceil(abs(a1 - a0) / step))
    points = [
        (
            center[0] + radius * math.cos(a0 + (a1 - a0) * k / count),
            center[1] + radius * math.sin(a0 + (a1 - a0) * k / count),
        )
        for k in range(1, count)
    ]
    return [*points, end]


def regular_polygon(diameter: float, vertices: int, rotation: float, cx=0.0, cy=0.0):
    """Regular polygon, first vertex on the +x axis before rotation."""
    r = diameter / 2
    points = [
        (
            cx + r * math.cos(2 * math.pi * k / vertices),
            cy + r * math.sin(2 * math.pi * k / vertices),
        )
        for k in range(vertices)
    ]
    return affinity.rotate(Polygon(points), rotation, origin=(cx, cy))


def evaluate(expression: str, variables: dict[int, float]) -> float:
    """Value of an aperture macro expression ($n variables, + - x / and parentheses)."""
    text = re.sub(r"\$(\d+)", lambda m: repr(variables.get(int(m.group(1)), 0.0)), expression)
    text = text.replace("x", "*").replace("X", "*")
    if not re.fullmatch(r"[0-9.eE+\-*/() ]*", text):
        raise ValueError(f"unsupported macro expression: {expression}")
    return float(eval(text, {"__builtins__": {}}, {}))


def macro_shape(body: list[str], params: list[float]):
    """Shape of a macro aperture with the given parameters."""
    variables = {index + 1: value for index, value in enumerate(params)}
    shape = EMPTY
    for statement in body:
        statement = statement.strip()
        if not statement or statement.startswith("0 ") or statement == "0":
            continue
        if statement.startswith("$"):
            name, expression = statement[1:].split("=", 1)
            variables[int(name)] = evaluate(expression, variables)
            continue
        code, *raw = statement.split(",")
        a = [evaluate(value, variables) for value in raw]
        match int(code):
            case 1:  # circle: exposure, diameter, x, y[, rotation]
                part = circle(a[2], a[3], a[1] / 2)
                part = affinity.rotate(part, a[4] if len(a) > 4 else 0, origin=(0, 0))
            case 2 | 20:  # vector line: exposure, width, x1, y1, x2, y2, rotation
                line = LineString([(a[2], a[3]), (a[4], a[5])])
                part = affinity.rotate(line.buffer(a[1] / 2, cap_style="flat"), a[6], origin=(0, 0))
            case 21:  # center line: exposure, width, height, x, y, rotation
                rect = box(a[3] - a[1] / 2, a[4] - a[2] / 2, a[3] + a[1] / 2, a[4] + a[2] / 2)
                part = affinity.rotate(rect, a[5], origin=(0, 0))
            case 22:  # lower-left line: exposure, width, height, x, y, rotation
                part = affinity.rotate(
                    box(a[3], a[4], a[3] + a[1], a[4] + a[2]), a[5], origin=(0, 0)
                )
            case 4:  # outline: exposure, n, x0, y0, ..., xn, yn, rotation
                n = int(a[1])
                points = [(a[2 + 2 * k], a[3 + 2 * k]) for k in range(n + 1)]
                part = affinity.rotate(polygonal(Polygon(points)), a[4 + 2 * n], origin=(0, 0))
            case 5:  # polygon: exposure, vertices, x, y, diameter, rotation
                part = regular_polygon(a[4], int(a[1]), 0, a[2], a[3])
                part = affinity.rotate(part, a[5], origin=(0, 0))
            case 7:  # thermal: x, y, outer, inner, gap, rotation (always dark)
                ring = circle(a[0], a[1], a[2] / 2).difference(circle(a[0], a[1], a[3] / 2))
                gap = shapely.union(
                    box(a[0] - a[2], a[1] - a[4] / 2, a[0] + a[2], a[1] + a[4] / 2),
                    box(a[0] - a[4] / 2, a[1] - a[2], a[0] + a[4] / 2, a[1] + a[2]),
                )
                part = affinity.rotate(ring.difference(gap), a[5], origin=(0, 0))
                a = [1.0, *a]
            case _:
                raise ValueError(f"unsupported macro primitive {code}")
        shape = shape.union(part) if a[0] >= 0.5 else shape.difference(part)
    return shape


class GerberReader:
    """Reads one RS-274X / X2 file into geometry and flash/stroke hits."""

    def __init__(self) -> None:
        self.scale = 1.0  # mm per file unit
        self.decimals = 6
        self.omit_trailing = False
        self.integers = 3
        self.apertures: dict[int, Aperture] = {}
        self.macros: dict[str, list[str]] = {}
        self.aperture: Aperture | None = None
        self.x = self.y = 0.0
        self.mode = Interpolation.LINEAR
        self.multi_quadrant = True
        self.in_region = False
        self.contour: list[tuple[float, float]] = []
        self.dark = True
        self.items: list[tuple[bool, object]] = []
        self.block: list[tuple[bool, object]] | None = None
        self.repeat: tuple[int, int, float, float] = (1, 1, 0.0, 0.0)
        self.function = ""
        self.hits: list[Hit] = []
        # open aperture blocks (%ABDnn*% … %AB*%): saved drawing state and the block's D code
        self.blocks: list[tuple[list, list | None, tuple, bool, int]] = []

    # --- input ---------------------------------------------------------------------------

    def read(self, text: str) -> None:
        """Process the whole file."""
        position = 0
        while position < len(text):
            char = text[position]
            if char in "\r\n \t":
                position += 1
            elif char == "%":
                end = text.index("%", position + 1)
                self.extended(text[position + 1 : end])
                position = end + 1
            else:
                end = text.find("*", position)
                if end < 0:
                    break
                self.word(text[position:end].strip())
                position = end + 1
        self.close_repeat()

    def number(self, digits: str) -> float:
        """Coordinate value in mm from its file notation."""
        if "." in digits:
            return float(digits) * self.scale
        sign = -1 if digits.startswith("-") else 1
        digits = digits.lstrip("+-")
        if self.omit_trailing:
            digits = digits.ljust(self.integers + self.decimals, "0")
        return sign * int(digits) / 10**self.decimals * self.scale

    def extended(self, block: str) -> None:
        """Extended command block between % signs."""
        statements = [s.strip() for s in block.replace("\r", "").replace("\n", "").split("*")]
        head = statements[0]
        if head.startswith("AM"):
            self.macros[head[2:]] = [s for s in statements[1:] if s]
            return
        for statement in statements:
            if statement:
                self.parameter(statement)

    def parameter(self, statement: str) -> None:
        """One extended statement (FS, MO, AD, AB, LP, SR, TF)."""
        if statement.startswith("AB"):
            self.aperture_block(statement[2:])
        elif statement.startswith("FS"):
            m = re.match(r"FS([LT])([AI])X(\d)(\d)Y(\d)(\d)", statement)
            self.omit_trailing = m.group(1) == "T"
            self.integers, self.decimals = int(m.group(3)), int(m.group(4))
        elif statement.startswith("MO"):
            self.scale = 25.4 if statement[2:4] == "IN" else 1.0
        elif statement.startswith("AD"):
            self.define_aperture(statement[2:])
        elif statement.startswith("LP"):
            self.dark = statement[2] == "D"
        elif statement.startswith("SR"):
            self.close_repeat()
            m = re.match(r"SRX(\d+)Y(\d+)I([\d.+-]+)J([\d.+-]+)", statement)
            if m and (int(m.group(1)), int(m.group(2))) != (1, 1):
                nx, ny = int(m.group(1)), int(m.group(2))
                self.repeat = (
                    nx,
                    ny,
                    float(m.group(3)) * self.scale,
                    float(m.group(4)) * self.scale,
                )
                self.block = []
        elif statement.startswith("TF.FileFunction,"):
            self.function = statement.split(",", 1)[1]

    def aperture_block(self, text: str) -> None:
        """AB statement: ``ABDnn`` opens a block aperture, a bare ``AB`` closes it.

        The objects between them, with their own polarities, become the aperture's shape;
        flashing it places that shape with the current polarity.
        """
        if text:
            code = int(re.fullmatch(r"D(\d+)", text).group(1))
            self.blocks.append((self.items, self.block, self.repeat, self.dark, code))
            self.items, self.block, self.repeat, self.dark = [], None, (1, 1, 0.0, 0.0), True
            return
        self.close_contour()
        shape = compose(self.items)
        self.items, self.block, self.repeat, self.dark, code = self.blocks.pop()
        self.apertures[code] = Aperture(shape)

    def define_aperture(self, text: str) -> None:
        """AD statement: D code, template and parameters."""
        m = re.match(r"D(\d+)([^,]+),?(.*)", text)
        code, template = int(m.group(1)), m.group(2)
        params = [float(v) * self.scale for v in m.group(3).split("X") if v] if m.group(3) else []
        match template:
            case "C":
                shape, aperture = circle(0, 0, params[0] / 2), Aperture(EMPTY, diameter=params[0])
            case "R":
                w, h = params[0], params[1]
                shape, aperture = box(-w / 2, -h / 2, w / 2, h / 2), Aperture(EMPTY, size=(w, h))
            case "O":
                w, h = params[0], params[1]
                r = min(w, h) / 2
                dx, dy = max(0.0, w / 2 - r), max(0.0, h / 2 - r)
                line = LineString([(-dx, -dy), (dx, dy)]) if dx or dy else Point(0, 0)
                aperture = Aperture(EMPTY, slot=(2 * r, dx, dy))
                shape = line.buffer(r, quad_segs=16)
            case "P":
                rotation = params[2] / self.scale if len(params) > 2 else 0.0
                vertices = round(params[1] / self.scale)
                shape, aperture = regular_polygon(params[0], vertices, rotation), Aperture(EMPTY)
                params = [params[0], 0.0, 0.0, *params[3:]]
            case _:
                raw = [float(v) for v in m.group(3).split("X") if v] if m.group(3) else []
                shape = macro_shape(self.macros[template], raw)
                shape = affinity.scale(shape, self.scale, self.scale, origin=(0, 0))
                aperture, params = Aperture(EMPTY), []
        hole_index = {"C": 1, "R": 2, "O": 2, "P": 3}.get(template)
        if hole_index is not None and len(params) > hole_index and params[hole_index] > 0:
            shape = shape.difference(circle(0, 0, params[hole_index] / 2))
        aperture.shape = shape
        self.apertures[code] = aperture

    def word(self, statement: str) -> None:
        """One function code statement (G, D, M codes and coordinates)."""
        if not statement or statement.startswith("G04"):
            return
        while m := re.match(r"G0*(\d+)", statement):
            self.g_code(int(m.group(1)))
            statement = statement[m.end() :]
        if statement.startswith(("M02", "M00")):
            return
        if (m := re.fullmatch(r"D0*(\d+)", statement)) and int(m.group(1)) >= 10:
            self.aperture = self.apertures[int(m.group(1))]
            return
        coords = dict(re.findall(r"([XYIJ])([+-]?[\d.]+)", statement))
        operation = re.search(r"D0*([123])$", statement)
        target = (
            self.number(coords["X"]) if "X" in coords else self.x,
            self.number(coords["Y"]) if "Y" in coords else self.y,
        )
        offset = (
            self.number(coords["I"]) if "I" in coords else 0.0,
            self.number(coords["J"]) if "J" in coords else 0.0,
        )
        if operation is None:
            if coords:
                self.x, self.y = target
            return
        match int(operation.group(1)):
            case 1:
                self.interpolate(target, offset)
            case 2:
                self.close_contour()
                self.x, self.y = target
            case 3:
                self.flash(target)

    def g_code(self, code: int) -> None:
        """G codes that change the state."""
        match code:
            case 1:
                self.mode = Interpolation.LINEAR
            case 2:
                self.mode = Interpolation.CLOCKWISE
            case 3:
                self.mode = Interpolation.COUNTERCLOCKWISE
            case 74:
                self.multi_quadrant = False
            case 75:
                self.multi_quadrant = True
            case 36:
                self.in_region, self.contour = True, []
            case 37:
                self.close_contour()
                self.in_region = False
            case 70:
                self.scale = 25.4
            case 71:
                self.scale = 1.0

    # --- drawing ---------------------------------------------------------------------------

    def add(self, geometry) -> None:
        """Add a shape with the current polarity."""
        (self.block if self.block is not None else self.items).append((self.dark, geometry))

    def path(self, target, offset) -> list[tuple[float, float]]:
        """Points from the current point to target, start excluded."""
        start = (self.x, self.y)
        if self.mode is Interpolation.LINEAR:
            return [target]
        clockwise = self.mode is Interpolation.CLOCKWISE
        if self.multi_quadrant:
            center = (start[0] + offset[0], start[1] + offset[1])
        else:
            candidates = [
                (start[0] + sx * abs(offset[0]), start[1] + sy * abs(offset[1]))
                for sx in (1, -1)
                for sy in (1, -1)
            ]
            center = min(candidates, key=lambda c: self.quadrant_error(start, target, c, clockwise))
        return arc_points(start, target, center, clockwise)

    @staticmethod
    def quadrant_error(start, end, center, clockwise: bool) -> float:
        """How badly a candidate center fits a single-quadrant arc (0 = fits)."""
        r0, r1 = math.dist(start, center), math.dist(end, center)
        a0 = math.atan2(start[1] - center[1], start[0] - center[0])
        a1 = math.atan2(end[1] - center[1], end[0] - center[0])
        sweep = (a0 - a1) if clockwise else (a1 - a0)
        sweep %= 2 * math.pi
        return abs(r0 - r1) + (0 if sweep <= math.pi / 2 + 1e-9 else 10)

    def interpolate(self, target, offset) -> None:
        """D01: extend the region contour or draw a stroke."""
        points = self.path(target, offset)
        start = (self.x, self.y)
        if self.in_region:
            if not self.contour:
                self.contour.append(start)
            self.contour.extend(points)
        elif self.aperture is not None:
            self.stroke([start, *points])
            if self.aperture.diameter is not None:
                self.hits.append(Hit(self.aperture.diameter, start, target))
        self.x, self.y = target

    def stroke(self, points: list[tuple[float, float]]) -> None:
        """Draw along points with the current aperture."""
        aperture = self.aperture
        if aperture.diameter is not None:
            width = max(aperture.diameter, MIN_STROKE_MM)
            line = LineString(points) if len(points) > 1 else Point(points[0])
            step = 2 * math.acos(max(-1.0, 1 - ARC_TOLERANCE_MM / (width / 2)))
            quad_segs = max(4, min(64, math.ceil((math.pi / 2) / step)))
            self.add(line.buffer(width / 2, quad_segs=quad_segs))
            return
        parts = [
            shapely.convex_hull(
                shapely.union(
                    affinity.translate(aperture.shape, *a), affinity.translate(aperture.shape, *b)
                )
            )
            for a, b in pairwise(points)
        ]
        self.add(shapely.union_all(parts) if parts else EMPTY)

    def flash(self, target) -> None:
        """D03: place the aperture."""
        self.close_contour()
        if self.aperture is not None:
            self.add(affinity.translate(self.aperture.shape, *target))
            if self.aperture.slot is not None:  # Altium's drill X2 flashes slots as obrounds
                width, dx, dy = self.aperture.slot
                x, y = target
                end = (x + dx, y + dy) if dx or dy else None
                self.hits.append(Hit(width, (x - dx, y - dy), end))
            elif self.aperture.diameter is not None:
                self.hits.append(Hit(self.aperture.diameter, target))
        self.x, self.y = target

    def close_contour(self) -> None:
        """Finish the current region contour."""
        if self.in_region and len(self.contour) >= 3:
            self.add(filled(self.contour))
        self.contour = []

    def close_repeat(self) -> None:
        """Copy a step-and-repeat block into the image."""
        if self.block is None:
            return
        nx, ny, dx, dy = self.repeat
        for ix in range(nx):
            for iy in range(ny):
                for dark, geometry in self.block:
                    self.items.append((dark, affinity.translate(geometry, ix * dx, iy * dy)))
        self.block, self.repeat = None, (1, 1, 0.0, 0.0)

    def image(self):
        """The final image: dark shapes minus later clear shapes, in order."""
        return compose(self.items)


def compose(items: list[tuple[bool, object]]):
    """Dark shapes minus later clear shapes, in order (an image or an aperture block)."""
    result = EMPTY
    for dark, run in groupby(items, key=lambda item: item[0]):
        merged = shapely.union_all([g for _, g in run if not g.is_empty])
        result = result.union(merged) if dark else result.difference(merged)
    return polygonal(result)


def filled(points: list[tuple[float, float]]):
    """The area a region contour covers, filled by the nonzero winding rule.

    A valid ring is its polygon. A ring that crosses itself (a cut-in contour whose bridge
    edges cross after rounding to the file's format) is split into faces at the crossings;
    a face is dark where the contour winds around it (nonzero), as CAM tools fill it.
    shapely's make_valid would fill by parity instead and drop doubly covered faces.
    """
    polygon = Polygon(points)
    if polygon.is_valid:
        return polygon
    ring = [*points, points[0]]
    noded = shapely.node(LineString(ring))
    faces = shapely.get_parts(shapely.polygonize(shapely.get_parts(noded)))
    dark = [face for face in faces if winding(ring, face.representative_point()) != 0]
    return shapely.union_all(dark) if dark else EMPTY


def winding(ring: list[tuple[float, float]], point) -> int:
    """Winding number of a closed ring around a point."""
    px, py = point.x, point.y
    number = 0
    for (x0, y0), (x1, y1) in pairwise(ring):
        side = (x1 - x0) * (py - y0) - (px - x0) * (y1 - y0)
        if y0 <= py < y1 and side > 0:
            number += 1
        elif y1 <= py < y0 and side < 0:
            number -= 1
    return number


def polygonal(geometry):
    """Only the polygon parts of a geometry (make_valid may leave lines and points)."""
    geometry = shapely.make_valid(geometry)
    parts = [p for p in shapely.get_parts(geometry) if p.geom_type in ("Polygon", "MultiPolygon")]
    return shapely.union_all(parts) if parts else EMPTY


def read_excellon(text: str) -> tuple[str, list[Hit], bool]:
    """Plating type, hits (drill hits, G85 slots, rout paths) and whether it routs."""
    scale, integers, decimals, keep_leading = 1.0, 3, 3, True
    tools: dict[int, float] = {}
    plating, tool, x, y = "", 0, 0.0, 0.0
    rout, tool_down, routed, hits = False, False, False, []

    def value(digits: str) -> float:
        if "." in digits:
            return float(digits) * scale
        sign = -1 if digits.startswith("-") else 1
        digits = digits.lstrip("+-")
        if keep_leading:
            digits = digits.ljust(integers + decimals, "0")
        return sign * int(digits) / 10**decimals * scale

    in_header = True
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith(";"):
            if m := re.match(r";FILE_FORMAT=(\d+):(\d+)", line):
                integers, decimals = int(m.group(1)), int(m.group(2))
            if m := re.match(r";TYPE=(\w+)", line):
                plating = m.group(1)
            continue
        if in_header:
            if line in ("M71", "M72"):
                scale = 1.0 if line == "M71" else 25.4
            elif line.startswith(("METRIC", "INCH")):
                scale = 1.0 if line.startswith("METRIC") else 25.4
                keep_leading = "TZ" not in line
                if line.startswith("INCH") and ";FILE_FORMAT" not in text:
                    integers, decimals = 2, 4
            elif m := re.match(r"T(\d+)\S*C([\d.]+)", line):
                tools[int(m.group(1))] = float(m.group(2)) * scale
            elif line in ("%", "M95"):
                in_header = False
            continue
        if m := re.fullmatch(r"T(\d+)", line):
            tool = int(m.group(1))
            continue
        if line in ("M15",):
            tool_down = True
            continue
        if line in ("M16", "M17"):
            tool_down = False
            continue
        if line.startswith(("G05", "G90")):
            rout = False
        if line.startswith("G00"):
            rout, tool_down = True, False
        slot = line.split("G85")
        coords = dict(re.findall(r"([XY])([+-]?[\d.]+)", slot[0]))
        if not coords:
            continue
        nx = value(coords["X"]) if "X" in coords else x
        ny = value(coords["Y"]) if "Y" in coords else y
        diameter = tools.get(tool, 0.0)
        if len(slot) > 1:
            end_coords = dict(re.findall(r"([XY])([+-]?[\d.]+)", slot[1]))
            ex = value(end_coords["X"]) if "X" in end_coords else nx
            ey = value(end_coords["Y"]) if "Y" in end_coords else ny
            hits.append(Hit(diameter, (nx, ny), (ex, ey)))
            x, y = ex, ey
        elif rout and line.startswith("G01") and tool_down:
            hits.append(Hit(diameter, (x, y), (nx, ny)))
            routed = True
            x, y = nx, ny
        else:
            if not rout:
                hits.append(Hit(diameter, (nx, ny)))
            x, y = nx, ny
    return plating, hits, routed


def hits_geometry(hits: list[Hit]):
    """Area of drill hits: circles for holes, round-ended strips for slots."""
    parts = []
    for hit in hits:
        if hit.end is None or hit.end == hit.start:
            parts.append(circle(*hit.start, hit.diameter / 2))
        else:
            parts.append(LineString([hit.start, hit.end]).buffer(hit.diameter / 2, quad_segs=16))
    return shapely.union_all(parts) if parts else EMPTY


def function_key(function: str) -> str:
    """Key that pairs files of the same layer across different writers."""
    parts = function.split(",")
    kind = parts[0]
    if kind == "Copper":
        return f"Copper,{parts[1]}"
    if kind in ("Soldermask", "Legend", "Paste", "Pads") and len(parts) > 1:
        return f"{kind},{parts[1]}"
    if kind == "Profile":
        return "Profile"
    if kind in ("Plated", "NonPlated"):
        return f"Drill,{kind}"
    if kind in ("Other", "OtherDrawing") and len(parts) > 1:
        return f"Drawing,{parts[1].replace('_', ' ')}"  # Altium X2: "V_Cut" for "V Cut"
    return function


def read_layer(path: Path) -> Layer | None:
    """Read a Gerber or Excellon file; None for any other file."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if text.lstrip().startswith("M48"):
        plating, hits, routed = read_excellon(text)
        kind = {"PLATED": "Plated", "NON_PLATED": "NonPlated"}.get(plating, "")
        key = "Rout" if routed or not kind else f"Drill,{kind}"
        return Layer(path, key, plating or "Excellon", hits_geometry(hits), hits, is_drill=True)
    if "%FS" not in text:
        return None
    reader = GerberReader()
    reader.read(text)
    key = function_key(reader.function) if reader.function else path.suffix.upper()
    is_drill = key.startswith("Drill,")
    geometry = hits_geometry(reader.hits) if is_drill else reader.image()
    return Layer(path, key, reader.function, geometry, reader.hits, is_drill)


@dataclass
class LayerResult:
    """Comparison of one layer."""

    key: str
    reference: Layer | None
    test: Layer | None
    area_reference: float = 0.0
    area_test: float = 0.0
    area_xor: float = 0.0
    area_beyond: float = 0.0
    places: list[tuple[float, float, float, float]] = field(default_factory=list)
    hits_reference: int = 0
    hits_test: int = 0
    hits_unmatched_reference: list[Hit] = field(default_factory=list)
    hits_unmatched_test: list[Hit] = field(default_factory=list)

    @property
    def equal(self) -> bool:
        """True if both sides exist and agree within the tolerance."""
        return (
            self.reference is not None
            and self.test is not None
            and self.area_beyond < 1e-4
            and not self.hits_unmatched_reference
            and not self.hits_unmatched_test
        )


def match_hits(reference: list[Hit], test: list[Hit], tolerance: float):
    """Pair hits with equal diameter and position (and slot end) within the tolerance."""
    grid: dict[tuple[int, int], list[int]] = {}
    cell = max(tolerance * 4, 0.01)
    for index, hit in enumerate(test):
        grid.setdefault((int(hit.start[0] // cell), int(hit.start[1] // cell)), []).append(index)
    used = set()
    unmatched_reference = []
    for hit in reference:
        cx, cy = int(hit.start[0] // cell), int(hit.start[1] // cell)
        found = None
        for gx in (cx - 1, cx, cx + 1):
            for gy in (cy - 1, cy, cy + 1):
                for index in grid.get((gx, gy), []):
                    other = test[index]
                    if index in used or abs(other.diameter - hit.diameter) > 0.001:
                        continue
                    if math.dist(other.start, hit.start) > tolerance:
                        continue
                    ends = (hit.end or hit.start, other.end or other.start)
                    if math.dist(*ends) > tolerance:
                        continue
                    found = index
                    break
                if found is not None:
                    break
            if found is not None:
                break
        if found is None:
            unmatched_reference.append(hit)
        else:
            used.add(found)
    unmatched_test = [hit for index, hit in enumerate(test) if index not in used]
    return unmatched_reference, unmatched_test


def compare_layer(key: str, reference: Layer | None, test: Layer | None, tolerance: float):
    """Compare two layers by area and, for drill files, by hits."""
    result = LayerResult(key, reference, test)
    if reference is None or test is None:
        return result
    a, b = reference.geometry, test.geometry
    result.area_reference, result.area_test = a.area, b.area
    xor = shapely.symmetric_difference(a, b)
    result.area_xor = xor.area
    beyond = xor.buffer(-tolerance).buffer(tolerance) if not xor.is_empty else EMPTY
    result.area_beyond = beyond.area
    parts = sorted((g for g in shapely.get_parts(beyond) if not g.is_empty), key=lambda g: -g.area)
    result.places = [tuple(round(v, 3) for v in part.bounds) for part in parts[:5]]
    if reference.is_drill and test.is_drill:
        result.hits_reference, result.hits_test = len(reference.hits), len(test.hits)
        unmatched = match_hits(reference.hits, test.hits, tolerance)
        result.hits_unmatched_reference, result.hits_unmatched_test = unmatched
    return result


def read_folder(folder: Path) -> dict[str, Layer]:
    """All Gerber and Excellon files of a folder, by layer key."""
    layers: dict[str, Layer] = {}
    for path in sorted(folder.iterdir()):
        if path.is_file():
            layer = read_layer(path)
            if layer is not None:
                if layer.key in layers:
                    layer.key = f"{layer.key} ({path.name})"
                layers[layer.key] = layer
    return layers


def format_report(reference: Path, test: Path, results: list[LayerResult], extra: list[Layer]):
    """Markdown report."""
    lines = ["# Gerber comparison", "", f"- reference: `{reference}`", f"- test: `{test}`", ""]
    lines += [
        (
            "| Layer | Reference | Test | Area ref mm² | Area test mm² | XOR mm² "
            "| Beyond tol. mm² | Hits ref/test | Result |"
        ),
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        hits = f"{r.hits_reference}/{r.hits_test}" if r.hits_reference or r.hits_test else ""
        verdict = "equal" if r.equal else ("missing" if r.test is None else "DIFFERENT")
        lines.append(
            f"| {r.key} | {r.reference.path.name if r.reference else '-'} "
            f"| {r.test.path.name if r.test else '-'} | {r.area_reference:.4f} "
            f"| {r.area_test:.4f} | {r.area_xor:.4f} | {r.area_beyond:.4f} | {hits} | {verdict} |"
        )
    for r in results:
        if r.equal or r.test is None:
            continue
        lines += ["", f"## {r.key}", ""]
        for bounds in r.places:
            lines.append(
                f"- difference at x {bounds[0]}..{bounds[2]}, y {bounds[1]}..{bounds[3]} mm"
            )
        for hit in r.hits_unmatched_reference[:10]:
            lines.append(f"- hit only in reference: {hit}")
        for hit in r.hits_unmatched_test[:10]:
            lines.append(f"- hit only in test: {hit}")
    if extra:
        lines += ["", "## Only in test (no reference file)", ""]
        lines += [f"- {layer.key}: {layer.path.name}" for layer in extra]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Parse arguments, compare the folders, print and optionally write the report."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("reference", type=Path, help="folder with the reference output (Altium)")
    parser.add_argument("test", type=Path, help="folder with the output to check")
    parser.add_argument("--tolerance-um", type=float, default=2.5, help="edge tolerance in µm")
    parser.add_argument("--report", type=Path, help="write the report to this file")
    args = parser.parse_args(argv)

    tolerance = args.tolerance_um / 1000
    reference, test = read_folder(args.reference), read_folder(args.test)
    results = [compare_layer(k, reference[k], test.get(k), tolerance) for k in reference]
    extra = [layer for key, layer in test.items() if key not in reference]
    report = format_report(args.reference, args.test, results, extra)
    if args.report:
        args.report.write_text(report, encoding="utf-8")
    print(report)
    return 0 if all(r.equal for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())

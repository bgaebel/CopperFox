"""Move, rotate and flip a placed component together with its children, as Altium does.

The rules come from comparing PcbDocs Altium saved before and after PlaceOnPcb.pas runs and
hand flips (planning/research/m1a.md, section ``cfx pcb place``). Checked against Altium:

- A child point goes to footprint space with the old pose and back with the new one:
  ``board = R(rotation) * S(local) + origin``, where S mirrors y on the bottom side.
- Pad angles: ``local = s_old * (a - rot_old)``, ``a' = rot_new + s_new * local`` with s = -1
  on the bottom side; free texts add 180 degrees on the bottom side and toggle the mirror flag.
  A turned angle that comes out zero is written 0 for pads, Components6 and manual designator
  and comment texts, 360 for free texts, fills and TEXTUREROTATION, and for MODEL.3D.ROTZ 0
  on the bottom side, 360 on the top.
- Partial arcs: start in [0, 360), end in (0, 360], computed unreduced from the stored value;
  a mirror swaps start and end. Round region vertices on a flip and turn: both in (0, 360].
- Fills: the centre, floored to an integer, moves; both corners shift by the same amount.
- Designator and comment texts with autoposition (a non-zero NAMEAUTOPOSITION or
  COMMENTAUTOPOSITION in the Components6 record) keep their offset from the component origin
  (x negated on a flip); Altium re-positions a visible one when the part turns, which this
  module cannot (``Moved.visible_text_turned``). Without the key (manual position) they turn
  with the part like free texts (162 of 162 hidden manual texts on turned parts), but a zero
  rotation is stored 0 (30 of 30 on top turns; free texts on the same turns: 360).
- Tracks are stored with the lower (x, y) end first; body outlines reverse on a flip (a
  closed outline stays closed); MODEL.3D.ROTZ and BODYPROJECTION as in ``Motion``.
- Layers swap on a flip through the board's layer pairs; copper and overlay are checked.
- Components6 changes only X, Y, ROTATION, LAYER and LOCKED, each only when its value changes,
  so a component already in place keeps every byte; the built-in side and board classes list
  their members in component order.

Region outlines (both records) keep their vertex order on a flip, and a round vertex keeps its
arc, with start and end swapped (hand flip of the logo N1, DA08_PowerSupply ~(21)->~(22)).

Assumed, without an Altium file that shows them (planning/research/m1a.md): vias inside a
footprint (on a flip their span, tenting, testpoint flags, mask expansions and per-layer lanes
follow the layer pairs, as for pads), holes and round vertices in a body outline (moved and
reversed like the outline), mechanical layer pairs (by v7 id, legacy byte 72 for layers 17
and up, as Altium writes it everywhere), pads with different top and bottom stacks, angles
that are not multiples of 90 degrees (rounded half away from zero), the zero form of texts,
fills and TEXTUREROTATION after a bottom turn or a flip (as on the top side), partial arcs
and fills on a flipped part, round region vertices on a turn without a flip (only the stored
state of turned parts shows (0, 360]), full-circle round vertices (kept, like full arcs),
manual designator and comment texts on a flip (as free texts), and TEXTUREROTATION on a flip
(hand flips show an extra 180 degrees in some cases; it only orients a texture).

Uses private parts of altium-monkey 2026.11.26 (gap L14): the authoring builder, the raw
property texts, the embedded model list and the layer helpers.
"""

from __future__ import annotations

import copy
import math
import re
import struct
from dataclasses import dataclass

import altium_monkey as am
from altium_monkey.altium_pcb_region_outline import inline_outline_from_properties
from altium_monkey.altium_pcb_text_codec import encode_pcb_ansi
from altium_monkey.altium_pcbdoc import _component_body_uses_model_placement
from altium_monkey.altium_pcbdoc_builder import PcbDocClassesData
from altium_monkey.altium_pcbdoc_builder_models import PcbDocEmbeddedModelSpec
from altium_monkey.altium_pcbdoc_layers import _legacy_layer_id_from_v7_save_id

from copperfox.io.pcb import IU_PER_MIL

NO_SNAP = -2147483648  # text snap point not set
MECH_V7 = 0x01020000  # v7 save id of mechanical layer n is MECH_V7 + n
CLASS_SIDE = {False: "Top Side Components", True: "Bottom Side Components"}
CLASS_BOARD = {True: "Inside Board Components", False: "Outside Board Components"}
FAMILIES = (
    "pads",
    "tracks",
    "arcs",
    "texts",
    "fills",
    "vias",
    "regions",
    "shapebased_regions",
    "component_bodies",
    "shapebased_component_bodies",
)


class PoseError(Exception):
    """A component that cannot be moved (unsupported child primitive); nothing was changed."""


def legacy_layer(v7: int) -> int | None:
    """The legacy layer byte Altium writes for a v7 layer id (72 for mechanical 17 and up)."""
    if MECH_V7 + 1 <= v7 <= MECH_V7 + 16:
        return 56 + v7 - MECH_V7
    if MECH_V7 + 17 <= v7 <= MECH_V7 + 32:
        return 72
    return _legacy_layer_id_from_v7_save_id(v7)


@dataclass(frozen=True)
class Pose:
    """Position (internal units), rotation (degrees) and side of a component."""

    x: int
    y: int
    rotation: float
    bottom: bool

    def same_place(self, other: Pose) -> bool:
        """True if both poses put the component at the same place."""
        return (self.x, self.y, self.bottom) == (other.x, other.y, other.bottom) and abs(
            _turn(other.rotation - self.rotation)
        ) < 1e-9


def _turn(angle: float) -> float:
    """Angle difference in (-180, 180]."""
    a = math.fmod(angle, 360.0)
    if a <= -180:
        a += 360
    elif a > 180:
        a -= 360
    return a


def mil_text(iu: int) -> str:
    """Altium's mil text: up to four decimals, trailing zeros dropped ('13015mil')."""
    return f"{iu / IU_PER_MIL:.4f}".rstrip("0").rstrip(".") + "mil"


def angle_text(degrees: float) -> str:
    """Altium's angle text in Components6 and bodies (' 9.00000000000000E+0001')."""
    mantissa, exponent = f"{float(degrees): .14E}".split("E", 1)
    return f"{mantissa}E{int(exponent):+05d}"


def parse_mil(text: str) -> int:
    """'13015.5mil' to internal units."""
    return round(float(str(text).strip().removesuffix("mil")) * IU_PER_MIL)


def round_iu(value: float) -> int:
    """Nearest internal unit, half away from zero (as Altium rounds a computed coordinate)."""
    return int(math.copysign(math.floor(abs(value) + 0.5), value))


def _rotate(x: float, y: float, degrees: float) -> tuple[float, float]:
    """Rotate counter-clockwise; exact for multiples of 90 degrees."""
    quarter = degrees / 90
    if abs(quarter - round(quarter)) < 1e-9:
        return [(x, y), (-y, x), (-x, -y), (y, -x)][round(quarter) % 4]
    r = math.radians(degrees)
    c, s = math.cos(r), math.sin(r)
    return x * c - y * s, x * s + y * c


def pose_of(component) -> Pose:
    """The current pose of a component, from its Components6 record."""
    record = component.raw_record
    return Pose(
        parse_mil(record["X"]),
        parse_mil(record["Y"]),
        float(record.get("ROTATION", "0") or 0),
        str(record.get("LAYER", "TOP")).upper() == "BOTTOM",
    )


class Motion:
    """The transform from one pose of a component to another."""

    def __init__(self, before: Pose, after: Pose):
        self.before = before
        self.after = after
        self.flipped = before.bottom != after.bottom
        self.turned = self.flipped or abs(_turn(after.rotation - before.rotation)) > 1e-9
        self.sign_before = -1 if before.bottom else 1
        self.sign_after = -1 if after.bottom else 1

    def point_float(self, x: float, y: float) -> tuple[float, float]:
        """A board point of a child at the new pose (unrounded)."""
        b, a = self.before, self.after
        lx, ly = _rotate(x - b.x, y - b.y, -b.rotation)
        if self.flipped:
            ly = -ly
        bx, by = _rotate(lx, ly, a.rotation)
        return a.x + bx, a.y + by

    def point(self, x: int, y: int) -> tuple[int, int]:
        """A board point of a child at the new pose, in internal units."""
        if not self.turned:  # a pure move is exact
            return x + self.after.x - self.before.x, y + self.after.y - self.before.y
        fx, fy = self.point_float(x, y)
        return round_iu(fx), round_iu(fy)

    def offset(self, x: int, y: int) -> tuple[int, int]:
        """Designator/comment rule: keep the offset from the origin, x negated on a flip."""
        dx, dy = x - self.before.x, y - self.before.y
        return self.after.x + (-dx if self.flipped else dx), self.after.y + dy

    def direction(self, angle: float) -> float:
        """A direction angle (pads, fills, texture) at the new pose, in [0, 360)."""
        local = self.sign_before * (angle - self.before.rotation)
        return (self.after.rotation + self.sign_after * local) % 360

    def text_direction(self, angle: float) -> float:
        """A free text's rotation at the new pose (180 degrees more on the bottom side)."""
        local = self.sign_before * (angle - self.before.rotation - 180 * self.before.bottom)
        return (self.after.rotation + 180 * self.after.bottom + self.sign_after * local) % 360

    def texture(self, angle: float) -> float:
        """A body's TEXTUREROTATION: turns with the component (PlaceOnPcb flips, DA08_CPU ~(5))."""
        return (angle + self.after.rotation - self.before.rotation) % 360

    def model_z(self, rotz: float) -> float:
        """MODEL.3D.ROTZ of a model-placement body at the new pose, in [0, 360)."""
        local = rotz - self.sign_before * self.before.rotation
        return (local + self.sign_after * self.after.rotation) % 360

    def stored(self, angle: float, by_side: bool = False) -> float:
        """How Altium stores a turned angle that comes out zero.

        Free texts, fills and TEXTUREROTATION: 360 (every top turn in the DA08 history; on the
        bottom side these fields are only ever stored as 360). MODEL.3D.ROTZ (``by_side``):
        0 when the component ends on the bottom side, 360 on the top side.
        """
        if angle:
            return angle
        return 0.0 if by_side and self.after.bottom else 360.0

    def raw_direction(self, angle: float) -> float:
        """A direction at the new pose, not reduced (a stored 360 acts like 0)."""
        return self.after.rotation + self.sign_after * self.sign_before * (
            angle - self.before.rotation
        )


def _autopositioned(record: dict, kind: str) -> bool:
    """Whether Components6 places the designator (``NAME``) or comment automatically."""
    try:
        return int(float(record.get(f"{kind}AUTOPOSITION") or 0)) != 0
    except ValueError:
        return False


@dataclass
class Moved:
    """What set_pose changed for one component."""

    moved: bool = False
    lock_changed: bool = False
    visible_text_turned: bool = False
    bodies_turned: bool = False


class Placement:
    """Pose changes on one opened PcbDoc (``PcbSession``)."""

    def __init__(self, session):
        self.session = session
        self.doc = session.doc
        board = self.doc.board
        self.layer_map = dict(board.component_layer_flip_map)
        self.v7_map = dict(board.component_v7_layer_flip_map)
        self.children: dict[int, list] = {}
        for family in FAMILIES:
            for primitive in getattr(self.doc, family, None) or []:
                index = getattr(primitive, "component_index", None)
                if index is not None:
                    self.children.setdefault(index, []).append((family, primitive))
        self.start: dict[int, tuple[bool, bool]] = {}  # index -> (bottom, inside) before the run
        self._auto = (False, False)  # (designator, comment) autopositioned, per set_pose
        self.bodies_turned = False
        self._outline = [
            (v.x_mils * IU_PER_MIL, v.y_mils * IU_PER_MIL) for v in board.outline.vertices
        ]

    # finding ----------------------------------------------------------------------------------

    def find(self, designator: str) -> int | None:
        """Index of the first component with this displayed designator (as Altium looks up)."""
        return next(
            (i for i, c in enumerate(self.doc.components) if c.designator == designator), None
        )

    def inside(self, x: int, y: int) -> bool:
        """True if the point lies inside the board outline (ray casting over its vertices)."""
        result = False
        points = self._outline
        for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1], strict=True):
            if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
                result = not result
        return result

    # the pose change --------------------------------------------------------------------------

    def set_pose(self, index: int, target: Pose, locked: bool) -> Moved:
        """Put component ``index`` at ``target`` and set its lock state."""
        component = self.doc.components[index]
        record = component.raw_record
        before = pose_of(component)
        result = Moved()
        if not before.same_place(target):
            motion = Motion(before, target)
            self.check(index, motion)  # raises PoseError before anything changes
            self.start.setdefault(index, (before.bottom, self.inside(before.x, before.y)))
            self._auto = (_autopositioned(record, "NAME"), _autopositioned(record, "COMMENT"))
            for family, primitive in self.children.get(index, []):
                getattr(self, f"_move_{family}")(primitive, motion, result)
            self._set_record(component, before, target)
            if motion.turned and (
                record.get("NAMEON") == "TRUE" or record.get("COMMENTON") == "TRUE"
            ):
                result.visible_text_turned = True
            result.moved = True
        lock_text = "TRUE" if locked else "FALSE"
        if record.get("LOCKED") != lock_text:
            record["LOCKED"] = lock_text
            result.lock_changed = True
        if result.moved or result.lock_changed:
            self.doc.mark_modified()
        return result

    def check(self, index: int, motion: Motion) -> None:
        """Raise PoseError if a child of component ``index`` cannot take this motion."""
        for family, primitive in self.children.get(index, []):
            if family in ("regions", "shapebased_regions"):
                if not hasattr(primitive, "outline_vertices"):
                    raise PoseError("a shape-based region of this kind cannot be moved yet")
                if inline_outline_from_properties(primitive.properties) is not None or getattr(
                    primitive, "_trailing_data", b""
                ):
                    raise PoseError("a region with an exact arc outline cannot be moved yet")
                if motion.flipped and primitive.v7_layer:
                    _require(primitive, ["V7_LAYER"])
            elif family in ("component_bodies", "shapebased_component_bodies"):
                _require(primitive, _body_keys(primitive, motion))

    def _set_record(self, component, before: Pose, after: Pose) -> None:
        record = component.raw_record
        if (after.x, after.y) != (before.x, before.y):
            record["X"], record["Y"] = mil_text(after.x), mil_text(after.y)
            component.x, component.y = record["X"], record["Y"]
        if abs(_turn(after.rotation - before.rotation)) > 1e-9:
            record["ROTATION"] = angle_text(after.rotation % 360)
            component.rotation = record["ROTATION"]
        if after.bottom != before.bottom:
            record["LAYER"] = "BOTTOM" if after.bottom else "TOP"
            component.layer = record["LAYER"]

    # layers -----------------------------------------------------------------------------------

    def _flip_saved(self, primitive, attr: str) -> None:
        """Flip a primitive's layer by its v7 id (attr) and set the legacy byte to match."""
        legacy = int(primitive.layer)
        saved = getattr(primitive, attr, None)
        mapped = self.v7_map.get(int(saved), int(saved)) if saved else None
        if mapped is not None:
            setattr(primitive, attr, mapped)
        from_v7 = legacy_layer(mapped) if mapped is not None else None
        primitive.layer = from_v7 if from_v7 is not None else self.layer_map.get(legacy, legacy)

    def _flip_layer_token(self, primitive) -> str | None:
        """Flip a body's or region's V7_LAYER text and legacy byte; the new text, if any."""
        legacy = int(primitive.layer)
        token = primitive.v7_layer
        if not token:
            primitive.layer = self.layer_map.get(legacy, legacy)
            return None
        flipped = self._flip_token(token)
        text = flipped.strip().upper()
        if text.startswith("MECHANICAL") and text[10:].isdigit():
            primitive.layer = legacy_layer(MECH_V7 + int(text[10:]))
        else:
            primitive.layer = self.layer_map.get(legacy, legacy)
        primitive.v7_layer = flipped
        return flipped

    def _flip_token(self, token: str) -> str:
        """Flip a V7_LAYER text ('MECHANICAL13', 'TOPOVERLAY')."""
        text = token.strip().upper()
        if text.startswith("MECHANICAL") and text[10:].isdigit():
            mapped = self.v7_map.get(MECH_V7 + int(text[10:]))
            return f"MECHANICAL{mapped - MECH_V7}" if mapped else token
        if text.startswith("TOP"):
            return "BOTTOM" + token.strip()[3:]
        if text.startswith("BOTTOM"):
            return "TOP" + token.strip()[6:]
        return token

    # children ---------------------------------------------------------------------------------

    def _move_pads(self, pad, motion: Motion, result: Moved) -> None:
        pad.x, pad.y = motion.point(pad.x, pad.y)
        if motion.turned:
            pad.rotation = motion.direction(pad.rotation)
        if motion.flipped:
            pad._mirror_to_opposite_side(self.layer_map, self.v7_map)
            self._flip_saved(pad, "layer_v7_save_id")

    def _move_tracks(self, track, motion: Motion, result: Moved) -> None:
        a = motion.point(track.start_x, track.start_y)
        b = motion.point(track.end_x, track.end_y)
        (track.start_x, track.start_y), (track.end_x, track.end_y) = sorted((a, b))
        if motion.flipped:
            self._flip_saved(track, "v7_layer_id")

    def _move_arcs(self, arc, motion: Motion, result: Moved) -> None:
        arc.center_x, arc.center_y = motion.point(arc.center_x, arc.center_y)
        full = abs(math.fmod(arc.end_angle - arc.start_angle, 360.0)) < 1e-9
        if motion.turned and not full:  # full circles keep 0..360
            start, end = _turned_angles(motion, arc.start_angle, arc.end_angle)
            arc.start_angle, arc.end_angle = _norm0(start), _norm360(end)
        if motion.flipped:
            self._flip_saved(arc, "v7_layer_id")

    def _move_texts(self, text, motion: Motion, result: Moved) -> None:
        # autopositioned designator/comment: offset rule; manual ones and free texts: rigid
        auto = (text.is_designator and self._auto[0]) or (text.is_comment and self._auto[1])
        move = motion.offset if auto else motion.point
        text.x, text.y = move(text.x, text.y)
        if text.snap_point_x != NO_SNAP:
            text.snap_point_x, text.snap_point_y = move(text.snap_point_x, text.snap_point_y)
        if motion.turned and not auto:
            direction = motion.text_direction(text.rotation)
            # a zero is stored 0 for designator and comment texts, 360 for free texts
            own = text.is_designator or text.is_comment
            text.rotation = direction if own else motion.stored(direction)
        if motion.flipped:
            text.is_mirrored = not text.is_mirrored
            self._flip_saved(text, "barcode_layer_v7")

    def _move_fills(self, fill, motion: Motion, result: Moved) -> None:
        # Altium moves the centre, floored to an integer, and shifts both corners by the same
        # amount: a half unit stays on the +x/+y side (8 of 8 clean turns in the DA08 history)
        cx, cy = (fill.pos1_x + fill.pos2_x) // 2, (fill.pos1_y + fill.pos2_y) // 2
        nx, ny = motion.point(cx, cy)
        dx, dy = nx - cx, ny - cy
        fill.pos1_x, fill.pos1_y = fill.pos1_x + dx, fill.pos1_y + dy
        fill.pos2_x, fill.pos2_y = fill.pos2_x + dx, fill.pos2_y + dy
        if motion.turned:
            fill.rotation = motion.stored(motion.direction(fill.rotation))
        if motion.flipped:
            self._flip_saved(fill, "v7_layer_id")

    def _move_vias(self, via, motion: Motion, result: Moved) -> None:
        via.x, via.y = motion.point(via.x, via.y)
        if motion.flipped:  # assumed as for pads: no Altium flip of a footprint via on record
            start, end = int(via.layer_start), int(via.layer_end)
            via.layer_start = self.layer_map.get(end, end)
            via.layer_end = self.layer_map.get(start, start)
            for top, bottom in _VIA_SIDES:
                a, b = getattr(via, top), getattr(via, bottom)
                setattr(via, top, b)
                setattr(via, bottom, a)
            for lanes in ("diameter_by_layer", "is_pad_removed"):
                old = list(getattr(via, lanes, None) or [])
                if len(old) >= 32:
                    new = old[:]
                    for k in range(1, 33):
                        new[self.layer_map.get(k, k) - 1] = old[k - 1]
                    setattr(via, lanes, new)

    def _move_vertices(self, vertices, motion: Motion, reverse: bool = False) -> None:
        """Move outline vertices; ``reverse`` the list on a flip (body outlines only)."""
        for v in vertices:
            if hasattr(v, "x_raw"):  # Regions6 vertex: binary64 internal units
                v.x_raw, v.y_raw = _point_raw(motion, v.x_raw, v.y_raw)
                continue
            v.x, v.y = motion.point(v.x, v.y)
            if getattr(v, "saved_x", None) is not None:
                v.saved_x, v.saved_y = float(v.x), float(v.y)
            if getattr(v, "is_round", False):
                v.center_x, v.center_y = motion.point(v.center_x, v.center_y)
                full = abs(math.fmod(v.end_angle - v.start_angle, 360.0)) < 1e-9
                if motion.turned and not full:  # full circles keep their angles, as arcs do
                    start, end = _turned_angles(motion, v.start_angle, v.end_angle)
                    v.start_angle, v.end_angle = _norm360(start), _norm360(end)
        if reverse and motion.flipped and len(vertices) > 2:
            _reverse(vertices)

    def _move_regions(self, region, motion: Motion, result: Moved) -> None:
        self._move_vertices(region.outline_vertices, motion)
        for hole in region.hole_vertices or []:
            self._move_vertices(hole, motion)
        if motion.flipped:
            token = self._flip_layer_token(region)
            if token:
                _patch_properties(region, {"V7_LAYER": token})

    def _move_shapebased_regions(self, region, motion: Motion, result: Moved) -> None:
        if not hasattr(region, "outline_vertices"):
            raise PoseError("a shape-based region of this kind cannot be moved yet")
        self._move_regions(region, motion, result)

    def _move_component_bodies(self, body, motion: Motion, result: Moved) -> None:
        self._move_vertices(body.outline, motion, reverse=True)
        for hole in body.holes or []:  # assumed like the outline: no Altium body with a cutout
            self._move_vertices(hole, motion, reverse=True)
        body.model_2d_x, body.model_2d_y = motion.point(body.model_2d_x, body.model_2d_y)
        values = {"MODEL.2D.X": mil_text(body.model_2d_x), "MODEL.2D.Y": mil_text(body.model_2d_y)}
        if motion.turned:
            if _component_body_uses_model_placement(body):  # extruded bodies keep ROTZ
                rotz = motion.stored(motion.model_z(body.model_3d_rotz), by_side=True)
                body.model_3d_rotz = round(rotz, 3)
                values["MODEL.3D.ROTZ"] = f"{body.model_3d_rotz:.3f}"
                self.bodies_turned = True
            body.texture_rotation = motion.stored(motion.texture(body.texture_rotation))
            values["TEXTUREROTATION"] = angle_text(body.texture_rotation)
        if motion.flipped:
            body.body_projection = 1 - int(body.body_projection)
            values["BODYPROJECTION"] = str(body.body_projection)
            token = self._flip_layer_token(body)
            if token:
                values["V7_LAYER"] = token
        _patch_properties(body, values)

    _move_shapebased_component_bodies = _move_component_bodies

    # after all poses --------------------------------------------------------------------------

    def finish(self) -> None:
        """Update the built-in component classes and the embedded model list."""
        self._update_classes()
        if self.bodies_turned:
            rebuild_models(self.doc)
        # a later run on the same session starts from what this run wrote
        self.start.clear()
        self.bodies_turned = False

    def _update_classes(self) -> None:
        """Top/Bottom Side and Inside/Outside Board Components, as Altium keeps them.

        Only a component's state after the whole run counts. A changed class lists its members
        in component order (every built-in class in the DA08 history does); its record keeps
        every other key in place. Untouched records keep their bytes.
        """
        drops: set[tuple[str, str]] = set()
        adds: set[tuple[str, str]] = set()
        names = [c.designator for c in self.doc.components]
        for index, (was_bottom, was_inside) in self.start.items():
            now = pose_of(self.doc.components[index])
            now_inside = self.inside(now.x, now.y)
            if now.bottom != was_bottom:
                drops.add((CLASS_SIDE[was_bottom], names[index]))
                adds.add((CLASS_SIDE[now.bottom], names[index]))
            if now_inside != was_inside:
                drops.add((CLASS_BOARD[was_inside], names[index]))
                adds.add((CLASS_BOARD[now_inside], names[index]))
        if not adds:
            return
        order = {}
        for i, name in enumerate(names):
            order.setdefault(name, i)
        builder = self.doc._authoring_builder
        records, chunks, changed = [], [], False
        for record in builder.classes_data.records:
            gone = {m for (name, m) in drops if name == record.name}
            new = {m for (name, m) in adds if name == record.name}
            members = [m for m in record.members if m not in gone]
            members += sorted(new - set(members), key=lambda m: order.get(m, len(order)))
            if members != list(record.members):
                members.sort(key=lambda m: order.get(m, len(order)))
                record = copy.copy(record)
                record.members = members
                record.member_count = len(members)
                chunk = _class_chunk(record, members)
                if getattr(record, "_source_payload", None) is not None:
                    record._source_payload = chunk[4:-1]  # a later update starts from these
                chunks.append(chunk)
                changed = True
            else:
                chunks.append(_class_chunk(record, None))
            records.append(record)
        if changed:
            builder.classes_data = KeptClassesData(records=tuple(records), chunks=tuple(chunks))


@dataclass(frozen=True)
class KeptClassesData(PcbDocClassesData):
    """Classes6/Data written from saved record bytes (altium-monkey re-encodes every record)."""

    chunks: tuple[bytes, ...] = ()

    def build_stream(self) -> bytes:
        return b"".join(self.chunks)


def _class_chunk(record, members: list[str] | None) -> bytes:
    """A Classes6 record with its length; new members replace the old ones in place."""
    source = getattr(record, "_source_payload", None)
    if source is None:
        return PcbDocClassesData(records=(record,)).build_stream()
    if members is not None:
        pairs = [p for p in source.split(b"|")]
        is_member = [bool(re.fullmatch(rb"M\d+=.*", p, re.S)) for p in pairs]
        at = (
            is_member.index(True)
            if any(is_member)
            else next((k for k, p in enumerate(pairs) if p.startswith(b"SELECTED=")), len(pairs))
        )
        kept = [p for p, m in zip(pairs, is_member, strict=True) if not m]
        at -= sum(is_member[:at])
        new = [b"M%d=" % k + encode_pcb_ansi(m) for k, m in enumerate(members)]
        pairs = kept[:at] + new + kept[at:]
        pairs = [
            b"MEMBERCOUNT=%d" % len(members) if p.startswith(b"MEMBERCOUNT=") else p for p in pairs
        ]
        source = b"|".join(pairs)
    payload = source + b"\x00"  # every Classes6 record in the DA08 boards ends with NUL
    return struct.pack("<I", len(payload)) + payload


def _turned_angles(motion: Motion, start: float, end: float) -> tuple[float, float]:
    """Start and end of an arc at the new pose, unreduced; a mirror runs from the old end."""
    a, b = motion.raw_direction(start), motion.raw_direction(end)
    return (b, a) if motion.flipped else (a, b)


def _norm0(angle: float) -> float:
    """[0, 360): an arc's start angle as Altium stores it (not ``%``: -1e-17 % 360 is 360)."""
    a = math.fmod(angle, 360.0)
    if a < 0:
        a += 360.0
    if a >= 360.0:
        a -= 360.0
    return a


def _norm360(angle: float) -> float:
    """(0, 360]: an arc's end angle and both angles of a round region vertex; 0 is 360."""
    a = _norm0(angle)
    return 360.0 if a == 0.0 else a


def _point_raw(motion: Motion, x: float, y: float) -> tuple[float, float]:
    """A Regions6 vertex (binary64 internal units) at the new pose."""
    if not motion.turned:
        return x + motion.after.x - motion.before.x, y + motion.after.y - motion.before.y
    fx, fy = motion.point_float(x, y)
    if float(x).is_integer() and float(y).is_integer():
        return float(round_iu(fx)), float(round_iu(fy))
    return fx, fy


_VIA_SIDES = (
    ("is_tent_top", "is_tent_bottom"),
    ("is_test_fab_top", "is_test_fab_bottom"),
    ("is_assy_testpoint_top", "is_assy_testpoint_bottom"),
    ("soldermask_expansion_front", "soldermask_expansion_back"),
    ("_has_soldermask_expansion_front", "_has_soldermask_expansion_back"),
)
_ARC_FIELDS = ("_is_round_raw", "center_x", "center_y", "radius", "start_angle", "end_angle")


def _xy(v) -> tuple[float, float]:
    return (v.x_raw, v.y_raw) if hasattr(v, "x_raw") else (v.x, v.y)


def _reverse(vertices: list) -> None:
    """Reverse a body outline after a mirror, as Altium does; a closed list stays closed.

    Region outlines keep their order (PowerSupply ~(21)->~(22), logo N1). A round vertex holds
    the arc of the segment to the next vertex, so after the reversal each vertex takes the arc
    data of the vertex that now follows it (assumed: no flipped body with arcs is on record).
    """
    closed = _xy(vertices[0]) == _xy(vertices[-1])
    body = vertices[:-1] if closed else vertices[:]
    body.reverse()
    if hasattr(body[0], "_is_round_raw"):
        arcs = [tuple(getattr(v, f) for f in _ARC_FIELDS) for v in body]
        for k, v in enumerate(body):
            for f, value in zip(_ARC_FIELDS, arcs[(k + 1) % len(body)], strict=True):
                setattr(v, f, value)
    vertices[:] = [*body, copy.copy(body[0])] if closed else body


def _body_keys(body, motion: Motion) -> list[str]:
    """The property keys a motion rewrites in a body's text."""
    keys = ["MODEL.2D.X", "MODEL.2D.Y"]
    if motion.turned:
        keys.append("TEXTUREROTATION")
        if _component_body_uses_model_placement(body):
            keys.append("MODEL.3D.ROTZ")
    if motion.flipped:
        keys.append("BODYPROJECTION")
        if body.v7_layer:
            keys.append("V7_LAYER")
    return keys


def _raw_attr(primitive) -> str:
    return (
        "_raw_properties_bytes"
        if hasattr(primitive, "_raw_properties_bytes")
        else "_properties_raw"
    )


def _has_key(raw: bytes, key: str) -> bool:
    return re.search(rb"(^|\|)" + re.escape(key.encode()) + rb"=", raw) is not None


def _require(primitive, keys: list[str]) -> None:
    raw = getattr(primitive, _raw_attr(primitive), None)
    missing = [k for k in keys if raw is None or not _has_key(raw, k)]
    if missing:
        kind = type(primitive).__name__.removeprefix("AltiumPcb")
        raise PoseError(f"{kind} without {', '.join(missing)} in its properties")


def _patch_properties(primitive, values: dict[str, str]) -> None:
    """Rewrite single keys of a body's or region's property text; every other byte stays."""
    attr = _raw_attr(primitive)
    raw = getattr(primitive, attr)
    for key, value in values.items():
        pattern = re.compile(rb"(^|\|)" + re.escape(key.encode()) + rb"=[^|\x00]*")
        raw, found = pattern.subn(
            lambda m, k=key, v=value: m.group(1) + k.encode() + b"=" + v.encode(), raw, count=1
        )
        if not found:  # check() makes sure this does not happen half-way
            raise PoseError(f"no {key} in the properties")
        primitive.properties[key] = value
    setattr(primitive, attr, raw)
    if attr == "_properties_raw" and hasattr(primitive, "_properties_field_signature"):
        primitive._properties_raw_signature = primitive._properties_field_signature()


def rebuild_models(doc: am.AltiumPcbDoc) -> bool:
    """Models/Data as Altium keeps it: one entry per (id, ROTX, ROTY, ROTZ, DZ) of an embedded
    model body, in the order of first use in ComponentBodies6; unused entries are dropped
    (493 of 493 DA08 states). Altium also re-orders ComponentBodies6 when parts move, by a rule
    the history does not show, so after a move the order can differ from Altium's; the set is
    the same. Never altium-monkey's add_embedded_model: it keeps one entry per model id.
    """
    builder = doc._authoring_builder
    specs = list(builder._embedded_models)
    payload = {str(s.model.id).upper(): s.embedded_payload for s in specs}
    prototype = {str(s.model.id).upper(): s.model for s in specs}

    def key_of(model_id, rotx, roty, rotz, dz):  # rounded: ROTZ is written with 3 decimals
        return str(model_id).upper(), *(round(float(v), 6) for v in (rotx, roty, rotz, dz))

    old = {
        key_of(
            s.model.id, s.model.rotation_x, s.model.rotation_y, s.model.rotation_z, s.model.z_offset
        ): s
        for s in specs
    }
    new: dict[tuple, PcbDocEmbeddedModelSpec] = {}
    for body in doc.component_bodies:
        model_id = str(body.model_id).upper()
        if model_id not in payload:
            continue
        key = key_of(
            model_id, body.model_3d_rotx, body.model_3d_roty, body.model_3d_rotz, body.model_3d_dz
        )
        if key in new:
            continue
        if key in old:
            new[key] = old[key]
        else:
            model = copy.deepcopy(prototype[model_id])
            model.rotation_x, model.rotation_y, model.rotation_z, model.z_offset = key[1:]
            new[key] = PcbDocEmbeddedModelSpec(model=model, embedded_payload=payload[model_id])
    if list(new) == list(old):
        return False
    builder._embedded_models = list(new.values())
    builder.models = [s.model for s in new.values()]
    builder._models_dirty = True
    doc._mirror_authoring_builder_state()
    return True

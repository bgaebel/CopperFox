"""Drill files as Gerber X2, the way Altium's Gerber X2 output writes them.

altium-monkey writes drill data only as Excellon; Altium's Gerber X2 set holds two Gerber files
instead (measured on three boards' zips, ``planning/research/m2.md``):

- ``…_PTH_Drill.gbr`` with ``%TF.FileFunction,Plated,1,<n>,PTH,Drill*%`` and
  ``…_NPTH_Drill.gbr`` with ``NonPlated,1,<n>,NPTH,Drill``, n = number of copper layers;
- one flash per hole: a circle aperture of the drill size, a slot as an obround aperture of
  drill size by slot length in its final orientation;
- aperture functions ``ComponentDrill`` (pad of a component), ``ViaDrill,NotFilled`` (via) and
  ``OtherDrill,Pad Free-<pin> (<x>mm,<y>mm)`` (a free pad, one aperture each);
- coordinates relative to the board origin, like the other files of the set.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

NM_PER_MM = 1_000_000


def _given(value: object) -> object | None:
    """None for msgspec's UNSET (altium-monkey's view leaves unset fields UNSET)."""
    return None if type(value).__name__ == "UnsetType" else value


def mm_text(nm: float) -> str:
    """A length in mm as Altium labels free pads: up to 4 decimals, no trailing zeros."""
    text = f"{nm / NM_PER_MM:.4f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


@dataclass(frozen=True)
class Flash:
    """One hole: its aperture (function, shape) and its centre in nm relative to the origin."""

    function: str
    shape: tuple  # ("C", diameter) or ("O", width, height), all in nm
    x: float
    y: float


@dataclass
class DrillSet:
    """The flashes of both files and what cfx could not write."""

    plated: list[Flash] = field(default_factory=list)
    non_plated: list[Flash] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _transform(placement: object, x: float, y: float) -> tuple[float, float]:
    """Apply a copy's or a pad's affine placement (none: unchanged)."""
    p = _given(placement)
    if p is None:
        return x, y
    return p.a * x + p.c * y + p.tx, p.b * x + p.d * y + p.ty


def collect(view: object) -> DrillSet:
    """The holes of the board's view (altium-monkey ``FabView``) as flashes per file."""
    result = DrillSet()
    origin = view.board().origin
    owners = {o.id: o for o in view.owners()}
    pairs = view.drill_pairs()
    if len(pairs) != 1 or pairs[0].kind != "regular":
        spans = ", ".join(f"{p.kind} {'-'.join(p.span)}" for p in pairs) or "none"
        result.errors.append(f"drill pairs other than one Top-Bottom pair ({spans})")
    for hole in view.holes():
        if _given(hole.backdrills) or _given(hole.cavity):
            result.errors.append(f"{hole.id}: backdrill or cavity (not written)")
            continue
        flash = _flash(hole, owners.get(hole.source), origin)
        if isinstance(flash, str):
            result.errors.append(flash)
        elif hole.plated:
            result.plated.append(flash)
        else:
            result.non_plated.append(flash)
    return result


def _flash(hole: object, owner: object | None, origin: object) -> Flash | str:
    """The flash of one hole, or why it cannot be written."""
    drill = hole.drill
    if drill.form == "round":
        centre = hole.shape.center
        x, y = _transform(hole.placement, centre.x, centre.y)
        shape: tuple = ("C", drill.tool)
    elif drill.form == "slot" and _given(drill.rout):
        (x1, y1), (x2, y2) = ((p.x, p.y) for p in drill.rout)
        x, y = (x1 + x2) / 2, (y1 + y2) / 2
        length = hole.shape.length
        if x1 == x2:
            shape = ("O", drill.tool, length)
        elif y1 == y2:
            shape = ("O", length, drill.tool)
        else:
            return f"{hole.id}: slanted slot (not written)"
    else:
        return f"{hole.id}: drill form {drill.form} (not written)"
    if hole.role == "via":
        function = "ViaDrill,NotFilled"
    elif owner is not None and _given(owner.component) is None:
        px, py = _transform(owner.placement, 0, 0)
        function = (
            f"OtherDrill,Pad Free-{owner.pin} "
            f"({mm_text(px - origin.x)}mm,{mm_text(py - origin.y)}mm)"
        )
    else:
        function = "ComponentDrill"
    return Flash(function, shape, x - origin.x, y - origin.y)


def _number(nm: float, decimals: int) -> str:
    """A coordinate in the 4.<decimals> mm format, leading zeros omitted."""
    return str(round(nm / 10 ** (6 - decimals)))


def _size(nm: float) -> str:
    return f"{nm / NM_PER_MM:.5f}"


def gerber(flashes: Iterable[Flash], header: list[str], decimals: int) -> list[str]:
    """The lines of one drill file after its header (without ``%TF.MD5`` and ``M02``)."""
    flashes = list(flashes)
    lines = [*header, "G01*", "G75*"]
    codes: dict[tuple[str, tuple], int] = {}
    order = ("ComponentDrill", "ViaDrill", "OtherDrill")
    keys = sorted(
        {(f.function, f.shape) for f in flashes},
        key=lambda k: (order.index(k[0].split(",")[0]), k[0], k[1]),
    )
    current = None
    for function, shape in keys:
        if function != current:
            lines.append(f"%TA.AperFunction,{function}*%")
            current = function
        code = 10 + len(codes)
        codes[(function, shape)] = code
        size = "X".join(_size(v) for v in shape[1:])
        lines.append(f"%ADD{code}{shape[0]},{size}*%")
    if keys:
        lines.append("%TD*%")
    for key in keys:
        lines.append(f"D{codes[key]}*")
        for f in flashes:
            if (f.function, f.shape) == key:
                lines.append(f"X{_number(f.x, decimals)}Y{_number(f.y, decimals)}D03*")
    return lines

"""STEP models for 3D bodies: check that a file can be read and size the body as Altium does.

Altium sizes a 3D body from the solids of the STEP model: the projection outline is the
axis-aligned box of the rotated solids, the standoff its lowest and the overall height its
highest point. Free curves in the file (sketch wires some vendors leave in) do not count.
This matches all 19 bodies Altium made from the template's modul jobs to 0.0001 mil
(``planning/research/m1a.md``). altium-monkey's own estimate includes the free curves and
comes out up to 16 mil wider per side for such models, so OpenCascade (the optional ``step``
extra) is used when it is installed; without it altium-monkey's estimate is the fallback.
"""

from __future__ import annotations

import math
import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

MM_PER_MIL = 0.0254
STEP_MAGIC = b"ISO-10303-21"


class StepError(ValueError):
    """The file is not a STEP model that can be read."""


@dataclass(frozen=True)
class StepBounds:
    """Placed body extents in mils: projection (left, bottom, right, top), lowest, highest z."""

    bounds_mils: tuple[float, float, float, float]
    min_z_mils: float
    max_z_mils: float


def check_header(data: bytes) -> None:
    """Refuse bytes that do not start like a STEP file (ISO 10303-21)."""
    if not data.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(STEP_MAGIC):
        raise StepError("not a STEP file (no ISO-10303-21 header)")


def opencascade_available() -> bool:
    """True when OpenCascade (cadquery-ocp) can be imported."""
    try:
        import OCP.STEPControl  # noqa: F401
    except ImportError:
        return False
    return True


@contextmanager
def _quiet_stdout():
    """OpenCascade prints transfer messages straight to file descriptor 1; hide them."""
    sys.stdout.flush()
    try:
        saved = os.dup(1)
    except OSError:  # no real stdout (e.g. captured in tests)
        yield
        return
    try:
        with open(os.devnull, "w") as null:
            os.dup2(null.fileno(), 1)
            yield
    finally:
        sys.stdout.flush()
        os.dup2(saved, 1)
        os.close(saved)


@lru_cache(maxsize=32)
def _solids(path: str, mtime_ns: int, size: int):
    """The solids of a STEP file as one compound (all shapes if it has no solid)."""
    from OCP.BRep import BRep_Builder
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS_Compound

    reader = STEPControl_Reader()
    with _quiet_stdout():
        status = reader.ReadFile(path)
        if status != IFSelect_RetDone:
            raise StepError("OpenCascade could not read the file")
        reader.TransferRoots()
        shape = reader.OneShape()
    if shape is None or shape.IsNull():
        raise StepError("the file holds no shape")
    builder = BRep_Builder()
    compound = TopoDS_Compound()
    builder.MakeCompound(compound)
    count = 0
    explorer = TopExp_Explorer(shape, TopAbs_SOLID)
    while explorer.More():
        builder.Add(compound, explorer.Current())
        count += 1
        explorer.Next()
    return compound if count else shape


def body_bounds(
    path: Path,
    rotation_degrees: tuple[float, float, float],
    location_mils: tuple[float, float],
    z_offset_mils: float,
) -> StepBounds:
    """Extents of a STEP model rotated about X, then Y, then Z and then moved, as Altium places it.

    Raises StepError when the file cannot be read.
    """
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf

    stat = path.stat()
    shape = _solids(str(path), stat.st_mtime_ns, stat.st_size)
    transform = gp_Trsf()
    for angle, axis in zip(rotation_degrees, ((1, 0, 0), (0, 1, 0), (0, 0, 1)), strict=True):
        if angle:
            step = gp_Trsf()
            step.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(*axis)), math.radians(angle))
            transform = step.Multiplied(transform)
    placed = BRepBuilderAPI_Transform(shape, transform, True).Shape()
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(placed, box, False, False)
    if box.IsVoid():
        raise StepError("the model has no extent")
    low, high = box.CornerMin(), box.CornerMax()
    x, y = location_mils
    return StepBounds(
        (
            low.X() / MM_PER_MIL + x,
            low.Y() / MM_PER_MIL + y,
            high.X() / MM_PER_MIL + x,
            high.Y() / MM_PER_MIL + y,
        ),
        low.Z() / MM_PER_MIL + z_offset_mils,
        high.Z() / MM_PER_MIL + z_offset_mils,
    )


def fallback_bounds(
    data: bytes,
    name: str,
    rotation_degrees: tuple[float, float, float],
    location_mils: tuple[float, float],
    z_offset_mils: float,
) -> StepBounds:
    """altium-monkey's estimate (wn-geometer; includes free curves). Raises StepError."""
    from altium_monkey.altium_pcb_step_bounds import compute_step_model_bounds_mils

    try:
        result = compute_step_model_bounds_mils(
            data,
            filename_hint=name,
            rotation_x_degrees=rotation_degrees[0],
            rotation_y_degrees=rotation_degrees[1],
            rotation_z_degrees=rotation_degrees[2],
            location_mils=location_mils,
            z_offset_mils=z_offset_mils,
        )
    except Exception as exc:
        raise StepError(f"could not be read ({exc})") from exc
    return StepBounds(tuple(result.bounds_mils), result.min_z_mils, result.max_z_mils)

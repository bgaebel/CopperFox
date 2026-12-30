"""Where Altium's films differ from altium-monkey 2026.11.26's drawing of the same board.

Found on the DA08_AnalogBoard panel (planning/research/m2.md, step 5), by comparing films:

* L17: with ``DESIGNATORDISPLAYMODE=1`` in Board6 a multi-channel board draws the logical
  designator (``U200``), not the physical one (``U200_IS6``).
* L19: a Simple pad may carry leftover surface rows (paste, solder) with a shape but no size.
  Altium ignores them; altium-monkey takes the paste row's zero size for a pad on a solder
  mask layer and draws no opening.
* L20: a dimension's lines and arrows also draw on solder mask and paste films, and its number
  has the decimal separator of the Windows regional settings.
* L16: on a panel's plane film the child board's split lines, cutouts and pullback stay free of
  the panel's own plane copper.

``prepare`` corrects a loaded document in memory (never saved). ``altium_drawing`` applies the
same to child boards while altium-monkey loads them and patches the dimension drawing.
``clear_child_boards`` keeps the panel's plane copper out of its child boards.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from shapely.geometry import Polygon
from shapely.ops import unary_union

from copperfox.fab.strings import resolve_layer_ids

CHECKED_VERSION = "2026.11.26"
LOGICAL_DESIGNATORS = "1"  # Board6 DESIGNATORDISPLAYMODE; "0" draws the physical ones
SIMPLE_PAD = 0  # pad_mode
SURFACE_ROW = 0x0103  # flags of a pad's paste and solder rows
PLANE_LAYER_ID = 0x01010000  # V9 stack layer id of Internal Plane n is this plus n
DEFAULT_PULLBACK_MILS = 20.0  # Altium's pullback of a new plane
NM_PER_MIL = 25_400.0


@dataclass
class Drawing:
    """What the corrections did: child documents by file hash, notes and errors."""

    children: dict[str, object] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def logical_designators(pcbdoc: object) -> int:
    """Put the logical designators into the texts if the board displays them; returns how many."""
    record = pcbdoc.board.raw_record if pcbdoc.board is not None else None
    if str((record or {}).get("DESIGNATORDISPLAYMODE", "")).strip() != LOGICAL_DESIGNATORS:
        return 0
    changed = 0
    for text in pcbdoc.texts:
        index = text.component_index
        if index is None or not 0 <= index < len(pcbdoc.components):
            continue
        component = pcbdoc.components[index]
        source = (component.raw_record or {}).get("SOURCEDESIGNATOR")
        if not source or source == component.designator:
            continue
        shown = text.text_content or ""
        if shown.lower() == ".designator" or (text.is_designator and shown == component.designator):
            text.text_content = source
            changed += 1
    return changed


def drop_empty_rows(pcbdoc: object) -> int:
    """Drop the surface rows without a size from Simple pads; returns how many pads had some."""
    changed = 0
    for pad in pcbdoc.pads:
        rows = pad.full_stack_layer_entries
        if pad.pad_mode != SIMPLE_PAD or not rows:
            continue
        kept = [r for r in rows if not (r[1] == SURFACE_ROW and r[3] == 0 and r[4] == 0)]
        if len(kept) != len(rows):
            pad.full_stack_layer_entries = kept
            changed += 1
    return changed


def prepare(pcbdoc: object, name: str) -> list[str]:
    """Correct a loaded document in memory; returns notes, each starting with ``name``."""
    notes = resolve_layer_ids(pcbdoc)
    if count := logical_designators(pcbdoc):
        notes.append(f"{count} texts draw the logical designator (DESIGNATORDISPLAYMODE=1)")
    if count := drop_empty_rows(pcbdoc):
        notes.append(f"{count} Simple pads: paste and solder rows without a size ignored")
    return [f"{name}: {note}" for note in notes]


def _internals() -> tuple[object, object, object] | None:
    """altium-monkey's embedded board, dimension and view modules, if they are as checked."""
    try:
        from altium_monkey.fab.view import dimensions, embedded_boards, pcb_fab_view
    except ImportError:
        return None
    view = getattr(pcb_fab_view, "PcbFabView", None)
    needed = (
        hasattr(embedded_boards, "AltiumPcbDoc")
        and callable(getattr(dimensions, "_fixed", None))
        and callable(getattr(view, "_indexed_direct_aperture_sources", None))
        and callable(getattr(view, "_drawn_dimensions", None))
        and hasattr(pcb_fab_view, "_DirectApertureCandidate")
        and callable(getattr(pcb_fab_view, "_candidate_layer_scope", None))
    )
    return (embedded_boards, dimensions, pcb_fab_view) if needed else None


@contextmanager
def altium_drawing(pcbdoc: object, decimal: str) -> Iterator[Drawing]:
    """While active, altium-monkey draws child boards and dimensions as Altium does."""
    report = Drawing()
    found = _internals()
    if found is None:
        if pcbdoc.embedded_boards or pcbdoc.dimensions:
            report.errors.append(
                "embedded boards or dimensions: cannot draw them as Altium does with this "
                f"altium-monkey (checked with {CHECKED_VERSION}) (L16, L17, L19, L20)"
            )
        yield report
        return
    eb, dimensions, pfv = found
    document_class, fixed = eb.AltiumPcbDoc, dimensions._fixed
    aperture_sources = pfv.PcbFabView._indexed_direct_aperture_sources

    class ChildDocument:
        """Loads a child board and corrects it like the board itself."""

        @staticmethod
        def from_file(path: Path) -> object:
            document = document_class.from_file(path)
            digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
            if digest not in report.children:
                report.notes.extend(prepare(document, Path(path).name))
            else:
                prepare(document, Path(path).name)
            report.children[digest] = document
            return document

    def fixed_local(value: float, precision: int) -> str:
        return fixed(value, precision).replace(".", decimal)

    def with_dimensions(view: object, layer_ref: object) -> tuple[object, ...]:
        """The mask or paste film's sources, and the lines of the dimensions on it."""
        rows = list(aperture_sources(view, layer_ref))
        number = {name: len(getattr(view._pcbdoc, name)) for name in ("tracks", "arcs")}
        order = sum(len(items) for items in (view._direct_aperture_sources or {}).values())
        for _, graphics in view._drawn_dimensions().drawn:
            for name in number:
                for item in getattr(graphics, name):
                    ref, scope = pfv._candidate_layer_scope(name, item, view._layer_scopes)
                    if ref == layer_ref:
                        rows.append(
                            pfv._DirectApertureCandidate(name, number[name], order, item, scope)
                        )
                    number[name] += 1
                    order += 1
        return tuple(rows)

    eb.AltiumPcbDoc = ChildDocument
    dimensions._fixed = fixed_local
    pfv.PcbFabView._indexed_direct_aperture_sources = with_dimensions
    try:
        yield report
    finally:
        eb.AltiumPcbDoc = document_class
        dimensions._fixed = fixed
        pfv.PcbFabView._indexed_direct_aperture_sources = aperture_sources


def plane_pullback(record: dict[str, object], number: int) -> float:
    """The pullback of Internal Plane ``number`` in mils, from Board6."""
    text = ""
    for key, value in record.items():
        match = re.fullmatch(r"V9_STACK_LAYER(\d+)_LAYERID", str(key))
        if match and str(value).strip() == str(PLANE_LAYER_ID + number):
            text = str(record.get(f"V9_STACK_LAYER{match[1]}_PULLBACKDISTANCE", ""))
    text = text or str(record.get(f"PLANE{number}PULLBACK", ""))
    match = re.fullmatch(r"\s*([\d.]+)\s*mil\s*", text)
    return float(match[1]) if match else DEFAULT_PULLBACK_MILS


def child_area(rings: list[list[tuple[float, float]]], pullback: float) -> Polygon:
    """The area of a child board without the panel's plane copper: the outline (first ring) and
    the cutouts, filled, and the pullback stroked along the outline.

    Altium strokes no pullback around a cutout on the panel's side (AnalogBoard panel).
    """
    outline = Polygon(rings[0])
    parts = [Polygon(ring).buffer(0) for ring in rings]
    return unary_union([*parts, outline.exterior.buffer(pullback, quad_segs=32)])


def _copper(view: object) -> list[object]:
    """A board's copper layers, top to bottom."""
    layers = [la for la in view.layers() if la.role == "conductor"]
    return sorted(layers, key=lambda la: la.copper_index)


def clear_child_boards(pcbdoc: object, view: object, report: Drawing) -> None:
    """Add, in memory, a region over each child board to the panel's plane layers.

    A region on a plane layer is free of copper; altium-monkey then draws the child's own plane
    copper into it. ``view`` is the panel's view, made while ``altium_drawing`` is active.
    """
    panel = _copper(view)
    if not any(la.key.startswith("PLANE") for la in panel):
        return
    for repeat in view.repeats():
        child = view.child(repeat.step)
        identity = child.board().file
        document = report.children.get(identity.sha256)
        layers = _copper(child)
        if document is None or len(layers) != len(panel):
            report.errors.append(
                f"{identity.file_name}: cannot match its planes with the panel's (L16)"
            )
            continue
        place = repeat.placement
        if place.a * place.d - place.b * place.c < 0:  # a flipped copy
            layers = layers[::-1]
        profile = child.profile()
        rings = [
            [
                (
                    (place.a * x + place.b * y + place.tx) / NM_PER_MIL,
                    (place.c * x + place.d * y + place.ty) / NM_PER_MIL,
                )
                for x, y in ring_points(ring)
            ]
            for ring in (profile.outer, *(cutout.ring for cutout in profile.cutouts))
        ]
        for mine, theirs in zip(panel, layers, strict=True):
            if not (mine.key.startswith("PLANE") and theirs.key.startswith("PLANE")):
                continue
            pullback = plane_pullback(document.board.raw_record, int(theirs.key[5:]))
            area = child_area(rings, pullback)
            for part in getattr(area, "geoms", [area]):
                pcbdoc.add_region(
                    outline_points_mils=list(part.exterior.coords[:-1]), layer=mine.key
                )


def ring_points(ring: object) -> list[tuple[float, float]]:
    """A ring of altium-monkey's view as points, arcs flattened to within 10 nm."""
    from altium_monkey.fab.geometry.planar_offset import _flatten_ring

    return _flatten_ring(ring, 10.0)

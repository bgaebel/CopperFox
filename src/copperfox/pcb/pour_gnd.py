"""``cfx pcb pour-gnd`` and ``cfx pcb repour``: orchestration of the pour (E24).

``run_pour_gnd`` replaces the template's ``GndFlaechen.pas``: one polygon ``<NET>_TOP``,
``<NET>_MID1`` …, ``<NET>_BOTTOM`` per signal layer of the stack (inner layers numbered in
stack order, plane layers skipped), each deleted and created anew with the script's
definition, then poured. ``run_repour`` pours existing polygons again without changing their
definition (Altium's Repour); only COPPERINVALIDATE is cleared.

Both work on an opened :class:`~copperfox.io.pcb.PcbSession` in memory and write nothing; the
command saves the session afterwards. Every refusal is raised as :class:`PourInputError`
before or during the run (the session is then discarded, nothing is written). The pieces come
from ``copperfox.pcb.pour.engine``, the records from ``copperfox.io.pour_records`` and the
connectivity report from ``copperfox.pcb.pour.connectivity``.

Coordinates are internal units (IU, 1/10000 mil); layers are legacy layer ids (TOP 1,
MID1..MID30 2..31, BOTTOM 32).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from copperfox.io.pcb import PcbSession
from copperfox.io.pour_records import PolygonInfo, PourRecords, PourRecordsRefusal
from copperfox.pcb.pour.connectivity import analyse, report_lines
from copperfox.pcb.pour.engine import PolygonSpec, PourError, PourResult, pour
from copperfox.pcb.pour.rules import PourRules, RuleError

MM2_PER_IU2 = (0.0254 / 10000) ** 2
DEFAULT_MIN_PIECE_AREA = 2.5e11  # IU^2 (2500 mil^2, the script's island threshold)
DERIVED_DATA_LINE = (
    "connections (Connections6) and net lengths are not rewritten; Altium recalculates them "
    "when it opens the file"
)


class PourInputError(Exception):
    """The board or the request is refused before anything is written (exit code 2)."""


@dataclass
class StackLayer:
    """One copper layer of the stack as the pour commands name it."""

    layer: int  # legacy layer id
    name: str  # display name in the stack (e.g. "Top Layer")
    short: str  # TOP, MID1 …, BOTTOM (signal layers in stack order); "" for planes
    plane: bool = False


@dataclass
class PourOutcome:
    """What a pour command did: log lines and counts."""

    log: list[str] = field(default_factory=list)
    polygons: int = 0  # polygons poured
    replaced: int = 0  # polygons deleted (pour-gnd)
    pieces: int = 0
    skipped: int = 0  # polygons left out (repour: split planes, hatched)
    open_connections: dict[str, int] = field(default_factory=dict)  # per poured net
    empty: list[str] = field(default_factory=list)  # polygons poured without any copper

    def summary(self) -> str:
        """One line for the console."""
        text = f"{self.polygons} polygon(s) poured, {plural(self.pieces, 'piece')}"
        if self.replaced:
            text += f", {self.replaced} old polygon(s) replaced"
        if self.skipped:
            text += f", {self.skipped} skipped"
        opens = sum(self.open_connections.values())
        text += f", {opens} open connection(s)"
        if self.empty:
            text += f"; warning: no copper in {', '.join(self.empty)}"
        return text


# layers ---------------------------------------------------------------------------------------


def stack_layers(doc) -> list[StackLayer]:
    """Copper layers of the stack in stack order: signal layers named, planes flagged."""
    found: list[tuple[int, int, str, bool]] = []
    for item in doc.layers().layers:
        legacy = item.ref.legacy_layer
        if legacy is None:
            continue
        lid = int(legacy)
        kind = str(getattr(item.kind, "value", item.kind))
        if kind == "copper" and 1 <= lid <= 32:
            found.append((int(item.order), lid, str(item.name), False))
        elif kind == "plane":
            found.append((int(item.order), lid, str(item.name), True))
    found.sort()
    result: list[StackLayer] = []
    inner = 0
    for _, lid, name, plane in found:
        if plane:
            result.append(StackLayer(lid, name, "", plane=True))
            continue
        if lid == 1:
            short = "TOP"
        elif lid == 32:
            short = "BOTTOM"
        else:
            inner += 1
            short = f"MID{inner}"
        result.append(StackLayer(lid, name, short))
    return result


def select_layers(stack: list[StackLayer], wanted: list[str] | None) -> list[StackLayer]:
    """The signal layers to pour: all, or those named (TOP/MID1/BOTTOM or the layer name).

    Names are case-insensitive; a list entry may hold several names separated by commas.
    Raises PourInputError for an unknown name or a plane layer.
    """
    signal = [s for s in stack if not s.plane]
    if not wanted:
        return signal
    names = [n.strip() for entry in wanted for n in entry.split(",") if n.strip()]
    if not names:
        raise PourInputError("--layers names no layer")
    chosen: list[StackLayer] = []
    for name in names:
        key = name.casefold()
        match = next((s for s in signal if s.short.casefold() == key), None)
        match = match or next((s for s in signal if s.name.casefold() == key), None)
        if match is None:
            plane = next((s for s in stack if s.plane and s.name.casefold() == key), None)
            if plane is not None:
                raise PourInputError(
                    f"--layers: {plane.name} is a plane layer; planes are not poured"
                )
            known = ", ".join(f"{s.short} ({s.name})" for s in signal)
            raise PourInputError(f"--layers: no signal layer {name!r} (layers: {known})")
        if match not in chosen:
            chosen.append(match)
    return [s for s in signal if s in chosen]  # stack order, as the script poured


def layer_display(doc, layer: int) -> str:
    """Display name of a legacy copper layer (or ``layer N``)."""
    for item in stack_layers(doc):
        if item.layer == layer:
            return item.name
    return f"layer {layer}"


# log lines ------------------------------------------------------------------------------------


def plural(count: int, noun: str) -> str:
    """``1 piece``, ``2 pieces``: a count with its noun in singular or plural."""
    return f"{count} {noun}" + ("" if count == 1 else "s")


def _mm2(area: float) -> str:
    """An area in IU^2 as mm^2 text."""
    return f"{area * MM2_PER_IU2:.2f}"


def polygon_line(name: str, layer_name: str, action: str, result: PourResult) -> str:
    """The log line of one poured polygon."""
    area = sum(p.area for p in result.pieces)
    return (
        f"{name} ({layer_name}): {action}; {plural(len(result.pieces), 'piece')}, "
        f"{_mm2(area)} mm2; removed {plural(result.islands_removed, 'island')} "
        f"({_mm2(result.island_area)} mm2), {plural(result.dead_removed, 'dead piece')} "
        f"({_mm2(result.dead_area)} mm2)"
    )


def replaced_text(count: int) -> str:
    """``replaced N polygon(s)``, or ``new polygon`` when none was there."""
    if count == 0:
        return "new polygon"
    return f"replaced {plural(count, 'polygon')}"


def _connectivity(session: PcbSession, nets: dict[int, float], outcome: PourOutcome) -> None:
    """Connectivity report lines of each poured net (saved pour copper = the new pieces)."""
    for net_index, min_area in sorted(nets.items()):
        result = analyse(session, net_index)
        outcome.open_connections[result.net] = result.open_connections
        outcome.log.extend(report_lines(result, min_area))


def _rules(session: PcbSession) -> PourRules:
    """The board's rules for the pour; refused (PourInputError) if they cannot be read."""
    try:
        return PourRules.from_doc(session.doc)
    except RuleError as exc:
        raise PourInputError(f"design rules: {exc}") from exc


def _pour(session: PcbSession, spec: PolygonSpec, rules: PourRules, extra=None) -> PourResult:
    """Pour one polygon; rule and pour problems become PourInputError (nothing is written)."""
    try:
        return pour(session.doc, spec, rules, extra_obstacles=extra)
    except RuleError as exc:
        raise PourInputError(f"{spec.name}: design rules: {exc}") from exc
    except PourError as exc:
        raise PourInputError(str(exc)) from exc


def _net_index(session: PcbSession, net_name: str) -> int:
    """Index of a net in Nets6; PourInputError if the board has no such net."""
    for i, net in enumerate(session.doc.nets):
        if str(net.name) == net_name:
            return i
    folded = net_name.casefold()
    for i, net in enumerate(session.doc.nets):
        if str(net.name).casefold() == folded:
            return i
    raise PourInputError(f"net {net_name} not found")


def _shelved(info: PolygonInfo) -> bool:
    """Whether the polygon is shelved (SHELVED=TRUE): Altium leaves it unpoured."""
    for key, value in info.record.items():
        if str(key).strip().upper() == "SHELVED":
            return str(value).strip().upper() == "TRUE"
    return False


def _empty_warning(name: str, result: PourResult) -> str | None:
    """A warning line when a polygon ends without copper (all islands or dead copper)."""
    if result.pieces:
        return None
    return (
        f"  warning: {name} has no copper left (everything was removed as islands or dead "
        "copper); the polygon is written empty"
    )


def _check_board(session: PcbSession, net_index: int, net: str) -> None:
    """Refuse boards pour-gnd cannot serve: embedded board arrays, nets without pads or vias."""
    doc = session.doc
    if getattr(doc, "embedded_boards", ()):
        raise PourInputError(
            "the board contains embedded boards (a panel); cfx does not pour panels, pour the "
            "source boards instead"
        )
    pads = sum(1 for pad in doc.pads if pad.net_index == net_index)
    vias = sum(1 for via in doc.vias if via.net_index == net_index)
    if pads + vias == 0:
        raise PourInputError(
            f"net {net} has no pads or vias on the board; its pour would be removed as dead copper"
        )


def _regular(info: PolygonInfo) -> bool:
    """A copper polygon on a signal layer (not a split plane, not a cutout)."""
    return (
        info.kind.strip().casefold() == "polygon"
        and info.layer is not None
        and 1 <= info.layer <= 32
    )


# commands -------------------------------------------------------------------------------------


def run_pour_gnd(
    session: PcbSession, net_name: str = "GND", layers: list[str] | None = None, force: bool = False
) -> PourOutcome:
    """Replace the polygons ``<NET>_<layer>`` on the chosen signal layers and pour them.

    One layer after another: every polygon with the target name is deleted (with its
    pieces), the new one is appended with GndFlaechen's definition and poured, and its pieces
    are written. Another polygon of the same net on a target layer is refused unless
    ``force`` (then it stays, as with the script). Boards with embedded boards (panels) and
    nets without pads or vias are refused. Raises PourInputError on refusals.
    """
    doc = session.doc
    net_index = _net_index(session, net_name)
    net = str(doc.nets[net_index].name)
    _check_board(session, net_index, net)
    stack = stack_layers(doc)
    targets = select_layers(stack, layers)
    if not targets:
        raise PourInputError("the layer stack has no signal layer")
    records = PourRecords(session)
    rules = _rules(session)
    outcome = PourOutcome()
    if not layers:
        for plane in (s for s in stack if s.plane):
            outcome.log.append(f"{plane.name}: plane layer, skipped")

    names = {t.layer: f"{net}_{t.short}" for t in targets}
    replaced_names = {name.casefold() for name in names.values()}  # deleted anyway
    others = [
        p
        for p in records.polygons()
        if p.layer in names and p.net_index == net_index and p.name.casefold() not in replaced_names
    ]
    if others:
        listed = ", ".join(f"{p.name} ({layer_display(doc, p.layer)})" for p in others)
        if not force:
            raise PourInputError(
                f"other {net} polygons lie on the target layers: {listed}; delete them in "
                "Altium, choose other layers with --layers, or --force to leave them"
            )
        outcome.log.append(f"left in place (--force): {listed}")

    for target in targets:
        name = names[target.layer]
        replaced = 0
        try:
            while (index := records.find(name)) is not None:
                records.delete_polygon(index)
                replaced += 1
            index = records.add_polygon_gndflaechen(name, target.layer, net_index)
        except PourRecordsRefusal as exc:
            raise PourInputError(f"{name}: {exc}") from exc
        spec = PolygonSpec.for_new(name, target.layer, net_index, None, doc)
        spec.index = index
        min_area = spec.area_threshold or DEFAULT_MIN_PIECE_AREA  # the same on every layer
        result = _pour(session, spec, rules)
        try:
            records.set_pieces(index, result.pieces)
        except PourRecordsRefusal as exc:
            raise PourInputError(f"{name}: {exc}") from exc
        outcome.polygons += 1
        outcome.replaced += replaced
        outcome.pieces += len(result.pieces)
        outcome.log.append(polygon_line(name, target.name, replaced_text(replaced), result))
        outcome.log.extend(f"  {note}" for note in result.notes)
        if warning := _empty_warning(name, result):
            outcome.log.append(warning)
            outcome.empty.append(name)
    _connectivity(session, {net_index: min_area}, outcome)
    outcome.log.append(DERIVED_DATA_LINE)
    return outcome


def run_repour(session: PcbSession, polygon_names: list[str] | None = None) -> PourOutcome:
    """Pour existing polygons again, in POURINDEX order; definitions stay unchanged.

    All regular copper polygons, or only the named ones (case-insensitive). Pieces poured
    earlier in this run replace the saved copper of their polygon as obstacles of the later
    ones. Split planes are skipped; a hatched polygon is skipped when all are repoured and
    refused when named. COPPERINVALIDATE is cleared on every repoured polygon. Raises
    PourInputError on refusals. Shelved polygons stay unpoured: skipped when all are
    repoured, refused when named.
    """
    doc = session.doc
    records = PourRecords(session)
    infos = records.polygons()
    if polygon_names:
        chosen: list[PolygonInfo] = []
        for name in polygon_names:
            found = [p for p in infos if p.name.casefold() == name.strip().casefold()]
            if not found:
                known = ", ".join(p.name for p in infos) or "none"
                raise PourInputError(f"no polygon {name!r} on the board (polygons: {known})")
            for info in found:
                if not _regular(info):
                    raise PourInputError(
                        f"{info.name} is a {info.kind} on layer {info.layer}; only copper "
                        "polygons on signal layers are repoured"
                    )
                if _shelved(info):
                    raise PourInputError(
                        f"{info.name} is shelved; restore it in Altium before repouring it"
                    )
                if info not in chosen:
                    chosen.append(info)
    else:
        chosen = [p for p in infos if _regular(p) and not _shelved(p)]
    if not chosen:
        raise PourInputError("the board has no copper polygon to repour")
    rules = _rules(session)
    outcome = PourOutcome()
    for info in infos:
        if polygon_names:
            continue
        if not _regular(info):
            outcome.skipped += 1
            outcome.log.append(f"{info.name}: {info.kind} on layer {info.layer}, skipped")
        elif _shelved(info):
            outcome.skipped += 1
            outcome.log.append(f"{info.name}: shelved, skipped (Altium leaves it unpoured)")
    chosen.sort(key=lambda p: (p.pour_index if p.pour_index is not None else 1 << 30, p.index))

    poured: list[tuple[PolygonInfo, PolygonSpec, PourResult]] = []
    extra: list[tuple[int | None, int, object, int, str]] = []
    for info in chosen:
        polygon = doc.polygons[info.index]
        try:
            spec = PolygonSpec.from_polygon(polygon, info.index, doc, rules)
        except RuleError as exc:
            raise PourInputError(f"{info.name}: design rules: {exc}") from exc
        if str(spec.hatch_style).casefold() not in ("solid", "") and not polygon_names:
            outcome.skipped += 1
            outcome.log.append(f"{info.name}: hatch style {spec.hatch_style}, not poured by cfx")
            continue
        result = _pour(session, spec, rules, extra)
        extra.extend(
            (spec.net_index, spec.layer, piece, info.index, info.name) for piece in result.pieces
        )
        poured.append((info, spec, result))

    nets: dict[int, float] = {}
    for info, spec, result in poured:  # all poured before anything changes in the session
        try:
            records.set_pieces(info.index, result.pieces)
        except PourRecordsRefusal as exc:
            raise PourInputError(f"{info.name}: {exc}") from exc
        records.clear_copper_invalidate(info.index)
        outcome.polygons += 1
        outcome.pieces += len(result.pieces)
        layer_name = layer_display(doc, spec.layer)
        outcome.log.append(polygon_line(info.name, layer_name, "repoured", result))
        outcome.log.extend(f"  {note}" for note in result.notes)
        if warning := _empty_warning(info.name, result):
            outcome.log.append(warning)
            outcome.empty.append(info.name)
        if spec.net_index is not None:
            threshold = spec.area_threshold if spec.area_threshold > 0 else DEFAULT_MIN_PIECE_AREA
            nets[spec.net_index] = min(nets.get(spec.net_index, threshold), threshold)
    _connectivity(session, nets, outcome)
    outcome.log.append(DERIVED_DATA_LINE)
    return outcome

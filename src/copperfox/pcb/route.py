"""Apply routing files of the Altium project template, as RouteOnPcb.pas did in Altium.

Lines (coordinates in micrometres relative to the board origin)::

    TRACK|<layer>|x1|y1|x2|y2|width|<net>    layer TOP, MID1, MID2, BOTTOM
    VIA|x|y|diameter|hole|<net>               through via, top to bottom
    DELVIA|x|y                                remove the first via at this point
    DELTRACK|<layer>|x1|y1|x2|y2              remove this track

Delete lines run first, then TRACK and VIA lines in file order. A track or via that is
already there (within 0.2 mil; tracks in either direction) is not placed twice. An unknown
net leaves the primitive without a net and is logged; an empty net field means no net. Any
other line is logged as a problem.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from copperfox.io.handoff import fields
from copperfox.io.pcb import COPPER_LAYERS, PcbSession, Point, um_to_iu

TOLERANCE = 2000  # internal units (0.2 mil), as in RouteOnPcb.pas


@dataclass
class RouteResult:
    """What one routing file did; ``log`` holds the lines of its .log file."""

    removed: int = 0
    tracks: int = 0
    vias: int = 0
    skipped: int = 0
    problems: int = 0
    log: list[str] = field(default_factory=list)

    def summary(self) -> str:
        """Last log line, like the 'Fertig' line of RouteOnPcb.pas."""
        return (
            f"Done: {self.removed} removed, {self.tracks} tracks and {self.vias} vias placed, "
            f"{self.skipped} already there."
        )


class Router:
    """Applies routing lines to one opened PcbDoc."""

    def __init__(self, session: PcbSession):
        self.session = session
        self.origin = session.origin

    def point(self, x_um: str, y_um: str) -> Point:
        """Board point from micrometres relative to the origin."""
        return self.origin[0] + um_to_iu(int(x_um)), self.origin[1] + um_to_iu(int(y_um))

    def layer(self, name: str, line: str, result: RouteResult):
        """Copper layer of a line; an unknown name means top (as in Altium) and is logged."""
        layer = COPPER_LAYERS.get(name.upper())
        if layer is None:
            result.log.append(f"unknown layer {name!r}, using TOP: {line}")
            result.problems += 1
            return COPPER_LAYERS["TOP"]
        return layer

    def net(self, name: str, result: RouteResult):
        """Net by name; None for an empty name, None and a log line for an unknown one."""
        if not name:
            return None
        net = self.session.net(name)
        if net is None:
            result.log.append(f"net missing in PcbDoc: {name}")
            result.problems += 1
        return net

    def apply(self, lines: list[str]) -> RouteResult:
        """Apply the lines of one routing file."""
        result = RouteResult()
        ordered = [ln for ln in lines if fields(ln)[0] in ("DELVIA", "DELTRACK")]
        ordered += [ln for ln in lines if fields(ln)[0] in ("TRACK", "VIA")]
        for line in lines:
            if fields(line)[0] not in ("DELVIA", "DELTRACK", "TRACK", "VIA"):
                result.log.append(f"unknown line: {line}")
                result.problems += 1
        for line in ordered:
            try:
                self.apply_line(line, result)
            except (IndexError, ValueError) as exc:
                result.log.append(f"bad line ({exc}): {line}")
                result.problems += 1
        result.log.append(result.summary())
        return result

    def apply_line(self, line: str, result: RouteResult) -> None:
        """Apply one line."""
        f = fields(line)
        match f[0]:
            case "DELVIA":
                via = self.session.find_via(self.point(f[1], f[2]), TOLERANCE)
                self.remove(via, line, result)
            case "DELTRACK":
                layer = self.layer(f[1], line, result)
                p, q = self.point(f[2], f[3]), self.point(f[4], f[5])
                self.remove(self.session.find_track(layer, p, q, TOLERANCE), line, result)
            case "TRACK":
                layer = self.layer(f[1], line, result)
                p, q = self.point(f[2], f[3]), self.point(f[4], f[5])
                if self.session.find_track(layer, p, q, TOLERANCE) is not None:
                    result.log.append(f"already there: {line}")
                    result.skipped += 1
                    return
                width = um_to_iu(int(f[6]))
                net = self.net(f[7] if len(f) > 7 else "", result)
                track = self.session.add_track(p, q, width, layer, net)
                p, q = sorted((p, q))
                exact = (track.start_x, track.start_y, track.end_x, track.end_y, track.width)
                if exact != (*p, *q, width):
                    result.log.append(f"rounded differently: {line} -> {exact}")
                    result.problems += 1
                result.tracks += 1
            case "VIA":
                p = self.point(f[1], f[2])
                if self.session.find_via(p, TOLERANCE) is not None:
                    result.log.append(f"already there: {line}")
                    result.skipped += 1
                    return
                net = self.net(f[5] if len(f) > 5 else "", result)
                self.session.add_via(p, um_to_iu(int(f[3])), um_to_iu(int(f[4])), net)
                result.vias += 1

    def remove(self, obj, line: str, result: RouteResult) -> None:
        """Delete a found primitive, or log that it was not found."""
        if obj is None:
            result.log.append(f"not found: {line}")
        else:
            self.session.delete(obj)
            result.removed += 1

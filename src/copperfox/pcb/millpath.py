"""Place a milling contour, as FraesKontur.pas did in Altium.

The template's ``fraeskontur.py`` writes ``<Board>_fraeskontur.txt`` (lengths in nanometres,
angles in micro-degrees, relative to the board origin; arcs run counter-clockwise)::

    LAGE|<mechanical layer number>
    TRACK|x1|y1|x2|y2|width
    ARC|cx|cy|r|start|end|width

Tracks and arcs go on the mechanical layer. One that is already there (0.01 mil; tracks in
either direction, width ignored; arc angles within 0.01°) is not placed twice.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from copperfox.io.handoff import fields
from copperfox.io.pcb import PcbSession, Point, mechanical, nm_to_iu

TOLERANCE = 100  # internal units (0.01 mil), as in FraesKontur.pas
ANGLE_TOLERANCE = 0.01  # degrees
LAYERS = range(1, 33)  # FraesKontur.pas accepts mechanical 1..32


def layer_of(lines: list[str]) -> int | None:
    """The layer number from the last LAGE line, or None."""
    number = None
    for line in lines:
        f = fields(line)
        if f[0] == "LAGE" and len(f) > 1:
            number = int(f[1])
    return number


@dataclass
class MillResult:
    """What one contour file did; ``log`` holds the lines of its .log file."""

    layer: int
    tracks: int = 0
    arcs: int = 0
    skipped: int = 0
    problems: int = 0
    log: list[str] = field(default_factory=list)

    def summary(self) -> str:
        """Last log line, like the one of FraesKontur.pas."""
        return (
            f"Mill contour on Mechanical {self.layer}: {self.tracks} tracks, {self.arcs} arcs "
            f"placed, {self.skipped} already there."
        )


class MillPath:
    """Places the contour lines on one opened PcbDoc."""

    def __init__(self, session: PcbSession, layer: int):
        self.session = session
        self.number = layer
        self.layer = mechanical(layer)
        self.origin = session.origin

    def point(self, x_nm: str, y_nm: str) -> Point:
        """Board point from nanometres relative to the origin."""
        return self.origin[0] + nm_to_iu(int(x_nm)), self.origin[1] + nm_to_iu(int(y_nm))

    def existing(self, lines: list[str]) -> tuple[int, int]:
        """Tracks/arcs already on the layer, and how many of them belong to this contour."""
        total = self.session.count_on(self.layer)
        ours = sum(self.find(fields(line)) is not None for line in lines)
        return total, ours

    def find(self, f: list[str]):
        """The primitive a TRACK or ARC line describes, if it is already there."""
        try:
            match f[0]:
                case "TRACK":
                    p, q = self.point(f[1], f[2]), self.point(f[3], f[4])
                    return self.session.find_track_on(self.layer, p, q, TOLERANCE)
                case "ARC":
                    return self.session.find_arc(
                        self.layer,
                        self.point(f[1], f[2]),
                        nm_to_iu(int(f[3])),
                        int(f[4]) / 1_000_000,
                        int(f[5]) / 1_000_000,
                        TOLERANCE,
                        ANGLE_TOLERANCE,
                    )
        except (IndexError, ValueError):
            return None
        return None

    def apply(self, lines: list[str]) -> MillResult:
        """Apply the lines of one contour file."""
        result = MillResult(self.number)
        for line in lines:
            f = fields(line)
            if f[0] == "LAGE":
                continue
            try:
                self.apply_line(f, line, result)
            except (IndexError, ValueError) as exc:
                result.log.append(f"bad line ({exc}): {line}")
                result.problems += 1
        result.log.append(result.summary())
        return result

    def apply_line(self, f: list[str], line: str, result: MillResult) -> None:
        """Apply one TRACK or ARC line."""
        match f[0]:
            case "TRACK" | "ARC" if self.find(f) is not None:
                result.log.append(f"already there: {line}")
                result.skipped += 1
            case "TRACK":
                p, q = self.point(f[1], f[2]), self.point(f[3], f[4])
                self.session.add_track(p, q, nm_to_iu(int(f[5])), self.layer)
                result.log.append(f"placed: {line}")
                result.tracks += 1
            case "ARC":
                self.session.add_arc(
                    self.point(f[1], f[2]),
                    nm_to_iu(int(f[3])),
                    int(f[4]) / 1_000_000,
                    int(f[5]) / 1_000_000,
                    nm_to_iu(int(f[6])),
                    self.layer,
                )
                result.log.append(f"placed: {line}")
                result.arcs += 1
            case _:
                result.log.append(f"unknown line: {line}")
                result.problems += 1

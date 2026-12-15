"""Place components from placement.txt, as PlaceOnPcb.pas did in Altium.

The template's ``build_placement.py`` (and hand-written files such as ``feste_teile.txt``)
write, in micrometres relative to the board origin::

    PLACE|<designator>|x|y|rotation_degrees|TOP|BOTTOM[|FEST]
    KEEPOUT|x1|y1|x2|y2|width

PLACE puts the component (looked up by its displayed designator) at the position with the
rotation, on the given side (an empty side keeps it), and locks it with FEST; without FEST the
component is unlocked, as the script made every placed part movable first. KEEPOUT adds a track
on the Keep-Out layer unless one with the same ends (either direction) and width is there,
within 0.01 mil. Lines are applied in file order; comment lines (#) and empty lines are
skipped, any other line is logged as a problem.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import altium_monkey as am

from copperfox.io.handoff import fields
from copperfox.io.pcb import PcbSession, Point, um_to_iu
from copperfox.pcb.pose import Placement, Pose, PoseError

KEEPOUT_TOLERANCE = 100  # internal units (0.01 mil), as KeepoutDa in PlaceOnPcb.pas


class PlaceAbort(Exception):
    """An unexpected error while a component was moved: the board must not be written."""


@dataclass
class PlaceResult:
    """What one placement file did; ``log`` holds the lines of its .log file."""

    placed: int = 0
    keepouts: int = 0
    problems: int = 0
    log: list[str] = field(default_factory=list)
    texts_turned: list[str] = field(default_factory=list)

    def summary(self) -> str:
        """Last log line, like the 'Fertig' line of PlaceOnPcb.pas."""
        return f"Done: {self.placed} components placed, {self.keepouts} keep-out tracks."


def has_work(lines: list[str]) -> bool:
    """True if the file holds at least one PLACE or KEEPOUT line."""
    return any(fields(line)[0] in ("PLACE", "KEEPOUT") for line in lines)


class Placer:
    """Applies placement lines to one opened PcbDoc."""

    def __init__(self, session: PcbSession):
        self.session = session
        self.origin = session.origin
        self.placement = Placement(session)

    def point(self, x_um: str, y_um: str) -> Point:
        """Board point from micrometres relative to the origin."""
        return self.origin[0] + um_to_iu(int(x_um)), self.origin[1] + um_to_iu(int(y_um))

    def apply(self, lines: list[str]) -> PlaceResult:
        """Apply the lines of one placement file."""
        result = PlaceResult()
        for line in lines:
            kind = fields(line)[0].strip()
            try:
                match kind:
                    case "PLACE":
                        self.place(line, result)
                    case "KEEPOUT":
                        self.keepout(line, result)
                    case _ if not line.strip() or line.lstrip().startswith("#"):
                        pass
                    case _:
                        result.log.append(f"unknown line: {line}")
                        result.problems += 1
            except (IndexError, ValueError) as exc:
                result.log.append(f"bad line ({exc}): {line}")
                result.problems += 1
        self.placement.finish()
        if result.texts_turned:
            result.log.append(
                "visible designator or comment on a turned or flipped component (Altium may "
                "position it anew when the component is touched): " + ", ".join(result.texts_turned)
            )
        result.log.append(result.summary())
        return result

    def place(self, line: str, result: PlaceResult) -> None:
        """One PLACE line."""
        f = fields(line)
        designator = f[1]
        x, y = self.point(f[2], f[3])
        rotation = int(f[4])
        side = f[5].upper() if len(f) > 5 else ""
        locked = len(f) > 6 and f[6].upper() == "FEST"
        index = self.placement.find(designator)
        if index is None:
            result.log.append(f"missing in PcbDoc: {designator}")
            result.problems += 1
            return
        current = self.placement.doc.components[index].raw_record
        bottom = {"BOTTOM": True, "TOP": False}.get(
            side, str(current.get("LAYER", "TOP")).upper() == "BOTTOM"
        )
        try:
            moved = self.placement.set_pose(
                index, Pose(x, y, float(rotation % 360), bottom), locked
            )
        except PoseError as exc:  # raised before anything changed
            result.log.append(f"error at {designator}: {exc}")
            result.problems += 1
            return
        except Exception as exc:  # the component may be half moved
            raise PlaceAbort(f"while placing {designator}: {type(exc).__name__}: {exc}") from exc
        if moved.visible_text_turned:
            result.texts_turned.append(designator)
        what = "placed and locked" if locked else "placed"
        result.log.append(f"{what}: {designator} {side} {rotation} deg")
        result.placed += 1

    def keepout(self, line: str, result: PlaceResult) -> None:
        """One KEEPOUT line."""
        f = fields(line)
        p, q = self.point(f[1], f[2]), self.point(f[3], f[4])
        width = um_to_iu(int(f[5]))
        if self.find_keepout(p, q, width) is not None:
            result.log.append(f"keep-out already there: {line}")
            return
        self.session.add_track(p, q, width, am.PcbLayer.KEEPOUT)
        result.log.append(f"keep-out placed: {line}")
        result.keepouts += 1

    def find_keepout(self, p: Point, q: Point, width: int):
        """A track on the Keep-Out layer with these ends (either direction) and width."""

        def near(a: Point, b: Point) -> bool:
            return abs(a[0] - b[0]) < KEEPOUT_TOLERANCE and abs(a[1] - b[1]) < KEEPOUT_TOLERANCE

        for track in self.session.doc.tracks:
            if int(track.layer) != int(am.PcbLayer.KEEPOUT):
                continue
            if abs(track.width - width) >= KEEPOUT_TOLERANCE:
                continue
            a, b = (track.start_x, track.start_y), (track.end_x, track.end_y)
            if (near(a, p) and near(b, q)) or (near(a, q) and near(b, p)):
                return track
        return None

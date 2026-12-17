"""Copper layers of an embedded board by stack position, as Altium places them (L15).

A panel (embedded board array) draws its child board's copper on its own copper layers.
Altium matches them by position in the layer stack: the child's first inner layer lands on the
panel's first inner layer, whatever their layer numbers. altium-monkey 2026.11.26 matches them
by layer token (``MID1`` on ``MID1``), so a panel whose inner layers are MID5/MID6 (DA08_CPU
panel) gets no inner copper from a child whose inner layers are MID1/MID2.

``stack_order`` changes that, while it is active, in one place of altium-monkey: the child
board object (``embedded_boards._Child``) translates between child and panel tokens by stack
position before its own lookups. It only touches boards whose copper layer counts are equal and
whose tokens differ. The internals are checked first; a different altium-monkey version without
them makes ``stack_order`` report an error for panels instead of drawing them wrong.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

CHECKED_VERSION = "2026.11.26"


@dataclass
class StackOrder:
    """What ``stack_order`` did: notes per child board, and errors."""

    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _internals() -> tuple[object, object] | None:
    """altium-monkey's embedded board module and its ``_Child`` class, if they are as checked."""
    try:
        from altium_monkey.fab.view import embedded_boards as eb
    except ImportError:
        return None
    child = getattr(eb, "_Child", None)
    composition = getattr(eb, "_Composition", None)
    needed = (
        child is not None
        and composition is not None
        and dataclasses.is_dataclass(child)
        and {f.name for f in dataclasses.fields(child)} >= {"view", "refs", "flip"}
        and callable(getattr(composition, "_load_child", None))
        and callable(getattr(eb, "_copper_layers", None))
    )
    return (eb, child) if needed else None


def copper_tokens(layers: dict[str, tuple[int, object]]) -> list[str]:
    """Copper layer tokens top to bottom, from altium-monkey's ``{token: (index, ref)}``."""
    return [token for token, _ in sorted(layers.items(), key=lambda item: item[1][0])]


def token_map(child: list[str], panel: list[str]) -> dict[str, str] | None:
    """Child copper token to panel copper token by stack position; None if the counts differ."""
    if len(child) != len(panel):
        return None
    return dict(zip(child, panel, strict=True))


def _kind(token: str) -> str:
    """The layer kind of a copper token: TOP, MID, PLANE or BOTTOM."""
    return token.rstrip("0123456789")


@contextmanager
def stack_order(has_embedded_boards: bool) -> Iterator[StackOrder]:
    """While active, panels place their child boards' copper layers by stack position."""
    report = StackOrder()
    found = _internals()
    if found is None:
        if has_embedded_boards:
            report.errors.append(
                "embedded boards: cannot match the child boards' copper layers by stack "
                f"position with this altium-monkey (checked with {CHECKED_VERSION}); the "
                "panel's inner layers may lack the boards' copper (L15)"
            )
        yield report
        return
    eb, child_class = found

    @dataclass
    class StackChild(child_class):  # type: ignore[misc, valid-type]
        """A child board that knows its copper layers' panel tokens."""

        to_panel: dict[str, str] = field(default_factory=dict)
        to_child: dict[str, str] = field(default_factory=dict)

        def layer(self, panel_token: str, flipped: bool) -> object | None:
            if panel_token in self.to_panel and panel_token not in self.to_child:
                return None  # a moved child layer is reached by its panel token only
            token = self.to_child.get(panel_token, panel_token)
            return self.refs.get(self.flip.get(token, token) if flipped else token)

        def panel_token(self, child_token: str, flipped: bool) -> str:
            token = self.flip.get(child_token, child_token) if flipped else child_token
            return self.to_panel.get(token, token)

    original = eb._Composition._load_child

    def load_child(composition: object, path: object) -> object:
        child = original(composition, path)
        if child is None:
            return child
        mine = copper_tokens(eb._copper_layers(child.view))
        theirs = copper_tokens(composition._panel_copper)
        mapping = token_map(mine, theirs)
        name = getattr(path, "name", str(path))
        if mapping is None:
            report.notes.append(
                f"{name}: {len(mine)} copper layers, panel {len(theirs)}: layers matched by "
                "token as altium-monkey does"
            )
            return child
        moved = {a: b for a, b in mapping.items() if a != b and _kind(a) == _kind(b)}
        crossed = [f"{a}->{b}" for a, b in mapping.items() if _kind(a) != _kind(b)]
        if crossed:
            report.notes.append(
                f"{name}: signal and plane layers at the same stack position ("
                + ", ".join(crossed)
                + ") are matched by token as altium-monkey does"
            )
        if not moved:
            return child
        report.notes.append(
            f"{name}: copper by stack position " + ", ".join(f"{a}->{b}" for a, b in moved.items())
        )
        values = {f.name: getattr(child, f.name) for f in dataclasses.fields(child)}
        return StackChild(**values, to_panel=moved, to_child={b: a for a, b in moved.items()})

    eb._Composition._load_child = load_child
    try:
        yield report
    finally:
        eb._Composition._load_child = original

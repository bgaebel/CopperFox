"""The Gerber X2 settings of a board as Altium keeps them in the project (PrjPcb).

Altium stores each output of a project's output groups in the PrjPcb as ``OutputType<n>=Gerber X2``
with a configuration item ``Record=GerberX2View|…`` (``|``-separated ``KEY=VALUE`` pairs). Read:

- ``PlotX2.Set``: the plotted layers as Altium V7 layer ids (``<id>~1`` = plotted),
- ``NumberOfDecimals`` and ``GerberUnit`` (format 4.<decimals>, mm or inch),
- ``PlotBoardProfile`` and ``PlotPTHPair0_Checked`` / ``PlotNPTHPair0_Checked``,
- ``DocumentPath``: the PcbDoc the settings were last made for.

Without such an output the defaults below apply (every copper, overlay, mask and paste layer,
the profile and both drill files, 5 decimals in mm).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

# Altium V7 layer ids of the non-signal layers that a Gerber X2 file set holds (the encoding
# is that of altium_monkey.altium_resolved_layer_stack.legacy_layer_to_v7_save_id)
MISC_LAYERS = {
    0x01030006: "TOPOVERLAY",
    0x01030007: "BOTTOMOVERLAY",
    0x01030008: "TOPPASTE",
    0x01030009: "BOTTOMPASTE",
    0x0103000A: "TOPSOLDER",
    0x0103000B: "BOTTOMSOLDER",
}
DEFAULT_KEYS = (
    "TOPOVERLAY",
    "BOTTOMOVERLAY",
    "TOPPASTE",
    "BOTTOMPASTE",
    "TOPSOLDER",
    "BOTTOMSOLDER",
)


class SettingsError(Exception):
    """Gerber X2 settings that cfx cannot follow (the command refuses, exit code 2)."""


def layer_key(v7_id: int) -> str | None:
    """altium-monkey's layer key of an Altium V7 layer id, None for a layer cfx does not plot.

    Signal layers are ``0x01000000 + n`` (1 = TOP, n = Mid-Layer n-1) and ``0x0100FFFF`` for
    BOTTOM, internal planes ``0x01010000 + n``, mechanical layers ``0x01020000 + n``.
    """
    family, number = v7_id >> 16, v7_id & 0xFFFF
    match family:
        case 0x0100 if number == 0xFFFF:
            return "BOTTOM"
        case 0x0100 if number == 1:
            return "TOP"
        case 0x0100 if 2 <= number <= 31:
            return f"MID{number - 1}"
        case 0x0101 if 1 <= number <= 16:
            return f"PLANE{number}"
        case 0x0102 if 1 <= number <= 32:
            return f"MECHANICAL{number}"
        case _:
            return MISC_LAYERS.get(v7_id)


@dataclass
class GerberX2Settings:
    """What to plot and how; ``layers`` None means every copper layer plus DEFAULT_KEYS."""

    source: str = "default (no Gerber X2 output in the project)"
    layers: set[str] | None = None
    decimals: int = 5
    profile: bool = True
    plated: bool = True
    non_plated: bool = True
    skipped: list[str] = field(default_factory=list)  # plotted layers cfx does not write

    def wants(self, key: str | None, role: str) -> bool:
        """True if the layer of this key (and role) is plotted."""
        if self.layers is None:
            return role == "conductor" or key in DEFAULT_KEYS
        return key in self.layers


def _pairs(item: str) -> dict[str, str]:
    """The ``KEY=VALUE`` pairs of one configuration item."""
    pairs = {}
    for part in item.split("|"):
        key, sep, value = part.partition("=")
        if sep:
            pairs[key.strip()] = value
    return pairs


def _configurations(text: str) -> list[dict[str, str]]:
    """Every Gerber X2 configuration of the project file, in file order."""
    found = []
    for line in text.splitlines():
        _, sep, value = line.partition("=")
        if sep and "Record=GerberX2View" in value:
            found.append(_pairs(value))
    return found


def _flag(pairs: dict[str, str], key: str, default: bool) -> bool:
    value = pairs.get(key)
    return default if value is None else value.strip().lower() == "true"


def _parse(pairs: dict[str, str], source: str) -> GerberX2Settings:
    """Settings from one configuration item."""
    unit = pairs.get("GerberUnit", "Metric").strip()
    if unit != "Metric":
        raise SettingsError(f"{source}: GerberUnit={unit}; cfx fab writes metric files only")
    try:
        decimals = int(pairs.get("NumberOfDecimals", "5"))
    except ValueError as exc:
        raise SettingsError(f"{source}: NumberOfDecimals is not a number") from exc
    if not 3 <= decimals <= 6:
        raise SettingsError(f"{source}: NumberOfDecimals={decimals} (cfx fab: 3 to 6)")
    settings = GerberX2Settings(
        source=source,
        layers=set(),
        decimals=decimals,
        profile=_flag(pairs, "PlotBoardProfile", True),
        plated=_flag(pairs, "PlotPTHPair0_Checked", True),
        non_plated=_flag(pairs, "PlotNPTHPair0_Checked", True),
    )
    for entry in pairs.get("PlotX2.Set", "").split(","):
        raw, sep, state = entry.partition("~")
        if not sep or not raw.strip().isdigit() or state.strip() != "1":
            continue  # the header entries (SerializeLayerHash.Version~2, ClassName~…)
        key = layer_key(int(raw))
        if key is None:
            settings.skipped.append(f"0x{int(raw):08X}")
        else:
            settings.layers.add(key)
    return settings


def read_settings(project: Path | None, pcb: Path) -> GerberX2Settings:
    """The Gerber X2 settings for this PcbDoc from the project file, else the defaults.

    Of several Gerber X2 outputs the one whose ``DocumentPath`` names this PcbDoc wins, else
    the only one; several that name other documents are refused as ambiguous.
    """
    if project is None:
        return GerberX2Settings()
    text = project.read_text(encoding="utf-8-sig", errors="replace")
    configs = _configurations(text)
    if not configs:
        return GerberX2Settings(source=f"default (no Gerber X2 output in {project.name})")
    mine = [
        c
        for c in configs
        if PureWindowsPath(c.get("DocumentPath", "")).name.lower() == pcb.name.lower()
    ]
    if mine:
        return _parse(mine[0], f"{project.name}, Gerber X2 output for {pcb.name}")
    if len(configs) == 1:
        named = PureWindowsPath(configs[0].get("DocumentPath", "")).name or "no document"
        return _parse(configs[0], f"{project.name}, Gerber X2 output (made for {named})")
    raise SettingsError(
        f"{project.name} has {len(configs)} Gerber X2 outputs and none names {pcb.name}"
    )


def find_project(pcb: Path, given: Path | None) -> Path | None:
    """The PrjPcb: the one given, else the only one next to the PcbDoc, else None.

    A PrjPcb next to the PcbDoc counts only if it lists the PcbDoc (``DocumentPath=``).
    """
    if given is not None:
        return given
    found = []
    for candidate in sorted(pcb.parent.glob("*.PrjPcb")):
        text = candidate.read_text(encoding="utf-8-sig", errors="replace")
        names = re.findall(r"^DocumentPath=(.*)$", text, flags=re.MULTILINE)
        if any(PureWindowsPath(n.strip()).name.lower() == pcb.name.lower() for n in names):
            found.append(candidate)
    return found[0] if len(found) == 1 else None

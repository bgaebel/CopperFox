"""Altium's Gerber X2 file set of a board: names, file attributes and selection.

The geometry comes from altium-monkey (``fab().to_gerbers``, the drill files from
``copperfox.fab.drill``); this module renames and selects the files the way Altium's
"Gerber X2 Files" output does and gives them Altium's file attributes (measured on the zips of
EtherCATConnectBoard, the DA08_CPU panel and the AnalogBoard panel, ``planning/research/m2.md``):

- ``<PcbDoc stem>_<name>.gbr``: ``Copper_Signal_Top``, ``Copper_Signal_<i>`` (i-th inner signal
  layer in stack order), ``Copper_Plane_<i>``, ``Copper_Signal_Bot``, ``Legend_Top/Bot``,
  ``Soldermask_Top/Bot``, ``Paste_Top/Bot``, a mechanical layer by its name (spaces as ``_``),
  ``Profile``, ``PTH_Drill`` and ``NPTH_Drill``;
- ``%TF.FileFunction`` as Altium writes it (``Copper,L1,Top,Signal``, ``Other,V_Cut``),
  ``%TF.Part`` (``Single``, ``CustomerPanel`` for a board with embedded boards),
  ``G04 Layer_Physical_Order=<n>`` on copper and ``%TF.MD5`` (over the file without CR and LF)
  before ``M02``.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from copperfox import __version__
from copperfox.fab import drill
from copperfox.fab.settings import GerberX2Settings

GENERATOR = f"%TF.GenerationSoftware,CopperFox,cfx,{__version__}*%"
SIDES = {"TOP": "Top", "BOTTOM": "Bot"}
FIXED = {
    "TOPOVERLAY": ("Legend_Top", "Legend,Top"),
    "BOTTOMOVERLAY": ("Legend_Bot", "Legend,Bot"),
    "TOPSOLDER": ("Soldermask_Top", "Soldermask,Top"),
    "BOTTOMSOLDER": ("Soldermask_Bot", "Soldermask,Bot"),
    "TOPPASTE": ("Paste_Top", "Paste,Top"),
    "BOTTOMPASTE": ("Paste_Bot", "Paste,Bot"),
}


@dataclass
class FileSet:
    """The written files (name, bytes) and the lines of the log."""

    files: list[tuple[str, bytes]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def attribute(text: str, name: str) -> str | None:
    """The value of a file attribute ``%TF.<name>,<value>*%``, None if absent."""
    match = re.search(rf"%TF\.{name},([^*]*)\*%", text)
    return match.group(1) if match else None


def safe_name(name: str) -> str:
    """A layer name as Altium puts it in file names and attributes: spaces (and characters
    that Gerber fields or Windows file names do not take) become ``_``."""
    return re.sub(r'[\s,*%<>:"/\\|?]', "_", name.strip())


def finish(lines: list[str]) -> bytes:
    """The file with ``%TF.MD5`` and ``M02``, Windows line ends.

    The MD5 runs over every byte before the attribute without CR and LF (Gerber spec, and as
    Altium's files check out)."""
    body = "".join(lines).encode("utf-8")
    lines = [*lines, f"%TF.MD5,{hashlib.md5(body).hexdigest()}*%", "M02*"]
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def retag(text: str, function: str, part: str, order: int | None) -> list[str]:
    """altium-monkey's file with Altium's attributes, without its ``M02`` (added by finish)."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line == "M02*" or line.startswith(("%TF.MD5,", "%TF.Part,")):
            continue
        if line.startswith("%TF.GenerationSoftware,"):
            out.append(GENERATOR)
            if order is not None:
                out.append(f"G04 Layer_Physical_Order={order}*")
        elif line.startswith("%TF.FileFunction,"):
            out.extend((f"%TF.FileFunction,{function}*%", f"%TF.Part,{part}*%"))
        else:
            out.append(line)
    return out


def _copper(files: list[object]) -> dict[str, tuple[str, str, int]]:
    """Name, file function and position of each copper key, from altium-monkey's attributes."""
    copper = []
    for f in files:
        if f.role == "conductor":
            function = attribute(f.text, "FileFunction") or ""
            match = re.match(r"Copper,L(\d+),(Top|Inr|Bot)", function)
            if match:
                copper.append((int(match.group(1)), f.key))
    copper.sort()
    names, signal, plane = {}, 0, 0
    for position, key in copper:
        if key in SIDES:
            names[key] = (
                f"Copper_Signal_{SIDES[key]}",
                f"Copper,L{position},{SIDES[key]},Signal",
                position,
            )
        elif str(key).startswith("PLANE"):
            plane += 1
            names[key] = (f"Copper_Plane_{plane}", f"Copper,L{position},Inr,Plane", position)
        else:
            signal += 1
            names[key] = (f"Copper_Signal_{signal}", f"Copper,L{position},Inr,Signal", position)
    return names


def build(
    fab: object, stem: str, settings: GerberX2Settings, creation_date: str | None = None
) -> FileSet:
    """Altium's Gerber X2 set of a board (altium-monkey ``Fab``), named after ``stem``.

    ``creation_date`` (ISO 8601 with offset) is written as ``%TF.CreationDate``; default now.
    """
    result = FileSet()
    dated = {"creation_date": creation_date} if creation_date else {}
    output = fab.to_gerbers(
        **dated,
        decimal_digits=settings.decimals,
        drill_drawing=False,
        drill_guide=False,
        keepout=False,
        pad_masters=False,
    )
    view = fab.view()
    part = "CustomerPanel" if view.repeats() else "Single"
    files = list(output.values())
    copper = _copper(files)
    count = max((pos for _, _, pos in copper.values()), default=0)
    _diagnostics(output, result)
    present = set()
    for f in files:
        present.add(f.key)
        if f.role == "profile":
            if not settings.profile:
                continue
            name, function, order = "Profile", "Profile,NP", None
        elif not settings.wants(f.key, f.role):
            continue
        elif f.key in copper:
            name, function, order = copper[f.key]
        elif f.key in FIXED:
            (name, function), order = FIXED[f.key], None
        elif f.role == "mechanical":
            title = (attribute(f.text, "FileFunction") or "").partition(",")[2]
            name = safe_name(title or str(f.key))
            function, order = f"Other,{name}", None
        else:
            result.notes.append(f"{f.key}: layer kind {f.role} is not part of the set, skipped")
            continue
        if f.status == "unavailable":
            result.errors.append(f"{f.key}: altium-monkey made no file ({f.cause})")
            continue
        if f.status == "empty":
            result.notes.append(f"{stem}_{name}.gbr: the layer is empty")
        lines = retag(f.text, function, part, order)
        result.files.append((f"{stem}_{name}.gbr", finish(lines)))
    if settings.layers is not None:
        absent = sorted(k for k in settings.layers - present if not k.startswith("MECHANICAL"))
        if absent:
            result.notes.append("plotted in the settings, not on the board: " + ", ".join(absent))
    if settings.skipped:
        result.notes.append(
            "plotted in the settings, not written by cfx: " + ", ".join(settings.skipped)
        )
    _drills(view, files, stem, part, count, settings, result)
    return result


def _diagnostics(output: object, result: FileSet) -> None:
    """altium-monkey's findings: errors and warnings one line each, infos counted."""
    infos: Counter[str] = Counter()
    for d in output.diagnostics:
        where = f"{d.layer_key or d.role}: " if (d.layer_key or d.role) else ""
        match d.severity:
            case "error":
                result.errors.append(f"{where}{d.message} [{d.code}]")
            case "warning":
                result.warnings.append(f"{where}{d.message} [{d.code}]")
            case _:
                infos[d.code] += 1
    if infos:
        result.notes.append(
            "altium-monkey infos: " + ", ".join(f"{code} {n}x" for code, n in sorted(infos.items()))
        )


def _drills(
    view: object,
    files: list[object],
    stem: str,
    part: str,
    count: int,
    settings: GerberX2Settings,
    result: FileSet,
) -> None:
    """The two drill files, with the header (format, coordinates id) of the other files."""
    if not (settings.plated or settings.non_plated):
        return
    holes = drill.collect(view)
    result.errors.extend(holes.errors)
    first = files[0].text if files else ""
    keep = ("%FS", "%MO", "%TF.SameCoordinates", "%TF.CreationDate")
    common = [ln.strip() for ln in first.splitlines() if ln.strip().startswith(keep)]
    for wanted, flashes, name, function in (
        (settings.plated, holes.plated, "PTH_Drill", f"Plated,1,{count},PTH,Drill"),
        (settings.non_plated, holes.non_plated, "NPTH_Drill", f"NonPlated,1,{count},NPTH,Drill"),
    ):
        if not wanted:
            continue
        header = [
            GENERATOR,
            *common,
            "%TF.FilePolarity,Positive*%",
            f"%TF.FileFunction,{function}*%",
            f"%TF.Part,{part}*%",
        ]
        if not flashes:
            result.notes.append(f"{stem}_{name}.gbr: no holes")
        result.files.append(
            (f"{stem}_{name}.gbr", finish(drill.gerber(flashes, header, settings.decimals)))
        )


def zip_bytes(files: list[tuple[str, bytes]]) -> bytes:
    """A zip of the Gerber files (deflated), as the set goes to the board maker."""
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files:
            if Path(name).suffix.lower() == ".gbr":
                archive.writestr(name, data)
    return buffer.getvalue()

"""Create library parts from a parts_job.txt or modul_job.txt, as CreateLibParts.pas did.

The template's ``build_parts.py`` and ``build_modul.py`` write the job (Windows-1252)::

    LIB|PCB|<path>[|ADD]          new PcbLib, or add to an existing one
    FP|<name>|<description>|<height um>
    PAD|<no>|x|y|w|h|rect/round|SMD/THT|<hole>[|NPTH]     (micrometres)
    BODY|<STEP file>|x|y|rot x|rot y|rot z|dz              (um, 1/1000 degree)
    TRACK|x1|y1|x2|y2|<width>                              top overlay (um)
    DOT|x|y|r                                              filled circle (um)
    FPEND
    LIB|SCH|<path>[|ADD]          new SchLib, or add to an existing one
    SYM|<lib ref>|<designator>|<comment>|<description>|<part count>
    PARAM|<name>|<value>
    MODEL|<footprint name>
    RECT|part|x1|y1|x2|y2          (job units, 1 = 10 mil)
    LINE|part|x1|y1|x2|y2
    PIN|part|no|name|x|y|orientation 0-3|electrical 0-7|length|name shown|no shown
    TEXTPOS|designator x|y|comment x|y
    SYMEND / LIBEND / END

As in the script, a new library is never written over an existing file, and ADD skips
footprints and symbols whose name is already in the library. Libraries are kept in memory and
returned as bytes in ``outputs``; the caller writes them (and the log) through the write guard.
"""

from __future__ import annotations

import logging
import tempfile
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import altium_monkey as am
from altium_monkey import LineWidth, PinElectrical, Rotation90
from altium_monkey.altium_sch_object_factory import make_sch_pin

from copperfox.guard import same_file
from copperfox.io import step as step_io
from copperfox.io.handoff import fields, map_dropbox_path
from copperfox.io.pcb import (
    IU_PER_MIL,
    compound_problem,
    pcblib_kind_problem,
    pcblib_listed_count,
    um_to_iu,
)
from copperfox.io.sch import (
    is_link,
    new_component_record,
    symbol_count_problem,
    underlined_font_id,
    use_altium_sheet_size,
)

UNIT_MILS = 10  # one schematic job unit in mils
SUFFIXES = {"PCB": ".pcblib", "SCH": ".schlib"}

# Colours set by CreateLibParts.pas, and Altium's defaults for new symbol texts
RECT_LINE = 0x000080
RECT_AREA = 0xB0FFFF
LINE_COLOUR = 0xFF0000
TEXT_COLOUR = 0x800000

# Altium's defaults for a new pad (eCreate_Default), seen in Altium-written footprints
PAD_DEFAULTS = {
    "cache_power_plane_clearance": 200000,
    "cache_power_plane_relief_expansion": 200000,
    "cache_relief_air_gap": 100000,
    "cache_relief_conductor_width": 100000,
    "plane_connection_style": 0,
}


class State(Enum):
    """Where the job reader is: which library and which part block is open."""

    IDLE = "idle"
    PCBLIB = "pcblib"
    FOOTPRINT = "footprint"
    SCHLIB = "schlib"
    SYMBOL = "symbol"


def mils(um: str) -> float:
    """Micrometres (job text) to mils, rounded to internal units like MMsToCoord."""
    return um_to_iu(int(um)) / IU_PER_MIL


def height_text(um: str) -> str:
    """Footprint HEIGHT as Altium writes it: mils with up to four decimals."""
    text = f"{um_to_iu(int(um)) / IU_PER_MIL:.4f}".rstrip("0").rstrip(".")
    return f"{text}mil"


def unit(value: str) -> int:
    """Schematic job units (10 mil) to mils."""
    return int(value) * UNIT_MILS


def footprint_names(lib: am.AltiumPcbLib) -> set[str]:
    """Upper-case names of all footprints, also those added since the last save."""
    names = [fp.name for fp in lib.footprints]
    builder = getattr(lib, "_authoring_builder", None)  # new parts live here until save
    if builder is not None:
        names += [spec.footprint.name for spec in getattr(builder, "_footprints", [])]
    return {name.upper() for name in names}


def symbol_names(lib: am.AltiumSchLib) -> set[str]:
    """Upper-case library references of all symbols (Altium compares them case-insensitively)."""
    return {(s.original_name or s.name).upper() for s in lib.symbols}


@dataclass
class Library:
    """One library opened by a LIB line."""

    path: Path
    kind: str  # "PCB" or "SCH"
    doc: am.AltiumPcbLib | am.AltiumSchLib
    add: bool


@dataclass
class Creator:
    """Executes a parts/modul job line by line (state machine like the script)."""

    dropbox_root: Path | None = None
    state: State = State.IDLE
    library: Library | None = None
    skip_lib: bool = False  # the whole LIB block is skipped (file exists, missing, …)
    skip_part: bool = False  # only this footprint/symbol (ADD: name already there)
    footprint: object | None = None
    symbol: object | None = None
    symbol_name: str = ""
    child_index: int = 0  # Altium's IndexInSheet: running number of the symbol's children
    libraries: dict[Path, Library] = field(default_factory=dict)  # opened in this job
    outputs: dict[Path, bytes] = field(default_factory=dict)  # saved by LIBEND, in order
    sources: set[Path] = field(default_factory=set)  # folders of every library the job names
    log: list[str] = field(default_factory=list)
    errors: int = 0
    footprints: int = 0
    symbols: int = 0

    def error(self, text: str) -> None:
        """Log an error and count it."""
        self.errors += 1
        self.log.append(f"ERROR {text}")

    # --- dispatch ------------------------------------------------------------------------

    def execute(self, number: int, line: str) -> None:
        """Execute one job line; a line that fails is logged and the job goes on."""
        line = line.strip()
        if not line or line.startswith("#"):
            return
        f = fields(line)
        try:
            self.dispatch(f, line)
        except Exception as exc:  # the script logged any failing line and went on
            self.error(f"in line {number} ({type(exc).__name__}: {exc}): {line}")

    def dispatch(self, f: list[str], line: str) -> None:
        """Run the handler of one command."""
        match f[0]:
            case "LIB":
                self.open_library(f)
            case "LIBEND":
                self.end_library()
            case "END":
                pass  # the script ignored it as well
            case "FP" | "PAD" | "TRACK" | "DOT" | "BODY" | "FPEND":
                self.footprint_line(f, line)
            case "SYM" | "PARAM" | "MODEL" | "RECT" | "LINE" | "PIN" | "TEXTPOS" | "SYMEND":
                self.symbol_line(f, line)
            case _:
                self.error(f"unknown line: {line}")

    def finish(self) -> None:
        """Report a library that was opened but never saved (no LIBEND)."""
        self.abandon("job ended without LIBEND")
        self.library = None
        self.state = State.IDLE

    def abandon(self, reason: str) -> None:
        """Drop the open block unsaved; a later LIB sees the file as last saved, not this block."""
        if self.library is None or self.skip_lib:
            return
        self.error(f"{reason}, not saved: {self.library.path}")
        self.libraries.pop(self.library.path, None)  # forget its unsaved parts

    # --- libraries -----------------------------------------------------------------------

    def open_library(self, f: list[str]) -> None:
        """LIB|PCB/SCH|<path>[|ADD]: open a library for the following block."""
        self.abandon("LIB before LIBEND")
        kind = f[1].upper()
        add = len(f) > 3 and f[3] == "ADD"
        self.library, self.skip_lib, self.skip_part = None, False, False
        self.footprint = self.symbol = None
        self.state = State.PCBLIB if kind == "PCB" else State.SCHLIB
        if kind not in SUFFIXES:
            self.error(f"unknown library kind {f[1]!r} (PCB or SCH)")
            self.skip_lib = True
            return
        path = map_dropbox_path(f[2], self.dropbox_root, new_file=not add).resolve()
        self.sources.add(path.parent)  # a source folder even if the library is skipped (--out)
        name = "PcbLib" if kind == "PCB" else "SchLib"
        if path.suffix.lower() != SUFFIXES[kind]:
            self.error(f"{name} must end in .{name}: {path}")
            self.skip_lib = True
            return
        known = self.known_library(path)
        saved = next((p for p in self.outputs if same_file(p, path)), None)
        if known is not None:
            path = known.path  # the same file under another spelling: one library
        elif saved is not None:
            path = saved
        if add:
            if known is None and saved is None and not path.is_file():
                self.error(f"{name} missing: {path}")
                self.skip_lib = True
                return
            if known is not None:
                if known.kind != kind:
                    self.error(f"{name} is already open as another library kind: {path}")
                    self.skip_lib = True
                    return
                known.add = True  # reopened with ADD (the script reopened the saved file)
                self.library = known
            else:
                try:
                    if saved is not None:  # saved earlier in this job, then a block was dropped
                        problem, doc = None, self.load_saved(path, kind)
                    else:
                        problem = self.unreadable(path, kind)
                        doc = None if problem else self.load(path, kind)
                except Exception as exc:  # altium-monkey refuses e.g. another file kind
                    problem = f"{type(exc).__name__}: {exc}"
                if problem:
                    self.error(f"{name} cannot be read, not changed: {path} ({problem})")
                    self.skip_lib = True
                    return
                self.library = Library(path, kind, doc, add)
            self.log.append(f"{name} (add): {path}")
        else:
            if known is not None or saved is not None or path.exists():
                self.log.append(f"skipped, file already exists: {path}")
                self.skip_lib = True
                return
            doc = am.AltiumPcbLib() if kind == "PCB" else am.AltiumSchLib()
            self.library = Library(path, kind, doc, add)
            self.log.append(f"{name}: {path}")
        self.libraries[path] = self.library

    def known_library(self, path: Path) -> Library | None:
        """A library of this job that is the same file as path (also via UNC or \\\\?\\)."""
        if path in self.libraries:
            return self.libraries[path]
        return next((lib for p, lib in self.libraries.items() if same_file(p, path)), None)

    @staticmethod
    def unreadable(path: Path, kind: str) -> str | None:
        """Why an existing library cannot be extended safely (e.g. cut off), or None."""
        if path.stat().st_size == 0:
            return "empty file"
        problem = compound_problem(path)
        if problem is None and kind == "PCB":
            problem = pcblib_kind_problem(path)
        return problem

    def load_saved(self, path: Path, kind: str) -> am.AltiumPcbLib | am.AltiumSchLib:
        """Read the state of a library as saved by an earlier block of this job."""
        with tempfile.TemporaryDirectory(prefix="cfx-lib-") as folder:
            temp = Path(folder) / path.name
            temp.write_bytes(self.outputs[path])
            return self.load(temp, kind)

    @staticmethod
    def load(path: Path, kind: str) -> am.AltiumPcbLib | am.AltiumSchLib:
        """Read an existing library; refuses one altium-monkey could only read as blank."""
        logging.disable(logging.WARNING)  # altium-monkey warns about unknown fields
        try:
            doc = am.AltiumPcbLib(path) if kind == "PCB" else am.AltiumSchLib(path)
        finally:
            logging.disable(logging.NOTSET)
        broken = getattr(doc, "unreadable_source", None)
        if broken:  # saving it would replace the whole library with the new parts only
            raise ValueError(broken)
        if kind == "PCB":
            listed = pcblib_listed_count(path)
            if listed is not None and listed > len(doc.footprints):
                raise ValueError(f"lists {listed} footprints, only {len(doc.footprints)} readable")
        else:
            problem = symbol_count_problem(path, len(doc.symbols))
            if problem:
                raise ValueError(problem)
        return doc

    def end_library(self) -> None:
        """LIBEND: save the open library (to ``outputs``)."""
        if self.skip_lib or self.library is None:
            self.skip_lib = False
            self.library = None
            self.state = State.IDLE
            return
        library = self.library
        if self.state is State.SYMBOL:  # the script added a symbol only at SYMEND
            self.error(f"LIBEND before SYMEND, symbol {self.symbol_name} not added")
            library.doc.remove_symbol(self.symbol)
        elif self.state is State.FOOTPRINT:  # the script registered it at FP already
            self.error(f"LIBEND before FPEND, footprint {self.footprint.name} not finished")
        if library.kind == "SCH" and not library.add and library.path not in self.outputs:
            use_altium_sheet_size(library.doc)  # a new SchLib
        try:
            with tempfile.TemporaryDirectory(prefix="cfx-lib-") as folder:
                temp = Path(folder) / library.path.name
                library.doc.save(temp)
                data = temp.read_bytes()
        finally:  # a failed save must not leave the block open for the next LIB line
            self.library = None
            self.state = State.IDLE
        self.outputs.pop(library.path, None)  # saved again: move to the end
        self.outputs[library.path] = data
        self.log.append("  saved")

    # --- footprints ----------------------------------------------------------------------

    def footprint_line(self, f: list[str], line: str) -> None:
        """FP, PAD, TRACK, DOT, BODY, FPEND."""
        if self.skip_lib:
            return
        if self.library is None or self.library.kind != "PCB":
            self.error(f"{f[0]} outside a PcbLib block: {line}")
            return
        if f[0] == "FP":
            self.new_footprint(f)
            return
        if self.skip_part:
            if f[0] == "FPEND":
                self.skip_part = False
            return
        if self.state is not State.FOOTPRINT:
            self.error(f"{f[0]} outside a footprint (FP … FPEND): {line}")
            return
        match f[0]:
            case "PAD":
                self.add_pad(f)
            case "TRACK":
                # Altium stores a track with its lower end first (x, then y)
                start, end = sorted(((mils(f[1]), mils(f[2])), (mils(f[3]), mils(f[4]))))
                self.footprint.add_track(
                    start, end, width_mils=mils(f[5]), layer=am.PcbLayer.TOP_OVERLAY
                )
            case "DOT":
                size = um_to_iu(int(f[3]))  # radius = size div 2, line width = size
                self.footprint.add_arc(
                    center_mils=(mils(f[1]), mils(f[2])),
                    radius_mils=(size // 2) / IU_PER_MIL,
                    start_angle_degrees=0,
                    end_angle_degrees=360,
                    width_mils=size / IU_PER_MIL,
                    layer=am.PcbLayer.TOP_OVERLAY,
                )
            case "BODY":
                self.add_body(f)
            case "FPEND":
                self.footprints += 1
                self.footprint = None
                self.state = State.PCBLIB

    def new_footprint(self, f: list[str]) -> None:
        """FP|<name>|<description>|<height um>."""
        if self.state is State.FOOTPRINT:
            self.error(f"FP before FPEND: footprint {self.footprint.name} not finished")
        self.skip_part = False
        lib: am.AltiumPcbLib = self.library.doc
        name = f[1]
        if name.upper() in footprint_names(lib):
            if self.library.add:
                self.log.append(f"  skipped, footprint already exists: {name}")
            else:  # a library cannot hold two footprints of one name; keep the first
                self.error(f"footprint {name} twice in one new library, second one skipped")
            self.skip_part = True
            self.state = State.PCBLIB
            return
        self.footprint = lib.add_footprint(name, height=height_text(f[3]), description=f[2])
        self.state = State.FOOTPRINT
        self.log.append(f"  Footprint {name}")

    def add_pad(self, f: list[str]) -> None:
        """PAD|<no>|x|y|w|h|rect/round|SMD/THT|<hole>[|NPTH]."""
        through = f[7] == "THT"
        pad = self.footprint.add_pad(
            designator=f[1],
            position_mils=(mils(f[2]), mils(f[3])),
            width_mils=mils(f[4]),
            height_mils=mils(f[5]),
            shape="round" if f[6] == "round" else "rectangle",
            layer=am.PcbLayer.MULTI_LAYER if through else am.PcbLayer.TOP,
            hole_size_mils=mils(f[8]) if through else 0.0,
            plated=not (through and len(f) > 9 and f[9] == "NPTH"),
        )
        for name, value in PAD_DEFAULTS.items():
            setattr(pad, name, value)

    def add_body(self, f: list[str]) -> None:
        """BODY|<STEP file>|x|y|rot x|rot y|rot z|dz: embedded 3D body on Mechanical 1.

        As in the script, a STEP file that cannot be read is an error and adds nothing.
        """
        if len(f) < 8:
            raise ValueError("BODY needs file, x, y, rot x, rot y, rot z and dz")
        location = (mils(f[2]), mils(f[3]))
        rotation = (int(f[4]) / 1000, int(f[5]) / 1000, int(f[6]) / 1000)
        dz = mils(f[7])
        step = map_dropbox_path(f[1], self.dropbox_root)
        if not step.is_file():
            self.error(f"STEP missing: {f[1]}")
            return
        data = step.read_bytes()
        try:
            step_io.check_header(data)
            if step_io.opencascade_available():
                extent = step_io.body_bounds(step, rotation, location, dz)
            else:
                extent = step_io.fallback_bounds(data, step.name, rotation, location, dz)
        except step_io.StepError as exc:
            self.error(f"STEP not read: {step} ({exc})")
            return
        lib: am.AltiumPcbLib = self.library.doc
        # the model record keeps the placement too (M.SetState in the script)
        model = lib.add_embedded_model(
            name=step.name,
            model_data=data,
            rotation_x_degrees=rotation[0],
            rotation_y_degrees=rotation[1],
            rotation_z_degrees=rotation[2],
            z_offset_mils=dz,
        )
        body = self.footprint.add_embedded_3d_model(
            model,
            bounds_mils=extent.bounds_mils,
            overall_height_mils=extent.max_z_mils,
            location_mils=location,
            rotation_x_degrees=rotation[0],
            rotation_y_degrees=rotation[1],
            rotation_z_degrees=rotation[2],
            standoff_height_mils=dz,
            layer=am.PcbLayer.MECHANICAL_1,
        )
        body.standoff_height = round(extent.min_z_mils * IU_PER_MIL)
        body.identifier = ""  # bodies the script made carry no identifier
        self.log.append(f"    3D {step.name}")

    # --- symbols -------------------------------------------------------------------------

    def symbol_line(self, f: list[str], line: str) -> None:
        """SYM, PARAM, MODEL, RECT, LINE, PIN, TEXTPOS, SYMEND."""
        if self.skip_lib:
            return
        if self.library is None or self.library.kind != "SCH":
            self.error(f"{f[0]} outside a SchLib block: {line}")
            return
        if f[0] == "SYM":
            self.new_symbol(f)
            return
        if self.skip_part:
            if f[0] == "SYMEND":
                self.skip_part = False
            return
        if self.state is not State.SYMBOL:
            self.error(f"{f[0]} outside a symbol (SYM … SYMEND): {line}")
            return
        symbol = self.symbol
        if f[0] in ("PARAM", "RECT", "LINE", "PIN"):
            index, self.child_index = self.child_index, self.child_index + 1
        match f[0]:
            case "PARAM":
                parameter = symbol.add_parameter(
                    f[1], f[2], is_hidden=True, index_in_sheet=index, owner_part_id=-1
                )
                parameter.color = TEXT_COLOUR
                if is_link(f[2]):
                    parameter.font_id = underlined_font_id(self.library.doc)
            case "MODEL":
                implementation = symbol.add_footprint(f[1], description="Footprint")
                implementation.model_datafiles = []  # no library path, as in the script
                implementation.datafile_count = 0
            case "RECT":
                shape = symbol.add_rectangle(
                    unit(f[2]),
                    unit(f[3]),
                    unit(f[4]),
                    unit(f[5]),
                    color=RECT_LINE,
                    area_color=RECT_AREA,
                    line_width=LineWidth.SMALL,
                    is_solid=True,
                    owner_part_id=int(f[1]),
                )
                shape.index_in_sheet = index
            case "LINE":
                shape = symbol.add_line(
                    unit(f[2]),
                    unit(f[3]),
                    unit(f[4]),
                    unit(f[5]),
                    color=LINE_COLOUR,
                    line_width=LineWidth.SMALL,
                    owner_part_id=int(f[1]),
                )
                shape.index_in_sheet = index
            case "PIN":
                self.add_pin(f)
            case "TEXTPOS":
                for designator in symbol.designators:
                    designator.location = type(designator.location).from_mils(
                        unit(f[1]), unit(f[2])
                    )
                for parameter in symbol.parameters:
                    if parameter.name == "Comment":
                        parameter.location = type(parameter.location).from_mils(
                            unit(f[3]), unit(f[4])
                        )
            case "SYMEND":
                symbol.component_record = new_component_record(symbol)
                self.symbols += 1
                self.log.append(f"  Symbol {self.symbol_name}")
                self.symbol = None
                self.state = State.SCHLIB

    def new_symbol(self, f: list[str]) -> None:
        """SYM|<lib ref>|<designator>|<comment>|<description>|<part count>."""
        if self.state is State.SYMBOL:
            self.error(f"SYM before SYMEND: symbol {self.symbol_name} not finished")
            self.library.doc.remove_symbol(self.symbol)
        self.skip_part = False
        lib: am.AltiumSchLib = self.library.doc
        name = f[1]
        if name.upper() in symbol_names(lib):
            if self.library.add:
                self.log.append(f"  skipped, symbol already exists: {name}")
            else:
                self.error(f"symbol {name} twice in one new library, second one skipped")
            self.skip_part = True
            self.state = State.SCHLIB
            return
        part_count = int(f[5])
        try:
            symbol = lib.add_symbol(name, f[4])
        except ValueError as exc:  # e.g. names over 31 characters (gap, see research/m1a.md)
            self.error(f"symbol {name} not added: {exc}")
            self.skip_part = True
            self.state = State.SCHLIB
            return
        symbol.set_part_count(part_count)
        designator = symbol.add_designator(f[2], color=TEXT_COLOUR, owner_part_id=-1)
        comment = symbol.add_parameter("Comment", f[3], owner_part_id=-1)
        comment.color = TEXT_COLOUR
        designator.owner_part_id = comment.owner_part_id = -1
        self.symbol, self.symbol_name, self.child_index = symbol, name, 0
        self.state = State.SYMBOL

    def add_pin(self, f: list[str]) -> None:
        """PIN|part|no|name|x|y|orientation|electrical|length|name shown|no shown."""
        pin = make_sch_pin(
            designator=f[2],
            name=f[3],
            location_mils=am.SchPointMils.from_mils(unit(f[4]), unit(f[5])),
            orientation=list(Rotation90)[int(f[6])],
            electrical_type=PinElectrical(int(f[7])),
            length_mils=unit(f[8]),
            name_visible=f[9] == "1",
            designator_visible=f[10] == "1",
            owner_part_id=int(f[1]),
        )
        pin.is_not_accessible = True  # as in every Altium-written pin of the libraries
        self.symbol.add_pin(pin)

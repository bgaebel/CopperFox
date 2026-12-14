"""Execute a job.txt of the Altium project template, as PlaceFromNetlist.pas did in Altium.

The template's ``build_job.py`` writes the job; lines (coordinates in Altium units, 1 = 10 mil)::

    PROJECT|<PrjPcb>                         noted only
    DOC|<SchDoc>|<sheet no>                  start a sheet (from --blank or the existing file)
    PARAM|<name>|<value>                     sheet parameter (title block)
    COMP|<lib>|<lib ref>|<des>|x|y|rot|part|<comment>|<value>|<footprint>|<name=val^...>
    WIRE|x1|y1|x2|y2
    NETLABEL|x|y|<text>
    POWER|x|y|<net>|<style>|<orientation>
    PORT|x|y|<name>|<io type>|<width>
    NOERC|x|y
    JUNCTION|x|y
    PARAMSET|x|y|orient|<name>|<class name>|<description 1>|<rule 1>|...
    TEXT|x|y|<text>
    SHEETSYM|x|y|<width>|<height>|<designator>|<file>     x/y top left
    ENTRY|<name>|<side 0=left 1=right>|<distance from top>|<io type>
    HARNESS|x|y|<width>|<height>|<type>|<primary position>  x/y top left
    HENTRY|<name>|<side 0=left 1=right>|<distance from top>
    SIGHARNESS|x1|y1|x2|y2
    SAVE / END

Paths in the job that do not exist on this computer are mapped by their part after
"\\Dropbox\\" onto the local Dropbox folder. Not yet done (gap L8, milestone M1b):
automatic junctions, Altium's autoposition of designator and comment, sheet numbers.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path, PureWindowsPath

import altium_monkey as am

UNIT_MILS = 10  # one job unit in mils

# Colours that Altium's default objects (SchObjectFactory with eCreate_Default, as used by
# PlaceFromNetlist) carry, read from sheets PlaceFromNetlist wrote (DA08_CPU, 14.12.2026).
# Text objects there use FontID 1, the sheet's system font (see system_font()).
DARK_RED = am.ColorValue(128)  # net labels, ports, power ports, junctions, sheet symbols
NAVY = am.ColorValue(8388608)  # wires, free text, sheet name and file name
LIGHT_YELLOW = am.ColorValue(8454143)  # port and sheet entry fill
LIGHT_GREEN = am.ColorValue(8454016)  # sheet symbol fill
HARNESS_TEXT = am.ColorValue(7354880)  # harness entry text (DA08_CPU_Probe, 10.12.2026)
# Object types a job places. A sheet holding any of them is already filled; labels, parameters
# and polylines are left out because the blank sheet's title block consists of them.
PLACED_TYPES = {
    "AltiumSchComponent",
    "AltiumSchWire",
    "AltiumSchNetLabel",
    "AltiumSchPowerPort",
    "AltiumSchPort",
    "AltiumSchNoErc",
    "AltiumSchJunction",
    "AltiumSchParameterSet",
    "AltiumSchSheetSymbol",
    "AltiumSchHarnessConnector",
    "AltiumSchSignalHarness",
}


class State(Enum):
    """Where the executor stands while reading the job."""

    NO_SHEET = "no sheet"  # before the first DOC or after SAVE
    SHEET = "sheet"  # a sheet is open
    SKIPPED = "skipped"  # the sheet of the current DOC block is refused; skip to the next DOC
    DONE = "done"  # END read


@dataclass
class Executor:
    """Executes job lines one by one; holds the open sheet and its open container objects.

    Saved sheets are collected in ``outputs`` (target path -> file contents); the caller
    writes them, in place through the guard or into a copy folder.
    """

    blank: Path | None
    dropbox_root: Path | None
    force: bool = False
    state: State = State.NO_SHEET
    doc: am.AltiumSchDoc | None = None
    target: Path | None = None
    font: am.SchFontSpec | None = None  # system font of the open sheet
    sheet_symbol: object | None = None  # receives ENTRY lines
    harness: object | None = None  # receives HENTRY lines
    harness_pending: bool = False  # harness built, not yet added to the sheet
    log: list[str] = field(default_factory=list)
    errors: int = 0
    outputs: dict[Path, bytes] = field(default_factory=dict)
    sources: set[Path] = field(default_factory=set)  # folders of every sheet the job names
    symbol_names: dict[Path, dict[str, str]] = field(default_factory=dict)

    # --- helpers ---------------------------------------------------------------------------

    def storage_name(self, library: Path, lib_ref: str) -> str:
        """Name under which a symbol is stored in its SchLib.

        OLE storage names cannot hold some characters (e.g. ':'), so Altium stores the symbol
        "Jumper 1:1" as "Jumper 1_1"; altium-monkey looks symbols up by the stored name.
        """
        names = self.symbol_names.get(library)
        if names is None:
            names = {}
            for symbol in am.AltiumSchLib(library).symbols:
                names[symbol.name] = symbol.name
                names.setdefault(symbol.original_name or symbol.name, symbol.name)
            self.symbol_names[library] = names
        return names.get(lib_ref, lib_ref)

    def error(self, text: str) -> None:
        """Log an error and count it."""
        self.errors += 1
        self.log.append(f"ERROR {text}")

    def map_path(self, stored: str) -> Path:
        """Return the job path, or its counterpart in the local Dropbox folder."""
        path = Path(stored)
        if path.exists() or self.dropbox_root is None:
            return path
        parts = PureWindowsPath(stored).parts
        lowered = [p.lower() for p in parts]
        if "dropbox" in lowered:
            rest = parts[lowered.index("dropbox") + 1 :]
            mapped = self.dropbox_root.joinpath(*rest)
            if mapped.exists():
                return mapped
        return path

    # --- dispatch ------------------------------------------------------------------------

    def execute(self, number: int, line: str) -> None:
        """Execute one job line."""
        fields = line.split("|")
        command = fields[0]
        # Like PlaceFromNetlist (CurSym, CurHarn), ENTRY and HENTRY lines go to the last sheet
        # symbol or harness of the sheet, even with other lines in between.
        match (self.state, command):
            case (_, ""):
                return
            case (State.DONE, _):
                self.log.append(f"ignored after END (line {number}): {line}")
            case (_, "END"):
                if self.state is State.SHEET:
                    self.error(f"job ended without SAVE: {self.target}")
                self.state = State.DONE
            case (_, "PROJECT"):
                self.log.append(f"Project: {self.map_path(fields[1])}")
            case (_, "DOC"):
                self.open_doc(fields)
            case (State.SKIPPED, _):
                return
            case (State.NO_SHEET, _):
                self.log.append(f"skipped (no sheet, line {number}): {line}")
            case (State.SHEET, "SAVE"):
                self.save_doc()
            case (State.SHEET, _):
                if command != "HENTRY":
                    self.flush_harness()
                handler = getattr(self, f"place_{command.lower()}", None)
                if handler is None:
                    self.error(f"unknown command in line {number}: {line}")
                    return
                try:
                    handler(fields)
                except Exception as exc:  # one bad line must not stop the job
                    self.error(f"line {number}: {line} ({type(exc).__name__}: {exc})")

    # --- project and sheets ----------------------------------------------------------------

    def open_doc(self, fields: list[str]) -> None:
        """DOC|<SchDoc>|<no>: start a sheet from the blank sheet or from the existing file.

        The sheet is written back to the file named in the job. Like PlaceFromNetlist, the
        executor does not clear sheets: an existing sheet that already holds components would
        get everything twice, so it is refused unless the job starts from a blank sheet.
        """
        if self.state is State.SHEET:
            self.error(f"sheet not saved before next DOC: {self.target}")
        if len(fields) < 2 or not fields[1]:
            self.error(f"DOC line without sheet: {'|'.join(fields)}")
            self.state = State.SKIPPED
            return
        stored = self.map_path(fields[1])
        self.sources.add(stored.resolve().parent)
        start = self.blank if self.blank is not None else stored
        self.state = State.NO_SHEET
        self.sheet_symbol = self.harness = None
        self.harness_pending = False
        if not start.is_file():
            self.error(f"sheet not found: {start}")
            self.state = State.SKIPPED
            return
        try:
            doc = am.AltiumSchDoc(start)
        except Exception as exc:  # unreadable file: log it and go on with the next DOC
            self.error(f"sheet not readable: {start} ({type(exc).__name__}: {exc})")
            self.state = State.SKIPPED
            return
        placed = sum(type(o).__name__ in PLACED_TYPES for o in doc.objects)
        if self.blank is None and placed and not self.force:
            self.error(
                f"sheet already holds {placed} placed objects, the job would place everything "
                f"twice: {stored} (blank it with build_job.py --blatt, or --force)"
            )
            self.state = State.SKIPPED
            return
        self.doc, self.font, self.target = doc, system_font(doc), stored
        self.state = State.SHEET
        self.log.append(f"Sheet: {self.target} (from {start.name})")

    def save_doc(self) -> None:
        """SAVE: keep the finished sheet for writing."""
        try:
            self.flush_harness()
            with tempfile.TemporaryDirectory(prefix="cfx-") as folder:
                temp = Path(folder) / self.target.name
                if self.doc.save(temp) is False or not temp.is_file():
                    self.error(f"save failed: {self.target}")
                else:
                    self.outputs[self.target] = temp.read_bytes()
        except Exception as exc:  # one sheet must not stop the job
            self.error(f"save failed: {self.target} ({type(exc).__name__}: {exc})")
        self.doc, self.state = None, State.NO_SHEET

    # --- objects ---------------------------------------------------------------------------

    @staticmethod
    def point(x: str, y: str) -> am.SchPointMils:
        """Job coordinates (10 mil units) as a point in mils."""
        return am.SchPointMils(int(x) * UNIT_MILS, int(y) * UNIT_MILS)

    def place_param(self, f: list[str]) -> None:
        """PARAM|<name>|<value>: set a sheet parameter, add it hidden if missing."""
        name, value = f[1], f[2]
        for parameter in self.doc.parameters:
            if getattr(parameter, "name", "").upper() == name.upper():
                parameter.text = value
                return
        self.doc.add_object(
            am.make_sch_parameter(
                location_mils=am.SchPointMils(0, 0), name=name, text=value, hidden=True
            )
        )

    def place_comp(self, f: list[str]) -> None:
        """COMP|...: place a component from its SchLib and set comment, value, footprint."""
        f = f + [""] * (12 - len(f))
        library = self.map_path(f[1])
        lib_ref, designator = f[2], f[3]
        x, y = int(f[4]) * UNIT_MILS, int(f[5]) * UNIT_MILS
        stored = self.storage_name(library, lib_ref)
        component = self.doc.add_component_from_library(
            library, stored, designator, x, y, orientation=int(f[6]), part_id=int(f[7])
        )
        component.lib_reference = lib_ref  # the real name, not the storage name
        # As Altium stores a component loaded from a library: design item = library reference,
        # library path "*" (also keeps the local path of this computer out of the file).
        component.design_item_id = lib_ref
        component.library_path = "*"
        comment, value, footprint, extra = f[8], f[9], f[10], f[11]
        if comment:
            set_component_parameter(component, "Comment", comment)
        if value:
            set_component_parameter(component, "VALUE", value)
        if footprint:
            set_current_footprint(component, footprint)
        for pair in filter(None, extra.split("^")):
            name, _, text = pair.partition("=")
            if name:
                set_component_parameter(component, name, text)
        self.log.append(f"  Component {designator}")

    def place_wire(self, f: list[str]) -> None:
        """WIRE|x1|y1|x2|y2."""
        self.doc.add_object(
            am.make_sch_wire(
                points_mils=[self.point(f[1], f[2]), self.point(f[3], f[4])], color=NAVY
            )
        )

    def place_netlabel(self, f: list[str]) -> None:
        """NETLABEL|x|y|<text>."""
        self.doc.add_object(
            am.make_sch_net_label(
                location_mils=self.point(f[1], f[2]), text=f[3], font=self.font, color=DARK_RED
            )
        )

    def place_power(self, f: list[str]) -> None:
        """POWER|x|y|<net>|<style>|<orientation>."""
        self.doc.add_object(
            am.make_sch_power_port(
                location_mils=self.point(f[1], f[2]),
                text=f[3],
                style=am.PowerObjectStyle(int(f[4])),
                orientation=am.TextOrientation(int(f[5])),
                show_net_name=True,
                font=self.font,
                color=DARK_RED,
            )
        )

    def place_port(self, f: list[str]) -> None:
        """PORT|x|y|<name>|<io type>|<width>."""
        self.doc.add_object(
            am.make_sch_port(
                location_mils=self.point(f[1], f[2]),
                name=f[3],
                io_type=am.PortIOType(int(f[4])),
                width_mils=int(f[5]) * UNIT_MILS,
                font=self.font,
                border_color=DARK_RED,
                fill_color=LIGHT_YELLOW,
                text_color=DARK_RED,
            )
        )

    def place_noerc(self, f: list[str]) -> None:
        """NOERC|x|y."""
        self.doc.add_object(am.make_sch_no_erc(location_mils=self.point(f[1], f[2])))

    def place_junction(self, f: list[str]) -> None:
        """JUNCTION|x|y."""
        self.doc.add_object(
            am.make_sch_junction(location_mils=self.point(f[1], f[2]), color=DARK_RED)
        )

    def place_text(self, f: list[str]) -> None:
        """TEXT|x|y|<text>."""
        self.doc.add_object(
            am.make_sch_text_string(
                location_mils=self.point(f[1], f[2]), text=f[3], font=self.font, color=NAVY
            )
        )

    def place_paramset(self, f: list[str]) -> None:
        """PARAMSET|x|y|orient|<name>|<class>|<description>|<rule>|...: net class and rules."""
        location = self.point(f[1], f[2])
        parameter_set = am.make_sch_parameter_set(
            location_mils=location, name=f[4], orientation=am.Rotation90(int(f[3]))
        )
        self.doc.add_object(parameter_set)
        class_name = am.make_sch_parameter(
            location_mils=location, name="ClassName", text=f[5], hidden=True
        )
        self.doc.add_object(class_name, owner=parameter_set)
        index = 6
        while index + 1 < len(f) and f[index + 1]:
            rule = am.make_sch_parameter(
                location_mils=location, name="Rule", text=f[index + 1], hidden=True
            )
            rule.description = f[index]
            self.doc.add_object(rule, owner=parameter_set)
            index += 2

    def place_sheetsym(self, f: list[str]) -> None:
        """SHEETSYM|x|y|<width>|<height>|<designator>|<file>: x/y is the top-left corner."""
        x, y = int(f[1]) * UNIT_MILS, int(f[2]) * UNIT_MILS
        width, height = int(f[3]) * UNIT_MILS, int(f[4]) * UNIT_MILS
        symbol = am.make_sch_sheet_symbol(
            bounds_mils=am.SchRectMils(x, y, x + width, y - height),
            border_width=am.LineWidth.SMALLEST,
            border_color=DARK_RED,
            fill_color=LIGHT_GREEN,
        )
        # The factory already attaches empty name and file name labels: replace them.
        symbol.set_sheet_name(
            am.make_sch_sheet_name(
                text=f[5], location_mils=am.SchPointMils(x, y + 100), font=self.font, color=NAVY
            )
        )
        symbol.set_file_name(
            am.make_sch_file_name(
                text=f[6], location_mils=am.SchPointMils(x, y), font=self.font, color=NAVY
            )
        )
        self.doc.add_object(symbol)
        self.sheet_symbol = symbol
        self.log.append(f"  Sheet symbol {f[5]}")

    def place_entry(self, f: list[str]) -> None:
        """ENTRY|<name>|<side>|<distance from top>|<io type>: entry of the last sheet symbol."""
        if self.sheet_symbol is None:
            self.error(f"ENTRY without sheet symbol: {'|'.join(f)}")
            return
        entry = am.make_sch_sheet_entry(
            name=f[1],
            side=am.SheetEntrySide(int(f[2])),
            distance_from_top_mils=int(f[3]) * UNIT_MILS,
            io_type=am.SchSheetEntryIOType(int(f[4])),
            font=self.font,
            border_color=DARK_RED,
            fill_color=LIGHT_YELLOW,
            text_color=DARK_RED,
        )
        self.doc.add_object(entry, owner=self.sheet_symbol)

    def place_harness(self, f: list[str]) -> None:
        """HARNESS|x|y|<width>|<height>|<type>|<primary position>: x/y is the top-left corner.

        altium-monkey takes the type label and the entries only before the connector is added
        to the sheet, so the connector is added when the first line after its HENTRY lines
        comes (as FlushHarn in PlaceFromNetlist.pas).
        """
        x, y = int(f[1]) * UNIT_MILS, int(f[2]) * UNIT_MILS
        width, height = int(f[3]) * UNIT_MILS, int(f[4]) * UNIT_MILS
        connector = am.make_sch_harness_connector(
            bounds_mils=am.SchRectMils(x, y, x + width, y - height),
            primary_position_mils=int(f[6]) * UNIT_MILS,
        )
        connector.set_type_label(
            am.make_sch_harness_type(
                text=f[5], location_mils=am.SchPointMils(x, y), font=self.font, color=NAVY
            )
        )
        self.harness, self.harness_pending = connector, True
        self.log.append(f"  Harness {f[5]}")

    def place_hentry(self, f: list[str]) -> None:
        """HENTRY|<name>|<side>|<distance from top>: entry of the last harness connector."""
        if self.harness is None or not self.harness_pending:
            self.error(f"HENTRY without harness: {'|'.join(f)}")
            return
        self.harness.add_entry(
            am.make_sch_harness_entry(
                name=f[1],
                distance_from_top_mils=int(f[3]) * UNIT_MILS,
                side=am.SchHarnessConnectorSide(int(f[2])),
                font=self.font,
                text_color=HARNESS_TEXT,
            )
        )

    def flush_harness(self) -> None:
        """Add a finished harness connector to the sheet."""
        if self.harness_pending:
            self.doc.add_object(self.harness)
            self.harness_pending = False

    def place_sigharness(self, f: list[str]) -> None:
        """SIGHARNESS|x1|y1|x2|y2."""
        self.doc.add_object(
            am.make_sch_signal_harness(
                points_mils=[self.point(f[1], f[2]), self.point(f[3], f[4])],
                line_width=am.LineWidth.SMALL,
            )
        )


def system_font(doc: am.AltiumSchDoc) -> am.SchFontSpec:
    """Font 1 of the sheet, which Altium's default objects use."""
    record = doc.sheet.serialize_to_record()
    return am.SchFontSpec(
        name=str(record.get("FontName1", "Times New Roman")),
        size=int(record.get("Size1", 10)),
        bold=record.get("Bold1") == "T",
        italic=record.get("Italic1") == "T",
        underline=record.get("Underline1") == "T",
        strikeout=record.get("StrikeOut1") == "T",
    )


def set_component_parameter(component: object, name: str, text: str) -> None:
    """Set a component parameter like PlaceFromNetlist: existing one, else a new hidden one."""
    for parameter in component.parameters:
        if (getattr(parameter, "name", "") or "").upper() == name.upper():
            parameter.text = text
            return
    component.add_parameter(name, text, visible=False)


def set_current_footprint(component: object, footprint: str) -> None:
    """Rename the current PCB footprint model, as PlaceFromNetlist does."""
    for child in component.parameters:
        for implementation in getattr(child, "children", []) or []:
            model_type = (getattr(implementation, "model_type", "") or "").upper()
            if model_type == "PCBLIB" and getattr(implementation, "is_current", False):
                implementation.model_name = footprint


def dropbox_root_of(path: Path) -> Path | None:
    """The Dropbox folder that contains path, if any."""
    for parent in [path, *path.parents]:
        if parent.name.lower() == "dropbox":
            return parent
    return None

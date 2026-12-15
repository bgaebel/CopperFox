"""Bring parts in SchLibs and placed parts in SchDocs into line, as NormalizeLibParams.pas did.

The template's ``normalize_libs.py`` writes the job ``libparams_job.txt`` (Windows-1252)::

    LIB|<SchLib>                    open a library
    COMP|<lib ref>                  select a symbol (case-insensitive)
    DEL|<name>                      remove the parameters of exactly this name
    SET|<name>|<value>              set a parameter (name case-insensitive, renamed to the
                                    job's spelling); a missing one is added hidden
    FPLOCAL                         footprint models without library binding ("Any"): every
                                    PCB model is added anew with name, description, pin map
    CMPLOCAL|<library name>         detach the part from the Altium Content Vault (the six vault
                                    GUIDs go, SourceLibraryName = library name or *)
    PINTYPE|<pin>|<type>            electrical type of a pin: Input, IO, Output, OpenCollector,
                                    Passive, HiZ, OpenEmitter, Power
    COMPEND / LIBEND                LIBEND saves the library if anything changed
    SHEET|<SchDoc>                  open a schematic sheet
    INST|<lib ref>|<library name>   every placed part with this lib ref: CMPLOCAL + FPLOCAL
    DES|<designator>                select placed parts (all parts of a multi-part component)
                                    for SET and CMPLOCAL
    SHEETEND / END

Like the script, every SET, FPLOCAL model, CMPLOCAL and PINTYPE counts as a change, also when
nothing differs, and a file is saved only when its block changed something. Unlike the script,
misplaced and unknown lines are errors (it ignored them), a block of the same file later in the
job continues where the last saved block left it, and an unsaved block is dropped with an error
(research/m1a.md lists the differences). Documents are returned as bytes in ``outputs``; the
caller writes them and the log through the write guard.
"""

from __future__ import annotations

import logging
import re
import string
import tempfile
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import altium_monkey as am
from altium_monkey.altium_record_sch__designator import AltiumSchDesignator
from altium_monkey.altium_record_sch__implementation import (
    AltiumSchImplementation,
    AltiumSchImplementationList,
    AltiumSchMapDefiner,
    AltiumSchMapDefinerList,
)
from altium_monkey.altium_record_sch__parameter import AltiumSchParameter
from altium_monkey.altium_record_types import CoordPoint
from altium_monkey.altium_sch_enums import PinElectrical
from altium_monkey.altium_schlib import _create_record_object
from altium_monkey.altium_symbol_transform import to_schematic_space

from copperfox.guard import same_file
from copperfox.io.handoff import map_dropbox_path
from copperfox.io.pcb import compound_problem
from copperfox.io.sch import mark_saved_by_altium, new_unique_id, symbol_count_problem

PIN_TYPES = {
    "Input": 0,
    "IO": 1,
    "Output": 2,
    "OpenCollector": 3,
    "Passive": 4,
    "HiZ": 5,
    "OpenEmitter": 6,
    "Power": 7,
}
VAULT_FIELDS = (
    "VaultGUID",
    "ItemGUID",
    "RevisionGUID",
    "SymbolVaultGUID",
    "SymbolItemGUID",
    "SymbolRevisionGUID",
)
PARAMETER_COLOUR = 0x800000  # Altium's colour of a new parameter (eCreate_Default)


class Block(Enum):
    """Which kind of document block is open."""

    NONE = "none"
    LIB = "lib"
    SHEET = "sheet"


@dataclass
class Document:
    """One SchLib or SchDoc named by a LIB or SHEET line."""

    path: Path
    kind: Block
    doc: am.AltiumSchLib | am.AltiumSchDoc
    shown: str = ""  # SchLib: the symbol Altium's editor shows on opening (upper case)


def fld(f: list[str], n: int) -> str:
    """Field n of a line, '' when missing (like Fld in the script)."""
    return f[n] if n < len(f) else ""


def natural_key(name: str) -> list:
    """Sort key like Windows Explorer: digit runs by value, text case-insensitive
    (Altium lists 74LVC1G79 before 18650, 24AA0x before 24AA02)."""
    return [
        (0, int(run), "") if run.isdigit() else (1, 0, run.casefold())
        for run in re.findall(r"\d+|\D+", name)
    ]


def symbol_name(symbol) -> str:
    return symbol.original_name or symbol.name


def first_shown(lib: am.AltiumSchLib) -> str:
    """The symbol Altium's editor shows when it opens the library: the first in its list."""
    names = [symbol_name(s) for s in lib.symbols]
    return min(names, key=natural_key).upper() if names else ""


def plain_parameters(owner) -> list[AltiumSchParameter]:
    """Parameters of a symbol or placed part, without designator and pin/model parameters."""
    return [p for p in owner.parameters if type(p) is AltiumSchParameter]


def find_parameter(owner, name: str, exact: bool) -> AltiumSchParameter | None:
    """First parameter of this name (DEL: exact, SET: case-insensitive, as in the script)."""
    for p in plain_parameters(owner):
        if p.name == name if exact else upper(p.name or "") == upper(name):
            return p
    return None


def is_comment(p: AltiumSchParameter) -> bool:
    return (p.name or "").casefold() == "comment"


def text_before_name(p: AltiumSchParameter, value: str) -> None:
    """Altium writes Text before Name; a parameter saved with empty text has no Text key yet."""
    raw = getattr(p, "_raw_record", None)
    if raw is None or any(k.casefold() == "text" for k in raw):
        return
    items = list(raw.items())
    at = next((k for k, (key, _) in enumerate(items) if key.casefold() == "name"), len(items))
    items.insert(at, ("Text", value))
    raw.clear()
    raw.update(items)


_ASCII_UPPER = str.maketrans(string.ascii_lowercase, string.ascii_uppercase)


def upper(text: str) -> str:
    """Upper case as the script's UpperCase: only a-z (so "Maße" and "MASSE" stay different)."""
    return text.translate(_ASCII_UPPER)


def _tail_object(o) -> bool:
    """Designator, Comment and model list: the objects that close a symbol or placed part."""
    if isinstance(o, (AltiumSchDesignator, AltiumSchImplementationList)):
        return True
    return type(o) is AltiumSchParameter and is_comment(o)


def designator_text(component) -> str:
    """Designator of a placed part (the same on every part of a multi-part component)."""
    d = next((p for p in component.parameters if isinstance(p, AltiumSchDesignator)), None)
    return d.text if d is not None else ""


def find_symbol(lib: am.AltiumSchLib, lib_ref: str):
    """Symbol with this library reference (case-insensitive; also names with ':' or > 31)."""
    key = upper(lib_ref)
    for symbol in lib.symbols:
        if upper(symbol.original_name or symbol.name) == key:
            return symbol
    return next((s for s in lib.symbols if upper(s.name) == key), None)


def set_record_field(record: dict, key: str, value: str) -> None:
    """Set a field of a raw record in place (or append it); drops its %UTF8% copy."""
    for k in [k for k in record if k.lower() == "%utf8%" + key.lower()]:
        del record[k]
    for k in record:
        if k.lower() == key.lower():
            record[k] = value
            return
    record[key] = value


def drop_record_field(record: dict, key: str) -> None:
    for k in [k for k in record if k.lower() in (key.lower(), "%utf8%" + key.lower())]:
        del record[k]


def implementation_record(name: str, description: str, current: bool) -> dict[str, str]:
    """A footprint model without library binding, as Altium writes it (FPLOCAL)."""
    record = {"RECORD": "45", "OwnerIndex": "0", "IndexInSheet": "-1"}
    if description:
        record["Description"] = description
    record |= {"ModelName": name, "ModelType": "PCBLIB"}
    if current:
        record["IsCurrent"] = "T"
    record["UniqueID"] = new_unique_id()
    return record


def bare_definer(definer) -> dict:
    """A map definer as a raw record without its place in the old tree."""
    record = dict(definer.serialize_to_record())
    record.pop("OwnerIndex", None)
    record.pop("IndexInSheet", None)
    return record


def current_name(models) -> str:
    """The name of the model(s) to mark current, as the script chose it: the last current
    model, else the first model. Every model of that name becomes current (Altium keeps both
    flags when two models share the name, ISO7762FDBQR in research/m1a.md)."""
    current = [m.model_name for m in models if m.is_current]
    return current[-1] if current else models[0].model_name


@dataclass
class Normalizer:
    """Executes a libparams job line by line (state machine like the script)."""

    dropbox_root: Path | None = None
    block: Block = Block.NONE
    document: Document | None = None
    skip_block: bool = False  # LIB/SHEET failed: its lines are skipped (error already logged)
    changes: int = 0  # changes of the open block
    symbol: object | None = None  # COMP selection
    parts: list | None = None  # DES selection
    selection_failed: bool = False  # COMP/DES found nothing: following lines are skipped
    documents: dict[Path, Document] = field(default_factory=dict)
    outputs: dict[Path, bytes] = field(default_factory=dict)  # saved documents, in order
    sources: set[Path] = field(default_factory=set)  # folders of every file the job names
    log: list[str] = field(default_factory=list)
    errors: int = 0
    saved_libraries: int = 0
    saved_sheets: int = 0
    unchanged: int = 0

    def error(self, text: str, indent: str = "") -> None:
        """Log an error and count it."""
        self.errors += 1
        self.log.append(f"{indent}ERROR {text}")

    # --- dispatch ------------------------------------------------------------------------

    def execute(self, number: int, line: str) -> None:
        """Execute one job line; a line that fails is logged and the job goes on."""
        if not line.strip() or line.lstrip().startswith("#"):
            return
        f = line.split("|")  # values keep their spaces, as in the script
        try:
            self.dispatch(f, line)
        except Exception as exc:  # the script logged any failing line and went on
            self.error(f"in line {number} ({type(exc).__name__}: {exc}): {line}")

    def dispatch(self, f: list[str], line: str) -> None:
        """Run the handler of one command."""
        match f[0]:
            case "LIB":
                self.open_document(fld(f, 1), Block.LIB)
            case "SHEET":
                self.open_document(fld(f, 1), Block.SHEET)
            case "LIBEND":
                self.end_document(Block.LIB, line)
            case "SHEETEND":
                self.end_document(Block.SHEET, line)
            case "COMPEND":
                self.clear_selection()
            case "END":
                pass  # the script ignored it as well
            case "COMP":
                if self.inside(Block.LIB, line):
                    self.select_symbol(fld(f, 1))
            case "DES":
                if self.inside(Block.SHEET, line):
                    self.select_parts(fld(f, 1))
            case "INST":
                if self.inside(Block.SHEET, line):
                    self.instances(fld(f, 1), fld(f, 2))
            case "SET":
                if len(f) > 3:  # the script silently dropped everything after a second '|'
                    self.error(f"SET value must not contain '|': {line}")
                elif self.selected(line, parts_allowed=True):
                    for owner in self.selection():
                        self.set_parameter(owner, fld(f, 1), fld(f, 2))
            case "CMPLOCAL":
                if self.selected(line, parts_allowed=True):
                    for owner in self.selection():
                        self.component_local(owner, fld(f, 1))
            case "DEL":
                if self.selected(line, parts_allowed=False):
                    self.delete_parameter(self.symbol, fld(f, 1))
            case "FPLOCAL":
                if self.selected(line, parts_allowed=False):
                    self.footprints_local(self.symbol)
            case "PINTYPE":
                if self.selected(line, parts_allowed=False):
                    self.pin_type(fld(f, 1), fld(f, 2))
            case _:
                self.error(f"unknown line: {line}")

    def inside(self, block: Block, line: str) -> bool:
        """True if the line may run: its block is open (and was readable)."""
        if self.block is not block:
            name = "LIB" if block is Block.LIB else "SHEET"
            self.error(f"{line.split('|')[0]} outside a {name} block: {line}")
            return False
        return not self.skip_block

    def selected(self, line: str, parts_allowed: bool) -> bool:
        """True if the line has a selection to act on (COMP, or DES where allowed)."""
        if self.block is Block.NONE:
            self.error(f"{line.split('|')[0]} outside a LIB or SHEET block: {line}")
            return False
        if self.skip_block or self.selection_failed:
            return False  # the failed LIB/SHEET/COMP/DES was reported once
        if self.symbol is not None or (parts_allowed and self.parts is not None):
            return True
        if self.parts is not None:  # the script's Comp was Nil after DES: it did nothing
            self.error(f"{line.split('|')[0]} applies to a COMP selection, not to DES: {line}")
        else:
            needs = "COMP or DES" if parts_allowed else "COMP"
            self.error(f"{line.split('|')[0]} without {needs}: {line}")
        return False

    def selection(self) -> list:
        return [self.symbol] if self.symbol is not None else list(self.parts or [])

    def clear_selection(self) -> None:
        self.symbol = None
        self.parts = None
        self.selection_failed = False

    # --- documents -----------------------------------------------------------------------

    def open_document(self, stored: str, kind: Block) -> None:
        """LIB|<SchLib> or SHEET|<SchDoc>: open a document for the following block."""
        self.abandon("LIB before LIBEND" if self.block is Block.LIB else "SHEET before SHEETEND")
        self.block, self.document, self.skip_block, self.changes = kind, None, False, 0
        self.clear_selection()
        path = map_dropbox_path(stored, self.dropbox_root).resolve()
        self.sources.add(path.parent)  # a source folder even if nothing is saved there (--out)
        suffix, name = (".schlib", "SchLib") if kind is Block.LIB else (".schdoc", "SchDoc")
        if path.suffix.lower() != suffix:
            self.error(f"{'LIB' if kind is Block.LIB else 'SHEET'} needs a .{name}: {path}")
            self.skip_block = True
            return
        known = next((d for p, d in self.documents.items() if same_file(p, path)), None)
        if known is not None:
            if known.kind is not kind:
                self.error(f"{path} is already open as another kind of document")
                self.skip_block = True
                return
            self.document = known  # continues where the last saved block left it
        else:
            saved = next((p for p in self.outputs if same_file(p, path)), None)
            if saved is None and not path.is_file():
                self.error(f"file missing: {path}")
                self.skip_block = True
                return
            try:
                doc = self.load(saved or path, kind, self.outputs.get(saved))
            except Exception as exc:
                self.error(f"{name} cannot be read, not changed: {path} ({exc})")
                self.skip_block = True
                return
            self.document = Document(saved or path, kind, doc)
            if kind is Block.LIB:
                self.document.shown = first_shown(doc)
            self.documents[self.document.path] = self.document
        self.log.append(f"{'Library' if kind is Block.LIB else 'Sheet'}: {self.document.path}")

    @staticmethod
    def load(path: Path, kind: Block, saved: bytes | None = None):
        """Read a SchLib or SchDoc (from disk, or as saved earlier in this job)."""
        if saved is not None:
            with tempfile.TemporaryDirectory(prefix="cfx-norm-") as folder:
                temp = Path(folder) / path.name
                temp.write_bytes(saved)
                return Normalizer.load(temp, kind)
        if path.stat().st_size == 0:
            raise ValueError("empty file")
        problem = compound_problem(path)
        if problem:  # e.g. a half-synced copy: saving it would lose what is cut off
            raise ValueError(problem)
        logging.disable(logging.WARNING)  # altium-monkey warns about unknown fields
        try:
            doc = am.AltiumSchLib(path) if kind is Block.LIB else am.AltiumSchDoc(path)
        finally:
            logging.disable(logging.NOTSET)
        if kind is Block.LIB:
            problem = symbol_count_problem(path, len(doc.symbols))
            if problem:
                raise ValueError(problem)
        return doc

    def abandon(self, reason: str) -> None:
        """Drop an open block unsaved; a later block sees the file as last saved."""
        if self.block is Block.NONE or self.skip_block or self.document is None:
            return
        if self.changes:
            self.error(f"{reason}, not saved: {self.document.path}")
            self.documents.pop(self.document.path, None)  # forget its unsaved changes
        else:
            self.error(f"{reason}: {self.document.path}")

    def end_document(self, kind: Block, line: str) -> None:
        """LIBEND / SHEETEND: save the document if its block changed something."""
        if self.block is Block.NONE:
            self.error(f"{line.split('|')[0]} without an open block: {line}")
            return
        if self.block is not kind:  # the script saved it with the wrong document kind
            self.abandon(f"{line.split('|')[0]} closes a {self.block.value.upper()} block")
            self.block, self.document, self.skip_block = Block.NONE, None, False
            self.clear_selection()
            return
        document, changes = self.document, self.changes
        self.block, self.document, self.changes = Block.NONE, None, 0
        self.clear_selection()
        if self.skip_block or document is None:
            self.skip_block = False
            return
        if not changes:
            self.log.append("  no change")
            self.unchanged += 1
            return
        if document.kind is Block.LIB:
            mark_saved_by_altium(document.doc)
        try:
            with tempfile.TemporaryDirectory(prefix="cfx-norm-") as folder:
                temp = Path(folder) / document.path.name
                document.doc.save(temp)
                data = temp.read_bytes()
        except Exception:
            self.documents.pop(document.path, None)  # its state is unknown now
            raise
        if document.path not in self.outputs:
            if document.kind is Block.LIB:
                self.saved_libraries += 1
            else:
                self.saved_sheets += 1
        self.outputs.pop(document.path, None)  # saved again: moves to the end
        self.outputs[document.path] = data
        self.log.append(f"  saved ({changes} changes)")

    # --- selection -----------------------------------------------------------------------

    def select_symbol(self, lib_ref: str) -> None:
        """COMP|<lib ref>."""
        self.clear_selection()
        self.symbol = find_symbol(self.document.doc, lib_ref)
        if self.symbol is None:
            self.error(f"component missing: {lib_ref}", "  ")
            self.selection_failed = True
        else:
            self.log.append(f"  Component {lib_ref}")

    def select_parts(self, designator: str) -> None:
        """DES|<designator>: all part records of the placed component."""
        self.clear_selection()
        key = upper(designator)
        found = [c for c in self.document.doc.components if upper(designator_text(c)) == key]
        if not found:
            self.error(f"component missing: {designator}", "  ")
            self.selection_failed = True
            return
        self.parts = found
        self.log.append(f"  {designator} ({len(found)} part(s))")

    def instances(self, lib_ref: str, library: str) -> None:
        """INST|<lib ref>|<library>: every placed part with this lib ref, CMPLOCAL + FPLOCAL."""
        self.clear_selection()
        key = upper(lib_ref)
        found = [c for c in self.document.doc.components if upper(c.lib_reference or "") == key]
        if not found:
            self.log.append(f"  no component {lib_ref}")  # a note, as in the script
        for component in found:
            self.log.append(f"  {designator_text(component)} ({lib_ref})")
            self.component_local(component, library)
            self.footprints_local(component)

    # --- changes -------------------------------------------------------------------------

    def set_parameter(self, owner, name: str, value: str) -> None:
        """SET: change the first parameter of this name (any case) or add a hidden one."""
        p = find_parameter(owner, name, exact=False)
        if p is None:
            if self.block is Block.LIB:
                self.new_library_parameter(owner, name, value)
            else:
                self.new_sheet_parameter(owner, name, value)
            self.log.append(f"    new {name} = {value}")
        else:
            if p.name != name:
                p.name = name  # the script renamed it to the job's spelling
            text_before_name(p, value)
            p.text = value
            self.log.append(f"    set {name} = {value}")
        self.changes += 1

    def new_library_parameter(self, symbol, name: str, value: str) -> None:
        """A new parameter where Altium puts it (research/m1a.md, derived from 401 cases).

        In the symbol Altium's editor shows on opening the library (the first in its list),
        after the last ordinary parameter, at the start if there is none; in every other symbol
        at the end, before Designator, Comment and the model list.
        """
        p = symbol.add_parameter(name, value, is_hidden=True, unique_id=new_unique_id())
        p.owner_part_id = -1  # add_parameter leaves -1 out; Altium writes it
        p.color = PARAMETER_COLOUR
        objects = symbol._objects
        objects.remove(p)
        top = [k for k, o in enumerate(objects) if getattr(o, "parent", None) is None]
        if symbol_name(symbol).upper() == self.document.shown:
            last = max(
                (
                    k
                    for k in top
                    if type(objects[k]) is AltiumSchParameter and not is_comment(objects[k])
                ),
                default=None,
            )
            objects.insert(last + 1 if last is not None else 0, p)
            return
        tail = len(objects)
        for k in reversed(top):
            if not _tail_object(objects[k]):
                break
            tail = k
        objects.insert(tail, p)

    def new_sheet_parameter(self, component, name: str, value: str) -> None:
        """A new parameter on a placed part, built like the script's SetParam: hidden, at the
        part's location, any name (also Description or Designator: the script looked only at
        parameters, so these become ordinary parameters too).

        Placed after the last ordinary parameter, else before Designator, Comment and the model
        list (Altium's placed parts keep their parameters before those; where Altium puts a
        parameter added later is not known, no reference run has one). IndexInSheet is the
        position among the part's objects, as on every Altium-written DA08 sheet (11566 objects,
        pins, model lists and -1 aside; research/m1a.md); the objects behind move up by one.
        """
        doc = self.document.doc
        template = AltiumSchParameter()
        template.location = CoordPoint.from_mils(0, 0)
        p = to_schematic_space(template, component, regenerate_id=False)
        p.name = name
        p.text = value
        p.is_hidden = True
        p.owner_part_id = -1
        p.color = PARAMETER_COLOUR
        p.font_id = 1
        p.unique_id = new_unique_id()
        doc.add_object(p, owner=component)
        children = component.children
        children.remove(p)
        last = max(
            (
                k
                for k, o in enumerate(children)
                if type(o) is AltiumSchParameter and not is_comment(o)
            ),
            default=None,
        )
        if last is not None:
            at = last + 1
        else:
            at = len(children)
            while at > 0 and _tail_object(children[at - 1]):
                at -= 1
        children.insert(at, p)
        p.index_in_sheet = at
        for o in children[at + 1 :]:
            if (o.index_in_sheet or 0) > 0:
                o.index_in_sheet += 1
        doc._sync_component_group_objects(component)  # file order follows the children

    def delete_parameter(self, symbol, name: str) -> None:
        """DEL: remove every parameter of exactly this name."""
        while (p := find_parameter(symbol, name, exact=True)) is not None:
            symbol.remove_object(p)
            self.log.append(f"    removed {name}")
            self.changes += 1

    def component_local(self, owner, library: str) -> None:
        """CMPLOCAL: the vault GUIDs go, SourceLibraryName = library (or *)."""
        library = library or "*"
        if self.block is Block.LIB:  # in a SchLib they exist only in the raw record
            record = owner.component_record
            for key in VAULT_FIELDS:
                drop_record_field(record, key)
            set_record_field(record, "SourceLibraryName", library)
        else:
            for key in (
                "vault_guid",
                "item_guid",
                "revision_guid",
                "symbol_vault_guid",
                "symbol_item_guid",
                "symbol_revision_guid",
            ):
                setattr(owner, key, "")
            owner.source_library_name = library
        self.log.append(f"    component local, source {library}")
        self.changes += 1

    def footprints_local(self, owner) -> None:
        """FPLOCAL: add every PCB model anew without library binding.

        A model edited in place is lost when altium-monkey saves, so the models are removed
        and added again, with name, description, current flag and pin map (map definers).
        """
        if self.block is Block.LIB:
            models = [i for i in owner.implementations if (i.model_type or "").upper() == "PCBLIB"]
            if not models:
                self.log.append("    no footprint model")
                return
            keep = current_name(models)
            saved = [(m.model_name, m.description, self.library_definers(owner, m)) for m in models]
            for m in models:
                owner.remove_object(m)  # with its map definers
            for name, description, definers in saved:
                record = implementation_record(name, description, name == keep)
                owner.add_implementation(record, [{"RECORD": "46"}, *definers, {"RECORD": "48"}])
                self.log.append(f"    footprint local {name}")
                self.changes += 1
            return
        holder = self.model_holder(owner)
        models = [i for i in sheet_models(holder) if (i.model_type or "").upper() == "PCBLIB"]
        if not models:
            self.log.append("    no footprint model")
            return
        doc = self.document.doc
        keep = current_name(models)
        saved = [(m.model_name, m.description, sheet_definers(m)) for m in models]
        model_list = models[0].parent
        for m in models:
            doc.remove_object(m)  # with its map definers and model parameters
        for name, description, definers in saved:
            model = _create_record_object(implementation_record(name, description, name == keep))
            doc.add_object(model, owner=model_list)
            model.map.index_in_sheet = None  # a new model comes with its RECORD=46
            for definer in definers:
                doc.add_object(_create_record_object(definer), owner=model.map)
            doc.add_object(_create_record_object({"RECORD": "48"}), owner=model)
            self.log.append(f"    footprint local {name}")
            self.changes += 1

    def model_holder(self, component):
        """The part record that holds the models: on a multi-part component only the first
        part has them, Altium shows them on every part (same designator and lib ref)."""
        if sheet_models(component):
            return component
        key = (upper(designator_text(component)), upper(component.lib_reference or ""))
        for other in self.document.doc.components:
            same = (upper(designator_text(other)), upper(other.lib_reference or "")) == key
            if other is not component and same and sheet_models(other):
                return other
        return component

    @staticmethod
    def library_definers(symbol, model) -> list[dict]:
        """Map definers below one model of a library symbol, in order."""
        out = []
        for definer in symbol.map_definers:
            parent = getattr(definer, "parent", None)
            while parent is not None and not isinstance(parent, AltiumSchImplementation):
                parent = getattr(parent, "parent", None)
            if parent is model:
                out.append(bare_definer(definer))
        return out

    def pin_type(self, pin: str, type_name: str) -> None:
        """PINTYPE: electrical type of every pin with this designator (all parts)."""
        if type_name not in PIN_TYPES:
            self.error(f"unknown pin type: {type_name}", "    ")
            return
        hits = [p for p in self.symbol.pins if p.designator == pin]
        if not hits:
            self.error(f"pin missing: {pin}", "    ")
            return
        for p in hits:
            p.electrical = PinElectrical(PIN_TYPES[type_name])
        self.log.append(f"    pin {pin} type = {type_name}")
        self.changes += 1

    def finish(self) -> None:
        """Report a block that was opened but never ended."""
        end = "LIBEND" if self.block is Block.LIB else "SHEETEND"
        self.abandon(f"job ended without {end}")
        self.block, self.document = Block.NONE, None


def sheet_models(component) -> list:
    """Models (implementations) of a placed part record."""
    out = []
    for p in component.parameters:
        if isinstance(p, AltiumSchImplementationList):
            out += [i for i in p.children if isinstance(i, AltiumSchImplementation)]
    return out


def sheet_definers(model) -> list[dict]:
    """Map definers of a placed part's model, in order."""
    out = []
    for child in model.children:
        if isinstance(child, AltiumSchMapDefinerList):
            out += [bare_definer(d) for d in child.children if isinstance(d, AltiumSchMapDefiner)]
    return out

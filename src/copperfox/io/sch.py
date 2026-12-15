"""Small adapter for schematic libraries: the only place for altium-monkey internals there (L14)."""

from __future__ import annotations

import re
from pathlib import Path

import altium_monkey as am
from altium_monkey.altium_ole import AltiumOleFile

URL_PREFIXES = ("http://", "https://", "www.", "ftp://", "file://", "mailto:")


def underlined_font_id(lib: am.AltiumSchLib | am.AltiumSchDoc) -> int:
    """Id of the underlined default font (Times New Roman 10), created if missing.

    Altium shows parameter values that are links in this font.
    """
    manager = lib.font_manager or lib._ensure_font_manager()
    return manager.get_or_create_font("Times New Roman", 10, underline=True)


def is_link(text: str) -> bool:
    """True for a parameter value that Altium treats as a hyperlink."""
    return text.strip().lower().startswith(URL_PREFIXES)


# Altium's colours of a new component (eCreate_Default): lines navy, area light yellow
COMPONENT_COLOUR = 0x000080
COMPONENT_AREA_COLOUR = 0xB0FFFF


def new_component_record(symbol) -> dict[str, str]:
    """Component record of a new library symbol in Altium's field order and values.

    altium-monkey 2026.11.26 writes a shorter record for symbols it creates (no PartIDLocked,
    AllPinCount, SheetPartFileName, colours; an extra DesignItemId; gap L13). A missing
    PartIDLocked reads as unlocked, which Altium never writes itself. The record also carries
    the description into the library's FileHeader (CompDescr).
    """
    record = {
        "RECORD": "1",
        "LibReference": symbol.original_name or symbol.name,
        "ComponentDescription": symbol.description or "",
        "PartCount": str(symbol.part_count + 1),  # Altium stores parts + 1
        "DisplayModeCount": str(symbol.display_mode_count),
        "IndexInSheet": "-1",
        "OwnerPartId": "-1",
        "CurrentPartId": "1",
        "LibraryPath": "*",
        "SourceLibraryName": "*",
        "SheetPartFileName": "*",
        "TargetFileName": "*",
    }
    if symbol.unique_id:
        record["UniqueID"] = symbol.unique_id
    record |= {
        "AreaColor": str(COMPONENT_AREA_COLOUR),
        "Color": str(COMPONENT_COLOUR),
        "PartIDLocked": "T",
        "AllPinCount": str(len(symbol.pins)),
    }
    if not record["ComponentDescription"]:
        del record["ComponentDescription"]
    return record


def use_altium_sheet_size(lib: am.AltiumSchLib) -> None:
    """Give a new SchLib Altium's library sheet (18000 x 18000; altium-monkey writes 20000)."""
    if not lib.file_header:
        lib.file_header = lib._synthesize_file_header()
    lib.file_header["CustomX"] = lib.file_header["CustomY"] = "18000"


def symbol_count_problem(path: Path, loaded: int) -> str | None:
    """Why fewer symbols were read than the SchLib's FileHeader lists (CompCount), or None."""
    ole = AltiumOleFile(str(path))
    try:
        header = ole.openstream("FileHeader") if ole.exists("FileHeader") else b""
    finally:
        ole.close()
    match = re.search(rb"\|CompCount=(\d+)", header)
    if match and int(match.group(1)) > loaded:
        return f"lists {int(match.group(1))} symbols, only {loaded} readable"
    return None


# --- record order as Altium writes it ----------------------------------------------------------
#
# altium-monkey 2026.11.26 keeps unchanged records as they were, but an edited file still came
# out different from Altium's for the same edit. The four patches below make an edited SchLib or
# SchDoc byte-equal to Altium's (record UniqueIDs aside), checked against Altium's own output of
# NormalizeLibParams runs (research/m1a.md). They are installed on import.

_IMPLEMENTATION_CHILDREN = {"44", "46", "47", "48"}
_KEYS_BEFORE_INDEX = ("OwnerIndex", "IsNotAccesible", "OwnerIndexAdditionalList")


def _normalize_index_in_sheet_field(record: dict, index_in_sheet: int) -> None:
    """IndexInSheet as Altium writes it in a SchLib.

    Right after RECORD/OwnerIndex/IsNotAccesible (altium-monkey appended it at the end), left
    out when 0, -1 on implementations (RECORD=45) and none on their lists and map definers
    (altium-monkey numbered them 0, 1, …).
    """
    if record.get("__BINARY_RECORD__"):
        return
    kind = str(record.get("RECORD", ""))
    old_key = next((k for k in record if k.casefold() == "indexinsheet"), None)
    if kind == "45":
        value = "-1"
    elif kind in _IMPLEMENTATION_CHILDREN or index_in_sheet == 0:
        value = None
    else:
        value = str(index_in_sheet) if index_in_sheet > 0 else "-1"
    if value is None:
        if old_key:
            record.pop(old_key)
        return
    if old_key:
        record[old_key] = value  # keeps its place
        return
    items = list(record.items())
    at = 1 if items and items[0][0] == "RECORD" else 0
    while len(items) > at and items[at][0] in _KEYS_BEFORE_INDEX:
        at += 1
    items.insert(at, ("IndexInSheet", value))
    record.clear()
    record.update(items)


def _install_record_order() -> None:
    from altium_monkey.altium_record_sch__pin import AltiumSchPin
    from altium_monkey.altium_record_types import SchPrimitive
    from altium_monkey.altium_schdoc import AltiumSchDoc
    from altium_monkey.altium_schlib import AltiumSymbol

    if getattr(AltiumSymbol, "_cfx_record_order", False):
        return
    AltiumSymbol._cfx_record_order = True

    # 1. IndexInSheet in Altium's place and form (SchLib)
    AltiumSymbol._normalize_index_in_sheet_field = staticmethod(_normalize_index_in_sheet_field)

    # 2. no empty "<symbol>/Additional" stream: altium-monkey wrote one (|RECORD=0) after any
    #    added or removed object; none of 128 Altium-written SchLibs has one
    sync_additional = AltiumSymbol._sync_additional_to_raw_records

    def _sync_additional_to_raw_records(self) -> bool:
        wrote = sync_additional(self)
        had = any(n.casefold() == "additional" for n in getattr(self, "_original_streams", ()))
        empty = not self._additional_raw_records and not getattr(self, "_additional_tail", b"")
        return False if wrote and not had and empty else wrote

    AltiumSymbol._sync_additional_to_raw_records = _sync_additional_to_raw_records

    # 3. a new object is written where it stands in the symbol's object list (altium-monkey put
    #    every new object after all records read from the file)
    def _data_reconciliation_input(objects, old_objects):
        highest = max(old_objects, default=0)
        ordered = [old_objects[i] for i in range(1, highest + 1) if i in old_objects]
        known = {id(s) for s in old_objects.values()}
        previous = None
        for source in objects:
            if id(source) not in known:
                place = {id(s): k for k, s in enumerate(ordered)}
                if previous is None:
                    at = 0  # first object: right after the component record
                else:
                    at = place[id(previous)] + 1 if id(previous) in place else len(ordered)
                ordered.insert(at, source)
            previous = source
        return ordered

    AltiumSymbol._data_reconciliation_input = staticmethod(_data_reconciliation_input)

    # 4. a changed OwnerIndex/IndexInSheet/OwnerPartId keeps its place in the record
    #    (altium-monkey moved it to the end, so one added parameter re-encoded every later
    #    record of a SchDoc); one that was missing goes where Altium writes it
    managed_int = SchPrimitive._serialize_managed_optional_int

    def _serialize_managed_optional_int(self, record, canonical, names, value, source):
        if self._raw_record is not None and value == source:
            return
        folded = {n.casefold() for n in names}
        present = [k for k in record if k.casefold() in folded]
        if present and value not in (None, 0):
            for key in present[1:]:
                record.pop(key)
            record[present[0]] = str(value)
            return
        if (
            self._raw_record is not None  # read from the file, or built from a record dict
            and not present
            and value not in (None, 0)
            and canonical.casefold() == "indexinsheet"
            and str(record.get("RECORD", "")) != "1"
        ):
            # a record that had none (index 0) gets it where Altium writes it, on sheets and in
            # SchLibs alike: after RECORD/OwnerIndex/IsNotAccesible (altium-monkey appended it)
            items = list(record.items())
            at = 1 if items and items[0][0] == "RECORD" else 0
            while len(items) > at and items[at][0] in _KEYS_BEFORE_INDEX:
                at += 1
            items.insert(at, ("IndexInSheet", str(value)))  # canonical is upper case
            record.clear()
            record.update(items)
            return
        managed_int(self, record, canonical, names, value, source)

    SchPrimitive._serialize_managed_optional_int = _serialize_managed_optional_int

    # 5. SchDoc: a pin's own parameters (PinUniqueId …) stay right after their pin when the
    #    component's objects change (altium-monkey moved them behind the implementations)
    group_sync = AltiumSchDoc._sync_component_group_objects

    def _sync_component_group_objects(self, component):
        group_sync(self, component)
        objects = self._objects
        pins = [c for c in self._iter_component_children(component) if isinstance(c, AltiumSchPin)]
        for pin in pins:
            owned = [o for o in objects if getattr(o, "parent", None) is pin]
            if not owned or pin not in objects:
                continue
            for o in owned:
                objects.remove(o)
            at = objects.index(pin) + 1
            objects[at:at] = owned
        self._invalidate_structural_sync(component)

    AltiumSchDoc._sync_component_group_objects = _sync_component_group_objects


_install_record_order()


def new_unique_id() -> str:
    """A record UniqueID as Altium makes them (8 letters A to Z)."""
    from altium_monkey.altium_record_types import generate_unique_id

    return generate_unique_id()


def mark_saved_by_altium(lib: am.AltiumSchLib) -> None:
    """Altium writes MinorVersion 9 into the FileHeader of every SchLib it saves."""
    if lib.file_header:
        lib.file_header["MinorVersion"] = "9"

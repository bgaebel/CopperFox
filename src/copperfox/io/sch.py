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

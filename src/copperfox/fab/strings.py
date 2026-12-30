"""Special strings Altium resolves when it writes an output (L18).

Altium draws ``.Print_Date`` and ``.Print_Time`` with the Windows short date and long time
format of the machine that writes the output (``12.12.2026`` under German settings), and
``.Layer_ID`` with the number of the text's own layer. altium-monkey draws the date in the
United States form and leaves ``.Layer_ID`` as written; cfx gives both their values here.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from datetime import datetime

# Windows' own default for English (United States), used where no Windows locale can be read.
US_DATE = "M/d/yyyy"
US_TIME = "h:mm:ss tt"
TOP_LAYER = 1  # legacy layer number of Top Layer; ".Layer_ID" draws "1" there (Altium 26.12)

_LAYER_ID = re.compile(r"\.layer_id\b", re.IGNORECASE)
_TOKEN = re.compile(r"'[^']*'|dddd|ddd|dd|d|MMMM|MMM|MM|M|yyyy|yy|y|HH|H|hh|h|mm|m|ss|s|tt|t")


class FormatError(ValueError):
    """A date or time pattern cfx cannot write."""


@dataclass(frozen=True)
class DateFormats:
    """The date and time patterns (Windows notation) and where they come from."""

    date: str
    time: str
    source: str


def locale_formats() -> DateFormats:
    """The current user's Windows short date and long time patterns, as Altium uses them.

    Off Windows, or if Windows gives none, the patterns of English (United States).
    """
    if sys.platform == "win32":
        date, time = _windows_pattern(0x1F), _windows_pattern(0x1003)
        if date and time:
            return DateFormats(date, time, "Windows regional settings")
    return DateFormats(US_DATE, US_TIME, "English (United States), no Windows regional settings")


def decimal_separator() -> str:
    """The user's Windows decimal separator, as Altium's dimensions use it; "." elsewhere."""
    return (_windows_pattern(0x0E) if sys.platform == "win32" else None) or "."


def _windows_pattern(kind: int) -> str | None:
    """One setting of the user's locale (``GetLocaleInfoEx``): 0x1F short date, 0x1003 time,
    0x0E decimal separator."""
    import ctypes

    buffer = ctypes.create_unicode_buffer(100)
    count = ctypes.windll.kernel32.GetLocaleInfoEx(None, kind, buffer, len(buffer))
    return buffer.value if count else None


def format_moment(pattern: str, moment: datetime) -> str:
    """``moment`` in a Windows date or time pattern (numeric parts, AM/PM, quoted text).

    Raises FormatError for day or month names, which depend on the language.
    """
    out, pos = [], 0
    for match in _TOKEN.finditer(pattern):
        out.append(pattern[pos : match.start()])
        out.append(_part(match.group(), moment))
        pos = match.end()
    out.append(pattern[pos:])
    return "".join(out)


def _part(token: str, moment: datetime) -> str:
    """The value of one pattern token."""
    hour12 = moment.hour % 12 or 12
    match token:
        case _ if token.startswith("'"):
            return token[1:-1]
        case "d" | "M" | "H" | "h" | "m" | "s":
            return str(_number(token, moment, hour12))
        case "dd" | "MM" | "HH" | "hh" | "mm" | "ss" | "yy":
            return f"{_number(token, moment, hour12):02d}"
        case "yyyy" | "y":
            return str(moment.year)
        case "tt":
            return "AM" if moment.hour < 12 else "PM"
        case "t":
            return "A" if moment.hour < 12 else "P"
        case _:
            raise FormatError(f"pattern part {token!r} (a day or month name) is not supported")


def _number(token: str, moment: datetime, hour12: int) -> int:
    """The number a numeric token stands for."""
    match token[0]:
        case "d":
            return moment.day
        case "M":
            return moment.month
        case "H":
            return moment.hour
        case "h":
            return hour12
        case "m":
            return moment.minute
        case "s":
            return moment.second
        case _:  # "yy"
            return moment.year % 100


def print_parameters(moment: datetime, formats: DateFormats) -> dict[str, str]:
    """``.Print_Date`` and ``.Print_Time`` at ``moment``, as parameters for altium-monkey."""
    return {
        "Print_Date": format_moment(formats.date, moment),
        "Print_Time": format_moment(formats.time, moment),
    }


def resolve_layer_ids(pcbdoc: object) -> list[str]:
    """Replace ``.Layer_ID`` in the board's texts (in memory) by the text's layer number.

    Returns notes for texts not on Top Layer, whose value is not checked against Altium.
    """
    notes = []
    for text in pcbdoc.texts:
        content = text.text_content
        if not isinstance(content, str) or not _LAYER_ID.search(content):
            continue
        # a single-line text starting with "." is one name: ".Layer_ID x" is drawn as written
        if not text.is_frame and content.startswith(".") and content.lower() != ".layer_id":
            continue
        layer = int(text.layer)
        text.text_content = _LAYER_ID.sub(str(layer), content)
        if layer != TOP_LAYER:
            notes.append(
                f".Layer_ID on layer {layer} drawn as {layer}: only Top Layer (1) is checked "
                "against Altium"
            )
    return notes

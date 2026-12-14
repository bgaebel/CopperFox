"""Hand-off files of the Altium project template (job.txt, placement.txt, routing_*.txt …).

The template's Python tools write plain-text files with ``|``-separated fields that the
DelphiScripts used to execute inside Altium. Encodings and line ends vary by file (cp1252 for
job and library files, UTF-8 for routing files, LF or CRLF); ``#`` starts a comment line.
"""

from __future__ import annotations

from pathlib import Path


class HandoffError(ValueError):
    """A hand-off file that cannot be read as text."""


def decode_text(raw: bytes, name: str = "file") -> str:
    """Text of a hand-off file: UTF-16 or UTF-8 with BOM, UTF-8, else Windows-1252."""
    text = None
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            text = raw.decode("utf-16")
        except UnicodeDecodeError:
            text = None  # not UTF-16 after all (e.g. cp1252 text starting with "ÿþ")
    if text is None:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = raw.decode("cp1252")
            except UnicodeDecodeError as exc:
                raise HandoffError(
                    f"{name} is not a text file ({exc.reason} at byte {exc.start})"
                ) from exc
    if "\x00" in text:
        raise HandoffError(f"{name} is not a text file (NUL bytes)")
    return text


def read_text(path: Path) -> str:
    """Decoded text of a hand-off file."""
    path = Path(path)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise HandoffError(f"cannot read {path.name}: {exc.strerror or exc}") from exc
    return decode_text(raw, path.name)


def read_lines(path: Path) -> list[str]:
    """Non-empty, non-comment lines of a hand-off file, stripped."""
    lines = (line.strip() for line in read_text(path).splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def fields(line: str) -> list[str]:
    """The ``|``-separated fields of a line (like ``Fld`` in the DelphiScripts)."""
    return line.split("|")


def log_path(input_path: Path) -> Path:
    """Where a command writes the log for an input file: same name, extension ``.log``."""
    return Path(input_path).with_suffix(".log")

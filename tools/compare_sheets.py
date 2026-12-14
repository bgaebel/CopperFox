"""Compare the schematic sheets of two Altium projects object by object (milestone M0).

Used to check sheets written without Altium (tools/apply_job.py) against the sheets Altium
wrote from the same job (PlaceFromNetlist.pas), but works for any two projects:

- compiled netlist of both projects, net by net and pin by pin
- per sheet (matched by file name): every object outside the title-block template, keyed by
  its record type, position and text (wires by their vertices; children by their owner)
- for objects found in both: record fields that differ (fonts, colours, flags ...),
  counted per object type and field

Usage:
    python tools/compare_sheets.py REFERENCE.PrjPcb TEST.PrjPcb [--report FILE]

Exit code 0 when netlists and object inventories are equal (field differences only
reported), otherwise 1.
"""

import argparse
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import altium_monkey as am

from roundtrip import NetlistResult, compare_netlists, project_documents

MAX_LISTED = 25
TEMPLATE_RECORD = "39"
VOLATILE_FIELDS = {"IndexInSheet", "UniqueID", "OwnerIndex", "OwnerIndexAdditionalList"}
IDENTITY_FIELDS = (
    "Location.X",
    "Location.X_Frac",
    "Location.Y",
    "Location.Y_Frac",
    "Text",
    "Name",
    "LibReference",
    "Orientation",
    "CurrentPartId",
    "Style",
    "IOType",
    "Side",
    "DistanceFromTop",
    "XSize",
    "YSize",
    "LocationCount",
    "ModelName",
)
VERTEX_FIELD = re.compile(r"^[XY]\d+(_Frac)?$")


@dataclass
class SheetResult:
    """Comparison of one sheet present in both projects."""

    name: str
    counts_reference: dict[str, int] = field(default_factory=dict)
    counts_test: dict[str, int] = field(default_factory=dict)
    only_reference: list[str] = field(default_factory=list)
    only_test: list[str] = field(default_factory=list)
    field_diffs: dict[str, tuple[int, str]] = field(default_factory=dict)

    @property
    def equal(self) -> bool:
        """True when both sheets hold the same objects (field differences aside)."""
        return not (self.only_reference or self.only_test)


@dataclass
class ObjectEntry:
    """One schematic object: its identity key, type name and comparable record."""

    key: str
    type_name: str
    record: dict[str, str]


def record_of(obj: object) -> dict[str, str]:
    """Record fields of an object without fields that change on every save."""
    record = obj.serialize_to_record()
    return {k: str(v) for k, v in record.items() if k not in VOLATILE_FIELDS}


def identity(record: dict[str, str]) -> str:
    """Key of an object: record type, position, text and geometry fields."""
    parts = [f"R{record.get('RECORD', '?')}"]
    parts += [f"{k}={record[k]}" for k in IDENTITY_FIELDS if k in record]
    parts += [f"{k}={v}" for k, v in record.items() if VERTEX_FIELD.match(k)]
    return " ".join(parts)


def owner_label(obj: object, record: dict[str, str]) -> str:
    """Short name of an owner for its children's keys (component: designator)."""
    for child in getattr(obj, "children", []) or []:
        if type(child).__name__ == "AltiumSchDesignator":
            return f"{record.get('LibReference', '')}:{getattr(child, 'text', '')}"
    return identity(record)


def collect(obj: object, prefix: str, entries: list[ObjectEntry]) -> None:
    """Add an object and, recursively, its children to entries."""
    record = record_of(obj)
    key = f"{prefix}{identity(record)}"
    entries.append(ObjectEntry(key, type(obj).__name__.removeprefix("AltiumSch"), record))
    children = getattr(obj, "children", []) or []
    if children:
        label = owner_label(obj, record)
        for child in children:
            collect(child, f"{prefix}[{label}] ", entries)


def sheet_entries(path: Path) -> list[ObjectEntry]:
    """All objects of a sheet except the title-block template and its children."""
    doc = am.AltiumSchDoc(path)
    entries: list[ObjectEntry] = []
    for obj in doc.all_objects:
        if getattr(obj, "parent", None) is not None:
            continue
        if str(obj.serialize_to_record().get("RECORD")) == TEMPLATE_RECORD:
            continue
        collect(obj, "", entries)
    return entries


def compare_sheet(name: str, reference: Path, test: Path) -> SheetResult:
    """Compare two sheets object by object."""
    result = SheetResult(name=name)
    ref_entries, test_entries = sheet_entries(reference), sheet_entries(test)
    result.counts_reference = dict(Counter(e.type_name for e in ref_entries))
    result.counts_test = dict(Counter(e.type_name for e in test_entries))

    ref_by_key: dict[str, list[ObjectEntry]] = defaultdict(list)
    test_by_key: dict[str, list[ObjectEntry]] = defaultdict(list)
    for entry in ref_entries:
        ref_by_key[entry.key].append(entry)
    for entry in test_entries:
        test_by_key[entry.key].append(entry)

    diffs: dict[str, tuple[int, str]] = {}
    for key in sorted(ref_by_key.keys() | test_by_key.keys()):
        refs, tests = ref_by_key.get(key, []), test_by_key.get(key, [])
        surplus = len(refs) - len(tests)
        if surplus > 0:
            result.only_reference += [key] * surplus
        elif surplus < 0:
            result.only_test += [key] * -surplus
        for ref, tst in zip(refs, tests, strict=False):
            for fld in sorted(ref.record.keys() | tst.record.keys()):
                a, b = ref.record.get(fld, "–"), tst.record.get(fld, "–")
                if a != b:
                    label = f"{ref.type_name}.{fld}"
                    count, example = diffs.get(label, (0, f"{a} -> {b}"))
                    diffs[label] = (count + 1, example)
    result.field_diffs = dict(sorted(diffs.items(), key=lambda item: -item[1][0]))
    return result


def sheets_of(prjpcb: Path) -> dict[str, Path]:
    """Schematic sheets of a project, keyed by lower-case file name."""
    return {
        path.name.lower(): path
        for _, path in project_documents(prjpcb)
        if path.suffix.lower() == ".schdoc" and path.is_file()
    }


def format_report(
    reference: Path,
    test: Path,
    netlist: NetlistResult,
    sheets: list[SheetResult],
    missing: list[str],
) -> str:
    """Markdown report."""
    lines = ["# Sheet comparison", "", f"- reference: {reference}", f"- test: {test}", ""]
    lines.append("## Netlist")
    if netlist.error:
        lines.append(f"- error: {netlist.error}")
    else:
        lines.append(
            f"- nets {netlist.nets_original} / {netlist.nets_copy}, components "
            f"{netlist.components_original} / {netlist.components_copy}: "
            + ("equal" if netlist.equal else "DIFFERENT")
        )
        lines += [f"- only in reference: {x}" for x in netlist.only_original[:MAX_LISTED]]
        lines += [f"- only in test: {x}" for x in netlist.only_copy[:MAX_LISTED]]
        lines += [f"- different pins: {x}" for x in netlist.different[:MAX_LISTED]]
    lines += [f"- sheet missing: {m}" for m in missing]
    for sheet in sheets:
        lines += [
            "",
            f"## {sheet.name}: {'objects equal' if sheet.equal else 'objects differ'}",
            "",
        ]
        types = sorted(sheet.counts_reference.keys() | sheet.counts_test.keys())
        lines += ["| Type | Reference | Test |", "| --- | --- | --- |"]
        lines += [
            f"| {t} | {sheet.counts_reference.get(t, 0)} | {sheet.counts_test.get(t, 0)} |"
            for t in types
        ]
        if sheet.only_reference:
            lines += ["", f"Only in reference ({len(sheet.only_reference)}):"]
            lines += [f"- `{k}`" for k in sheet.only_reference[:MAX_LISTED]]
        if sheet.only_test:
            lines += ["", f"Only in test ({len(sheet.only_test)}):"]
            lines += [f"- `{k}`" for k in sheet.only_test[:MAX_LISTED]]
        if sheet.field_diffs:
            lines += [
                "",
                "Field differences of matching objects (count, example reference -> test):",
            ]
            lines += [
                f"- {label}: {count}x, `{example}`"
                for label, (count, example) in list(sheet.field_diffs.items())[:MAX_LISTED]
            ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Compare two projects and print (and optionally write) the report."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("reference", type=Path, help="reference .PrjPcb (e.g. written by Altium)")
    parser.add_argument("test", type=Path, help=".PrjPcb to check")
    parser.add_argument("--report", type=Path, help="write the Markdown report here as well")
    args = parser.parse_args(argv)

    reference, test = args.reference.resolve(), args.test.resolve()
    netlist = compare_netlists(reference, test)
    ref_sheets, test_sheets = sheets_of(reference), sheets_of(test)
    missing = [f"{n} (only in reference)" for n in sorted(ref_sheets.keys() - test_sheets.keys())]
    missing += [f"{n} (only in test)" for n in sorted(test_sheets.keys() - ref_sheets.keys())]
    sheets = [
        compare_sheet(ref_sheets[n].name, ref_sheets[n], test_sheets[n])
        for n in sorted(ref_sheets.keys() & test_sheets.keys())
    ]
    report = format_report(reference, test, netlist, sheets, missing)
    if args.report:
        args.report.write_text(report, encoding="utf-8")
    print(report)
    return 0 if netlist.equal and not missing and all(s.equal for s in sheets) else 1


if __name__ == "__main__":
    sys.exit(main())

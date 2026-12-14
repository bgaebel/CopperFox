"""Compare two PcbDocs primitive by primitive (milestone M0).

Used to check a PcbDoc written by CopperFox against the one Altium saved after the same
change. Per primitive family the binary records are matched regardless of order; records
without an identical partner are paired by position, layer, size and net, and their
differing fields are listed. Streams are compared too, so derived data that Altium updates
on save (connections, net lengths, view) shows up separately.

Usage:
    python tools/compare_pcb.py REFERENCE.PcbDoc TEST.PcbDoc [--base BEFORE.PcbDoc]
        [--report FILE]

With --base (the PcbDoc both started from) each differing stream is marked with which side
changed it. Exit code 0 if every primitive family matches, otherwise 1.
"""

import argparse
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import altium_monkey as am

from roundtrip import read_streams

FAMILIES = ("tracks", "vias", "arcs", "pads", "fills", "regions", "texts", "components")
# Fields that identify a primitive when its binary record has no identical partner.
KEY_FIELDS = ("layer", "start_x", "start_y", "end_x", "end_y", "x", "y", "width", "diameter")
KEY_FIELDS += ("hole_size", "net_index", "component_index")
# Fields Altium fills with fresh random values (a via's tail holds its own GUID).
VOLATILE_FIELDS = {"unique_id_bytes", "tail_signature_bytes"}


@dataclass
class FamilyResult:
    """Comparison of one primitive family."""

    name: str
    count_reference: int = 0
    count_test: int = 0
    identical: int = 0
    same_order: bool = False
    only_reference: list[str] = field(default_factory=list)
    only_test: list[str] = field(default_factory=list)
    field_diffs: Counter = field(default_factory=Counter)
    examples: dict[str, tuple[object, object]] = field(default_factory=dict)

    @property
    def equal(self) -> bool:
        """True if both sides hold the same records apart from volatile fields."""
        return not (self.only_reference or self.only_test or self.field_diffs)


def public_fields(record: object) -> dict[str, object]:
    """Public, non-callable attributes of a record."""
    values = {}
    for name in dir(record):
        if name.startswith("_") or name in VOLATILE_FIELDS:
            continue
        try:
            value = getattr(record, name)
        except Exception:  # noqa: BLE001, S112 - some properties need context; skip them
            continue
        if not callable(value):
            values[name] = value
    return values


def binary(record: object) -> bytes:
    """Binary form of a record, or its field dump where it has none."""
    try:
        return record.serialize_to_binary()
    except (NotImplementedError, AttributeError, TypeError):
        return repr(sorted(public_fields(record).items())).encode()


def identity(record: object) -> tuple:
    """Key that pairs records without an identical partner."""
    return tuple(getattr(record, name, None) for name in KEY_FIELDS)


def compare_family(name: str, reference: list, test: list) -> FamilyResult:
    """Compare one family of primitives."""
    result = FamilyResult(name, len(reference), len(test))
    ref_bins, test_bins = [binary(r) for r in reference], [binary(t) for t in test]
    result.same_order = ref_bins == test_bins
    pool = defaultdict(list)
    for record, data in zip(reference, ref_bins):
        pool[data].append(record)
    rest_test = []
    for record, data in zip(test, test_bins):
        if pool[data]:
            pool[data].pop()
            result.identical += 1
        else:
            rest_test.append(record)
    by_identity = defaultdict(list)
    for records in pool.values():
        for record in records:
            by_identity[identity(record)].append(record)
    for record in rest_test:
        partners = by_identity.get(identity(record))
        if not partners:
            result.only_test.append(repr(record))
            continue
        ref_fields, test_fields = public_fields(partners.pop()), public_fields(record)
        for key in ref_fields.keys() | test_fields.keys():
            if ref_fields.get(key) != test_fields.get(key):
                result.field_diffs[key] += 1
                result.examples.setdefault(key, (ref_fields.get(key), test_fields.get(key)))
    result.only_reference = [repr(r) for records in by_identity.values() for r in records]
    return result


def compare_streams(reference: Path, test: Path, base: Path | None) -> list[str]:
    """Differing OLE streams, marked with the side that changed them when a base is given."""
    a, b = read_streams(reference), read_streams(test)
    c = read_streams(base) if base else None
    lines = []
    for name in sorted(a.keys() | b.keys()):
        if a.get(name) == b.get(name):
            continue
        note = ""
        if c is not None:
            sides = [
                side for side, s in (("reference", a), ("test", b)) if s.get(name) != c.get(name)
            ]
            note = f" (changed by {' and '.join(sides)})"
        size_a, size_b = len(a.get(name, b"")), len(b.get(name, b""))
        lines.append(f"{name}: {size_a} / {size_b} bytes{note}")
    return lines


def format_report(reference: Path, test: Path, results: list[FamilyResult], streams: list[str]):
    """Markdown report."""
    lines = ["# PcbDoc comparison", "", f"- reference: `{reference}`", f"- test: `{test}`", ""]
    lines += [
        "| Family | Reference | Test | Identical | Same order | Result |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        verdict = "equal" if r.equal else "DIFFERENT"
        order = "yes" if r.same_order else "no"
        lines.append(
            f"| {r.name} | {r.count_reference} | {r.count_test} | {r.identical} | {order} | {verdict} |"
        )
    for r in results:
        if r.equal:
            continue
        lines += ["", f"## {r.name}", ""]
        for key, count in r.field_diffs.most_common():
            ref_value, test_value = r.examples[key]
            lines.append(f"- field `{key}`: {count}x, e.g. {ref_value!r} -> {test_value!r}")
        for text in r.only_reference[:10]:
            lines.append(f"- only in reference: {text}")
        for text in r.only_test[:10]:
            lines.append(f"- only in test: {text}")
    lines += ["", "## Differing streams", ""] + [f"- {line}" for line in streams or ["none"]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Parse arguments, compare, print and optionally write the report."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("reference", type=Path, help="PcbDoc saved by Altium")
    parser.add_argument("test", type=Path, help="PcbDoc written by CopperFox")
    parser.add_argument("--base", type=Path, help="PcbDoc both started from")
    parser.add_argument("--report", type=Path, help="write the report to this file")
    args = parser.parse_args(argv)

    ref_doc = am.AltiumPcbDoc.from_file(args.reference)
    test_doc = am.AltiumPcbDoc.from_file(args.test)
    results = [compare_family(n, getattr(ref_doc, n), getattr(test_doc, n)) for n in FAMILIES]
    streams = compare_streams(args.reference, args.test, args.base)
    report = format_report(args.reference, args.test, results, streams)
    if args.report:
        args.report.write_text(report, encoding="utf-8")
    print(report)
    return 0 if all(r.equal for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())

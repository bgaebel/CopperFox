"""Compare footprints and symbols of two libraries field by field.

    python tools/compare_lib.py A.PcbLib B.PcbLib [--names N1,N2] [--ignore FIELD,...]
    python tools/compare_lib.py A.SchLib B.SchLib [--names ...]

Every public scalar attribute of every primitive (pads, tracks, arcs, bodies, …; pins,
rectangles, parameters, implementations, …) is compared; unique ids and record indices are
left out. Objects are paired by the most equal fields. Exit code 0 if all named parts are
equal, 1 otherwise. Used to check ``cfx lib create-parts`` against Altium-written libraries.
"""

from __future__ import annotations

import argparse
import enum
import logging
import sys
from collections.abc import Iterable
from pathlib import Path

import altium_monkey as am

SKIP_PARTS = ("guid", "uuid", "unique", "_index", "raw", "record", "dirty", "owner_index")
PCB_GROUPS = ("pads", "tracks", "arcs", "fills", "regions", "texts", "vias", "component_bodies")
SCH_GROUPS = (
    "pins",
    "rectangles",
    "lines",
    "polylines",
    "polygons",
    "arcs",
    "ellipses",
    "labels",
    "parameters",
    "designators",
    "implementations",
)
SCALARS = (int, float, str, bool, enum.Enum, type(None))


def scalar(value: object) -> object:
    """A comparable form of a field value, or a marker for values that are not compared."""
    if isinstance(value, enum.Enum):
        return f"{type(value).__name__}.{value.name}"
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, SCALARS):
        return value
    if isinstance(value, (tuple, list)) and all(isinstance(v, SCALARS) for v in value):
        return tuple(scalar(v) for v in value)
    for attrs in (("x", "y"), ("x_mils", "y_mils")):  # points
        if all(hasattr(value, a) for a in attrs):
            return tuple(scalar(getattr(value, a)) for a in attrs)
    return ...


def fields_of(obj: object, ignore: set[str]) -> dict[str, object]:
    """Public scalar fields of one primitive."""
    result = {}
    for name in dir(obj):
        if name.startswith("_") or name in ignore or any(p in name.lower() for p in SKIP_PARTS):
            continue
        try:
            value = getattr(obj, name)
        except Exception:  # some properties raise for unset data
            continue
        if callable(value):
            continue
        value = scalar(value)
        if value is not ...:
            result[name] = value
    return result


def pair_up(a: list[dict], b: list[dict]) -> list[tuple[dict | None, dict | None]]:
    """Pair equal objects first, then the rest greedily by the number of equal fields."""
    rest = list(b)
    pairs = []
    unmatched = []
    for item in a:
        if item in rest:
            rest.remove(item)
            pairs.append((item, item))
        else:
            unmatched.append(item)
    for item in unmatched:
        if not rest:
            pairs.append((item, None))
            continue
        best = max(rest, key=lambda other: sum(item.get(k) == v for k, v in other.items()))
        rest.remove(best)
        pairs.append((item, best))
    pairs.extend((None, other) for other in rest)
    return pairs


def compare_groups(
    label: str, a: object, b: object, groups: Iterable[str], ignore: set[str]
) -> list[str]:
    """Differences between two parts, one line per differing field."""
    lines = []
    top_a, top_b = fields_of(a, ignore), fields_of(b, ignore)
    for key in sorted(set(top_a) | set(top_b)):
        if top_a.get(key) != top_b.get(key):
            lines.append(f"{label}: {key}: {top_a.get(key)!r} != {top_b.get(key)!r}")
    for group in groups:
        items_a = [fields_of(o, ignore) for o in getattr(a, group, []) or []]
        items_b = [fields_of(o, ignore) for o in getattr(b, group, []) or []]
        if len(items_a) != len(items_b):
            lines.append(f"{label}: {group}: {len(items_a)} != {len(items_b)} objects")
        for index, (x, y) in enumerate(pair_up(items_a, items_b)):
            if x is None or y is None:
                continue
            for key in sorted(set(x) | set(y)):
                if x.get(key) != y.get(key):
                    lines.append(
                        f"{label}: {group}[{index}].{key}: {x.get(key)!r} != {y.get(key)!r}"
                    )
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("a", type=Path)
    parser.add_argument("b", type=Path)
    parser.add_argument("--names", help="comma-separated part names (default: all in A)")
    parser.add_argument("--ignore", default="", help="comma-separated field names to skip")
    args = parser.parse_args(argv)
    ignore = {name for name in args.ignore.split(",") if name}
    logging.disable(logging.WARNING)
    for path in (args.a, args.b):
        if not path.is_file():  # altium-monkey opens a missing file as an empty library
            parser.error(f"not found: {path}")
    pcb = args.a.suffix.lower() == ".pcblib"
    if pcb:
        lib_a, lib_b = am.AltiumPcbLib(args.a), am.AltiumPcbLib(args.b)
        names = args.names.split(",") if args.names else lib_a.footprint_names()

        def get(lib, name):
            return lib.find_footprint(name)

        groups = PCB_GROUPS
    else:
        lib_a, lib_b = am.AltiumSchLib(args.a), am.AltiumSchLib(args.b)
        names = args.names.split(",") if args.names else [s.name for s in lib_a.symbols]

        def get(lib, name):
            found = [
                s
                for s in lib.symbols
                if name.upper() in (s.name.upper(), (s.original_name or "").upper())
            ]
            return found[0] if found else None

        groups = SCH_GROUPS
    differences = 0
    for name in names:
        part_a, part_b = get(lib_a, name), get(lib_b, name)
        if part_a is None or part_b is None:
            print(f"{name}: missing in {'A' if part_a is None else 'B'}")
            differences += 1
            continue
        lines = compare_groups(name, part_a, part_b, groups, ignore)
        if pcb:
            params_a, params_b = dict(part_a.parameters), dict(part_b.parameters)
            for key in sorted(set(params_a) | set(params_b)):
                if params_a.get(key) != params_b.get(key):
                    lines.append(
                        f"{name}: parameter {key}: {params_a.get(key)!r} != {params_b.get(key)!r}"
                    )
        print(f"{name}: {'equal' if not lines else f'{len(lines)} differences'}")
        for line in lines:
            print("  " + line)
        differences += bool(lines)
    if pcb:
        count_a, count_b = (
            len(lib_a.embedded_model_summaries()),
            len(lib_b.embedded_model_summaries()),
        )
        print(f"embedded models: {count_a} / {count_b}")
    return 0 if differences == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

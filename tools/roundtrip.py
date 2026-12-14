"""Round-trip check for Altium files with altium-monkey (milestone M0).

Every SchDoc, PcbDoc, SchLib and PcbLib of a project (or the files given directly) is read
and written back unchanged twice, into an output folder:

    <out>/<name>/gen1/   first write of the originals
    <out>/<name>/gen2/   gen1 read and written again

and compared:

- OLE streams, original vs. gen1: byte-identical, changed, missing or added
- gen1 vs. gen2: does the writer reach a stable state?
- object model, original vs. gen1: schematic JSON; PCB object counts and pad nets;
  footprint primitive counts
- for a PrjPcb: the compiled netlist of the original vs. the round-tripped project

For a PrjPcb, gen1 also holds a copy of the project file whose document paths point to the
round-tripped files (libraries in gen1/libs/), so the copy can be opened, validated and
compared in Altium.

The originals are only read. The output folder must not lie inside a source folder.

Usage:
    python tools/roundtrip.py SOURCE [SOURCE ...] --out DIR

SOURCE is a .PrjPcb or a single SchDoc/PcbDoc/SchLib/PcbLib. Exit code 0 when every file
keeps its object model and every netlist is unchanged, otherwise 1.
"""

import argparse
import codecs
import json
import math
import re
import shutil
import sys
import time
import traceback
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path, PureWindowsPath

import altium_monkey as am

SUPPORTED_KINDS = {
    ".schdoc": "schdoc",
    ".pcbdoc": "pcbdoc",
    ".schlib": "schlib",
    ".pcblib": "pcblib",
}
MAX_LISTED_DIFFS = 15
DOCUMENT_PATH_RE = re.compile(r"^(DocumentPath=)([^\r\n]*)", re.MULTILINE)


class Verdict(Enum):
    """Outcome of one file's round trip, best first."""

    IDENTICAL = "identical"  # every OLE stream byte-identical
    MODEL_EQUAL = "model equal"  # streams differ, object model the same
    MODEL_DIFFERS = "model differs"
    FAILED = "failed"


@dataclass
class StreamDiff:
    """Stream-level comparison of two OLE files."""

    identical: int = 0
    changed: list[str] = field(default_factory=list)  # "path: size_a -> size_b"
    missing: list[str] = field(default_factory=list)  # in the first file only
    added: list[str] = field(default_factory=list)  # in the second file only

    @property
    def equal(self) -> bool:
        """True when both files hold the same streams with the same bytes."""
        return not (self.changed or self.missing or self.added)


@dataclass
class FileResult:
    """Round-trip result of one Altium file."""

    source: str
    kind: str
    verdict: Verdict = Verdict.FAILED
    streams: StreamDiff | None = None
    stable: bool | None = None  # gen1 and gen2 stream-identical
    model_diff_count: int = 0
    model_diffs: list[str] = field(default_factory=list)
    summary: dict[str, int] = field(default_factory=dict)
    reencoded: int = 0  # records whose cached bytes were dropped (--reencode)
    error: str = ""
    seconds: float = 0.0


@dataclass
class NetlistResult:
    """Comparison of the compiled netlists of the original and the round-tripped project."""

    nets_original: int = 0
    nets_copy: int = 0
    components_original: int = 0
    components_copy: int = 0
    only_original: list[str] = field(default_factory=list)
    only_copy: list[str] = field(default_factory=list)
    different: list[str] = field(default_factory=list)
    error: str = ""

    @property
    def equal(self) -> bool:
        """True when both netlists have the same nets with the same pins."""
        return not (self.error or self.only_original or self.only_copy or self.different) and (
            self.components_original == self.components_copy
        )


@dataclass
class ProjectResult:
    """Round-trip result of a project or of a set of single files."""

    name: str
    files: list[FileResult] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    netlist: NetlistResult | None = None
    project_copy: str = ""


# --- reading and writing ---------------------------------------------------------------


def load_document(path: Path, kind: str) -> object:
    """Read an Altium file with the altium-monkey class for its kind."""
    match kind:
        case "schdoc":
            return am.AltiumSchDoc(path)
        case "schlib":
            return am.AltiumSchLib(path)
        case "pcbdoc":
            return am.AltiumPcbDoc.from_file(path)
        case "pcblib":
            return am.AltiumPcbLib.from_file(path)
    raise ValueError(f"unsupported kind: {kind}")


def drop_raw_caches(obj: object, depth: int = 2) -> int:
    """Forget cached original record bytes so that save() must encode every record.

    altium-monkey keeps the bytes each PCB record was read from and writes them back while
    the record is unchanged; an unmodified round trip therefore proves little about the
    encoder. This walks the public lists of a PcbDoc/PcbLib (footprints one level deeper)
    and clears that private cache. Returns the number of records cleared.
    """
    cleared = 0
    for name, value in vars(obj).items():
        if name.startswith("_") or not isinstance(value, list | tuple):
            continue
        for item in value:
            if getattr(item, "_raw_binary", None) is not None:
                item._raw_binary = None
                item._raw_binary_signature = None
                cleared += 1
            elif depth > 1 and hasattr(item, "__dict__"):
                cleared += drop_raw_caches(item, depth - 1)
    return cleared


def save_document(doc: object, path: Path) -> None:
    """Write a loaded document; raise if altium-monkey reports failure."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if doc.save(path) is False:
        raise RuntimeError(f"save reported failure: {path}")


def read_streams(path: Path) -> dict[str, bytes]:
    """Return every OLE stream of a file, keyed by its slash-separated path."""
    ole = am.AltiumOleFile(path)
    try:
        return {"/".join(parts): ole.openstream(parts) for parts in ole.listdir()}
    finally:
        ole.close()


def compare_streams(first: Path, second: Path) -> StreamDiff:
    """Compare two OLE files stream by stream."""
    a, b = read_streams(first), read_streams(second)
    diff = StreamDiff()
    for name in sorted(a.keys() | b.keys()):
        if name not in b:
            diff.missing.append(name)
        elif name not in a:
            diff.added.append(name)
        elif a[name] == b[name]:
            diff.identical += 1
        else:
            diff.changed.append(f"{name}: {len(a[name])} -> {len(b[name])} bytes")
    return diff


# --- object model fingerprints -----------------------------------------------------------


def collection_counts(obj: object) -> dict[str, int]:
    """Count the entries of every public list, tuple or dict attribute of an object."""
    return {
        name: len(value)
        for name, value in sorted(vars(obj).items())
        if not name.startswith("_") and isinstance(value, list | tuple | dict)
    }


def pcb_fingerprint(pcb: object) -> dict[str, object]:
    """Object counts, net names, designators and the net of every pad of a PcbDoc."""
    nets = [net.name for net in pcb.nets]
    designators = [comp.designator for comp in pcb.components]

    def lookup(names: list[str], index: int | None) -> str:
        return names[index] if index is not None and 0 <= index < len(names) else ""

    pad_nets = sorted(
        f"{lookup(designators, pad.component_index)}.{pad.designator}={lookup(nets, pad.net_index)}"
        for pad in pcb.pads
    )
    track_nets = sorted(lookup(nets, track.net_index) for track in pcb.tracks)
    return {
        "counts": collection_counts(pcb),
        "nets": sorted(nets),
        "designators": sorted(designators),
        "pad_nets": pad_nets,
        "track_nets": track_nets,
    }


def pcblib_fingerprint(lib: object) -> dict[str, object]:
    """Footprint names with their primitive counts, plus library-level counts."""
    return {
        "counts": collection_counts(lib),
        "footprints": {fp.name: collection_counts(fp) for fp in lib.footprints},
    }


def model_fingerprint(doc: object, kind: str) -> object:
    """A comparable, JSON-like description of a loaded document."""
    match kind:
        case "schdoc" | "schlib":
            return doc.to_json()
        case "pcbdoc":
            return pcb_fingerprint(doc)
        case "pcblib":
            return pcblib_fingerprint(doc)
    raise ValueError(f"unsupported kind: {kind}")


def summarize(doc: object, kind: str) -> dict[str, int]:
    """A few object counts for the report."""
    match kind:
        case "pcbdoc":
            keys = (
                "components",
                "pads",
                "tracks",
                "vias",
                "arcs",
                "polygons",
                "regions",
                "rules",
                "nets",
            )
            counts = collection_counts(doc)
            return {k: counts.get(k, 0) for k in keys}
        case "pcblib":
            return {
                "footprints": len(doc.footprints),
                "models_3d": len(getattr(doc, "models_3d", [])),
            }
        case _:
            data = doc.to_json()
            return {"json_items": count_items(data)}


def count_items(value: object) -> int:
    """Number of leaf values in a JSON-like structure."""
    if isinstance(value, dict):
        return sum(count_items(v) for v in value.values())
    if isinstance(value, list | tuple):
        return sum(count_items(v) for v in value)
    return 1


def short(value: object, limit: int = 60) -> str:
    """Shortened repr for diff listings."""
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def both_nan(x: object, y: object) -> bool:
    """True when both values are float NaN (which never compare equal)."""
    return isinstance(x, float) and isinstance(y, float) and math.isnan(x) and math.isnan(y)


def diff_models(a: object, b: object) -> tuple[int, list[str]]:
    """Count differing leaves of two JSON-like structures; list the first few paths."""
    samples: list[str] = []
    count = 0

    def note(path: str, text: str) -> None:
        nonlocal count
        count += 1
        if len(samples) < MAX_LISTED_DIFFS:
            samples.append(f"{path}: {text}")

    def walk(x: object, y: object, path: str) -> None:
        if isinstance(x, dict) and isinstance(y, dict):
            for key in sorted(x.keys() | y.keys(), key=str):
                if key not in y:
                    note(f"{path}.{key}", "only in original")
                elif key not in x:
                    note(f"{path}.{key}", "only in copy")
                else:
                    walk(x[key], y[key], f"{path}.{key}")
        elif isinstance(x, list | tuple) and isinstance(y, list | tuple):
            if len(x) != len(y):
                note(path, f"length {len(x)} -> {len(y)}")
            for index, (xi, yi) in enumerate(zip(x, y, strict=False)):
                walk(xi, yi, f"{path}[{index}]")
        elif type(x) is not type(y) or (x != y and not both_nan(x, y)):
            note(path, f"{short(x)} -> {short(y)}")

    walk(a, b, "$")
    return count, samples


# --- round trip ----------------------------------------------------------------------------


def round_trip_file(source: Path, gen1: Path, gen2: Path, reencode: bool = False) -> FileResult:
    """Read source, write gen1, read gen1, write gen2; compare streams and object models.

    With reencode, cached record bytes are dropped before each save (PCB kinds only).
    """
    kind = SUPPORTED_KINDS[source.suffix.lower()]
    result = FileResult(source=str(source), kind=kind)
    started = time.perf_counter()
    try:
        original = load_document(source, kind)
        if reencode and kind in ("pcbdoc", "pcblib"):
            result.reencoded = drop_raw_caches(original)
        save_document(original, gen1)
        copy = load_document(gen1, kind)
        if reencode and kind in ("pcbdoc", "pcblib"):
            drop_raw_caches(copy)
        save_document(copy, gen2)

        result.streams = compare_streams(source, gen1)
        result.stable = compare_streams(gen1, gen2).equal
        result.summary = summarize(original, kind)
        # Fingerprint a freshly loaded original: saving may have touched the first object.
        result.model_diff_count, result.model_diffs = diff_models(
            model_fingerprint(load_document(source, kind), kind), model_fingerprint(copy, kind)
        )
        if result.streams.equal:
            result.verdict = Verdict.IDENTICAL
        elif result.model_diff_count == 0:
            result.verdict = Verdict.MODEL_EQUAL
        else:
            result.verdict = Verdict.MODEL_DIFFERS
    except Exception as exc:  # noqa: BLE001 - every failure belongs in the report
        result.verdict = Verdict.FAILED
        result.error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=4)}"
    result.seconds = round(time.perf_counter() - started, 2)
    return result


def read_text(path: Path) -> tuple[str, str]:
    """Read a text file of unknown encoding; return text and the encoding to write it back."""
    raw = path.read_bytes()
    if raw.startswith(codecs.BOM_UTF8):
        return raw.decode("utf-8-sig"), "utf-8-sig"
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("cp1252"), "cp1252"


def project_documents(prjpcb: Path) -> list[tuple[str, Path]]:
    """DocumentPath entries of a PrjPcb: the stored text and the resolved path."""
    text, _ = read_text(prjpcb)
    entries = []
    for match in DOCUMENT_PATH_RE.finditer(text):
        stored = match.group(2)
        resolved = prjpcb.parent.joinpath(*PureWindowsPath(stored).parts).resolve()
        entries.append((stored, resolved))
    return entries


def netlist_signature(prjpcb: Path) -> tuple[dict[str, frozenset[str]], int]:
    """Compiled nets of a project as {net name: pins}, and the number of components."""
    netlist = am.AltiumDesign.from_prjpcb(prjpcb).to_netlist()
    nets: dict[str, frozenset[str]] = {}
    for net in netlist.nets:
        name = net.name
        while name in nets:  # keep duplicate names apart
            name += "'"
        nets[name] = frozenset(f"{t.designator}.{t.pin}" for t in net.terminals)
    return nets, len(netlist.components)


def compare_netlists(original: Path, copy: Path) -> NetlistResult:
    """Compile both projects and compare their nets pin by pin."""
    result = NetlistResult()
    try:
        a, result.components_original = netlist_signature(original)
        b, result.components_copy = netlist_signature(copy)
    except Exception as exc:  # noqa: BLE001
        result.error = f"{type(exc).__name__}: {exc}"
        return result
    result.nets_original, result.nets_copy = len(a), len(b)
    result.only_original = sorted(a.keys() - b.keys())
    result.only_copy = sorted(b.keys() - a.keys())
    result.different = sorted(name for name in a.keys() & b.keys() if a[name] != b[name])
    return result


def unique_name(name: str, used: set[str]) -> str:
    """Return name, or name with a counter, so that it is not in used (case-insensitive)."""
    stem, suffix = Path(name).stem, Path(name).suffix
    candidate, counter = name, 1
    while candidate.lower() in used:
        counter += 1
        candidate = f"{stem}_{counter}{suffix}"
    used.add(candidate.lower())
    return candidate


def run_project(prjpcb: Path, work: Path, reencode: bool = False) -> ProjectResult:
    """Round-trip every supported document of a project and compare the netlists."""
    result = ProjectResult(name=prjpcb.name)
    gen1, gen2 = work / "gen1", work / "gen2"
    used: set[str] = set()
    new_paths: dict[str, str] = {}

    for stored, source in project_documents(prjpcb):
        kind = SUPPORTED_KINDS.get(source.suffix.lower())
        if kind is None:
            result.skipped.append(f"{stored} (not a supported file type)")
            continue
        if not source.is_file():
            result.skipped.append(f"{stored} (file not found)")
            continue
        if source.parent == prjpcb.parent:
            relative = source.name
            used.add(relative.lower())
        else:
            relative = f"libs/{unique_name(source.name, used)}"
        result.files.append(round_trip_file(source, gen1 / relative, gen2 / relative, reencode))
        new_paths[stored] = relative.replace("/", "\\")

    text, encoding = read_text(prjpcb)
    copy_text = DOCUMENT_PATH_RE.sub(
        lambda m: m.group(1) + new_paths.get(m.group(2), m.group(2)), text
    )
    project_copy = gen1 / prjpcb.name
    project_copy.write_bytes(copy_text.encode(encoding))
    result.project_copy = str(project_copy)
    result.netlist = compare_netlists(prjpcb, project_copy)
    return result


def run_files(files: list[Path], work: Path, reencode: bool = False) -> ProjectResult:
    """Round-trip single files without a project."""
    result = ProjectResult(name="files")
    used: set[str] = set()
    for source in files:
        name = unique_name(source.name, used)
        result.files.append(
            round_trip_file(source, work / "gen1" / name, work / "gen2" / name, reencode)
        )
    return result


# --- report --------------------------------------------------------------------------------


def project_ok(project: ProjectResult) -> bool:
    """True when every file keeps its model and the netlist (if any) is unchanged."""
    files_ok = all(f.verdict in (Verdict.IDENTICAL, Verdict.MODEL_EQUAL) for f in project.files)
    return files_ok and (project.netlist is None or project.netlist.equal)


def format_report(projects: list[ProjectResult]) -> str:
    """Markdown report of all round trips."""
    lines = ["# Round-trip report", ""]
    for project in projects:
        lines += [f"## {project.name}", ""]
        lines += [
            (
                "| File | Kind | Verdict | Streams same/changed/missing/added | gen1 = gen2 "
                "| Model diffs | Re-encoded | s |"
            ),
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for f in project.files:
            s = f.streams
            streams = (
                f"{s.identical}/{len(s.changed)}/{len(s.missing)}/{len(s.added)}" if s else "–"
            )
            stable = {True: "yes", False: "no", None: "–"}[f.stable]
            lines.append(
                f"| {Path(f.source).name} | {f.kind} | {f.verdict.value} | {streams} | {stable} "
                f"| {f.model_diff_count} | {f.reencoded or '–'} | {f.seconds} |"
            )
        lines.append("")
        for f in project.files:
            details = []
            if f.error:
                details.append("  - error: " + f.error.strip().splitlines()[0])
            if f.streams and f.streams.changed:
                details += [f"  - changed stream {c}" for c in f.streams.changed[:MAX_LISTED_DIFFS]]
            if f.streams and (f.streams.missing or f.streams.added):
                details += [f"  - missing stream {m}" for m in f.streams.missing]
                details += [f"  - added stream {a}" for a in f.streams.added]
            details += [f"  - model {d}" for d in f.model_diffs]
            if details:
                lines.append(f"- {Path(f.source).name} ({f.summary})")
                lines += details
        if project.skipped:
            lines += ["", "Skipped:"] + [f"- {s}" for s in project.skipped]
        if project.netlist:
            n = project.netlist
            lines += ["", "Netlist (original vs. round-tripped project):"]
            if n.error:
                lines.append(f"- error: {n.error}")
            else:
                lines.append(
                    f"- nets {n.nets_original} / {n.nets_copy}, components "
                    f"{n.components_original} / {n.components_copy}: "
                    + ("equal" if n.equal else "DIFFERENT")
                )
                lines += [f"- only in original: {x}" for x in n.only_original[:MAX_LISTED_DIFFS]]
                lines += [f"- only in copy: {x}" for x in n.only_copy[:MAX_LISTED_DIFFS]]
                lines += [f"- different pins: {x}" for x in n.different[:MAX_LISTED_DIFFS]]
            lines.append(f"- project copy for Altium: {project.project_copy}")
        lines += ["", f"Result: {'OK' if project_ok(project) else 'NOT OK'}", ""]
    return "\n".join(lines)


def to_jsonable(value: object) -> object:
    """Convert dataclasses and enums for json.dump."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {k: to_jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [to_jsonable(v) for v in value]
    return value


# --- command line --------------------------------------------------------------------------


def check_output_folder(out: Path, sources: list[Path]) -> None:
    """Refuse an output folder inside a source folder: originals must stay untouched."""
    for source in sources:
        folder = source.parent.resolve()
        if out == folder or out.is_relative_to(folder):
            raise SystemExit(f"output folder {out} lies inside source folder {folder}")


def main(argv: list[str] | None = None) -> int:
    """Parse arguments, run all round trips, write report.md and report.json."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sources", nargs="+", type=Path, help=".PrjPcb or single Altium files")
    parser.add_argument("--out", required=True, type=Path, help="output folder (outside sources)")
    parser.add_argument(
        "--reencode",
        action="store_true",
        help="drop cached record bytes before saving, so PCB records are encoded from the model",
    )
    args = parser.parse_args(argv)

    out = args.out.resolve()
    sources = [s.resolve() for s in args.sources]
    check_output_folder(out, sources)

    projects: list[ProjectResult] = []
    single_files: list[Path] = []
    for source in sources:
        if source.suffix.lower() == ".prjpcb":
            work = out / source.stem
            shutil.rmtree(work, ignore_errors=True)
            projects.append(run_project(source, work, args.reencode))
        elif source.suffix.lower() in SUPPORTED_KINDS:
            single_files.append(source)
        else:
            raise SystemExit(f"unsupported source: {source}")
    if single_files:
        work = out / "files"
        shutil.rmtree(work, ignore_errors=True)
        projects.append(run_files(single_files, work, args.reencode))

    report = format_report(projects)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.md").write_text(report, encoding="utf-8")
    with (out / "report.json").open("w", encoding="utf-8") as handle:
        json.dump([to_jsonable(asdict(p)) for p in projects], handle, indent=2, ensure_ascii=False)
    print(report)
    return 0 if all(project_ok(p) for p in projects) else 1


if __name__ == "__main__":
    sys.exit(main())

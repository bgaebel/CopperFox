"""Apply routing files of the Altium project template to a PcbDoc without Altium (M0).

The Altium project template (tools/route_*.py) writes routing files that the DelphiScript
RouteOnPcb.pas applies to the open PcbDoc inside Altium. This tool applies the same lines
with altium-monkey and writes a new PcbDoc:

    TRACK|<layer>|x1_um|y1_um|x2_um|y2_um|width_um|<net>   layer TOP, BOTTOM, MID1, MID2
    VIA|x_um|y_um|diameter_um|hole_um|<net>                 top to bottom
    DELVIA|x_um|y_um                                        remove the via at this point
    DELTRACK|<layer>|x1_um|y1_um|x2_um|y2_um                remove this track

As in RouteOnPcb.pas: delete lines run first, coordinates are micrometres relative to the
board origin, a track or via that is already there (within 0.2 mil, tracks in either
direction) is not placed twice, and an unknown net leaves the primitive without a net.
Like Altium, a track is stored with its lower (x, y) end first.

Usage:
    python tools/apply_routing.py ROUTING... --pcb SOURCE.PcbDoc --out DIR

Routing files are applied in the given order. Writes <out>/<pcb name> and one
<out>/<routing name>.log per routing file. The source PcbDoc is never written.
Exit code 0 if every line could be applied, otherwise 1.
"""

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path

import altium_monkey as am
from altium_monkey.altium_pcbdoc_builder import PcbGuidType

TOLERANCE = 2000  # internal units (1/10000 mil), as in RouteOnPcb.pas
LAYERS = {"TOP": am.PcbLayer.TOP, "BOTTOM": am.PcbLayer.BOTTOM}
LAYERS |= {"MID1": am.PcbLayer.MID1, "MID2": am.PcbLayer.MID2}
# Values a via created by RouteOnPcb.pas (PCBObjectFactory with eCreate_Default) carries,
# read from the vias Altium saved in DA08_CPU (history version 44, 14.12.2026).
ALTIUM_VIA_DEFAULTS = {
    "solder_mask_expansion_mode": 1,  # from the design rule
    "soldermask_expansion_front": 40000,  # 4 mil
    "soldermask_expansion_back": 40000,
    "power_plane_clearance": 200000,  # 20 mil
    "power_plane_relief_expansion": 200000,
    "thermal_relief_airgap": 100000,  # 10 mil
    "thermal_relief_conductorwidth": 100000,
    "thermal_relief_conductorcount": 4,
}


def um_to_coord(um: int) -> int:
    """Micrometres to Altium internal units (1/10000 mil), rounded like MMsToCoord."""
    return round(um / 1000 * 10000 / 0.0254)


def near(a: int, b: int) -> bool:
    """True if two coordinates are closer than the tolerance of RouteOnPcb.pas."""
    return abs(a - b) < TOLERANCE


@dataclass
class Router:
    """Applies routing lines to one PcbDoc and counts what happened."""

    doc: am.AltiumPcbDoc
    origin: tuple[int, int]
    nets: dict[str, object]
    log: list[str] = field(default_factory=list)
    removed: int = 0
    tracks: int = 0
    vias: int = 0
    skipped: int = 0
    problems: int = 0

    @classmethod
    def load(cls, path: Path) -> "Router":
        """Open a PcbDoc for routing."""
        doc = am.AltiumPcbDoc.from_file(path)
        doc._ensure_authoring_builder()  # documents' primitive lists are the builder's from here
        origin = (round(doc.board.origin_x * 10000), round(doc.board.origin_y * 10000))
        return cls(doc=doc, origin=origin, nets={net.name: net for net in doc.nets})

    def point(self, x_um: str, y_um: str) -> tuple[int, int]:
        """Board point in internal units from micrometres relative to the origin."""
        return self.origin[0] + um_to_coord(int(x_um)), self.origin[1] + um_to_coord(int(y_um))

    def apply(self, lines: list[str]) -> None:
        """Apply delete lines first, then TRACK and VIA lines, as RouteOnPcb.pas does."""
        for line in lines:
            if line.split("|")[0] in ("DELVIA", "DELTRACK"):
                self.apply_line(line)
        for line in lines:
            if line.split("|")[0] in ("TRACK", "VIA"):
                self.apply_line(line)

    def apply_line(self, line: str) -> None:
        """Apply one routing line."""
        f = line.split("|")
        match f[0]:
            case "DELVIA":
                self.delete_via(line, self.point(f[1], f[2]))
            case "DELTRACK":
                self.delete_track(
                    line, layer_of(f[1]), self.point(f[2], f[3]), self.point(f[4], f[5])
                )
            case "TRACK":
                self.place_track(line, f)
            case "VIA":
                self.place_via(line, f)

    def find_track(self, layer: am.PcbLayer, p: tuple[int, int], q: tuple[int, int]):
        """First track on the layer with these end points, in either direction."""
        for track in self.doc.tracks:
            if int(track.layer) != int(layer):
                continue
            a, b = (track.start_x, track.start_y), (track.end_x, track.end_y)
            if (
                near(a[0], p[0]) and near(a[1], p[1]) and near(b[0], q[0]) and near(b[1], q[1])
            ) or (near(a[0], q[0]) and near(a[1], q[1]) and near(b[0], p[0]) and near(b[1], p[1])):
                return track
        return None

    def find_via(self, p: tuple[int, int]):
        """First via at this point."""
        for via in self.doc.vias:
            if near(via.x, p[0]) and near(via.y, p[1]):
                return via
        return None

    def remove(self, family: list, guid_type: PcbGuidType, record: object) -> None:
        """Remove one primitive and its PrimitiveGuids row (as remove_text does for texts)."""
        index = next(i for i, item in enumerate(family) if item is record)
        self.doc._authoring_builder._drop_record_guid_rows((guid_type,), index, len(family))
        del family[index]
        self.doc.mark_modified()
        self.removed += 1

    def save(self, target: Path) -> None:
        """Write the PcbDoc.

        altium-monkey 2026.11.26 writes the source PrimitiveGuids table back unchanged when no
        primitive was added, which would keep the rows of removed primitives and shift the
        GUIDs of the others. After removals only, the corrected table is put in its place.
        """
        builder = self.doc._authoring_builder
        if self.removed and not builder._authored_primitive_guids:
            table = builder.primitive_guids_data
            builder._streams["PrimitiveGuids/Header"] = table.build_header()
            builder._streams["PrimitiveGuids/Data"] = table.build_stream()
        self.doc.save(target)

    def delete_via(self, line: str, p: tuple[int, int]) -> None:
        """DELVIA."""
        via = self.find_via(p)
        if via is None:
            self.log.append(f"not found: {line}")
        else:
            self.remove(self.doc.vias, PcbGuidType.VIA, via)

    def delete_track(self, line: str, layer, p: tuple[int, int], q: tuple[int, int]) -> None:
        """DELTRACK."""
        track = self.find_track(layer, p, q)
        if track is None:
            self.log.append(f"not found: {line}")
        else:
            self.remove(self.doc.tracks, PcbGuidType.TRACK, track)

    def net_of(self, name: str):
        """Net of the board with this name, or None (logged)."""
        net = self.nets.get(name)
        if net is None:
            self.log.append(f"net missing in PcbDoc: {name}")
            self.problems += 1
        return net

    def place_track(self, line: str, f: list[str]) -> None:
        """TRACK|layer|x1|y1|x2|y2|width|net."""
        layer = layer_of(f[1])
        p, q = sorted((self.point(f[2], f[3]), self.point(f[4], f[5])))
        if self.find_track(layer, p, q) is not None:
            self.log.append(f"already there: {line}")
            self.skipped += 1
            return
        width = um_to_coord(int(f[6]))
        track = self.doc.add_track(
            (p[0] / 10000, p[1] / 10000),
            (q[0] / 10000, q[1] / 10000),
            width_mils=width / 10000,
            layer=layer,
            net=self.net_of(f[7]),
        )
        exact = (track.start_x, track.start_y, track.end_x, track.end_y, track.width)
        if exact != (*p, *q, width):
            self.log.append(f"rounded differently: {line} -> {exact}")
            self.problems += 1
        self.tracks += 1

    def place_via(self, line: str, f: list[str]) -> None:
        """VIA|x|y|diameter|hole|net."""
        p = self.point(f[1], f[2])
        if self.find_via(p) is not None:
            self.log.append(f"already there: {line}")
            self.skipped += 1
            return
        via = self.doc.add_via(
            position_mils=(p[0] / 10000, p[1] / 10000),
            diameter_mils=um_to_coord(int(f[3])) / 10000,
            hole_size_mils=um_to_coord(int(f[4])) / 10000,
            layer_start=am.PcbLayer.TOP,
            layer_end=am.PcbLayer.BOTTOM,
            net=self.net_of(f[5]),
        )
        for name, value in ALTIUM_VIA_DEFAULTS.items():
            setattr(via, name, value)
        self.vias += 1


def layer_of(name: str) -> am.PcbLayer:
    """Copper layer of a routing line; unknown names mean top, as in RouteOnPcb.pas."""
    return LAYERS.get(name.upper(), am.PcbLayer.TOP)


def read_routing(path: Path) -> list[str]:
    """Lines of a routing file without comments and blank lines."""
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")
    return [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]


def main(argv: list[str] | None = None) -> int:
    """Parse arguments, apply the routing files, write the PcbDoc and the logs."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("routing", nargs="+", type=Path, help="routing_*.txt, applied in order")
    parser.add_argument("--pcb", required=True, type=Path, help="source PcbDoc (only read)")
    parser.add_argument("--out", required=True, type=Path, help="output folder")
    args = parser.parse_args(argv)

    out = args.out.resolve()
    sources = [args.pcb.resolve().parent, *(path.resolve().parent for path in args.routing)]
    for folder in sources:
        if out == folder or out.is_relative_to(folder):
            raise SystemExit(f"output folder {out} lies inside the source folder {folder}")
    router = Router.load(args.pcb.resolve())
    out.mkdir(parents=True, exist_ok=True)
    for path in args.routing:
        router.log = []
        before = (router.removed, router.tracks, router.vias, router.skipped)
        router.apply(read_routing(path))
        counts = (router.removed, router.tracks, router.vias, router.skipped)
        removed, tracks, vias, skipped = (now - then for now, then in zip(counts, before))
        router.log.append(
            f"Done: {removed} removed, {tracks} tracks and {vias} vias placed, "
            f"{skipped} already there."
        )
        (out / f"{path.stem}.log").write_text("\n".join(router.log) + "\n", encoding="utf-8")
        print(f"{path.name}: {router.log[-1]}")
    target = out / args.pcb.name
    router.save(target)
    print(f"written: {target} ({router.problems} problems)")
    return 0 if router.problems == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

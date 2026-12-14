"""CopperFox M0 viewer prototype: a PySide6 window showing a schematic sheet and a PCB (M0 item 8).

Usage:
    python tools/viewer.py PROJECT.PrjPcb [--screenshots DIR]

Reads the sheets and the PCB listed in the PrjPcb (read only) with altium-monkey.
- Schematic tab: the sheet's paint IR from altium-monkey, rendered as SVG and shown with
  QSvgRenderer; a click selects the object under the cursor via the paint IR groups (pins and
  lines select their component) and shows kind, name and unique ID.
- PCB tab: the board SVG with metadata is parsed into one Qt item per object (pad, track, via,
  text, pour) with layer colours, a layer list to switch layers on and off, and a click that
  names the object and highlights its net.
Wheel zooms around the cursor, right button drag pans, Home fits the view.
--screenshots DIR renders both tabs off screen (also a net highlight), saves PNGs, prints the
timings and exits.
"""

import argparse
import math
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from altium_monkey.altium_pcbdoc import AltiumPcbDoc
from altium_monkey.altium_schdoc import AltiumSchDoc
from altium_monkey.sch_paint_ir import SchPaintSvgOptions, SchPaintSvgRenderer
from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtSvgWidgets import QGraphicsSvgItem
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QGraphicsPathItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

SVG_NS = "{http://www.w3.org/2000/svg}"
BACKGROUND = QColor("#000000")
SURROUND = QColor("#3c3c3c")
SELECTION = QColor("#ff8c00")
HOLE = QColor("#c8c8c8")
# Approximation of Altium's default 2D layer colours (the PcbDoc stores none).
LAYER_COLOURS = {
    "TOP": "#ff0000",
    "MID1": "#bc8e00",
    "MID2": "#70dbfa",
    "BOTTOM": "#0000ff",
    "TOPOVERLAY": "#ffff00",
    "BOTTOMOVERLAY": "#808000",
    "TOPPASTE": "#808080",
    "BOTTOMPASTE": "#800000",
    "TOPSOLDER": "#800080",
    "BOTTOMSOLDER": "#ff00ff",
    "KEEPOUT": "#ff00ff",
    "PROFILE": "#ffffff",
}
ROLE_COLOURS = {"mechanical": "#a0a0ff", "conductor": "#c0c000", "holes": "#c8c8c8"}
VISIBLE_ROLES = {"conductor", "silkscreen", "profile", "holes", "keepout"}
TOKEN = re.compile(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
NET_ROLE = 2


def read_project(prjpcb: Path) -> tuple[list[Path], list[Path]]:
    """Existing SchDocs and PcbDocs listed in a PrjPcb, in project order."""
    text = prjpcb.read_text(encoding="utf-8", errors="replace")
    documents = [
        (prjpcb.parent / m.strip().replace("\\", "/")).resolve()
        for m in re.findall(r"^DocumentPath=(.+)$", text, flags=re.MULTILINE)
    ]
    sheets = [p for p in documents if p.suffix.lower() == ".schdoc" and p.exists()]
    boards = [p for p in documents if p.suffix.lower() == ".pcbdoc" and p.exists()]
    return sheets, boards


def arc_to(path: QPainterPath, start: tuple, end: tuple, radius: float, large: bool, sweep: bool):
    """Append a circular SVG arc (endpoint form, no rotation) to a painter path."""
    (x1, y1), (x2, y2) = start, end
    if (x1, y1) == (x2, y2):
        return
    hx, hy = (x1 - x2) / 2, (y1 - y2) / 2
    radius = max(radius, math.hypot(hx, hy))
    factor = math.sqrt(max(0.0, radius**2 - hx**2 - hy**2) / (hx**2 + hy**2))
    if large == sweep:
        factor = -factor
    cx, cy = factor * hy + (x1 + x2) / 2, -factor * hx + (y1 + y2) / 2
    theta1 = math.atan2(y1 - cy, x1 - cx)
    delta = math.atan2(y2 - cy, x2 - cx) - theta1
    if sweep and delta < 0:
        delta += 2 * math.pi
    elif not sweep and delta > 0:
        delta -= 2 * math.pi
    rect = QRectF(cx - radius, cy - radius, 2 * radius, 2 * radius)
    # Qt angles run counter-clockwise on screen (y down), SVG angles clockwise.
    path.arcTo(rect, -math.degrees(theta1), -math.degrees(delta))


def svg_path(d: str) -> QPainterPath:
    """Painter path of an SVG path string with M, L, A and Z commands (absolute)."""
    path, tokens = QPainterPath(), TOKEN.findall(d)
    i, command, current, start = 0, "", (0.0, 0.0), (0.0, 0.0)
    while i < len(tokens):
        if tokens[i].isalpha():
            command = tokens[i]
            i += 1
            if command == "Z":
                path.closeSubpath()
                current = start
            continue
        if command == "M":
            current = start = (float(tokens[i]), float(tokens[i + 1]))
            path.moveTo(*current)
            command, i = "L", i + 2
        elif command == "L":
            current = (float(tokens[i]), float(tokens[i + 1]))
            path.lineTo(*current)
            i += 2
        elif command == "A":
            radius, _, _, large, sweep, x, y = (float(t) for t in tokens[i : i + 7])
            arc_to(path, current, (x, y), radius, bool(large), bool(sweep))
            current, i = (x, y), i + 7
        else:
            raise ValueError(f"unsupported SVG path command {command!r}")
    return path


class ZoomView(QGraphicsView):
    """Graphics view: wheel zooms around the cursor, right drag pans, left click reports."""

    clicked = Signal(QPointF)

    def __init__(self, scene: QGraphicsScene):
        super().__init__(scene)
        self.setRenderHints(QPainter.RenderHint.Antialiasing)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setBackgroundBrush(QBrush(BACKGROUND))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._pan = None

    def fit(self) -> None:
        """Show the whole scene."""
        self.fitInView(self.scene().itemsBoundingRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def wheelEvent(self, event):
        """Zoom by 1.25 per wheel step around the cursor."""
        factor = 1.25 if event.angleDelta().y() > 0 else 0.8
        self.scale(factor, factor)

    def mousePressEvent(self, event):
        """Start panning (right button) or report a click (left button)."""
        if event.button() == Qt.MouseButton.RightButton:
            self._pan = event.position()
        elif event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.mapToScene(event.position().toPoint()))

    def mouseMoveEvent(self, event):
        """Pan while the right button is held."""
        if self._pan is not None:
            delta = event.position() - self._pan
            self._pan = event.position()
            self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
            self.translate(delta.x() / self.transform().m11(), delta.y() / self.transform().m22())
            self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)

    def mouseReleaseEvent(self, event):
        """Stop panning."""
        self._pan = None

    def keyPressEvent(self, event):
        """Home fits the view."""
        if event.key() == Qt.Key.Key_Home:
            self.fit()
        else:
            super().keyPressEvent(event)


class SchematicPage(QWidget):
    """Sheet selector and SVG view of one schematic sheet with click selection."""

    def __init__(self, sheets: list[Path], status):
        super().__init__()
        self.status, self.sheets = status, sheets
        self.scene = QGraphicsScene()
        self.view = ZoomView(self.scene)
        self.view.clicked.connect(self.select)
        self.chooser = QComboBox()
        self.chooser.addItems([p.name for p in sheets])
        self.chooser.currentIndexChanged.connect(self.load)
        layout = QVBoxLayout(self)
        layout.addWidget(self.chooser)
        layout.addWidget(self.view)
        self.groups, self.objects, self.top, self.marker = [], {}, 0.0, None
        self.by_key: dict = {}
        self.designators: dict[str, str] = {}
        self.timings: dict[str, float] = {}

    def load(self, index: int) -> None:
        """Load, render and show a sheet; record the timings."""
        path = self.sheets[index]
        start = time.perf_counter()
        doc = AltiumSchDoc(path)
        loaded = time.perf_counter()
        report = doc.to_paint_ir_report()
        svg = SchPaintSvgRenderer(SchPaintSvgOptions()).render(report.document)
        rendered = time.perf_counter()
        self.scene.clear()
        self.marker = None
        self.renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
        item = QGraphicsSvgItem()
        item.setSharedRenderer(self.renderer)
        item.setCacheMode(QGraphicsSvgItem.CacheMode.NoCache)  # stay sharp when zoomed in
        # Scene units = SVG viewBox units (mil); Qt sizes the item by width/height in px.
        box = self.renderer.viewBoxF()
        item.setScale(box.width() / self.renderer.defaultSize().width())
        item.setPos(box.topLeft())
        self.scene.addItem(item)
        match = re.search(r'id="scene"[^>]*transform="matrix\(1 0 0 -1 0 ([-\d.]+)\)"', svg)
        self.top = float(match.group(1)) if match else 0.0
        self.groups = [g for g in report.document.groups if g.source is not None]
        self.objects = {
            getattr(o, "unique_id", None): o
            for o in doc.all_objects
            if getattr(o, "unique_id", None)
        }
        self.by_key = {g.source.source_key: g for g in self.groups}
        self.designators = {
            self.owner(g): str(getattr(self.objects.get(g.source.unique_id), "text", ""))
            for g in self.groups
            if g.source.record_kind == "designator" and self.owner(g)
        }
        self.view.fit()
        self.view.viewport().repaint()
        shown = time.perf_counter()
        self.timings = {
            "load": loaded - start,
            "render": rendered - loaded,
            "show": shown - rendered,
        }
        self.status(
            f"{path.name}: geladen {self.timings['load']:.2f} s, Paint-IR und SVG "
            f"{self.timings['render']:.2f} s, angezeigt {self.timings['show']:.2f} s, "
            f"{len(self.groups)} Objekte"
        )

    @staticmethod
    def owner(group):
        """Source key of the object that owns a paint group (pin -> component), or None."""
        return group.source.locator.get("owner_source_key")

    def describe(self, group) -> str:
        """Short description of a selected schematic object."""
        source = group.source
        obj = self.objects.get(source.unique_id)
        if source.record_kind == "component":
            name = self.designators.get(source.source_key, "?")
            return f"Bauteil {name} {getattr(obj, 'lib_reference', '')}".rstrip()
        text = next(
            (str(getattr(obj, a)) for a in ("text", "name", "file_name") if getattr(obj, a, None)),
            "",
        )
        return f"{source.record_kind} {text}".rstrip()

    def select(self, point: QPointF) -> None:
        """Select the smallest object under the cursor (or its owner, e.g. the component)."""
        x, y = point.x(), self.top - point.y()
        tolerance = 4 / self.view.transform().m11()
        best, best_area = None, math.inf
        for group in self.groups:
            x0, y0, x1, y1 = group.bounds_mil
            if group.source.record_kind == "sheet":
                continue
            if x0 - tolerance <= x <= x1 + tolerance and y0 - tolerance <= y <= y1 + tolerance:
                area = (x1 - x0) * (y1 - y0)
                if area < best_area:
                    best, best_area = group, area
        if self.marker is not None:
            self.scene.removeItem(self.marker)
            self.marker = None
        if best is None:
            self.status("nichts getroffen")
            return
        while self.owner(best) in self.by_key:
            best = self.by_key[self.owner(best)]
        x0, y0, x1, y1 = best.bounds_mil
        margin = 6 / self.view.transform().m11()
        rect = QRectF(
            x0 - margin, self.top - y1 - margin, x1 - x0 + 2 * margin, y1 - y0 + 2 * margin
        )
        self.marker = QGraphicsRectItem(rect)
        self.marker.setPen(QPen(SELECTION, 0))
        self.scene.addItem(self.marker)
        self.status(f"{self.describe(best)} (UniqueID {best.source.unique_id})")


class PcbPage(QWidget):
    """Layer list and a Qt scene with one item per PCB object, click shows object and net."""

    def __init__(self, boards: list[Path], status):
        super().__init__()
        self.status, self.boards = status, boards
        self.scene = QGraphicsScene()
        self.view = ZoomView(self.scene)
        self.view.setBackgroundBrush(QBrush(SURROUND))
        self.view.clicked.connect(self.select)
        self.layers = QListWidget()
        self.layers.setMaximumWidth(240)
        self.layers.itemChanged.connect(self.toggle)
        layout = QHBoxLayout(self)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.layers)
        self.items_by_layer: dict[str, list] = {}
        self.highlighted: list = []
        self.timings: dict[str, float] = {}

    def load(self, index: int = 0) -> None:
        """Load the board, build the scene and the layer list; record the timings."""
        path = self.boards[index]
        start = time.perf_counter()
        doc = AltiumPcbDoc.from_file(path)
        loaded = time.perf_counter()
        svg = doc.fab().to_svg(metadata=True)["board.svg"].text
        rendered = time.perf_counter()
        root = ET.fromstring(svg)
        self.scene.clear()
        self.layers.clear()
        self.items_by_layer.clear()
        count = 0
        for z, group in enumerate(root.iter(f"{SVG_NS}g")):
            key = group.get("data-key") or group.get("data-layer", "")
            role = group.get("data-role", "")
            colour = QColor(LAYER_COLOURS.get(key) or ROLE_COLOURS.get(role, "#c0c0c0"))
            items = [self._item(e, colour, z, group.get("data-layer", key)) for e in group]
            items = [i for i in items if i is not None]
            count += len(items)
            self.items_by_layer[key] = items
            visible = role in VISIBLE_ROLES or key == "MECHANICAL2"
            for item in items:
                item.setVisible(visible)
            entry = QListWidgetItem(f"{group.get('data-layer', key)} ({len(items)})")
            swatch = QPixmap(12, 12)
            swatch.fill(colour)
            entry.setIcon(QIcon(swatch))
            entry.setData(Qt.ItemDataRole.UserRole, key)
            entry.setCheckState(Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked)
            self.layers.addItem(entry)
        built = time.perf_counter()
        self.view.fit()
        self.view.viewport().repaint()
        shown = time.perf_counter()
        self.timings = {
            "load": loaded - start,
            "render": rendered - loaded,
            "scene": built - rendered,
            "show": shown - built,
            "items": count,
        }
        self.status(
            f"{path.name}: geladen {self.timings['load']:.2f} s, SVG {self.timings['render']:.2f} s, "
            f"Szene {self.timings['scene']:.2f} s ({count} Objekte), angezeigt "
            f"{self.timings['show']:.2f} s"
        )

    def _item(self, element, colour: QColor, z: int, layer: str):
        """Qt item for one SVG element (path or circle), or None."""
        tag = element.tag.removeprefix(SVG_NS)
        if tag == "path":
            path = svg_path(element.get("d", ""))
            if element.get("fill-rule") == "evenodd":
                path.setFillRule(Qt.FillRule.OddEvenFill)
        elif tag == "circle":
            path = QPainterPath()
            r = float(element.get("r"))
            path.addEllipse(QPointF(float(element.get("cx")), float(element.get("cy"))), r, r)
        else:
            return None
        item = QGraphicsPathItem(path)
        fill, stroke = element.get("fill", "#000000"), element.get("stroke", "none")
        shade = colour
        if element.get("data-kind") == "profile_board":  # board area: black, below all layers
            shade, z = BACKGROUND, -1
        elif fill == "white":  # cut-outs and holes
            shade = HOLE if layer == "Holes" else BACKGROUND
        if stroke != "none":
            pen = QPen(shade, float(element.get("stroke-width", "0")))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            item.setPen(pen)
        else:
            item.setPen(QPen(Qt.PenStyle.NoPen))
        item.setBrush(QBrush(shade) if fill != "none" else QBrush(Qt.BrushStyle.NoBrush))
        item.setZValue(z)
        item.setData(0, element.get("data-kind", ""))
        item.setData(1, element.get("data-id", ""))
        item.setData(NET_ROLE, element.get("data-net", ""))
        item.setData(3, layer)
        self.scene.addItem(item)
        return item

    def toggle(self, entry: QListWidgetItem) -> None:
        """Show or hide the items of a layer."""
        visible = entry.checkState() == Qt.CheckState.Checked
        for item in self.items_by_layer.get(entry.data(Qt.ItemDataRole.UserRole), ()):
            item.setVisible(visible)

    def select(self, point: QPointF) -> None:
        """Name the topmost object under the cursor and highlight its net."""
        for item in self.highlighted:
            item.setOpacity(1.0)
        self.highlighted = []
        hits = [i for i in self.scene.items(point) if i.isVisible() and i.data(1)]
        if not hits:
            self.status("nichts getroffen")
            return
        hit = hits[0]
        net = hit.data(NET_ROLE)
        if net:
            members = [i for i in self.scene.items() if i.data(NET_ROLE) == net]
            others = [i for i in self.scene.items() if i.data(NET_ROLE) != net and i.isVisible()]
            for item in others:
                item.setOpacity(0.2)
            self.highlighted = others
            self.status(
                f"{hit.data(1)} ({hit.data(0)}) auf {hit.data(3)}, Netz {net}: "
                f"{len(members)} Objekte hervorgehoben"
            )
        else:
            self.status(f"{hit.data(1)} ({hit.data(0)}) auf {hit.data(3)}, ohne Netz")


class Window(QMainWindow):
    """Main window with a schematic tab and a PCB tab."""

    def __init__(self, prjpcb: Path):
        super().__init__()
        sheets, boards = read_project(prjpcb)
        self.setWindowTitle(f"CopperFox M0 – {prjpcb.name}")
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        self.schematic = SchematicPage(sheets, self.statusBar().showMessage)
        self.pcb = PcbPage(boards, self.statusBar().showMessage)
        self.tabs.addTab(self.schematic, f"Schaltplan ({len(sheets)} Blätter)")
        self.tabs.addTab(self.pcb, "Platine")
        self.resize(1400, 900)
        if sheets:
            self.schematic.load(0)
        if boards:
            self.pcb.load(0)


def click(view: ZoomView, point: QPointF) -> None:
    """Send a real left mouse click to the view at a scene point."""
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=view.mapFromScene(point))


def repaint_time(view: ZoomView) -> float:
    """Seconds for one full synchronous repaint of the view."""
    start = time.perf_counter()
    view.viewport().repaint()
    return time.perf_counter() - start


def screenshots(window: Window, out: Path) -> None:
    """Render both tabs, click objects with real mouse events, time repaints, save PNGs."""
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance()
    window.show()
    sch, pcb = window.schematic, window.pcb
    for index, name, page in ((0, "schematic", sch), (1, "pcb", pcb)):
        window.tabs.setCurrentIndex(index)
        app.processEvents()
        page.view.fit()
        app.processEvents()
        window.grab().save(str(out / f"{name}.png"))
        fit = repaint_time(page.view)
        page.view.scale(8, 8)
        zoomed = repaint_time(page.view)
        page.view.translate(-200, -150)
        panned = repaint_time(page.view)
        print(f"{name} repaint: fit {fit:.3f} s, 8x zoom {zoomed:.3f} s, panned {panned:.3f} s")
        page.view.fit()
    pins = [g for g in sch.groups if g.source.record_kind == "pin"]
    if pins:
        x0, y0, x1, y1 = pins[0].bounds_mil
        window.tabs.setCurrentIndex(0)
        app.processEvents()
        click(sch.view, QPointF((x0 + x1) / 2, sch.top - (y0 + y1) / 2))
        app.processEvents()
        print("schematic click on a pin:", window.statusBar().currentMessage())
        window.grab().save(str(out / "schematic-select.png"))
    pads = [i for i in pcb.items_by_layer.get("TOP", []) if i.data(NET_ROLE)]
    if pads:
        window.tabs.setCurrentIndex(1)
        app.processEvents()
        start = time.perf_counter()
        click(pcb.view, pads[len(pads) // 2].boundingRect().center())
        app.processEvents()
        took = time.perf_counter() - start
        print(f"pcb click: {window.statusBar().currentMessage()} ({took:.3f} s)")
        window.grab().save(str(out / "pcb-net.png"))
    print("pcb timings:", {k: round(v, 3) for k, v in pcb.timings.items()})
    window.tabs.setCurrentIndex(0)
    for index, path in enumerate(sch.sheets):
        sch.chooser.setCurrentIndex(index)
        if index == 0:
            sch.load(0)
        app.processEvents()
        window.grab().save(str(out / f"sheet-{path.stem}.png"))
        timings = {k: round(v, 3) for k, v in sch.timings.items()}
        print(f"sheet {path.name}: {timings}, {len(sch.groups)} objects")


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and run the window (or the screenshot mode)."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("project", type=Path, help="PrjPcb file (only read)")
    parser.add_argument("--screenshots", type=Path, help="save PNGs to this folder and exit")
    args = parser.parse_args(argv)
    app = QApplication(sys.argv[:1])
    start = time.perf_counter()
    window = Window(args.project.resolve())
    print(f"window ready in {time.perf_counter() - start:.2f} s")
    if args.screenshots:
        screenshots(window, args.screenshots)
        return 0
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

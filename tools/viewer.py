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
from PySide6.QtCore import QByteArray, QEvent, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QIcon,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTransform,
    QWheelEvent,
)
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
WORKSPACE = QColor("#c3c3c3")  # Altium's grey around a schematic sheet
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


_ASCENT: dict[tuple, float] = {}


def ascent_ratio(family: str, bold: bool, italic: bool) -> float:
    """Ascent of a font as a fraction of its pixel size (needs a QGuiApplication)."""
    key = (family, bold, italic)
    if key not in _ASCENT:
        font = QFont(family)
        font.setPixelSize(1000)
        font.setBold(bold)
        font.setItalic(italic)
        _ASCENT[key] = QFontMetricsF(font).ascent() / 1000
    return _ASCENT[key]


def hang_texts(svg: str) -> str:
    """Move every <text> down by its font ascent.

    altium-monkey places schematic texts with dominant-baseline="text-before-edge" (y is the
    top of the text); QtSvg ignores that attribute and puts the baseline at y, so without this
    every text sits one ascent too high (e.g. a sheet title overlapping the frame).
    """

    def shift(match: re.Match) -> str:
        tag = match.group(0)
        attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', tag))
        if "y" not in attrs or "font-size" not in attrs:
            return tag
        ratio = ascent_ratio(
            attrs.get("font-family", "Times New Roman"),
            attrs.get("font-weight", "400") in ("bold", "700", "800", "900"),
            attrs.get("font-style") == "italic",
        )
        try:
            y = float(attrs["y"]) + ratio * float(attrs["font-size"])
        except ValueError:  # units or lists: leave the text as it is
            return tag
        return re.sub(r' y="[^"]*"', f' y="{y:.4f}"', tag, count=1)

    if 'dominant-baseline="text-before-edge"' not in svg:
        return svg
    return re.sub(r"<text\b[^>]*>", shift, svg)


class ZoomView(QGraphicsView):
    """Graphics view: wheel zooms around the cursor, right drag pans, left click reports.

    Zoom and pan move the (hidden) scroll bars themselves, inside a scene rect padded far beyond
    the content, so the point under the cursor stays put even at the edges of the drawing. The
    zoom is limited to 1/16 .. 4096 times the fitted scale, which keeps the scroll bar values
    inside their int range. While the view shows the whole drawing (after Home), it refits when
    the window is shown or resized.
    """

    clicked = Signal(QPointF)
    MIN_ZOOM, MAX_ZOOM = 1 / 16, 4096

    def __init__(self, scene: QGraphicsScene):
        super().__init__(scene)
        self.setRenderHints(QPainter.RenderHint.Antialiasing)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setBackgroundBrush(QBrush(BACKGROUND))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.home = QRectF()
        self.at_home = True
        self._fit_scale = 1.0
        self._pan: tuple[QPointF, int, int] | None = None
        self._anchor: tuple | None = None

    def set_home(self, rect: QRectF) -> None:
        """Remember the rectangle Home shows and pad the scene rect around it for free panning."""
        self.home = QRectF(rect)
        w, h = rect.width(), rect.height()
        self.scene().setSceneRect(rect.adjusted(-20 * w, -20 * h, 20 * w, 20 * h))

    def fit(self) -> None:
        """Show the home rectangle (the sheet or the board with its texts)."""
        self._anchor = None
        self.at_home = True
        if not self.home.isEmpty():
            self.fitInView(self.home, Qt.AspectRatioMode.KeepAspectRatio)
            self._fit_scale = self.transform().m11()

    def showEvent(self, event):
        """Fit once the view has its real size (a fit before show uses a default size)."""
        super().showEvent(event)
        if self.at_home:
            self.fit()

    def resizeEvent(self, event):
        """Keep showing the whole drawing while the user has not zoomed or panned."""
        super().resizeEvent(event)
        if self.at_home:
            self.fit()

    def _state(self) -> tuple:
        """Scroll position and scale; the zoom anchor is valid only while these are unchanged."""
        return (
            self.horizontalScrollBar().value(),
            self.verticalScrollBar().value(),
            self.transform().m11(),
        )

    def scroll_by(self, dx: float, dy: float) -> None:
        """Move the visible area by dx, dy viewport pixels."""
        for bar, delta in ((self.horizontalScrollBar(), dx), (self.verticalScrollBar(), dy)):
            bar.setValue(max(bar.minimum(), min(bar.maximum(), round(bar.value() + delta))))

    def zoom_at(self, factor: float, pos: QPointF) -> None:
        """Scale by factor and keep the scene point under the viewport position pos in place.

        While the cursor and the view stay put, the exact scene point of the first step is
        reused, so the whole-pixel scroll positions do not add up to a drift over several steps.
        """
        current = self.transform().m11()
        low, high = self._fit_scale * self.MIN_ZOOM, self._fit_scale * self.MAX_ZOOM
        factor = max(low, min(high, current * factor)) / current
        if abs(factor - 1) < 1e-9:
            return
        key = (pos.x(), pos.y())
        if self._anchor is not None and self._anchor[:2] == (key, self._state()):
            anchor = self._anchor[2]
        else:
            anchor = self.viewportTransform().inverted()[0].map(pos)
        self.scale(factor, factor)
        moved = self.viewportTransform().map(anchor)
        self.scroll_by(moved.x() - pos.x(), moved.y() - pos.y())
        self._anchor = (key, self._state(), anchor)
        self.at_home = False

    def wheelEvent(self, event):
        """Zoom by 1.25 per wheel notch (120 units; touchpads send fractions) around the cursor."""
        steps = event.angleDelta().y() / 120
        if steps:
            self.zoom_at(1.25**steps, event.position())

    def mousePressEvent(self, event):
        """Start panning (right button) or report a click (left button)."""
        if event.button() == Qt.MouseButton.RightButton:
            bars = self.horizontalScrollBar(), self.verticalScrollBar()
            self._pan = (event.position(), bars[0].value(), bars[1].value())
        elif event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.mapToScene(event.position().toPoint()))

    def mouseMoveEvent(self, event):
        """Pan while the right button is held: the grabbed point follows the cursor exactly."""
        if self._pan is not None:
            start, h0, v0 = self._pan
            moved = event.position() - start
            self.horizontalScrollBar().setValue(round(h0 - moved.x()))
            self.verticalScrollBar().setValue(round(v0 - moved.y()))
            self.at_home = False

    def mouseReleaseEvent(self, event):
        """Stop panning when the right button is released."""
        if event.button() == Qt.MouseButton.RightButton:
            self._pan = None

    def keyPressEvent(self, event):
        """Home fits the view; other keys (arrows, page keys) scroll as usual."""
        if event.key() == Qt.Key.Key_Home:
            self.fit()
        else:
            super().keyPressEvent(event)
            self.at_home = False


class SchematicPage(QWidget):
    """Sheet selector and SVG view of one schematic sheet with click selection."""

    def __init__(self, sheets: list[Path], status):
        super().__init__()
        self.status, self.sheets = status, sheets
        self.scene = QGraphicsScene()
        self.view = ZoomView(self.scene)
        self.view.setBackgroundBrush(QBrush(WORKSPACE))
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
        self.renderer = QSvgRenderer(QByteArray(hang_texts(svg).encode("utf-8")))
        item = QGraphicsSvgItem()
        item.setSharedRenderer(self.renderer)
        item.setCacheMode(QGraphicsSvgItem.CacheMode.NoCache)  # stay sharp when zoomed in
        # Scene units = SVG viewBox units (mil); Qt sizes the item by width/height in px.
        box = self.renderer.viewBoxF()
        size = self.renderer.defaultSize()  # whole pixels; scale x and y separately
        item.setTransform(
            QTransform.fromScale(box.width() / size.width(), box.height() / size.height())
        )
        item.setPos(box.topLeft())
        item.setFlag(
            QGraphicsSvgItem.GraphicsItemFlag.ItemClipsToShape
        )  # grey workspace: view background
        self.scene.addItem(item)
        self.view.set_home(box)  # the sheet itself, without the grey workspace around it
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
        self.view.set_home(self.scene.itemsBoundingRect())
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


def wheel(view: ZoomView, pos: QPoint, steps: int) -> None:
    """Send real mouse wheel events (120 units per step) to the view at a viewport position."""
    for _ in range(abs(steps)):
        delta = QPoint(0, 120 if steps > 0 else -120)
        event = QWheelEvent(
            QPointF(pos),
            QPointF(view.viewport().mapToGlobal(pos)),
            QPoint(),
            delta,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(view.viewport(), event)


def check_zoom(name: str, view: ZoomView) -> bool:
    """Wheel-zoom in and out at the centre and near each corner; the point under the cursor
    must stay within 1 viewport pixel. Also pan with the right button by a known distance."""
    ok = True
    size = view.viewport().size()
    spots = [QPoint(size.width() // 2, size.height() // 2)] + [
        QPoint(int(size.width() * fx), int(size.height() * fy))
        for fx, fy in ((0.05, 0.05), (0.95, 0.05), (0.05, 0.95), (0.95, 0.95), (0.8, 0.3))
    ]
    for spot in spots:
        view.fit()
        before = view.mapToScene(spot)
        for steps in (6, 4, -3, -9):
            wheel(view, spot, steps)
            drift = view.mapFromScene(before) - spot
            if max(abs(drift.x()), abs(drift.y())) > 1:
                print(f"  {name}: zoom at {spot.toTuple()} by {steps} drifted {drift.toTuple()}")
                ok = False
    spot = spots[5]

    def drift_after(action, label: str) -> None:
        """Zoom 3 steps, run action without moving the cursor, zoom 1 more step, check drift."""
        nonlocal ok
        view.fit()
        wheel(view, spot, 3)
        action()
        before = view.mapToScene(spot)
        wheel(view, spot, 1)
        drift = view.mapFromScene(before) - spot
        if max(abs(drift.x()), abs(drift.y())) > 1:
            print(f"  {name}: zoom after {label} drifted {drift.toTuple()}")
            ok = False

    drift_after(lambda: QTest.keyClick(view.viewport(), Qt.Key.Key_Right), "arrow key")
    drift_after(lambda: view.scroll_by(85, -40), "programmatic scroll")
    window = view.window()
    drift_after(lambda: window.resize(window.width() - 150, window.height() - 90), "resize")
    window.resize(window.width() + 150, window.height() + 90)
    QApplication.processEvents()
    # extreme zoom: limited, no exception, point stays under the cursor
    view.fit()
    before = view.mapToScene(spot)
    for steps in (80, -80, -40):
        wheel(view, spot, steps)
        ratio = view.transform().m11() / view._fit_scale
        drift = view.mapFromScene(before) - spot
        limit = ZoomView.MIN_ZOOM * 0.999 <= ratio <= ZoomView.MAX_ZOOM * 1.001
        if not limit or (steps > 0 and max(abs(drift.x()), abs(drift.y())) > 1):
            print(f"  {name}: {steps} steps: zoom {ratio:.4g}x of fit, drift {drift.toTuple()}")
            ok = False
    # pan with the right button, also with fractional cursor positions (scaled displays)
    for step in (QPointF(1, 0), QPointF(0.5, -0.5), QPointF(2 / 3, 1 / 3)):
        view.fit()
        wheel(view, spots[0], 5)
        origin = QPointF(spots[0])
        grabbed = view.viewportTransform().inverted()[0].map(origin)
        send_mouse(view, QEvent.Type.MouseButtonPress, origin, Qt.MouseButton.RightButton)
        pos = QPointF(origin)
        for _ in range(60):
            pos += step
            send_mouse(view, QEvent.Type.MouseMove, pos, Qt.MouseButton.NoButton)
        send_mouse(view, QEvent.Type.MouseButtonRelease, pos, Qt.MouseButton.RightButton)
        off = view.viewportTransform().map(grabbed) - pos
        if max(abs(off.x()), abs(off.y())) > 1:
            print(f"  {name}: pan in steps {step.toTuple()} left the grabbed point {off.toTuple()}")
            ok = False
    view.fit()
    print(f"{name} zoom/pan check: {'OK' if ok else 'FAILED'}")
    return ok


def send_mouse(view: ZoomView, kind, pos: QPointF, button) -> None:
    """Send a mouse event with a fractional viewport position (right button held on moves)."""
    held = Qt.MouseButton.RightButton if kind == QEvent.Type.MouseMove else button
    event = QMouseEvent(
        kind,
        pos,
        QPointF(view.viewport().mapToGlobal(pos.toPoint())),
        button,
        held,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(view.viewport(), event)


def check_start_fit(window: Window) -> bool:
    """After the window is shown, each page must show its whole drawing without an extra fit,
    also after a resize."""
    app = QApplication.instance()
    ok = True
    for size in (None, (1100, 700), (1400, 900)):
        if size:
            window.resize(*size)
        for index, page in ((0, window.schematic), (1, window.pcb)):
            window.tabs.setCurrentIndex(index)
            app.processEvents()
            view = page.view
            shown = view.transform().m11()
            vp = view.viewport().size()
            expected = min(vp.width() / view.home.width(), vp.height() / view.home.height())
            if abs(shown / expected - 1) > 0.03:
                print(
                    f"  start fit {size}: page {index} scale {shown:.5g}, expected {expected:.5g}"
                )
                ok = False
    print(f"start/resize fit check: {'OK' if ok else 'FAILED'}")
    return ok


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
    app.processEvents()
    sch, pcb = window.schematic, window.pcb
    check_start_fit(window)
    for index, name, page in ((0, "schematic", sch), (1, "pcb", pcb)):
        window.tabs.setCurrentIndex(index)
        app.processEvents()
        window.grab().save(str(out / f"{name}.png"))
        fit = repaint_time(page.view)
        centre = QPointF(page.view.viewport().rect().center())
        page.view.zoom_at(8, centre)
        zoomed = repaint_time(page.view)
        page.view.scroll_by(200, 150)
        panned = repaint_time(page.view)
        print(f"{name} repaint: fit {fit:.3f} s, 8x zoom {zoomed:.3f} s, panned {panned:.3f} s")
        check_zoom(name, page.view)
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

"""Load a STEP model with OpenCascade, render it with VTK and tap a hole axis and an edge (M0).

Usage:
    python tools/step_pick.py MODEL.step [MODEL.step ...] --out DIR

For each model: reads the STEP file (OCP), meshes every face and renders the mesh off screen
(VTK, parallel projection, eight isometric views). Then it taps like a user would: it picks
at a screen pixel, maps the hit triangle back to its B-rep face and
- on a hole wall (concave cylinder spanning at least half a turn) reports the hole axis,
- near an edge (the edge of the hit face nearest the hit point, within a few pixels) reports
  the edge geometry.
The pixels are found by projecting points of a hole wall and the midpoint of a straight edge;
edge taps land 2 pixels beside the edge; a tap counts only if it resolves to that same
face or edge. Writes MODEL-hole.png and
MODEL-edge.png with the result drawn in, and prints the results. Exit code 0 if every model
gave an edge and, if it has holes, a hole axis.
"""

import argparse
import math
import sys
import time
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import vtkmodules.vtkRenderingOpenGL2  # noqa: F401  (registers the OpenGL render window)
from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepLProp import BRepLProp_SLProps
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Cylinder, GeomAbs_Line
from OCP.gp import gp_Pnt, gp_Vec
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS
from vtkmodules.vtkCommonCore import vtkIntArray, vtkPoints
from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
from vtkmodules.vtkFiltersCore import vtkPolyDataNormals
from vtkmodules.vtkFiltersSources import vtkLineSource, vtkSphereSource
from vtkmodules.vtkIOImage import vtkPNGWriter
from vtkmodules.vtkRenderingCore import (
    vtkActor,
    vtkCellPicker,
    vtkCoordinate,
    vtkPolyDataMapper,
    vtkRenderer,
    vtkRenderWindow,
    vtkWindowToImageFilter,
)

IMAGE_SIZE = 800
SNAP_PIXELS = 5.0
TAP_OFFSETS = [(2, 2), (-2, -2), (2, -2), (-2, 2)]
VIEWS = [(x, y, z) for z in (1, -1) for y in (1, -1) for x in (1, -1)]
MAX_HOLE_FACES = 40
MAX_EDGES = 60
SAMPLES_PER_FACE = 12


@dataclass
class Axis:
    """A hole axis: a point on the axis, its unit direction and the hole radius in mm."""

    origin: tuple[float, float, float]
    direction: tuple[float, float, float]
    radius: float


@dataclass
class Tap:
    """Result of one tap: view, pixel, hit point, time and the described target."""

    view: tuple[int, int, int]
    pixel: tuple[float, float]
    point: tuple[float, float, float]
    milliseconds: float
    description: str


def load_step(path: Path):
    """The shape of a STEP file (units in mm)."""
    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise RuntimeError(f"cannot read {path}")
    reader.TransferRoots()
    return reader.OneShape()


def sub_shapes(shape, kind, cast) -> list:
    """Distinct sub-shapes of one kind (faces or edges) in explorer order."""
    seen: dict[int, list] = {}
    result = []
    explorer = TopExp_Explorer(shape, kind)
    while explorer.More():
        item = cast(explorer.Current())
        bucket = seen.setdefault(hash(item), [])
        if not any(item.IsSame(other) for other in bucket):
            bucket.append(item)
            result.append(item)
        explorer.Next()
    return result


def model_size(shape) -> float:
    """Diagonal of the bounding box in mm."""
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    return box.CornerMin().Distance(box.CornerMax())


def mesh(shape, faces: list, deflection: float) -> tuple[vtkPolyData, dict[int, list]]:
    """Triangle mesh of all faces with the face index as cell data, and triangle centroids."""
    BRepMesh_IncrementalMesh(shape, deflection, False, 0.3, True)
    points, polys = vtkPoints(), vtkCellArray()
    face_ids = vtkIntArray()
    face_ids.SetName("face")
    centroids: dict[int, list] = {}
    for index, face in enumerate(faces):
        location = TopLoc_Location()
        triangulation = BRep_Tool.Triangulation_s(face, location)
        if triangulation is None:
            continue
        transform = location.Transformation()
        nodes = [
            triangulation.Node(i).Transformed(transform)
            for i in range(1, triangulation.NbNodes() + 1)
        ]
        base = points.GetNumberOfPoints()
        for node in nodes:
            points.InsertNextPoint(node.X(), node.Y(), node.Z())
        reverse = face.Orientation() == TopAbs_REVERSED
        for i in range(1, triangulation.NbTriangles() + 1):
            a, b, c = triangulation.Triangle(i).Get()
            if reverse:
                b, c = c, b
            polys.InsertNextCell(3, (base + a - 1, base + b - 1, base + c - 1))
            face_ids.InsertNextValue(index)
            corners = (nodes[a - 1], nodes[b - 1], nodes[c - 1])
            centroids.setdefault(index, []).append(
                tuple(sum(getattr(p, axis)() for p in corners) / 3 for axis in ("X", "Y", "Z"))
            )
    polydata = vtkPolyData()
    polydata.SetPoints(points)
    polydata.SetPolys(polys)
    polydata.GetCellData().AddArray(face_ids)
    return polydata, centroids


def hole_axis(face) -> Axis | None:
    """The axis of a hole wall: a concave cylinder face spanning at least half a turn."""
    surface = BRepAdaptor_Surface(face)
    if surface.GetType() != GeomAbs_Cylinder:
        return None
    if surface.LastUParameter() - surface.FirstUParameter() < math.pi - 1e-6:
        return None
    u = (surface.FirstUParameter() + surface.LastUParameter()) / 2
    v = (surface.FirstVParameter() + surface.LastVParameter()) / 2
    props = BRepLProp_SLProps(surface, u, v, 1, 1e-6)
    if not props.IsNormalDefined():
        return None
    normal = props.Normal()
    if face.Orientation() == TopAbs_REVERSED:
        normal.Reverse()
    cylinder = surface.Cylinder()
    axis = cylinder.Axis()
    point, direction = props.Value(), gp_Vec(axis.Direction())
    offset = gp_Vec(axis.Location(), point)
    along = offset.Dot(direction)
    radial = offset - direction * along
    if radial.Dot(gp_Vec(normal)) >= 0:
        return None  # convex: a pin, not a hole
    origin = axis.Location().Translated(direction * along)
    return Axis(
        (origin.X(), origin.Y(), origin.Z()),
        (direction.X(), direction.Y(), direction.Z()),
        cylinder.Radius(),
    )


def describe_edge(edge) -> str:
    """Kind and geometry of an edge in mm."""
    curve = BRepAdaptor_Curve(edge)
    start, end = curve.Value(curve.FirstParameter()), curve.Value(curve.LastParameter())
    if curve.GetType() == GeomAbs_Line:
        direction = gp_Vec(start, end).Normalized()
        return (
            f"line from {fmt(start)} to {fmt(end)}, length {start.Distance(end):.3f} mm, "
            f"direction {fmt(direction)}"
        )
    if curve.GetType() == GeomAbs_Circle:
        circle = curve.Circle()
        return (
            f"circle centre {fmt(circle.Location())}, axis {fmt(circle.Axis().Direction())}, "
            f"radius {circle.Radius():.3f} mm"
        )
    return f"curve from {fmt(start)} to {fmt(end)}"


def edge_points(edge, count: int = 32) -> list[tuple[float, float, float]]:
    """Points along an edge, for drawing."""
    curve = BRepAdaptor_Curve(edge)
    first, last = curve.FirstParameter(), curve.LastParameter()
    points = [curve.Value(first + (last - first) * i / (count - 1)) for i in range(count)]
    return [(p.X(), p.Y(), p.Z()) for p in points]


def fmt(item) -> str:
    """A point or direction as (x, y, z) with three decimals."""
    return "(" + ", ".join(f"{c:.3f}" for c in xyz(item)) + ")"


def xyz(item) -> tuple[float, float, float]:
    """Coordinates of an OCP point, vector or direction, or a plain tuple."""
    if isinstance(item, tuple):
        return item
    return item.X(), item.Y(), item.Z()


class Viewer:
    """Off-screen VTK view of a mesh with a cell picker."""

    def __init__(self, polydata: vtkPolyData):
        normals = vtkPolyDataNormals()
        normals.SetInputData(polydata)
        normals.SetFeatureAngle(30)
        normals.ConsistencyOff()
        normals.AutoOrientNormalsOff()
        mapper = vtkPolyDataMapper()
        mapper.SetInputConnection(normals.GetOutputPort())
        mapper.ScalarVisibilityOff()
        actor = vtkActor()
        actor.SetMapper(mapper)
        actor.GetProperty().SetColor(0.75, 0.72, 0.65)
        self.renderer = vtkRenderer()
        self.renderer.SetBackground(1, 1, 1)
        self.renderer.AddActor(actor)
        self.window = vtkRenderWindow()
        self.window.SetOffScreenRendering(1)
        self.window.SetSize(IMAGE_SIZE, IMAGE_SIZE)
        self.window.AddRenderer(self.renderer)
        self.picker = vtkCellPicker()
        self.picker.SetTolerance(0.0)
        self.picker.PickFromListOn()
        self.picker.AddPickList(actor)
        self.markers: list[vtkActor] = []

    def look(self, view: tuple[int, int, int]) -> None:
        """Isometric parallel view from the given octant, model filling the window."""
        camera = self.renderer.GetActiveCamera()
        camera.ParallelProjectionOn()
        camera.SetFocalPoint(0, 0, 0)
        camera.SetPosition(*view)
        camera.SetViewUp(0, 0, 1)
        self.renderer.ResetCamera()
        self.window.Render()

    def pixel_size(self) -> float:
        """World size of one pixel in mm."""
        return 2 * self.renderer.GetActiveCamera().GetParallelScale() / IMAGE_SIZE

    def to_pixel(self, point) -> tuple[float, float]:
        """Display coordinates (origin bottom left) of a world point."""
        coordinate = vtkCoordinate()
        coordinate.SetCoordinateSystemToWorld()
        coordinate.SetValue(*point)
        x, y = coordinate.GetComputedDoubleDisplayValue(self.renderer)
        return x, y

    def tap(self, pixel: tuple[float, float]) -> tuple[int, tuple, float] | None:
        """Face index, hit point and time in ms of a pick at a pixel, or None on a miss."""
        start = time.perf_counter()
        if not self.picker.Pick(pixel[0], pixel[1], 0, self.renderer):
            return None
        cell = self.picker.GetCellId()
        if cell < 0:
            return None
        face = self.picker.GetDataSet().GetCellData().GetArray("face").GetValue(cell)
        milliseconds = (time.perf_counter() - start) * 1000
        return face, tuple(self.picker.GetPickPosition()), milliseconds

    def mark(self, points: list, color: tuple, width: float = 4, dot: tuple | None = None):
        """Draw a polyline and optionally a dot (on top of the model)."""
        for a, b in pairwise(points):
            line = vtkLineSource()
            line.SetPoint1(*a)
            line.SetPoint2(*b)
            self._add(line, color, width)
        if dot is not None:
            sphere = vtkSphereSource()
            sphere.SetCenter(*dot)
            sphere.SetRadius(4 * self.pixel_size())
            self._add(sphere, color, 1)

    def _add(self, source, color: tuple, width: float) -> None:
        mapper = vtkPolyDataMapper()
        mapper.SetInputConnection(source.GetOutputPort())
        actor = vtkActor()
        actor.SetMapper(mapper)
        actor.GetProperty().SetColor(*color)
        actor.GetProperty().SetLineWidth(width)
        actor.GetProperty().LightingOff()
        self.renderer.AddActor(actor)
        self.markers.append(actor)

    def save(self, path: Path) -> None:
        """Write the current view as PNG and remove the markers."""
        self.window.Render()
        grab = vtkWindowToImageFilter()
        grab.SetInput(self.window)
        grab.Update()
        writer = vtkPNGWriter()
        writer.SetFileName(str(path))
        writer.SetInputConnection(grab.GetOutputPort())
        writer.Write()
        for actor in self.markers:
            self.renderer.RemoveActor(actor)
        self.markers.clear()


def nearest_edge(face, point) -> tuple[object, float]:
    """The edge of a face nearest to a point, and its distance in mm."""
    vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*point)).Vertex()
    best, best_distance = None, math.inf
    for edge in sub_shapes(face, TopAbs_EDGE, TopoDS.Edge):
        distance = BRepExtrema_DistShapeShape(vertex, edge).Value()
        if distance < best_distance:
            best, best_distance = edge, distance
    return best, best_distance


def spread(items: list, count: int) -> list:
    """Up to count items evenly spread over a list."""
    if len(items) <= count:
        return items
    return [items[i * len(items) // count] for i in range(count)]


def hole_faces(faces: list) -> list[tuple[int, Axis]]:
    """Index and axis of every hole wall, largest hole first."""
    holes = [(i, axis) for i, face in enumerate(faces) if (axis := hole_axis(face)) is not None]
    return sorted(holes, key=lambda item: -item[1].radius)


def tap_hole(viewer: Viewer, holes: list, centroids: dict, size: float, out: Path):
    """Tap the wall of the largest hole that is visible in one of the views, or None."""
    for index, axis in holes[:MAX_HOLE_FACES]:
        for view in VIEWS:
            viewer.look(view)
            for target in spread(centroids.get(index, []), SAMPLES_PER_FACE):
                pixel = viewer.to_pixel(target)
                hit = viewer.tap(pixel)
                if hit is None or hit[0] != index:
                    continue
                d, o = axis.direction, axis.origin
                half = size * 0.3
                ends = [tuple(o[k] + s * half * d[k] for k in range(3)) for s in (-1, 1)]
                viewer.mark(ends, (0.85, 0.1, 0.1), dot=hit[1])
                viewer.save(out)
                offset = [hit[1][k] - o[k] for k in range(3)]
                along = sum(offset[k] * d[k] for k in range(3))
                from_axis = math.dist(offset, [along * d[k] for k in range(3)])
                text = (
                    f"hole axis through {fmt(o)}, direction {fmt(d)}, "
                    f"diameter {2 * axis.radius:.3f} mm; hit point {from_axis:.3f} mm from the axis"
                )
                return Tap(view, pixel, hit[1], hit[2], text)
    return None


def tap_edge(viewer: Viewer, shape, faces: list, size: float, out: Path):
    """Tap near the midpoint of a straight edge; returns the Tap or None."""
    edges = []
    for edge in sub_shapes(shape, TopAbs_EDGE, TopoDS.Edge):
        curve = BRepAdaptor_Curve(edge)
        if curve.GetType() == GeomAbs_Line:
            start, end = curve.Value(curve.FirstParameter()), curve.Value(curve.LastParameter())
            if start.Distance(end) >= 0.05 * size:
                edges.append((start.Distance(end), edge))
    edges.sort(key=lambda item: -item[0])
    for view in VIEWS:
        viewer.look(view)
        for _, edge in edges[:MAX_EDGES]:
            curve = BRepAdaptor_Curve(edge)
            middle = curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2)
            x, y = viewer.to_pixel(xyz(middle))
            snap = SNAP_PIXELS * viewer.pixel_size()
            for dx, dy in TAP_OFFSETS:  # a finger lands a little beside the edge
                pixel = (x + dx, y + dy)
                hit = viewer.tap(pixel)
                if hit is None:
                    continue
                found, distance = nearest_edge(faces[hit[0]], hit[1])
                if found is not None and found.IsSame(edge) and distance <= snap:
                    break
            else:
                continue
            viewer.mark(edge_points(edge), (0.1, 0.3, 0.9), width=5, dot=hit[1])
            viewer.save(out)
            text = f"{describe_edge(edge)}; hit {distance:.4f} mm from it (snap {snap:.3f} mm)"
            return Tap(view, pixel, hit[1], hit[2], text)
    return None


def run(path: Path, out: Path) -> bool:
    """Load, render and tap one model; print the results."""
    start = time.perf_counter()
    shape = load_step(path)
    faces = sub_shapes(shape, TopAbs_FACE, TopoDS.Face)
    size = model_size(shape)
    polydata, centroids = mesh(shape, faces, deflection=size / 2000)
    viewer = Viewer(polydata)
    prepared = time.perf_counter() - start
    print(
        f"{path.name}: {len(faces)} faces, {polydata.GetNumberOfCells()} triangles, "
        f"size {size:.2f} mm, loaded and meshed in {prepared:.2f} s"
    )
    ok = True
    holes = hole_faces(faces)
    for label, tap in (
        ("hole", tap_hole(viewer, holes, centroids, size, out / f"{path.stem}-hole.png")),
        ("edge", tap_edge(viewer, shape, faces, size, out / f"{path.stem}-edge.png")),
    ):
        if tap is None and label == "hole" and not holes:
            print("  hole: the model has no hole (no concave cylinder of half a turn or more)")
            continue
        if tap is None:
            print(f"  {label}: no tap found")
            ok = False
            continue
        print(
            f"  {label}: view {tap.view}, pixel ({tap.pixel[0]:.1f}, {tap.pixel[1]:.1f}), "
            f"hit {fmt(tap.point)}, pick {tap.milliseconds:.1f} ms\n    {tap.description}"
        )
    return ok


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and tap every model."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("models", nargs="+", type=Path, help="STEP files")
    parser.add_argument("--out", required=True, type=Path, help="folder for the PNG images")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    results = [run(path, args.out) for path in args.models]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
__title__ = "Fixtures to\nCeiling Grid"
__doc__ = (
    "Align the lighting fixtures of THIS model to the ceilings of a linked "
    "architectural model: grid ceilings (tile centre or grid intersection) "
    "and plain / area ceilings (height only). Only fixtures within the "
    "search radius (350 mm by default) are moved - no families or types are "
    "created. The window stays open while you keep working in Revit and "
    "shows a 3D preview of every move before anything changes."
)

# Keep the IronPython engine alive so the modeless window's buttons keep
# working after this script returns (pyRevit modeless-window requirement).
__persistentengine__ = True

# =============================================================================
# LIGHT FIXTURES -> LINKED CEILING GRID ALIGN
# -----------------------------------------------------------------------------
# What it does
#   1. SCAN: every loaded Revit link (or the one chosen) is searched for
#      ceilings. For each horizontal bottom face of a ceiling the tool reads
#      the finish material's MODEL surface pattern (e.g. 600 x 600 grid):
#        - pattern found  -> GRID ceiling: fixtures snap in plan to the
#                            nearest tile centre (or grid intersection) and
#                            their height to the ceiling underside.
#        - no pattern     -> PLAIN / AREA ceiling (gypsum etc.): only the
#                            height is aligned, the plan position is kept.
#   2. The fixtures of THIS model (active view, current selection or whole
#      model) are matched to the ceiling directly above / below them within
#      the vertical search distance.
#   3. GRID ORIGIN. Revit does not expose where a moved ceiling grid starts,
#      so the tool finds it per ceiling:
#        Auto  -> a dimension is placed on the linked ceiling's grid lines
#                 in a ceiling plan inside a transaction that is ALWAYS
#                 rolled back; this reads the real grid position. If Revit
#                 refuses, the grid position that best fits the existing
#                 fixtures is used, else the link's origin (Revit default).
#        Pick  -> click a grid intersection in a ceiling plan; that ceiling
#                 uses it (overrides everything else).
#   4. RADIUS RULE: a fixture is only moved when its plan move is within the
#      radius (350 mm default). Two fixtures never take the same tile - the
#      nearer one wins, the other is reported.
#   5. A 3D preview (orbit / pan / zoom, top / below / iso) shows ceilings,
#      grid lines, every fixture's current box, its target box and the move.
#   6. ALIGN moves (and optionally rotates to the grid) the ticked fixtures
#      in ONE transaction - a single Ctrl+Z undoes it. Nothing is created:
#      no families, no types, no instances. Pinned or grouped fixtures are
#      never touched.
#
# MODELESS: the window stays open. Every Revit read / write runs through an
# ExternalEvent, so you can keep modelling, then press Scan again.
#
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
#   - Element ids are read through element_id_value(): ElementId.IntegerValue
#     was removed in Revit 2026 (ElementId.Value exists from 2024).
#   - Units use UnitTypeId (available from Revit 2021).
# =============================================================================

import math
import traceback

from Autodesk.Revit import DB
from Autodesk.Revit import UI
from Autodesk.Revit.Exceptions import OperationCanceledException
from Autodesk.Revit.UI.Selection import (
    ISelectionFilter, ObjectSnapTypes, ObjectType
)
from pyrevit import forms, revit, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
clr.AddReference("System.Data")
import System
from System.Data import DataTable
from System.Windows import SystemParameters
from System.Windows.Input import MouseButton
# Int32Collection is in System.Windows.Media (NOT Media3D).
from System.Windows.Media import (
    Color, SolidColorBrush, VisualTreeHelper, HitTestResultCallback,
    HitTestResultBehavior, Int32Collection, PointHitTestParameters
)
from System.Windows.Media.Media3D import (
    AmbientLight, DirectionalLight, DiffuseMaterial, GeometryModel3D,
    MeshGeometry3D, Model3DGroup, ModelVisual3D,
    PerspectiveCamera, Point3D, Point3DCollection, Vector3D,
    RayMeshGeometry3DHitTestResult
)


TITLE = "Fixtures to Ceiling Grid"
TRANSACTION_NAME = "Align light fixtures to linked ceiling grid"
EPSILON = 1e-9
ALIGNED_MM = 0.5            # closer than this = already aligned
ROTATION_TOL_DEG = 0.05     # smaller rotations are ignored
MAX_GRID_LINES = 300        # per grid of one ceiling face, in the preview
MAX_PREVIEW_SEGMENTS = 8000
MAX_PROBES = 400            # ceiling faces probed with a rolled-back dim

# Statuses shown in the list ---------------------------------------------------
ST_MOVE = "Move"
ST_HEIGHT = "Height only"
ST_ALIGNED = "Aligned"
ST_RADIUS = "Out of radius"
ST_OUTSIDE = "Target off ceiling"
ST_TAKEN = "Tile taken"
ST_NOCEIL = "No ceiling"
ST_PINNED = "Pinned"
ST_GROUP = "In group"
ST_NESTED = "Nested"
APPLY_STATUSES = (ST_MOVE, ST_HEIGHT)


# =============================================================================
# Names, units, ids
# =============================================================================
def mm_to_internal(value):
    """Millimetres -> Revit internal feet."""
    try:
        unit_id = DB.UnitTypeId.Millimeters
    except AttributeError:
        return DB.UnitUtils.ConvertToInternalUnits(
            value, DB.DisplayUnitType.DUT_MILLIMETERS
        )
    return DB.UnitUtils.ConvertToInternalUnits(value, unit_id)


FT_PER_MM = None


def mm(value):
    global FT_PER_MM
    if FT_PER_MM is None:
        FT_PER_MM = mm_to_internal(1.0)
    return value * FT_PER_MM


def to_mm(value):
    return value / mm(1.0)


def element_id_value(element_id):
    """ElementId -> integer on every Revit version (2023 - 2027)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def make_element_id(value):
    try:
        return DB.ElementId(System.Int64(value))
    except Exception:
        return DB.ElementId(int(value))


def type_name(element):
    if element is None:
        return "?"
    parameter = element.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
    if parameter is not None and parameter.AsString():
        return parameter.AsString()
    try:
        return element.Name
    except Exception:
        return "?"


def fixture_name(fixture):
    try:
        return u"{} : {}".format(fixture.Symbol.Family.Name,
                                 type_name(fixture.Symbol))
    except Exception:
        return u"Lighting fixture"


def link_name(link):
    try:
        return link.Name.split(" : ")[0]
    except Exception:
        return u"Link"


def parse_float(text, default, minimum=None):
    try:
        value = float(str(text).strip().replace(",", "."))
    except Exception:
        return default
    if minimum is not None and value < minimum:
        return default
    return value


# =============================================================================
# Pure geometry (plan XY in internal feet)
# =============================================================================
def point_in_loops(x, y, loops):
    """Even-odd test against every loop - holes in a ceiling count."""
    inside = False
    for loop in loops:
        count = len(loop)
        j = count - 1
        for i in range(count):
            xi, yi = loop[i]
            xj, yj = loop[j]
            if (yi > y) != (yj > y):
                cross = (xj - xi) * (y - yi) / (yj - yi) + xi
                if x < cross:
                    inside = not inside
            j = i
    return inside


def clip_line_to_loops(n, d, t, loops):
    """Segments of the infinite line {p : n.p = t} (direction d) lying
    inside the loops. Returns [(u0, u1)] measured along d."""
    hits = []
    for loop in loops:
        count = len(loop)
        for i in range(count):
            ax, ay = loop[i]
            bx, by = loop[(i + 1) % count]
            na = n[0] * ax + n[1] * ay - t
            nb = n[0] * bx + n[1] * by - t
            if (na > 0) == (nb > 0) or abs(na - nb) < EPSILON:
                continue
            ratio = na / (na - nb)
            ua = d[0] * ax + d[1] * ay
            ub = d[0] * bx + d[1] * by
            hits.append(ua + (ub - ua) * ratio)
    hits.sort()
    return [(hits[i], hits[i + 1]) for i in range(0, len(hits) - 1, 2)]


def wrap(value, period):
    return value - period * math.floor(value / period)


def snap_scalar(value, phase, spacing, offset):
    """Nearest value of phase + offset + k * spacing."""
    base = phase + offset
    k = round((value - base) / spacing)
    return base + k * spacing


def solve_target(x, y, constraints):
    """constraints: [(n, t)] - snap the point onto n.p = t for the first one
    or two non-parallel grids."""
    if not constraints:
        return x, y
    (n1, t1) = constraints[0]
    for (n2, t2) in constraints[1:]:
        det = n1[0] * n2[1] - n1[1] * n2[0]
        if abs(det) > 1e-6:
            tx = (t1 * n2[1] - n1[1] * t2) / det
            ty = (n1[0] * t2 - t1 * n2[0]) / det
            return tx, ty
    shift = t1 - (n1[0] * x + n1[1] * y)
    return x + shift * n1[0], y + shift * n1[1]


def circular_phase(values, spacing):
    """Best common phase of values modulo spacing. Returns (phase, R) where
    R (0..1) says how consistent the values are."""
    if not values:
        return None, 0.0
    sum_cos = 0.0
    sum_sin = 0.0
    for value in values:
        angle = 2.0 * math.pi * wrap(value, spacing) / spacing
        sum_cos += math.cos(angle)
        sum_sin += math.sin(angle)
    strength = math.sqrt(sum_cos ** 2 + sum_sin ** 2) / len(values)
    phase = math.atan2(sum_sin, sum_cos) * spacing / (2.0 * math.pi)
    return wrap(phase, spacing), strength


def angle_to_grid(fixture_angle, grid_angle):
    """Smallest rotation (radians, within +-45 deg) that lines the fixture
    up with the grid (90 deg symmetric - a fixture turned 90 stays)."""
    quarter = math.pi / 2.0
    delta = wrap(grid_angle - fixture_angle + quarter / 2.0, quarter)
    return delta - quarter / 2.0


# =============================================================================
# Data
# =============================================================================
class GridSet(object):
    """One family of parallel grid lines on a ceiling face (host coords)."""

    def __init__(self, direction, normal, spacing, base_phase):
        self.d = direction          # (x, y) unit, along the lines
        self.n = normal             # (x, y) unit, across the lines
        self.s = spacing            # feet
        self.base_phase = base_phase    # link origin / pattern origin
        self.phase = base_phase


class CeilingRegion(object):
    """One horizontal bottom face of one linked ceiling."""

    def __init__(self):
        self.key = ""
        self.link = None
        self.link_title = ""
        self.ceiling_id = 0
        self.name = ""
        self.level_name = ""
        self.z = 0.0
        self.loops = []
        self.bbox = (0.0, 0.0, 0.0, 0.0)
        self.triangles = []
        self.grids = []
        self.pattern_name = ""
        self.face_ref = None
        self.sample = None
        self.origin_source = ""
        self.fixtures = []

    @property
    def is_grid(self):
        return bool(self.grids)

    def contains(self, x, y):
        minx, miny, maxx, maxy = self.bbox
        if x < minx or x > maxx or y < miny or y > maxy:
            return False
        return point_in_loops(x, y, self.loops)

    def label(self):
        kind = (u"grid {}".format(self.pattern_name) if self.is_grid
                else u"plain")
        return u"{} [{}] ({})".format(self.name, self.level_name, kind)


class FixtureItem(object):
    def __init__(self):
        self.id = 0
        self.name = ""
        self.x = self.y = self.z = 0.0
        self.angle = 0.0
        self.size = (mm(600.0), mm(600.0), mm(60.0))
        self.region = None
        self.hosted = False
        self.pinned = False
        self.grouped = False
        self.nested = False
        self.tx = self.ty = self.tz = None
        self.rotation = 0.0
        self.move_xy = 0.0
        self.dz = 0.0
        self.status = ST_NOCEIL
        self.note = ""

    @property
    def has_target(self):
        return self.tx is not None


# =============================================================================
# Reading the links
# =============================================================================
def loaded_links(doc):
    links = []
    for link in DB.FilteredElementCollector(doc).OfClass(
            DB.RevitLinkInstance):
        try:
            if link.GetLinkDocument() is not None:
                links.append(link)
        except Exception:
            pass
    links.sort(key=lambda item: link_name(item).lower())
    return links


class LinkFilter(ISelectionFilter):
    """Only loaded Revit link instances can be picked."""

    def AllowElement(self, element):
        try:
            return (isinstance(element, DB.RevitLinkInstance)
                    and element.GetLinkDocument() is not None)
        except Exception:
            return False

    def AllowReference(self, reference, point):
        return False


def selected_link(doc, uidoc):
    """A loaded link already selected in Revit when the tool starts."""
    try:
        for element_id in uidoc.Selection.GetElementIds():
            element = doc.GetElement(element_id)
            if (isinstance(element, DB.RevitLinkInstance)
                    and element.GetLinkDocument() is not None):
                return element
    except Exception:
        pass
    return None


def link_label(link):
    """Link name plus its id, so two copies of one link are told apart."""
    return u"{}  (#{})".format(link_name(link), element_id_value(link.Id))


def pattern_is_solid(pattern):
    """FillPattern.IsSolidFill (the Revit API name - there is no IsSolid)."""
    try:
        return bool(pattern.IsSolidFill)
    except AttributeError:
        return False


def pattern_grids(pattern):
    """All FillGrids of a pattern, on every Revit version."""
    try:
        return list(pattern.GetFillGrids())
    except Exception:
        pass
    grids = []
    try:
        for index in range(pattern.GridCount):
            grids.append(pattern.GetFillGrid(index))
    except Exception:
        pass
    return grids


def surface_pattern(link_doc, material_id):
    """(FillPattern, name) of a material's MODEL surface pattern, else None."""
    if material_id is None or material_id == DB.ElementId.InvalidElementId:
        return None
    material = link_doc.GetElement(material_id)
    if material is None:
        return None
    for attribute in ("SurfaceForegroundPatternId",
                      "SurfaceBackgroundPatternId", "SurfacePatternId"):
        try:
            pattern_id = getattr(material, attribute)
        except Exception:
            continue
        if pattern_id is None or pattern_id == DB.ElementId.InvalidElementId:
            continue
        element = link_doc.GetElement(pattern_id)
        if not isinstance(element, DB.FillPatternElement):
            continue
        pattern = element.GetFillPattern()
        if pattern is None or pattern_is_solid(pattern):
            continue
        if pattern.Target != DB.FillPatternTarget.Model:
            continue
        if not pattern_grids(pattern):
            continue
        return pattern, element.Name
    return None


def ceiling_type_pattern(link_doc, ceiling):
    """Fallback: first layer material of the ceiling type with a pattern."""
    try:
        ceiling_type = link_doc.GetElement(ceiling.GetTypeId())
        structure = ceiling_type.GetCompoundStructure()
    except Exception:
        return None
    if structure is None:
        return None
    layers = list(structure.GetLayers())
    for layer in reversed(layers):      # bottom (finish) layer first
        found = surface_pattern(link_doc, layer.MaterialId)
        if found:
            return found
    return None


def build_grids(pattern, transform):
    """Pattern grids -> GridSets in host coordinates. Ceiling patterns are
    mapped on the link's X / Y axes; the link transform rotates them."""
    grids = []
    for fill_grid in pattern_grids(pattern):
        spacing = fill_grid.Offset
        if spacing <= mm(1.0):
            continue
        angle = fill_grid.Angle
        direction = transform.OfVector(
            DB.XYZ(math.cos(angle), math.sin(angle), 0.0))
        normal = transform.OfVector(
            DB.XYZ(-math.sin(angle), math.cos(angle), 0.0))
        origin = transform.OfPoint(
            DB.XYZ(fill_grid.Origin.U, fill_grid.Origin.V, 0.0))
        d = (direction.X, direction.Y)
        n = (normal.X, normal.Y)
        if any(abs(g.n[0] * n[1] - g.n[1] * n[0]) < 1e-6
               and abs(g.s - spacing) < mm(0.5) for g in grids):
            continue    # same family of lines twice (e.g. dashed copies)
        base = wrap(n[0] * origin.X + n[1] * origin.Y, spacing)
        grids.append(GridSet(d, n, spacing, base))
    return grids


def face_loops(face, transform):
    loops = []
    try:
        curve_loops = face.GetEdgesAsCurveLoops()
    except Exception:
        curve_loops = []
    for curve_loop in curve_loops:
        points = []
        for curve in curve_loop:
            tessellated = list(curve.Tessellate())
            for point in tessellated[:-1]:
                host = transform.OfPoint(point)
                points.append((host.X, host.Y))
        if len(points) >= 3:
            loops.append(points)
    return loops


def face_triangles(face, transform):
    triangles = []
    try:
        mesh = face.Triangulate()
    except Exception:
        return triangles
    for index in range(mesh.NumTriangles):
        triangle = mesh.get_Triangle(index)
        corners = []
        for corner in range(3):
            point = transform.OfPoint(triangle.get_Vertex(corner))
            corners.append((point.X, point.Y, point.Z))
        triangles.append(corners)
    return triangles


def read_regions(doc, links):
    regions = []
    notes = []
    for link in links:
        link_doc = link.GetLinkDocument()
        transform = link.GetTotalTransform()
        ceilings = (DB.FilteredElementCollector(link_doc)
                    .OfCategory(DB.BuiltInCategory.OST_Ceilings)
                    .WhereElementIsNotElementType()
                    .ToElements())
        for ceiling in ceilings:
            try:
                references = list(DB.HostObjectUtils.GetBottomFaces(ceiling))
            except Exception:
                continue
            ceiling_type = link_doc.GetElement(ceiling.GetTypeId())
            try:
                level = link_doc.GetElement(ceiling.LevelId)
                level_text = level.Name if level is not None else ""
            except Exception:
                level_text = ""
            type_pattern = None
            for face_index, reference in enumerate(references):
                face = ceiling.GetGeometryObjectFromReference(reference)
                if not isinstance(face, DB.PlanarFace):
                    continue
                normal = transform.OfVector(face.FaceNormal)
                if abs(normal.Z) < 0.999:
                    notes.append(u"Sloped ceiling skipped: {} #{}".format(
                        type_name(ceiling_type),
                        element_id_value(ceiling.Id)))
                    continue
                region = CeilingRegion()
                region.key = u"{}:{}:{}".format(
                    element_id_value(link.Id),
                    element_id_value(ceiling.Id), face_index)
                region.link = link
                region.link_title = link_name(link)
                region.ceiling_id = element_id_value(ceiling.Id)
                region.name = type_name(ceiling_type)
                region.level_name = level_text
                region.z = transform.OfPoint(face.Origin).Z
                region.loops = face_loops(face, transform)
                if not region.loops:
                    continue
                xs = [p[0] for loop in region.loops for p in loop]
                ys = [p[1] for loop in region.loops for p in loop]
                region.bbox = (min(xs), min(ys), max(xs), max(ys))
                region.triangles = face_triangles(face, transform)
                region.face_ref = reference
                if region.triangles:
                    first = region.triangles[0]
                    region.sample = (
                        sum(c[0] for c in first) / 3.0,
                        sum(c[1] for c in first) / 3.0,
                    )
                try:
                    found = surface_pattern(link_doc, face.MaterialElementId)
                    if found is None:
                        if type_pattern is None:
                            type_pattern = ceiling_type_pattern(
                                link_doc, ceiling) or False
                        found = type_pattern or None
                    if found:
                        pattern, pattern_name = found
                        region.grids = build_grids(pattern, transform)
                        region.pattern_name = pattern_name
                except Exception as error:
                    # One unreadable pattern must not stop the whole scan:
                    # the ceiling is then treated as plain (height only).
                    region.grids = []
                    notes.append(u"Grid pattern unreadable on {} #{}: "
                                 u"{}".format(type_name(ceiling_type),
                                              region.ceiling_id, error))
                regions.append(region)
    return regions, notes


# =============================================================================
# Reading the fixtures of THIS model
# =============================================================================
def fixture_size(fixture, angle):
    """Plan size along the fixture's own axes, from its bounding box."""
    try:
        box = fixture.get_BoundingBox(None)
    except Exception:
        box = None
    if box is None:
        return (mm(600.0), mm(600.0), mm(60.0))
    big_w = box.Max.X - box.Min.X
    big_h = box.Max.Y - box.Min.Y
    depth = max(min(box.Max.Z - box.Min.Z, mm(300.0)), mm(30.0))
    c = abs(math.cos(angle))
    s = abs(math.sin(angle))
    denominator = c * c - s * s
    if abs(denominator) > 0.2:
        width = (big_w * c - big_h * s) / denominator
        height = (big_h * c - big_w * s) / denominator
    else:
        width = height = min(big_w, big_h) / 1.4142
    width = min(max(width, mm(80.0)), mm(3000.0))
    height = min(max(height, mm(80.0)), mm(3000.0))
    return (width, height, depth)


def collect_fixtures(doc, uidoc, scope):
    if scope == "selection":
        ids = list(uidoc.Selection.GetElementIds())
        elements = [doc.GetElement(element_id) for element_id in ids]
    else:
        collector = None
        if scope == "view":
            try:
                collector = DB.FilteredElementCollector(
                    doc, uidoc.ActiveView.Id)
            except Exception:
                collector = None    # sheet / schedule: use the whole model
        if collector is None:
            collector = DB.FilteredElementCollector(doc)
        elements = list(collector
                        .OfCategory(DB.BuiltInCategory.OST_LightingFixtures)
                        .WhereElementIsNotElementType()
                        .ToElements())
    category_id = element_id_value(
        DB.Category.GetCategory(
            doc, DB.BuiltInCategory.OST_LightingFixtures).Id)
    items = []
    for element in elements:
        if not isinstance(element, DB.FamilyInstance):
            continue
        if (element.Category is None
                or element_id_value(element.Category.Id) != category_id):
            continue
        location = element.Location
        if not isinstance(location, DB.LocationPoint):
            continue
        item = FixtureItem()
        item.id = element_id_value(element.Id)
        item.name = fixture_name(element)
        point = location.Point
        item.x, item.y, item.z = point.X, point.Y, point.Z
        try:
            hand = element.HandOrientation
            item.angle = math.atan2(hand.Y, hand.X)
        except Exception:
            item.angle = 0.0
        item.size = fixture_size(element, item.angle)
        item.pinned = bool(element.Pinned)
        item.grouped = element.GroupId != DB.ElementId.InvalidElementId
        item.nested = element.SuperComponent is not None
        try:
            item.hosted = (element.HostFace is not None
                           or isinstance(element.Host, DB.RevitLinkInstance)
                           or isinstance(element.Host, DB.Ceiling))
        except Exception:
            item.hosted = False
        items.append(item)
    return items


# =============================================================================
# Grid origin: rolled-back dimension probe on the linked hatch lines
# =============================================================================
class WarningSwallower(DB.IFailuresPreprocessor):
    """Deletes Revit warnings so no dialog interrupts the run."""

    def __init__(self):
        self.count = 0

    def PreprocessFailures(self, failures_accessor):
        for message in list(failures_accessor.GetFailureMessages()):
            if message.GetSeverity() == DB.FailureSeverity.Warning:
                failures_accessor.DeleteWarning(message)
                self.count += 1
        return DB.FailureProcessingResult.Continue


class SilentFailures(DB.IFailuresPreprocessor):
    """For the throw-away probe transaction: drop everything."""

    def PreprocessFailures(self, failures_accessor):
        try:
            failures_accessor.DeleteAllWarnings()
        except Exception:
            pass
        return DB.FailureProcessingResult.Continue


def level_elevation(level):
    try:
        return level.ProjectElevation
    except AttributeError:
        return level.Elevation


def ceiling_plan_views(doc):
    views = []
    for view in DB.FilteredElementCollector(doc).OfClass(DB.ViewPlan):
        try:
            if view.IsTemplate or view.ViewType != DB.ViewType.CeilingPlan:
                continue
            level = view.GenLevel
            elevation = level_elevation(level) if level is not None else 0.0
            views.append((elevation, view))
        except Exception:
            pass
    return views


def probe_view_for(region, active_view, views):
    if (active_view is not None
            and active_view.ViewType == DB.ViewType.CeilingPlan):
        try:
            level = active_view.GenLevel
            if level is None or level_elevation(level) <= region.z + mm(10):
                return active_view
        except Exception:
            return active_view
    best = None
    for elevation, view in views:
        if elevation <= region.z + mm(10):
            if best is None or elevation > best[0]:
                best = (elevation, view)
    return best[1] if best else None


def hatch_reference_candidates(stable, grid_index, grid_count):
    """Known stable-reference layouts of a face's hatch lines: two lines
    of the same grid family (indices differ between Revit versions)."""
    pairs = (
        (grid_index + 1, grid_index + 2 * grid_count + 1),
        (2 * grid_index + 1, 2 * grid_index + 2),
        (2 * grid_index, 2 * grid_index + 1),
    )
    seen = set()
    for first, second in pairs:
        if (first, second) in seen:
            continue
        seen.add((first, second))
        yield (u"{}/{}".format(stable, first),
               u"{}/{}".format(stable, second))


def probe_phases(doc, regions, active_view):
    """Read the real grid line positions of the linked ceilings by placing a
    dimension on their hatch lines in a ceiling plan - in a transaction that
    is always rolled back. Returns {region.key: [phase per grid]}."""
    views = ceiling_plan_views(doc)
    if not views and (active_view is None
                      or active_view.ViewType != DB.ViewType.CeilingPlan):
        return {}
    found = {}
    transaction = DB.Transaction(doc, "Probe ceiling grid (rolled back)")
    options = transaction.GetFailureHandlingOptions()
    options.SetFailuresPreprocessor(SilentFailures())
    options.SetClearAfterRollback(True)
    transaction.SetFailureHandlingOptions(options)
    transaction.Start()
    try:
        planned = []
        for region in regions[:MAX_PROBES]:
            view = probe_view_for(region, active_view, views)
            if view is None or region.sample is None:
                continue
            try:
                link_ref = region.face_ref.CreateLinkReference(region.link)
                stable = link_ref.ConvertToStableRepresentation(doc)
            except Exception:
                continue
            for grid_index, grid in enumerate(region.grids):
                sx, sy = region.sample
                if region.fixtures:
                    sx, sy = region.fixtures[0].x, region.fixtures[0].y
                length = grid.s * 1.5
                start = DB.XYZ(sx - grid.n[0] * length,
                               sy - grid.n[1] * length, region.z)
                end = DB.XYZ(sx + grid.n[0] * length,
                             sy + grid.n[1] * length, region.z)
                line = DB.Line.CreateBound(start, end)
                for first, second in hatch_reference_candidates(
                        stable, grid_index, len(region.grids)):
                    try:
                        array = DB.ReferenceArray()
                        array.Append(
                            DB.Reference.ParseFromStableRepresentation(
                                doc, first))
                        array.Append(
                            DB.Reference.ParseFromStableRepresentation(
                                doc, second))
                        dimension = doc.Create.NewDimension(view, line, array)
                    except Exception:
                        continue
                    if dimension is not None:
                        planned.append((region, grid_index, dimension))
                        break
        if planned:
            doc.Regenerate()
        for region, grid_index, dimension in planned:
            grid = region.grids[grid_index]
            try:
                value = dimension.Value
                origin = dimension.Origin
            except Exception:
                continue
            if value is None or value < mm(1.0):
                continue
            ratio = value / grid.s
            if abs(ratio - round(ratio)) * grid.s > mm(1.0):
                continue    # not two lines of this grid family
            centre = grid.n[0] * origin.X + grid.n[1] * origin.Y
            phase = wrap(centre - value / 2.0, grid.s)
            found.setdefault(region.key, {})[grid_index] = phase
    finally:
        transaction.RollBack()
    result = {}
    for region in regions:
        phases = found.get(region.key)
        if phases and len(phases) == len(region.grids):
            result[region.key] = [phases[i] for i in range(len(region.grids))]
    return result


# =============================================================================
# The alignment plan
# =============================================================================
class Options(object):
    def __init__(self):
        self.radius = mm(350.0)
        self.vertical = mm(1000.0)
        self.target = "centre"      # centre / intersection
        self.origin = "auto"        # auto / fit / link
        self.align_z = True
        self.plain = True
        self.rotate = True
        self.z_offset = 0.0
        self.scope = "view"         # view / selection / model
        self.link_id = None         # None = all loaded links


def assign_regions(items, regions, vertical):
    for item in items:
        best = None
        for region in regions:
            dz = abs(region.z - item.z)
            if dz > vertical:
                continue
            if not region.contains(item.x, item.y):
                continue
            if best is None or dz < abs(best.z - item.z):
                best = region
        item.region = best
        if best is not None:
            best.fixtures.append(item)


def grid_offset(options, grid):
    return grid.s / 2.0 if options.target == "centre" else 0.0


def resolve_origins(doc, uidoc, regions, options, picks):
    """Set grid.phase of every grid region that has fixtures."""
    used = [r for r in regions if r.is_grid and r.fixtures]
    probed = {}
    if options.origin == "auto":
        need = [r for r in used
                if not any(r.contains(px, py) for px, py in picks)]
        try:
            probed = probe_phases(doc, need, uidoc.ActiveView)
        except Exception:
            probed = {}
    for region in used:
        pick = None
        for px, py in picks:
            if region.contains(px, py):
                pick = (px, py)
        if pick is not None:
            for grid in region.grids:
                grid.phase = wrap(grid.n[0] * pick[0] + grid.n[1] * pick[1],
                                  grid.s)
            region.origin_source = "picked point"
            continue
        if region.key in probed:
            for grid, phase in zip(region.grids, probed[region.key]):
                grid.phase = phase
            region.origin_source = "Revit grid"
            continue
        if options.origin in ("auto", "fit") and len(region.fixtures) >= 2:
            phases = []
            for grid in region.grids:
                values = [grid.n[0] * f.x + grid.n[1] * f.y
                          - grid_offset(options, grid)
                          for f in region.fixtures]
                phase, strength = circular_phase(values, grid.s)
                if phase is None or strength < 0.6:
                    phases = None
                    break
                phases.append(phase)
            if phases:
                for grid, phase in zip(region.grids, phases):
                    grid.phase = phase
                region.origin_source = "best fit to fixtures"
                continue
        for grid in region.grids:
            grid.phase = grid.base_phase
        region.origin_source = "link origin"


def plan_targets(items, options):
    for item in items:
        item.tx = item.ty = item.tz = None
        item.rotation = 0.0
        item.move_xy = item.dz = 0.0
        item.note = ""
        if item.nested:
            item.status = ST_NESTED
            continue
        region = item.region
        if region is None:
            item.status = ST_NOCEIL
            continue
        if not region.is_grid and not options.plain:
            item.status = ST_NOCEIL
            item.note = "plain ceiling (height-only switched off)"
            continue
        tx, ty = item.x, item.y
        if region.is_grid:
            constraints = []
            for grid in region.grids:
                value = grid.n[0] * item.x + grid.n[1] * item.y
                constraints.append((grid.n, snap_scalar(
                    value, grid.phase, grid.s, grid_offset(options, grid))))
            tx, ty = solve_target(item.x, item.y, constraints)
            if options.rotate:
                grid_angle = math.atan2(region.grids[0].d[1],
                                        region.grids[0].d[0])
                rotation = angle_to_grid(item.angle, grid_angle)
                if abs(math.degrees(rotation)) > ROTATION_TOL_DEG:
                    item.rotation = rotation
        tz = item.z
        if options.align_z:
            tz = region.z + options.z_offset
            if item.hosted:
                tz = item.z     # face-hosted: height follows the ceiling
        item.tx, item.ty, item.tz = tx, ty, tz
        item.move_xy = math.hypot(tx - item.x, ty - item.y)
        item.dz = tz - item.z
        if item.move_xy > options.radius:
            item.status = ST_RADIUS
        elif region.is_grid and not region.contains(tx, ty):
            item.status = ST_OUTSIDE
        elif (item.move_xy < mm(ALIGNED_MM) and abs(item.dz) < mm(ALIGNED_MM)
              and item.rotation == 0.0):
            item.status = ST_ALIGNED
        elif region.is_grid:
            item.status = ST_MOVE
        else:
            item.status = ST_HEIGHT
        if item.status in APPLY_STATUSES or item.status == ST_ALIGNED:
            if item.pinned:
                item.status = ST_PINNED
            elif item.grouped:
                item.status = ST_GROUP
    # One fixture per tile: the closest (or already aligned) one keeps it.
    claimed = {}
    for item in items:
        if item.status not in (ST_MOVE, ST_ALIGNED, ST_PINNED, ST_GROUP):
            continue
        if item.region is None or not item.region.is_grid:
            continue
        key = (item.region.key, int(round(to_mm(item.tx))),
               int(round(to_mm(item.ty))))
        claimed.setdefault(key, []).append(item)
    for group in claimed.values():
        if len(group) < 2:
            continue
        keeper = None
        for item in group:
            if item.status != ST_MOVE:      # aligned / locked stays put
                keeper = item
                break
        if keeper is None:
            keeper = min(group, key=lambda f: f.move_xy)
        for item in group:
            if item is not keeper and item.status == ST_MOVE:
                item.status = ST_TAKEN
                item.note = u"tile used by #{}".format(keeper.id)


def build_plan(doc, uidoc, options, picks):
    links = loaded_links(doc)
    if options.link_id is not None:
        links = [link for link in links
                 if element_id_value(link.Id) == options.link_id]
        if not links:
            raise Exception("The chosen Revit link is no longer loaded - "
                            "select the link again.")
    regions, notes = read_regions(doc, links)
    items = collect_fixtures(doc, uidoc, options.scope)
    assign_regions(items, regions, options.vertical)
    resolve_origins(doc, uidoc, regions, options, picks)
    plan_targets(items, options)
    return regions, items, notes


def apply_plan(doc, items, wanted_ids):
    moved = 0
    rotated = 0
    failures = []
    warnings = WarningSwallower()
    transaction = DB.Transaction(doc, TRANSACTION_NAME)
    options = transaction.GetFailureHandlingOptions()
    options.SetFailuresPreprocessor(warnings)
    transaction.SetFailureHandlingOptions(options)
    transaction.Start()
    try:
        for item in items:
            if item.id not in wanted_ids or item.status not in APPLY_STATUSES:
                continue
            element_id = make_element_id(item.id)
            element = doc.GetElement(element_id)
            if element is None or element.Pinned:
                continue
            try:
                if item.rotation:
                    axis = DB.Line.CreateBound(
                        DB.XYZ(item.x, item.y, item.z),
                        DB.XYZ(item.x, item.y, item.z + 1.0))
                    DB.ElementTransformUtils.RotateElement(
                        doc, element_id, axis, item.rotation)
                    rotated += 1
                vector = DB.XYZ(item.tx - item.x, item.ty - item.y, item.dz)
                if vector.GetLength() > EPSILON:
                    try:
                        DB.ElementTransformUtils.MoveElement(
                            doc, element_id, vector)
                    except Exception:
                        # Hosted on a face: the height cannot change.
                        flat = DB.XYZ(vector.X, vector.Y, 0.0)
                        if flat.GetLength() <= EPSILON:
                            raise
                        DB.ElementTransformUtils.MoveElement(
                            doc, element_id, flat)
                moved += 1
            except Exception as error:
                failures.append(u"#{} {}: {}".format(item.id, item.name,
                                                     error))
        transaction.Commit()
    except Exception:
        if transaction.HasStarted() and not transaction.HasEnded():
            transaction.RollBack()
        raise
    return moved, rotated, failures, warnings.count


# =============================================================================
# 3D preview (WPF Viewport3D) - orbit / pan / zoom
# =============================================================================
def rgb(r, g, b, a=255):
    brush = SolidColorBrush(Color.FromArgb(a, r, g, b))
    brush.Freeze()
    return brush


BRUSHES = {
    "ceiling": rgb(148, 163, 184, 70),
    "plain": rgb(203, 213, 225, 60),
    "grid": rgb(71, 85, 105),
    "edge": rgb(30, 41, 59),
    "current": rgb(249, 115, 22),
    "target": rgb(34, 197, 94),
    "aligned": rgb(20, 184, 166),
    "blocked": rgb(239, 68, 68),
    "ghost": rgb(239, 68, 68, 90),
    "idle": rgb(148, 163, 184),
    "move": rgb(234, 179, 8),
    "highlight": rgb(37, 99, 235),
}


class MeshBatch(object):
    """All geometry of one colour in one mesh (fast for thousands of
    fixtures). Boxes remember their owner for click picking."""

    def __init__(self, brush, pickable=False):
        self.brush = brush
        self.positions = Point3DCollection()
        self.indices = Int32Collection()
        self.owners = []
        self.pickable = pickable
        self.model = None

    def _point(self, point):
        self.positions.Add(Point3D(point[0], point[1], point[2]))

    def add_quad(self, a, b, c, d):
        base = self.positions.Count
        for point in (a, b, c, d):
            self._point(point)
        for index in (0, 1, 2, 0, 2, 3):
            self.indices.Add(base + index)

    def add_triangle(self, a, b, c):
        base = self.positions.Count
        for point in (a, b, c):
            self._point(point)
        for index in (0, 1, 2):
            self.indices.Add(base + index)

    def add_box(self, centre, half_x, half_y, half_z, angle, owner=None):
        cos_a = math.cos(angle)
        sin_a = math.sin(angle)

        def corner(sx, sy, sz):
            lx = sx * half_x
            ly = sy * half_y
            return (centre[0] + lx * cos_a - ly * sin_a,
                    centre[1] + lx * sin_a + ly * cos_a,
                    centre[2] + sz * half_z)
        c = {}
        for sx in (-1, 1):
            for sy in (-1, 1):
                for sz in (-1, 1):
                    c[(sx, sy, sz)] = corner(sx, sy, sz)
        faces = (
            ((-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1)),
            ((-1, -1, 1), (-1, 1, 1), (1, 1, 1), (1, -1, 1)),
            ((-1, -1, -1), (-1, -1, 1), (1, -1, 1), (1, -1, -1)),
            ((1, -1, -1), (1, -1, 1), (1, 1, 1), (1, 1, -1)),
            ((1, 1, -1), (1, 1, 1), (-1, 1, 1), (-1, 1, -1)),
            ((-1, 1, -1), (-1, 1, 1), (-1, -1, 1), (-1, -1, -1)),
        )
        for face in faces:
            self.add_quad(*[c[key] for key in face])    # 24 vertices / box
        self.owners.append(owner)

    def add_segment(self, a, b, width):
        dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        length = math.sqrt(dx * dx + dy * dy + dz * dz)
        if length < 1e-6:
            return
        # Ribbon perpendicular to the segment, lying flat when possible.
        px, py, pz = -dy, dx, 0.0
        plen = math.sqrt(px * px + py * py)
        if plen < 1e-9:
            px, py, plen = 1.0, 0.0, 1.0
        px, py = px / plen * width / 2.0, py / plen * width / 2.0
        self.add_quad((a[0] - px, a[1] - py, a[2] - pz),
                      (b[0] - px, b[1] - py, b[2] - pz),
                      (b[0] + px, b[1] + py, b[2] + pz),
                      (a[0] + px, a[1] + py, a[2] + pz))

    def build(self):
        if self.positions.Count == 0:
            return None
        mesh = MeshGeometry3D()
        mesh.Positions = self.positions
        mesh.TriangleIndices = self.indices
        mesh.Freeze()
        material = DiffuseMaterial(self.brush)
        material.Freeze()
        model = GeometryModel3D(mesh, material)
        model.BackMaterial = material
        self.model = model
        return model


class Preview3D(object):
    def __init__(self, viewport, host, on_pick):
        self.viewport = viewport
        self.host = host
        self.on_pick = on_pick
        self.camera = PerspectiveCamera()
        self.camera.FieldOfView = 45
        self.camera.NearPlaneDistance = 0.05
        self.camera.FarPlaneDistance = 100000
        self.camera.UpDirection = Vector3D(0, 0, 1)
        viewport.Camera = self.camera
        lights = Model3DGroup()
        lights.Children.Add(AmbientLight(Color.FromRgb(150, 150, 150)))
        lights.Children.Add(DirectionalLight(
            Color.FromRgb(120, 120, 120), Vector3D(-0.4, -0.6, -1.0)))
        lights.Children.Add(DirectionalLight(
            Color.FromRgb(70, 70, 70), Vector3D(0.4, 0.6, 1.0)))
        light_visual = ModelVisual3D()
        light_visual.Content = lights
        viewport.Children.Add(light_visual)
        self.scene_visual = ModelVisual3D()
        self.highlight_visual = ModelVisual3D()
        viewport.Children.Add(self.scene_visual)
        viewport.Children.Add(self.highlight_visual)
        self.centre = (0.0, 0.0, 0.0)
        self.target = Point3D(0, 0, 0)
        self.distance = 30.0
        self.yaw = math.radians(-60)
        self.pitch = math.radians(35)
        self.radius = 10.0
        self.pick_batches = []
        self.positions = {}
        self.drag_start = None
        self.drag_button = None
        self.moved = False
        host.MouseDown += self.mouse_down
        host.MouseMove += self.mouse_move
        host.MouseUp += self.mouse_up
        host.MouseWheel += self.mouse_wheel
        self.update_camera()

    # ---- coordinates -------------------------------------------------------
    def to_scene(self, x, y, z):
        """Revit feet -> scene metres around the scene centre."""
        return ((x - self.centre[0]) * 0.3048,
                (y - self.centre[1]) * 0.3048,
                (z - self.centre[2]) * 0.3048)

    # ---- camera ------------------------------------------------------------
    def update_camera(self):
        cp = math.cos(self.pitch)
        position = Point3D(
            self.target.X + self.distance * cp * math.cos(self.yaw),
            self.target.Y + self.distance * cp * math.sin(self.yaw),
            self.target.Z + self.distance * math.sin(self.pitch))
        self.camera.Position = position
        self.camera.LookDirection = Vector3D(
            self.target.X - position.X, self.target.Y - position.Y,
            self.target.Z - position.Z)
        self.camera.NearPlaneDistance = max(self.distance / 2000.0, 0.01)

    def set_view(self, name):
        if name == "top":
            self.yaw, self.pitch = math.radians(-90), math.radians(89.5)
        elif name == "below":
            self.yaw, self.pitch = math.radians(-90), math.radians(-89.5)
        else:
            self.yaw, self.pitch = math.radians(-60), math.radians(35)
        self.update_camera()

    def fit(self):
        self.target = Point3D(0, 0, 0)
        half_fov = math.radians(self.camera.FieldOfView / 2.0)
        self.distance = max(self.radius / math.sin(half_fov) * 1.05, 2.0)
        self.update_camera()

    def focus(self, fixture_id):
        position = self.positions.get(fixture_id)
        if position is None:
            return
        self.target = Point3D(*position)
        self.distance = min(self.distance, 8.0)
        self.update_camera()

    # ---- mouse -------------------------------------------------------------
    def mouse_down(self, sender, args):
        self.drag_start = args.GetPosition(self.host)
        self.drag_button = args.ChangedButton
        self.moved = False
        self.host.CaptureMouse()

    def mouse_move(self, sender, args):
        if self.drag_start is None:
            return
        point = args.GetPosition(self.host)
        dx = point.X - self.drag_start.X
        dy = point.Y - self.drag_start.Y
        if abs(dx) + abs(dy) < 2:
            return
        self.moved = True
        self.drag_start = point
        if self.drag_button == MouseButton.Left:
            self.yaw -= dx * 0.008
            self.pitch = max(min(self.pitch + dy * 0.008,
                                 math.radians(89.5)), math.radians(-89.5))
        else:
            look = self.camera.LookDirection
            look.Normalize()
            right = Vector3D.CrossProduct(look, Vector3D(0, 0, 1))
            if right.Length < 1e-6:
                right = Vector3D(math.sin(self.yaw), -math.cos(self.yaw), 0)
            right.Normalize()
            up = Vector3D.CrossProduct(right, look)
            scale = self.distance * 0.0018
            shift = right * (-dx * scale) + up * (dy * scale)
            self.target = Point3D(self.target.X + shift.X,
                                  self.target.Y + shift.Y,
                                  self.target.Z + shift.Z)
        self.update_camera()

    def mouse_up(self, sender, args):
        start_button = self.drag_button
        self.drag_start = None
        self.host.ReleaseMouseCapture()
        if not self.moved and start_button == MouseButton.Left:
            fixture_id = self.hit(args.GetPosition(self.viewport))
            if fixture_id is not None:
                self.on_pick(fixture_id)

    def mouse_wheel(self, sender, args):
        factor = 0.85 if args.Delta > 0 else 1.0 / 0.85
        self.distance = max(min(self.distance * factor, 50000.0), 0.3)
        self.update_camera()

    def hit(self, point):
        found = []

        def callback(result):
            if isinstance(result, RayMeshGeometry3DHitTestResult):
                for batch in self.pick_batches:
                    if System.Object.ReferenceEquals(result.ModelHit,
                                                   batch.model):
                        index = result.VertexIndex1 // 24
                        if 0 <= index < len(batch.owners):
                            found.append(batch.owners[index])
                            return HitTestResultBehavior.Stop
            return HitTestResultBehavior.Continue
        try:
            VisualTreeHelper.HitTest(
                self.viewport, None, HitTestResultCallback(callback),
                PointHitTestParameters(point))
        except Exception:
            return None
        return found[0] if found else None

    # ---- scene ---------------------------------------------------------------
    def build(self, regions, items, show_grid=True, show_ceilings=True,
              moves_only=False):
        self.positions = {}
        self.pick_batches = []
        shown_items = [i for i in items
                       if not moves_only or i.status in APPLY_STATUSES]
        used_regions = []
        seen = set()
        for item in items:
            if item.region is not None and item.region.key not in seen:
                seen.add(item.region.key)
                used_regions.append(item.region)
        if not used_regions:
            used_regions = regions[:200]
        xs, ys, zs = [], [], []
        for region in used_regions:
            xs.extend([region.bbox[0], region.bbox[2]])
            ys.extend([region.bbox[1], region.bbox[3]])
            zs.append(region.z)
        for item in shown_items:
            xs.append(item.x)
            ys.append(item.y)
            zs.append(item.z)
        group = Model3DGroup()
        if not xs:
            self.scene_visual.Content = group
            self.highlight_visual.Content = Model3DGroup()
            return
        self.centre = ((min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0,
                       (min(zs) + max(zs)) / 2.0)
        span = max(max(xs) - min(xs), max(ys) - min(ys),
                   max(zs) - min(zs), mm(3000.0)) * 0.3048
        self.radius = span * 0.75
        line_width = min(max(span / 900.0, 0.012), 0.12)
        lift = mm(4.0)

        batches = {}

        def batch(name, pickable=False):
            key = (name, pickable)
            if key not in batches:
                batches[key] = MeshBatch(BRUSHES[name], pickable)
            return batches[key]

        segments = 0
        for region in used_regions:
            z = region.z - lift
            for loop in region.loops:
                for index in range(len(loop)):
                    a = loop[index]
                    b = loop[(index + 1) % len(loop)]
                    batch("edge").add_segment(self.to_scene(a[0], a[1], z),
                                              self.to_scene(b[0], b[1], z),
                                              line_width * 1.6)
            if show_grid and region.is_grid:
                for grid in region.grids:
                    corners = [(region.bbox[0], region.bbox[1]),
                               (region.bbox[2], region.bbox[1]),
                               (region.bbox[0], region.bbox[3]),
                               (region.bbox[2], region.bbox[3])]
                    values = [grid.n[0] * cx + grid.n[1] * cy
                              for cx, cy in corners]
                    first = math.ceil((min(values) - grid.phase) / grid.s)
                    last = math.floor((max(values) - grid.phase) / grid.s)
                    if last - first > MAX_GRID_LINES:
                        continue
                    for k in range(int(first), int(last) + 1):
                        t = grid.phase + k * grid.s
                        for u0, u1 in clip_line_to_loops(
                                grid.n, grid.d, t, region.loops):
                            if segments > MAX_PREVIEW_SEGMENTS:
                                break
                            a = (grid.n[0] * t + grid.d[0] * u0,
                                 grid.n[1] * t + grid.d[1] * u0)
                            b = (grid.n[0] * t + grid.d[0] * u1,
                                 grid.n[1] * t + grid.d[1] * u1)
                            batch("grid").add_segment(
                                self.to_scene(a[0], a[1], z),
                                self.to_scene(b[0], b[1], z), line_width)
                            segments += 1

        for item in shown_items:
            hx, hy = item.size[0] / 2.0, item.size[1] / 2.0
            hz = max(item.size[2] / 2.0, mm(20.0)) * 0.6
            hx, hy, hz = hx * 0.3048, hy * 0.3048, hz * 0.3048
            current = self.to_scene(item.x, item.y, item.z)
            self.positions[item.id] = current
            if item.status in APPLY_STATUSES:
                colour = "current"
            elif item.status == ST_ALIGNED:
                colour = "aligned"
            elif item.status in (ST_RADIUS, ST_OUTSIDE, ST_TAKEN):
                colour = "blocked"
            else:
                colour = "idle"
            centre = (current[0], current[1], current[2] - hz)
            batch(colour, True).add_box(centre, hx, hy, hz, item.angle,
                                        item.id)
            if item.has_target and item.status != ST_ALIGNED:
                target = self.to_scene(item.tx, item.ty, item.tz)
                angle = item.angle + item.rotation
                tcentre = (target[0], target[1], target[2] - hz * 0.6)
                name = ("target" if item.status in APPLY_STATUSES
                        else "ghost")
                batch(name, True).add_box(tcentre, hx * 0.92, hy * 0.92,
                                          hz * 0.6, angle, item.id)
                if item.status in APPLY_STATUSES:
                    batch("move").add_segment(
                        (current[0], current[1], current[2] - hz * 2.2),
                        (target[0], target[1], target[2] - hz * 2.2),
                        line_width * 2.5)

        # Opaque geometry first, translucent ceilings last.
        for key, item_batch in batches.items():
            model = item_batch.build()
            if model is not None:
                group.Children.Add(model)
                if item_batch.pickable:
                    self.pick_batches.append(item_batch)
        if show_ceilings:
            for name in ("plain", "ceiling"):
                surface = MeshBatch(BRUSHES[name])
                for region in used_regions:
                    if (name == "ceiling") != region.is_grid:
                        continue
                    for triangle in region.triangles:
                        surface.add_triangle(*[
                            self.to_scene(c[0], c[1], c[2])
                            for c in triangle])
                model = surface.build()
                if model is not None:
                    group.Children.Add(model)
        group.Freeze()
        self.scene_visual.Content = group
        self.highlight_visual.Content = Model3DGroup()

    def highlight(self, item):
        group = Model3DGroup()
        if item is not None and item.id in self.positions:
            marker = MeshBatch(BRUSHES["highlight"])
            hx = item.size[0] / 2.0 * 0.3048 * 1.15
            hy = item.size[1] / 2.0 * 0.3048 * 1.15
            hz = max(item.size[2] / 2.0, mm(20.0)) * 0.3048
            x, y, z = self.positions[item.id]
            marker.add_box((x, y, z - hz * 0.6), hx, hy, hz * 0.7,
                           item.angle)
            if item.has_target:
                tx, ty, tz = self.to_scene(item.tx, item.ty, item.tz)
                marker.add_segment((x, y, z - hz * 2.5),
                                   (tx, ty, tz - hz * 2.5), hx * 0.12)
            model = marker.build()
            if model is not None:
                group.Children.Add(model)
        self.highlight_visual.Content = group


# =============================================================================
# Settings
# =============================================================================
DEFAULT_SETTINGS = {
    "radius": "350",
    "vertical": "1000",
    "z_offset": "0",
    "target": "centre",
    "origin": "auto",
    "align_z": "1",
    "plain": "1",
    "rotate": "1",
    "scope": "view",
    "link_name": "",
}


def load_settings():
    settings = dict(DEFAULT_SETTINGS)
    try:
        config = script.get_config()
    except Exception:
        return settings, None
    for key in DEFAULT_SETTINGS:
        try:
            stored = config.get_option(key, None)
        except Exception:
            stored = None
        if stored is not None and str(stored).strip() != "":
            settings[key] = str(stored)
    return settings, config


def save_settings(config, settings):
    if config is None:
        return
    try:
        for key, value in settings.items():
            setattr(config, key, value)
        script.save_config()
    except Exception:
        pass


# =============================================================================
# ExternalEvent bridge - every Revit API call from the window goes here
# =============================================================================
class ApiBridge(UI.IExternalEventHandler):
    def __init__(self):
        self.action = None
        self.window = None

    def Execute(self, uiapp):
        action, self.action = self.action, None
        if action is None:
            return
        try:
            action(uiapp)
        except Exception as error:
            if self.window is not None:
                self.window.report_error(error, traceback.format_exc())
        finally:
            if self.window is not None:
                self.window.set_busy(False)

    def GetName(self):
        return TITLE


# =============================================================================
# Window
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Fixtures to Ceiling Grid" Width="1280" Height="820"
        MinWidth="980" MinHeight="600"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        ResizeMode="CanResizeWithGrip" Background="#F1F4F9"
        FontFamily="Segoe UI" FontSize="12" Foreground="#1E293B"
        UseLayoutRounding="True">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="14,12"/>
      <Setter Property="Margin" Value="0,0,0,10"/>
    </Style>
    <Style x:Key="CardTitle" TargetType="TextBlock">
      <Setter Property="FontSize" Value="13"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Margin" Value="0,0,0,8"/>
    </Style>
    <Style x:Key="Hint" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Height" Value="26"/>
      <Setter Property="Padding" Value="4,3"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="26"/>
    </Style>
    <Style TargetType="CheckBox">
      <Setter Property="Margin" Value="0,4,0,0"/>
    </Style>
    <Style TargetType="RadioButton">
      <Setter Property="Margin" Value="0,0,14,0"/>
    </Style>
    <Style x:Key="Btn" TargetType="Button">
      <Setter Property="Height" Value="30"/>
      <Setter Property="Padding" Value="12,0"/>
      <Setter Property="Margin" Value="0,0,6,0"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
    </Style>
    <Style x:Key="Primary" TargetType="Button" BasedOn="{StaticResource Btn}">
      <Setter Property="Background" Value="#2563EB"/>
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="BorderBrush" Value="#1D4ED8"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
    </Style>
    <Style x:Key="ViewBtn" TargetType="Button">
      <Setter Property="Height" Value="24"/>
      <Setter Property="Padding" Value="8,0"/>
      <Setter Property="Margin" Value="0,0,4,0"/>
      <Setter Property="Background" Value="#F8FAFC"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="FontSize" Value="11"/>
    </Style>
  </Window.Resources>

  <Grid Margin="12">
    <Grid.ColumnDefinitions>
      <ColumnDefinition Width="330"/>
      <ColumnDefinition Width="12"/>
      <ColumnDefinition Width="*"/>
    </Grid.ColumnDefinitions>

    <!-- ===================== settings ===================== -->
    <DockPanel Grid.Column="0">
      <StackPanel DockPanel.Dock="Bottom">
        <Button x:Name="btnApply" Content="Align ticked fixtures"
                Style="{StaticResource Primary}" Height="36" Margin="0,4,0,6"
                Click="on_apply"/>
        <Grid>
          <Grid.ColumnDefinitions>
            <ColumnDefinition Width="*"/>
            <ColumnDefinition Width="*"/>
          </Grid.ColumnDefinitions>
          <Button x:Name="btnScan" Grid.Column="0" Content="Scan / Refresh"
                  Style="{StaticResource Btn}" Click="on_scan"/>
          <Button Grid.Column="1" Content="Close" Margin="0"
                  Style="{StaticResource Btn}" Click="on_close"/>
        </Grid>
      </StackPanel>
      <ScrollViewer VerticalScrollBarVisibility="Auto">
        <StackPanel>
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Text="1  Architectural link &amp; fixtures"
                         Style="{StaticResource CardTitle}"/>
              <TextBlock Text="Linked model with the ceilings"
                         Style="{StaticResource Hint}"/>
              <Grid Margin="0,3,0,8">
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="*"/>
                  <ColumnDefinition Width="Auto"/>
                </Grid.ColumnDefinitions>
                <ComboBox x:Name="cbLink"/>
                <Button x:Name="btnPickLink" Grid.Column="1"
                        Content="Select link..." Height="26"
                        Margin="6,0,0,0" Style="{StaticResource Btn}"
                        ToolTip="Click the architectural link in the Revit view"
                        Click="on_pick_link"/>
              </Grid>
              <TextBlock Text="Fixtures of this model to check"
                         Style="{StaticResource Hint}"/>
              <ComboBox x:Name="cbScope" Margin="0,3,0,0">
                <ComboBoxItem Content="Visible in active view" Tag="view"/>
                <ComboBoxItem Content="Current selection" Tag="selection"/>
                <ComboBoxItem Content="Whole model" Tag="model"/>
              </ComboBox>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Text="2  Alignment rule"
                         Style="{StaticResource CardTitle}"/>
              <Grid>
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="*"/>
                  <ColumnDefinition Width="80"/>
                </Grid.ColumnDefinitions>
                <Grid.RowDefinitions>
                  <RowDefinition/><RowDefinition/><RowDefinition/>
                </Grid.RowDefinitions>
                <TextBlock Text="Search radius - max plan move (mm)"
                           VerticalAlignment="Center"/>
                <TextBox x:Name="tbRadius" Grid.Column="1"/>
                <TextBlock Grid.Row="1" Text="Ceiling search above/below (mm)"
                           VerticalAlignment="Center" Margin="0,6,0,0"/>
                <TextBox x:Name="tbVertical" Grid.Row="1" Grid.Column="1"
                         Margin="0,6,0,0"/>
                <TextBlock Grid.Row="2" Text="Height offset from ceiling (mm)"
                           VerticalAlignment="Center" Margin="0,6,0,0"/>
                <TextBox x:Name="tbZOffset" Grid.Row="2" Grid.Column="1"
                         Margin="0,6,0,0"/>
              </Grid>
              <TextBlock Text="Grid ceilings - snap fixture centre to"
                         Style="{StaticResource Hint}" Margin="0,10,0,4"/>
              <StackPanel Orientation="Horizontal">
                <RadioButton x:Name="rbCentre" Content="Tile centre"
                             GroupName="target"/>
                <RadioButton x:Name="rbCross" Content="Grid intersection"
                             GroupName="target"/>
              </StackPanel>
              <CheckBox x:Name="cbAlignZ" Margin="0,10,0,0"
                        Content="Align height to the ceiling underside"/>
              <CheckBox x:Name="cbPlain"
                        Content="Plain / area ceilings: align height only"/>
              <CheckBox x:Name="cbRotate"
                        Content="Rotate fixtures square to the grid"/>
              <TextBlock Style="{StaticResource Hint}" Margin="0,8,0,0"
                         Text="Only existing fixtures are moved - no new families, types or instances are created. Pinned and grouped fixtures are never touched."/>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Text="3  Grid origin"
                         Style="{StaticResource CardTitle}"/>
              <ComboBox x:Name="cbOrigin">
                <ComboBoxItem Content="Auto - read Revit grid, else best fit"
                              Tag="auto"/>
                <ComboBoxItem Content="Best fit to existing fixtures"
                              Tag="fit"/>
                <ComboBoxItem Content="Link origin (Revit default)"
                              Tag="link"/>
              </ComboBox>
              <StackPanel Orientation="Horizontal" Margin="0,8,0,0">
                <Button x:Name="btnPick" Content="Pick grid intersection..."
                        Style="{StaticResource Btn}" Click="on_pick"/>
                <Button Content="Clear picks" Style="{StaticResource Btn}"
                        Click="on_clear_picks"/>
              </StackPanel>
              <TextBlock x:Name="txtPicks" Style="{StaticResource Hint}"
                         Margin="0,6,0,0"
                         Text="Optional: in a ceiling plan, click a grid intersection of a ceiling to fix that ceiling's grid exactly."/>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Text="Result" Style="{StaticResource CardTitle}"/>
              <TextBlock x:Name="txtSummary" TextWrapping="Wrap"
                         Text="Press Scan to read the linked ceilings."/>
            </StackPanel>
          </Border>
        </StackPanel>
      </ScrollViewer>
    </DockPanel>

    <!-- ===================== preview + list ===================== -->
    <Grid Grid.Column="2">
      <Grid.RowDefinitions>
        <RowDefinition Height="*" MinHeight="220"/>
        <RowDefinition Height="8"/>
        <RowDefinition Height="250" MinHeight="120"/>
        <RowDefinition Height="Auto"/>
      </Grid.RowDefinitions>

      <Border Grid.Row="0" Background="White" BorderBrush="#E2E8F0"
              BorderThickness="1" CornerRadius="10" ClipToBounds="True">
        <Grid>
          <Border x:Name="viewHost" Background="#0F172A">
            <Viewport3D x:Name="viewport" ClipToBounds="True"/>
          </Border>
          <StackPanel Orientation="Horizontal" VerticalAlignment="Top"
                      HorizontalAlignment="Left" Margin="10">
            <Button Content="Iso" Style="{StaticResource ViewBtn}"
                    Click="on_view_iso"/>
            <Button Content="Top" Style="{StaticResource ViewBtn}"
                    Click="on_view_top"/>
            <Button Content="From below" Style="{StaticResource ViewBtn}"
                    Click="on_view_below"/>
            <Button Content="Fit" Style="{StaticResource ViewBtn}"
                    Click="on_view_fit"/>
            <CheckBox x:Name="cbShowGrid" Content="Grid" Foreground="White"
                      Margin="8,4,0,0" IsChecked="True"
                      Click="on_preview_option"/>
            <CheckBox x:Name="cbShowCeil" Content="Ceilings" Foreground="White"
                      Margin="8,4,0,0" IsChecked="True"
                      Click="on_preview_option"/>
            <CheckBox x:Name="cbMovesOnly" Content="Moves only"
                      Foreground="White" Margin="8,4,0,0"
                      Click="on_preview_option"/>
          </StackPanel>
          <Border VerticalAlignment="Bottom" HorizontalAlignment="Left"
                  Margin="10" Padding="8,5" CornerRadius="6"
                  Background="#CC0F172A">
            <StackPanel Orientation="Horizontal">
              <Rectangle Width="10" Height="10" Fill="#F97316" Margin="0,0,4,0"/>
              <TextBlock Text="current" Foreground="White" Margin="0,0,10,0"/>
              <Rectangle Width="10" Height="10" Fill="#22C55E" Margin="0,0,4,0"/>
              <TextBlock Text="target" Foreground="White" Margin="0,0,10,0"/>
              <Rectangle Width="10" Height="10" Fill="#14B8A6" Margin="0,0,4,0"/>
              <TextBlock Text="aligned" Foreground="White" Margin="0,0,10,0"/>
              <Rectangle Width="10" Height="10" Fill="#EF4444" Margin="0,0,4,0"/>
              <TextBlock Text="out of radius / blocked" Foreground="White"
                         Margin="0,0,10,0"/>
              <Rectangle Width="10" Height="10" Fill="#94A3B8" Margin="0,0,4,0"/>
              <TextBlock Text="no ceiling / locked" Foreground="White"/>
            </StackPanel>
          </Border>
          <TextBlock VerticalAlignment="Bottom" HorizontalAlignment="Right"
                     Margin="10" Foreground="#94A3B8" FontSize="11"
                     Text="Left drag: orbit   Right/middle drag: pan   Wheel: zoom   Click: pick fixture"/>
        </Grid>
      </Border>

      <GridSplitter Grid.Row="1" Height="8" HorizontalAlignment="Stretch"
                    Background="Transparent" ResizeDirection="Rows"/>

      <Border Grid.Row="2" Background="White" BorderBrush="#E2E8F0"
              BorderThickness="1" CornerRadius="10" Padding="6">
        <DockPanel>
          <StackPanel DockPanel.Dock="Top" Orientation="Horizontal"
                      Margin="2,0,0,6">
            <Button Content="Tick all moves" Style="{StaticResource ViewBtn}"
                    Click="on_check_all"/>
            <Button Content="Untick all" Style="{StaticResource ViewBtn}"
                    Click="on_uncheck_all"/>
            <Button Content="Select in Revit" Style="{StaticResource ViewBtn}"
                    Click="on_select"/>
            <Button Content="Zoom in Revit" Style="{StaticResource ViewBtn}"
                    Click="on_zoom"/>
            <TextBlock Text="Double-click a row to zoom to it in the preview."
                       Style="{StaticResource Hint}"
                       VerticalAlignment="Center" Margin="8,0,0,0"/>
          </StackPanel>
          <DataGrid x:Name="grid" AutoGenerateColumns="False"
                    CanUserAddRows="False" CanUserDeleteRows="False"
                    SelectionMode="Extended" HeadersVisibility="Column"
                    GridLinesVisibility="Horizontal"
                    HorizontalGridLinesBrush="#EEF2F7"
                    BorderThickness="0" RowHeight="22"
                    SelectionChanged="on_row_selected"
                    MouseDoubleClick="on_row_double">
            <DataGrid.Columns>
              <DataGridTemplateColumn Header="Align" Width="46"
                                      SortMemberPath="Apply">
                <DataGridTemplateColumn.CellTemplate>
                  <DataTemplate>
                    <CheckBox HorizontalAlignment="Center" Margin="0"
                              IsChecked="{Binding Apply, Mode=TwoWay, UpdateSourceTrigger=PropertyChanged}"/>
                  </DataTemplate>
                </DataGridTemplateColumn.CellTemplate>
              </DataGridTemplateColumn>
              <DataGridTextColumn Header="Status" Binding="{Binding Status}"
                                  IsReadOnly="True" Width="105"/>
              <DataGridTextColumn Header="Id" Binding="{Binding Id}"
                                  IsReadOnly="True" Width="75"/>
              <DataGridTextColumn Header="Fixture" Binding="{Binding Fixture}"
                                  IsReadOnly="True" Width="2*"/>
              <DataGridTextColumn Header="Plan move mm"
                                  Binding="{Binding MoveXY}"
                                  IsReadOnly="True" Width="88"/>
              <DataGridTextColumn Header="Height mm" Binding="{Binding DZ}"
                                  IsReadOnly="True" Width="74"/>
              <DataGridTextColumn Header="Rotate deg" Binding="{Binding Rot}"
                                  IsReadOnly="True" Width="74"/>
              <DataGridTextColumn Header="Ceiling" Binding="{Binding Ceiling}"
                                  IsReadOnly="True" Width="2*"/>
              <DataGridTextColumn Header="Grid origin"
                                  Binding="{Binding Origin}"
                                  IsReadOnly="True" Width="120"/>
              <DataGridTextColumn Header="Note" Binding="{Binding Note}"
                                  IsReadOnly="True" Width="*"/>
            </DataGrid.Columns>
          </DataGrid>
        </DockPanel>
      </Border>

      <TextBlock x:Name="txtStatus" Grid.Row="3" Margin="4,8,0,0"
                 Foreground="#475569" TextTrimming="CharacterEllipsis"
                 Text="Ready. The window stays open while you work in Revit."/>
    </Grid>
  </Grid>
</Window>
"""


class AlignWindow(forms.WPFWindow):
    def __init__(self, links, settings, config, start_link=None):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True)
        self.link_ids = []
        self.link_names = {}
        self.config = config
        self.bridge = ApiBridge()
        self.bridge.window = self
        self.event = UI.ExternalEvent.Create(self.bridge)
        self.busy = False
        self.regions = []
        self.items = []
        self.item_by_id = {}
        self.table = None
        self.picks = []
        self.doc_key = None
        try:
            self.MaxHeight = SystemParameters.WorkArea.Height
        except Exception:
            pass
        self.preview = Preview3D(self.viewport, self.viewHost,
                                 self.on_preview_pick)

        self.remember_links(links)
        self.fill_links(
            links, settings.get("link_name", ""),
            element_id_value(start_link.Id) if start_link is not None
            else None)
        self.select_tag(self.cbScope, settings["scope"])
        self.select_tag(self.cbOrigin, settings["origin"])
        self.tbRadius.Text = settings["radius"]
        self.tbVertical.Text = settings["vertical"]
        self.tbZOffset.Text = settings["z_offset"]
        if settings["target"] == "intersection":
            self.rbCross.IsChecked = True
        else:
            self.rbCentre.IsChecked = True
        self.cbAlignZ.IsChecked = settings["align_z"] == "1"
        self.cbPlain.IsChecked = settings["plain"] == "1"
        self.cbRotate.IsChecked = settings["rotate"] == "1"
        self.Closed += self.on_closed

    # ---- helpers -----------------------------------------------------------
    @staticmethod
    def select_tag(combo, tag):
        for index in range(combo.Items.Count):
            if str(combo.Items[index].Tag) == tag:
                combo.SelectedIndex = index
                return
        combo.SelectedIndex = 0

    @staticmethod
    def selected_tag(combo):
        item = combo.SelectedItem
        return str(item.Tag) if item is not None else ""

    def fill_links(self, links, remembered, chosen_id=None):
        """Fill the link list. chosen_id (a link element id) wins, then the
        link selected now, then the remembered link name."""
        if chosen_id is None and self.cbLink.SelectedIndex > 0:
            chosen_id = self.link_ids[self.cbLink.SelectedIndex - 1]
        self.link_ids = []
        self.cbLink.Items.Clear()
        self.cbLink.Items.Add("All loaded links")
        selected = 0
        for index, link in enumerate(links):
            self.cbLink.Items.Add(link_label(link))
            link_id = element_id_value(link.Id)
            self.link_ids.append(link_id)
            if chosen_id is not None:
                if link_id == chosen_id:
                    selected = index + 1
            elif remembered and link_name(link) == remembered and not selected:
                selected = index + 1
        self.cbLink.SelectedIndex = selected

    def read_options(self):
        options = Options()
        options.radius = mm(parse_float(self.tbRadius.Text, 350.0, 0.0))
        options.vertical = mm(parse_float(self.tbVertical.Text, 1000.0, 0.0))
        options.z_offset = mm(parse_float(self.tbZOffset.Text, 0.0))
        options.target = ("intersection" if self.rbCross.IsChecked
                          else "centre")
        options.origin = self.selected_tag(self.cbOrigin) or "auto"
        options.align_z = bool(self.cbAlignZ.IsChecked)
        options.plain = bool(self.cbPlain.IsChecked)
        options.rotate = bool(self.cbRotate.IsChecked)
        options.scope = self.selected_tag(self.cbScope) or "view"
        index = self.cbLink.SelectedIndex
        options.link_id = (self.link_ids[index - 1]
                           if 0 < index <= len(self.link_ids) else None)
        remembered_link = u""
        if options.link_id is not None:
            remembered_link = self.link_names.get(options.link_id, u"")
        save_settings(self.config, {
            "radius": "{:g}".format(to_mm(options.radius)),
            "vertical": "{:g}".format(to_mm(options.vertical)),
            "z_offset": "{:g}".format(to_mm(options.z_offset)),
            "target": options.target,
            "origin": options.origin,
            "align_z": "1" if options.align_z else "0",
            "plain": "1" if options.plain else "0",
            "rotate": "1" if options.rotate else "0",
            "scope": options.scope,
            "link_name": remembered_link,
        })
        return options

    def set_status(self, text):
        self.txtStatus.Text = text

    def set_busy(self, busy):
        self.busy = busy
        for button in (self.btnScan, self.btnApply, self.btnPick,
                       self.btnPickLink):
            button.IsEnabled = not busy

    def run(self, action, message):
        """Queue an action for Revit's API context (modeless-safe)."""
        if self.busy:
            self.set_status("Still working - please wait...")
            return
        self.set_busy(True)
        self.set_status(message)
        self.bridge.action = action
        self.event.Raise()

    def report_error(self, error, details=""):
        self.set_status(u"Error: {}".format(error))
        try:
            forms.alert(u"{}\n\n{}".format(error, details[-1500:]),
                        title=TITLE, warn_icon=True)
        except Exception:
            pass

    @staticmethod
    def document_key(doc):
        try:
            return u"{}|{}".format(doc.PathName or doc.Title, doc.GetHashCode())
        except Exception:
            return None

    # ---- results -----------------------------------------------------------
    def show_results(self, regions, items, notes, keep_ticks=None):
        self.regions = regions
        self.items = items
        self.item_by_id = dict((item.id, item) for item in items)
        table = DataTable("fixtures")
        table.Columns.Add("Apply", clr.GetClrType(System.Boolean))
        table.Columns.Add("Status", clr.GetClrType(System.String))
        table.Columns.Add("Id", clr.GetClrType(System.Int64))
        table.Columns.Add("Fixture", clr.GetClrType(System.String))
        table.Columns.Add("MoveXY", clr.GetClrType(System.Double))
        table.Columns.Add("DZ", clr.GetClrType(System.Double))
        table.Columns.Add("Rot", clr.GetClrType(System.Double))
        table.Columns.Add("Ceiling", clr.GetClrType(System.String))
        table.Columns.Add("Origin", clr.GetClrType(System.String))
        table.Columns.Add("Note", clr.GetClrType(System.String))
        order = {ST_MOVE: 0, ST_HEIGHT: 1, ST_TAKEN: 2, ST_RADIUS: 3,
                 ST_OUTSIDE: 4, ST_PINNED: 5, ST_GROUP: 6, ST_ALIGNED: 7,
                 ST_NOCEIL: 8, ST_NESTED: 9}
        for item in sorted(items, key=lambda i: (order.get(i.status, 99),
                                                 -i.move_xy)):
            row = table.NewRow()
            applicable = item.status in APPLY_STATUSES
            if keep_ticks is not None:
                row["Apply"] = applicable and item.id in keep_ticks
            else:
                row["Apply"] = applicable
            row["Status"] = item.status
            row["Id"] = System.Int64(item.id)
            row["Fixture"] = item.name
            row["MoveXY"] = round(to_mm(item.move_xy), 1)
            row["DZ"] = round(to_mm(item.dz), 1)
            row["Rot"] = round(math.degrees(item.rotation), 2)
            row["Ceiling"] = (item.region.label() if item.region is not None
                              else u"")
            row["Origin"] = (item.region.origin_source
                             if item.region is not None and item.region.is_grid
                             else u"")
            row["Note"] = item.note
            table.Rows.Add(row)
        self.table = table
        self.grid.ItemsSource = table.DefaultView
        self.redraw(fit=True)

        counts = {}
        for item in items:
            counts[item.status] = counts.get(item.status, 0) + 1
        grid_regions = len([r for r in regions if r.is_grid])
        lines = [
            u"{} ceiling face(s) read: {} grid, {} plain.".format(
                len(regions), grid_regions, len(regions) - grid_regions),
            u"{} fixture(s) checked.".format(len(items)),
            u"",
        ]
        for status in (ST_MOVE, ST_HEIGHT, ST_ALIGNED, ST_RADIUS, ST_TAKEN,
                       ST_OUTSIDE, ST_NOCEIL, ST_PINNED, ST_GROUP,
                       ST_NESTED):
            if counts.get(status):
                lines.append(u"  {}: {}".format(status, counts[status]))
        sources = {}
        for region in regions:
            if region.is_grid and region.fixtures:
                sources[region.origin_source] = (
                    sources.get(region.origin_source, 0) + 1)
        if sources:
            lines.append(u"")
            lines.append(u"Grid origin: " + u", ".join(
                u"{} x {}".format(count, source)
                for source, count in sorted(sources.items())))
        sloped = len([n for n in notes if n.startswith(u"Sloped")])
        if sloped:
            lines.append(u"")
            lines.append(u"{} sloped ceiling face(s) skipped.".format(sloped))
        unreadable = [n for n in notes if n.startswith(u"Grid pattern")]
        if unreadable:
            lines.append(u"")
            lines.append(u"{} ceiling(s) with an unreadable grid pattern "
                         u"were treated as plain, e.g. {}".format(
                             len(unreadable), unreadable[0]))
        if not regions:
            lines.append(u"No ceilings found in the chosen link(s).")
        self.txtSummary.Text = u"\n".join(lines)

    def redraw(self, fit=False):
        self.preview.build(self.regions, self.items,
                           show_grid=bool(self.cbShowGrid.IsChecked),
                           show_ceilings=bool(self.cbShowCeil.IsChecked),
                           moves_only=bool(self.cbMovesOnly.IsChecked))
        if fit:
            self.preview.fit()
        self.on_row_selected(None, None)

    def ticked_ids(self):
        ids = set()
        if self.table is None:
            return ids
        for row in self.table.Rows:
            if row["Apply"]:
                ids.add(int(row["Id"]))
        return ids

    def selected_ids(self):
        ids = []
        for row_view in self.grid.SelectedItems:
            try:
                ids.append(int(row_view["Id"]))
            except Exception:
                pass
        return ids

    # ---- API actions (run inside Revit) --------------------------------------
    def scan_action(self, keep_ticks=None, message=None):
        options = self.read_options()

        def action(uiapp):
            uidoc = uiapp.ActiveUIDocument
            if uidoc is None:
                raise Exception("No Revit model is open.")
            doc = uidoc.Document
            key = self.document_key(doc)
            if key != self.doc_key:
                self.picks = []
                self.update_picks_text()
                self.doc_key = key
                links = loaded_links(doc)
                self.remember_links(links)
                self.fill_links(links, "")
                if options.link_id not in self.link_ids:
                    options.link_id = None      # other model: all links
            regions, items, notes = build_plan(doc, uidoc, options,
                                               self.picks)
            self.show_results(regions, items, notes, keep_ticks)
            self.set_status(message or u"Scanned {} - {} fixture(s), {} "
                            u"to align.".format(
                                doc.Title, len(items),
                                len([i for i in items
                                     if i.status in APPLY_STATUSES])))
        return action

    def on_scan(self, sender, args):
        self.run(self.scan_action(), "Reading linked ceilings and fixtures...")

    def on_apply(self, sender, args):
        wanted = self.ticked_ids()
        if not wanted:
            self.set_status("Nothing is ticked.")
            return
        options = self.read_options()

        def action(uiapp):
            uidoc = uiapp.ActiveUIDocument
            doc = uidoc.Document
            if self.document_key(doc) != self.doc_key:
                raise Exception("The active model changed - press Scan first.")
            # Re-plan on the CURRENT model: anything moved since the scan
            # is measured again, so the window can stay open while you work.
            regions, items, notes = build_plan(doc, uidoc, options,
                                               self.picks)
            moved, rotated, failures, warnings = apply_plan(doc, items,
                                                            wanted)
            regions, items, notes = build_plan(doc, uidoc, options,
                                               self.picks)
            self.show_results(regions, items, notes)
            text = u"Aligned {} fixture(s), {} rotated. Ctrl+Z in Revit " \
                   u"undoes it.".format(moved, rotated)
            if warnings:
                text += u" {} warning(s) dismissed.".format(warnings)
            self.set_status(text)
            if failures:
                forms.alert(u"Some fixtures could not be moved:\n\n"
                            + u"\n".join(failures[:30]), title=TITLE,
                            warn_icon=True)
        self.run(action, "Aligning fixtures...")

    def on_pick(self, sender, args):
        def action(uiapp):
            uidoc = uiapp.ActiveUIDocument
            view = uidoc.ActiveView
            if view.ViewType != DB.ViewType.CeilingPlan:
                raise Exception(
                    "Open a ceiling plan that shows the linked ceiling grid, "
                    "then pick again.")
            snaps = (ObjectSnapTypes.Intersections
                     | ObjectSnapTypes.Endpoints)
            try:
                point = uidoc.Selection.PickPoint(
                    snaps, "Click a ceiling grid intersection (Esc to stop)")
            except OperationCanceledException:
                self.set_status("Pick cancelled.")
                return
            self.doc_key = self.document_key(uidoc.Document)
            self.picks.append((point.X, point.Y))
            self.update_picks_text()
            self.scan_action(self.ticked_ids() or None,
                             u"Grid point picked - preview updated.")(uiapp)
        self.run(action, "Pick a grid intersection in the ceiling plan...")

    def on_pick_link(self, sender, args):
        def action(uiapp):
            uidoc = uiapp.ActiveUIDocument
            doc = uidoc.Document
            try:
                reference = uidoc.Selection.PickObject(
                    ObjectType.Element, LinkFilter(),
                    "Select the architectural Revit link (Esc to cancel)")
            except OperationCanceledException:
                self.set_status("Link selection cancelled.")
                return
            link = doc.GetElement(reference.ElementId)
            links = loaded_links(doc)
            self.remember_links(links)
            self.doc_key = self.document_key(doc)
            self.fill_links(links, u"", element_id_value(link.Id))
            self.scan_action(None, u"Link selected: {} - preview "
                             u"updated.".format(link_label(link)))(uiapp)
        self.run(action, "Click the architectural link in the Revit view...")

    def remember_links(self, links):
        self.link_names = dict((element_id_value(link.Id), link_name(link))
                               for link in links)

    def on_clear_picks(self, sender, args):
        self.picks = []
        self.update_picks_text()
        self.set_status("Picked grid points cleared - press Scan to update.")

    def update_picks_text(self):
        if self.picks:
            self.txtPicks.Text = (u"{} picked grid point(s) in use. "
                                  u"They override the grid of the ceiling "
                                  u"they sit on.".format(len(self.picks)))
        else:
            self.txtPicks.Text = (u"Optional: in a ceiling plan, click a grid "
                                  u"intersection of a ceiling to fix that "
                                  u"ceiling's grid exactly.")

    def select_in_revit(self, zoom):
        ids = self.selected_ids()
        if not ids:
            self.set_status("Select rows in the list first.")
            return

        def action(uiapp):
            uidoc = uiapp.ActiveUIDocument
            doc = uidoc.Document
            collection = System.Collections.Generic.List[DB.ElementId]()
            for value in ids:
                element_id = make_element_id(value)
                if doc.GetElement(element_id) is not None:
                    collection.Add(element_id)
            uidoc.Selection.SetElementIds(collection)
            if zoom and collection.Count:
                uidoc.ShowElements(collection)
            self.set_status(u"{} fixture(s) selected in Revit.".format(
                collection.Count))
        self.run(action, "Selecting in Revit...")

    def on_select(self, sender, args):
        self.select_in_revit(False)

    def on_zoom(self, sender, args):
        self.select_in_revit(True)

    # ---- list / preview UI -------------------------------------------------
    def set_all(self, value):
        if self.table is None:
            return
        for row in self.table.Rows:
            row["Apply"] = bool(value) and row["Status"] in APPLY_STATUSES

    def on_check_all(self, sender, args):
        self.set_all(True)

    def on_uncheck_all(self, sender, args):
        self.set_all(False)

    def on_row_selected(self, sender, args):
        ids = self.selected_ids()
        item = self.item_by_id.get(ids[0]) if ids else None
        self.preview.highlight(item)

    def on_row_double(self, sender, args):
        ids = self.selected_ids()
        if ids:
            self.preview.focus(ids[0])

    def on_preview_pick(self, fixture_id):
        if self.table is None:
            return
        view = self.table.DefaultView
        for index in range(view.Count):
            if int(view[index]["Id"]) == fixture_id:
                self.grid.SelectedItem = view[index]
                self.grid.ScrollIntoView(view[index])
                break

    def on_preview_option(self, sender, args):
        self.redraw(fit=False)

    def on_view_iso(self, sender, args):
        self.preview.set_view("iso")

    def on_view_top(self, sender, args):
        self.preview.set_view("top")

    def on_view_below(self, sender, args):
        self.preview.set_view("below")

    def on_view_fit(self, sender, args):
        self.preview.fit()

    def on_close(self, sender, args):
        self.Close()

    def on_closed(self, sender, args):
        try:
            self.event.Dispose()
        except Exception:
            pass


# =============================================================================
# MAIN
# =============================================================================
doc = revit.doc
start_links = loaded_links(doc)
if not start_links:
    forms.alert("No loaded Revit links found. Load the architectural model "
                "(with its ceilings) as a Revit link first.",
                title=TITLE, warn_icon=True)
    raise SystemExit

user_settings, user_config = load_settings()
window = AlignWindow(start_links, user_settings, user_config,
                     selected_link(doc, revit.uidoc))
window.Show()       # modeless - Revit stays usable
window.on_scan(None, None)

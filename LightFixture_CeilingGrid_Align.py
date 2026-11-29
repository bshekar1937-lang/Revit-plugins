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
#        Auto  -> the ceiling plan is exported in 2D (nothing changes) and
#                 the linked ceiling's real grid lines are measured. If that
#                 gives nothing, a dimension is placed on the grid lines in
#                 a transaction that is ALWAYS rolled back. If both fail the
#                 link origin is used and those fixtures show as 'Move?'
#                 and are NOT ticked - check them or pick the grid.
#        Pick  -> click a grid intersection in a ceiling plan; that ceiling
#                 uses it (overrides everything else).
#        Best fit to the existing fixtures is only used when chosen: it
#        cannot see a grid that ALL fixtures are equally off from.
#   The fixture's geometric centre (bounding box centre) is snapped, so
#   families whose insertion point is not in the middle still sit centred.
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
import re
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
from System.Windows import SystemParameters, Visibility
from System.Windows.Threading import DispatcherTimer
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
ST_UNVERIFIED = "Move?"     # grid position could not be read - check it
ST_HEIGHT = "Height only"
ST_ALIGNED = "Aligned"
ST_RADIUS = "Out of radius"
ST_OUTSIDE = "Target off ceiling"
ST_TAKEN = "Tile taken"
ST_NOCEIL = "No ceiling"
ST_PINNED = "Pinned"
ST_GROUP = "In group"
ST_NESTED = "Nested"
APPLY_STATUSES = (ST_MOVE, ST_UNVERIFIED, ST_HEIGHT)
SOURCE_VIEW = "ceiling plan lines"
SOURCE_DIM = "Revit grid"
SOURCE_PICK = "picked point"
SOURCE_PICK_TYPE = "same type as reference light"
SOURCE_USERDIM = "dimension in model"
SOURCE_REF = "reference fixture"
SOURCE_FIT = "best fit to fixtures"
SOURCE_CENTRE = "centred in ceiling / room"
USER_SOURCES = (SOURCE_REF, SOURCE_PICK, SOURCE_USERDIM)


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
        self.verified = False       # grid position really read / picked
        self.user_set = False       # from a pick or a user dimension
        self.assumed = False        # grid centred in the ceiling (rule)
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
        self.ox = self.oy = 0.0     # geometric centre - insertion point
        self.tcx = self.tcy = None  # target of the geometric centre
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

    @property
    def cx(self):
        return self.x + self.ox

    @property
    def cy(self):
        return self.y + self.oy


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


def geometric_offset(fixture, item):
    """Plan offset from the insertion point to the centre of the fixture's
    3D geometry - families whose insertion point is not in the middle are
    then still centred on the tile."""
    try:
        box = fixture.get_BoundingBox(None)
    except Exception:
        box = None
    if box is None:
        return 0.0, 0.0
    ox = (box.Min.X + box.Max.X) / 2.0 - item.x
    oy = (box.Min.Y + box.Max.Y) / 2.0 - item.y
    if math.hypot(ox, oy) > max(item.size[0], item.size[1]) * 0.75:
        return 0.0, 0.0     # odd bounding box (light cone etc.) - ignore
    if math.hypot(ox, oy) < mm(0.5):
        return 0.0, 0.0
    return ox, oy


class FixturePickFilter(ISelectionFilter):
    """Point-based family instances of THIS model (any category, so lights
    modelled as Electrical Fixtures etc. can be picked too)."""

    def AllowElement(self, element):
        return (isinstance(element, DB.FamilyInstance)
                and isinstance(element.Location, DB.LocationPoint))

    def AllowReference(self, reference, point):
        return False


def collect_fixtures(doc, uidoc, scope, use_centre=True, options=None,
                     notes=None):
    """scope 'selection': the Revit selection right now, else the fixtures
    remembered from the last selection / pick (pressing Esc in Revit clears
    the selection - the remembered set keeps working)."""
    by_selection = scope == "selection"
    if by_selection:
        ids = [element_id_value(i) for i in uidoc.Selection.GetElementIds()]
        if ids and options is not None:
            options.stored_ids[:] = ids
        elif options is not None:
            ids = list(options.stored_ids)
        elements = [doc.GetElement(make_element_id(i)) for i in ids]
        elements = [e for e in elements if e is not None]
        if notes is not None:
            if not ids:
                notes.append(u"Nothing is selected in Revit - select the "
                             u"fixtures (or use 'Pick fixtures...') and "
                             u"press Scan.")
            else:
                usable = [e for e in elements
                          if isinstance(e, DB.FamilyInstance)
                          and isinstance(e.Location, DB.LocationPoint)]
                if not usable:
                    notes.append(u"{} element(s) selected but none is a "
                                 u"point-based family (fixture).".format(
                                     len(ids)))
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
        if element.Category is None:
            continue
        # A selection is taken as chosen (any category); view / model scan
        # only Lighting Fixtures.
        if (not by_selection
                and element_id_value(element.Category.Id) != category_id):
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
        if use_centre:
            item.ox, item.oy = geometric_offset(element, item)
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
# Grid origin: read the ceiling pattern lines straight from a ceiling plan
# -----------------------------------------------------------------------------
# A 2D CustomExporter run on a ceiling plan hands over every drawn line,
# including the surface-pattern (grid) lines of linked ceilings when
# Export2DGeometricObjectsIncludingPatternLines is on. Only elements inside
# the chosen links' ceilings are processed; everything else is skipped.
# Nothing in the model changes.
# =============================================================================
PROCEED = DB.RenderNodeAction.Proceed
SKIP = DB.RenderNodeAction.Skip


class PatternLineCollector(DB.IExportContext2D):
    def __init__(self, doc, links):
        self.doc = doc
        self.link_docs = []         # (link id, link document) of chosen links
        for link in links:
            try:
                self.link_docs.append((element_id_value(link.Id),
                                       link.GetLinkDocument()))
            except Exception:
                pass
        self.link_ids = set(i for i, _ in self.link_docs)
        self.segments = {}          # (link id, ceiling id) -> [(a, b)]
        self.host_element = None    # id of the host element being exported
        self.links = []             # stack of (link id, link document)
        self.current = None         # (link id, ceiling id) being exported
        self.links_entered = 0      # diagnostics
        self.ceilings_seen = 0

    # ---- base context ------------------------------------------------------
    def Start(self):
        return True

    def Finish(self):
        pass

    def IsCanceled(self):
        return False

    def OnViewBegin(self, node):
        return PROCEED

    def OnViewEnd(self, element_id):
        pass

    def OnElementBegin(self, element_id):
        return PROCEED

    def OnElementEnd(self, element_id):
        pass

    def OnInstanceBegin(self, node):
        return PROCEED

    def OnInstanceEnd(self, node):
        pass

    def _match_link(self, link_doc):
        """Which chosen link a LinkNode belongs to: by the host element that
        was just announced, else by its document."""
        if self.host_element in self.link_ids:
            for link_id, document in self.link_docs:
                if link_id == self.host_element:
                    return link_id, document
        if link_doc is not None:
            for link_id, document in self.link_docs:
                try:
                    if document is not None and (
                            document.Equals(link_doc)
                            or (document.PathName
                                and document.PathName == link_doc.PathName)
                            or document.Title == link_doc.Title):
                        return link_id, document
                except Exception:
                    pass
        return None

    def OnLinkBegin(self, node):
        try:
            link_doc = node.GetDocument()
        except Exception:
            link_doc = None
        match = self._match_link(link_doc)
        if match is None:
            return SKIP
        self.links.append((match[0], link_doc or match[1]))
        self.links_entered += 1
        return PROCEED

    def OnLinkEnd(self, node):
        if self.links:
            self.links.pop()

    def OnLight(self, node):
        pass

    def OnRPC(self, node):
        pass

    def OnFaceBegin(self, node):
        return PROCEED

    def OnFaceEnd(self, node):
        pass

    def OnMaterial(self, node):
        pass

    def OnPolymesh(self, node):
        pass

    # ---- 2D context --------------------------------------------------------
    def OnElementBegin2D(self, node):
        element_id = node.ElementId
        # Newer Revit versions announce linked elements directly, with the
        # link instance on the node (no OnLinkBegin) - handle that first.
        link_instance = None
        try:
            instance_id = node.LinkInstanceId
            if (instance_id is not None
                    and instance_id != DB.ElementId.InvalidElementId):
                link_instance = element_id_value(instance_id)
        except Exception:
            link_instance = None
        if link_instance is not None:
            if link_instance not in self.link_ids:
                return SKIP
            link_doc = dict(self.link_docs).get(link_instance)
            try:
                link_doc = node.Document or link_doc
            except Exception:
                pass
            element = link_doc.GetElement(element_id) if link_doc else None
            if (element is None or element.Category is None
                    or element_id_value(element.Category.Id)
                    != int(DB.BuiltInCategory.OST_Ceilings)):
                return SKIP
            self.current = (link_instance, element_id_value(element_id))
            self.ceilings_seen += 1
            return PROCEED
        if not self.links:
            self.host_element = element_id_value(element_id)
            self.current = None
            element = self.doc.GetElement(element_id)
            # Proceed into links (the chosen ones are filtered in
            # OnLinkBegin); skip every element of this model.
            return (PROCEED if isinstance(element, DB.RevitLinkInstance)
                    else SKIP)
        link_id, link_doc = self.links[-1]
        element = link_doc.GetElement(element_id) if link_doc else None
        if (element is None or element.Category is None
                or element_id_value(element.Category.Id)
                != int(DB.BuiltInCategory.OST_Ceilings)):
            return SKIP
        self.current = (link_id, element_id_value(element_id))
        self.ceilings_seen += 1
        return PROCEED

    def OnElementEnd2D(self, node):
        if self.links:
            self.current = None

    def OnFaceEdge2D(self, node):
        return SKIP         # ceiling outline - not a grid line

    def OnFaceSilhouette2D(self, node):
        return SKIP

    def OnCurve(self, node):
        try:
            curve = node.GetCurve()
            if isinstance(curve, DB.Line):
                self._add(curve.GetEndPoint(0), curve.GetEndPoint(1))
        except Exception:
            pass
        return PROCEED      # may also come back as line segments

    def OnPolyline(self, node):
        try:
            points = list(node.GetPolyline().GetCoordinates())
            for index in range(len(points) - 1):
                self._add(points[index], points[index + 1])
        except Exception:
            pass
        return PROCEED

    def OnText(self, node):
        pass

    def _add(self, a, b):
        if self.current is None:
            return
        self.segments.setdefault(self.current, []).append(
            ((a.X, a.Y), (b.X, b.Y)))

    def OnLineSegment(self, segment):
        try:
            self._add(segment.StartPoint, segment.EndPoint)
        except Exception:
            pass

    def OnPolylineSegments(self, segments):
        try:
            points = list(segments.GetVertices())
        except Exception:
            return
        for index in range(len(points) - 1):
            self._add(points[index], points[index + 1])


def export_pattern_lines(doc, view, links):
    collector = PatternLineCollector(doc, links)
    exporter = DB.CustomExporter(doc, collector)
    # IncludeGeometricObjects must stay ON: it switches the line output
    # (and so the pattern lines) on.
    for name, value in (("IncludeGeometricObjects", True),
                        ("Export2DGeometricObjectsIncludingPatternLines", True),
                        ("Export2DIncludingAnnotationObjects", False),
                        ("ShouldStopOnError", False)):
        try:
            setattr(exporter, name, value)
        except Exception:
            pass
    try:
        exporter.Export(view)
    finally:
        try:
            exporter.Dispose()
        except Exception:
            pass
    return collector


def phase_from_values(values, spacing):
    """Most common line position (mod spacing) - robust to stray lines.
    Returns the phase or None when there is no clear answer."""
    if len(values) < 2:
        return None
    bin_size = mm(1.0)
    bins = max(int(round(spacing / bin_size)), 1)
    votes = {}
    for value in values:
        key = int(round(wrap(value, spacing) / bin_size)) % bins
        votes[key] = votes.get(key, 0) + 1
    best = max(votes, key=lambda k: votes.get(k, 0)
               + votes.get((k - 1) % bins, 0) + votes.get((k + 1) % bins, 0))
    support = (votes.get(best, 0) + votes.get((best - 1) % bins, 0)
               + votes.get((best + 1) % bins, 0))
    if support < 2 or support < 0.5 * len(values):
        return None
    centre = best * bin_size
    close = []
    for value in values:
        delta = wrap(value - centre + spacing / 2.0, spacing) - spacing / 2.0
        if abs(delta) <= mm(3.0):
            close.append(delta)
    return wrap(centre + sum(close) / len(close), spacing)


def region_phases_from_segments(region, segments, transform):
    """Phase of every grid of one ceiling face from its exported lines."""
    phases = []
    for grid in region.grids:
        values = []
        for a, b in segments:
            if transform is not None:
                pa = transform.OfPoint(DB.XYZ(a[0], a[1], 0.0))
                pb = transform.OfPoint(DB.XYZ(b[0], b[1], 0.0))
                a, b = (pa.X, pa.Y), (pb.X, pb.Y)
            dx, dy = b[0] - a[0], b[1] - a[1]
            length = math.hypot(dx, dy)
            if length < mm(5.0):
                continue
            if abs(dx * grid.d[1] - dy * grid.d[0]) / length > 0.002:
                continue    # not parallel to this grid's lines
            mx, my = (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0
            if not region.contains(mx, my):
                continue
            values.append(grid.n[0] * mx + grid.n[1] * my)
        phase = phase_from_values(values, grid.s)
        if phase is None:
            return None
        phases.append(phase)
    return phases


def view_phases(doc, regions, active_view):
    """{region.key: [phase per grid]} read from ceiling plan pattern lines."""
    if not regions:
        return {}, u""
    views = ceiling_plan_views(doc)
    chosen = []
    for region in regions:
        view = probe_view_for(region, active_view, views)
        if view is not None and not any(
                element_id_value(v.Id) == element_id_value(view.Id)
                for v in chosen):
            chosen.append(view)
    if not chosen:
        return {}, u"no ceiling plan view found"
    links = []
    for region in regions:
        if not any(element_id_value(l.Id) == element_id_value(region.link.Id)
                   for l in links):
            links.append(region.link)
    segments = {}
    errors = []
    stats = []
    for view in chosen[:6]:
        try:
            collector = export_pattern_lines(doc, view, links)
        except Exception as error:
            errors.append(u"{}: {}".format(view.Name, error))
            continue
        count = 0
        for key, lines in collector.segments.items():
            segments.setdefault(key, []).extend(lines)
            count += len(lines)
        stats.append(u"'{}': {} link(s) entered, {} ceiling(s), {} "
                     u"line(s)".format(view.Name, collector.links_entered,
                                       collector.ceilings_seen, count))
    result = {}
    for region in regions:
        lines = segments.get((element_id_value(region.link.Id),
                              region.ceiling_id))
        if not lines:
            continue
        # Lines may arrive in host or in link coordinates - use whichever
        # actually lies on this ceiling.
        phases = region_phases_from_segments(region, lines, None)
        if phases is None:
            phases = region_phases_from_segments(
                region, lines, region.link.GetTotalTransform())
        if phases is not None:
            result[region.key] = phases
    parts = [u"Grid read from ceiling plan " + u"; ".join(stats)] if stats \
        else []
    if errors:
        parts.append(u"ceiling plan export failed - " + errors[0])
    elif not segments:
        parts.append(u"no linked ceiling grid lines came out of the ceiling "
                     u"plan (is the link visible there, and are the "
                     u"ceilings inside the crop?)")
    parts.append(u"{} of {} ceiling face(s) read.".format(len(result),
                                                         len(regions)))
    return result, u" ".join(parts)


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
        self.use_centre = True      # snap geometric centre, not insertion
        self.stored_ids = []        # remembered selection (shared list)
        self.pick_same_type = True  # a pick also fixes same-type ceilings
        self.reference_ids = []     # fixtures already in a tile centre
        self.references = []        # their (x, y, z, id)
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


HATCH_REFERENCE = re.compile(r"SURFACE/\d+$")


def dimension_phases(doc, regions):
    """Grid line positions from dimensions already placed (by anyone, in any
    view) on the linked ceilings' grid lines - e.g. the '600' dimensions
    you draw in a ceiling plan. Returns {region.key: {grid index: phase}}."""
    by_ceiling = {}
    for region in regions:
        key = (element_id_value(region.link.Id), region.ceiling_id)
        by_ceiling.setdefault(key, []).append(region)
    found = {}
    for dimension in DB.FilteredElementCollector(doc).OfClass(DB.Dimension):
        try:
            references = list(dimension.References)
        except Exception:
            continue
        if len(references) < 2:
            continue
        key = None
        for reference in references:
            try:
                if reference.LinkedElementId == DB.ElementId.InvalidElementId:
                    key = None
                    break
                stable = reference.ConvertToStableRepresentation(doc)
                if not HATCH_REFERENCE.search(stable):
                    key = None      # not a grid (pattern) line
                    break
                this = (element_id_value(reference.ElementId),
                        element_id_value(reference.LinkedElementId))
            except Exception:
                key = None
                break
            if key is None:
                key = this
            elif key != this:
                key = None
                break
        if key is None or key not in by_ceiling:
            continue
        try:
            direction = dimension.Curve.Direction
        except Exception:
            continue
        measures = []
        try:
            if dimension.NumberOfSegments > 0:
                for segment in dimension.Segments:
                    measures.append((segment.Origin, segment.Value))
            else:
                measures.append((dimension.Origin, dimension.Value))
        except Exception:
            continue
        for region in by_ceiling[key]:
            for index, grid in enumerate(region.grids):
                along = direction.X * grid.n[0] + direction.Y * grid.n[1]
                if abs(along) < 0.9999:
                    continue        # dimension runs along another grid
                for origin, value in measures:
                    if value is None or value < mm(1.0):
                        continue
                    ratio = value / grid.s
                    if abs(ratio - round(ratio)) * grid.s > mm(1.0):
                        continue
                    centre = grid.n[0] * origin.X + grid.n[1] * origin.Y
                    found.setdefault(region.key, {})[index] = wrap(
                        centre - value / 2.0, grid.s)
    return found


def ensure_work_plane(doc, view):
    """Give a ceiling plan a work plane at its level so points can be
    picked in it. Returns True when one was set."""
    try:
        if view.SketchPlane is not None:
            return False
        level = view.GenLevel
        elevation = level_elevation(level) if level is not None else 0.0
        transaction = DB.Transaction(doc, "Set work plane for grid pick")
        transaction.Start()
        plane = DB.Plane.CreateByNormalAndOrigin(
            DB.XYZ.BasisZ, DB.XYZ(0.0, 0.0, elevation))
        view.SketchPlane = DB.SketchPlane.Create(doc, plane)
        transaction.Commit()
        return True
    except Exception:
        return False


def same_grid_layout(first, second):
    if len(first.grids) != len(second.grids):
        return False
    for a, b in zip(first.grids, second.grids):
        if abs(a.s - b.s) > mm(0.5):
            return False
        if abs(a.n[0] * b.n[1] - a.n[1] * b.n[0]) > 1e-4:
            return False
    return True


def pick_region(regions, pick):
    """The grid ceiling a picked point belongs to: it must contain the point
    in plan; with several (other floors) the nearest one at or above the
    picked level wins."""
    px, py = pick[0], pick[1]
    pz = pick[2] if len(pick) > 2 else None
    hits = [r for r in regions if r.is_grid and r.contains(px, py)]
    if not hits:
        return None
    if pz is None:
        return hits[0]
    above = [r for r in hits if r.z >= pz - mm(50.0)]
    return min(above or hits, key=lambda r: abs(r.z - pz))


def centred_phase(region, grid, mode):
    """Grid set out from the middle of the ceiling (= the room), as a
    ceiling grid is normally laid out:
       'tile'     -> a TILE is centred in the room
       'line'     -> a GRID LINE runs through the middle of the room
       'balanced' -> whichever leaves the bigger border tiles (no slivers)
    Returns the phase (position of a grid line, mod spacing)."""
    values = [grid.n[0] * x + grid.n[1] * y
              for loop in region.loops for x, y in loop]
    low, high = min(values), max(values)
    centre = (low + high) / 2.0
    half = (high - low) / 2.0
    line_phase = wrap(centre, grid.s)
    tile_phase = wrap(centre - grid.s / 2.0, grid.s)
    if mode == "line":
        return line_phase
    if mode == "tile":
        return tile_phase

    def border(width):
        width = wrap(width, grid.s)
        return grid.s if width < mm(1.0) else width
    if border(half) > border(half - grid.s / 2.0) + mm(1.0):
        return line_phase
    return tile_phase


def resolve_origins(doc, uidoc, regions, options, picks):
    """Set grid.phase of every grid region that has fixtures. Sources, in
    order: picked point -> dimensions on the linked grid -> grid lines read
    from a ceiling plan -> rolled-back dimension probe -> same type as a
    picked / dimensioned ceiling -> (best fit, only when chosen) -> grid
    centred in the ceiling / room (the usual set-out rule)."""
    grid_regions = [r for r in regions if r.is_grid]
    used = [r for r in grid_regions if r.fixtures]
    notes = []
    sources = []

    # Picks and dimensions count on ANY ceiling (also rooms without
    # selected fixtures) - they can then set same-type ceilings.
    ref_map = {}
    for cx, cy, cz, ref_id in getattr(options, "references", []):
        region = pick_region(grid_regions, (cx, cy, cz))
        if region is None:
            notes.append(u"Reference fixture #{} is not under a grid "
                         u"ceiling of the chosen link.".format(ref_id))
            continue
        ref_map[region.key] = dict(
            (i, wrap(g.n[0] * cx + g.n[1] * cy
                     - grid_offset(options, g), g.s))
            for i, g in enumerate(region.grids))
    sources.append((SOURCE_REF, ref_map))

    pick_map = {}
    for pick in picks:
        region = pick_region(grid_regions, pick)
        if region is not None:
            px, py = pick[0], pick[1]
            pick_map[region.key] = dict(
                (i, wrap(g.n[0] * px + g.n[1] * py, g.s))
                for i, g in enumerate(region.grids))
    sources.append((SOURCE_PICK, pick_map))

    try:
        dim_map = dimension_phases(doc, grid_regions)
    except Exception as error:
        dim_map = {}
        notes.append(u"reading dimensions failed: {}".format(error))
    sources.append((SOURCE_USERDIM, dim_map))
    if dim_map:
        notes.append(u"{} ceiling face(s) have dimensions on their "
                     u"grid.".format(len(dim_map)))

    def complete(region):
        return all(any(i in m.get(region.key, {}) for _, m in sources)
                   for i in range(len(region.grids)))

    need = [r for r in used if not complete(r)]
    view_map = {}
    if need:
        try:
            phases, note = view_phases(doc, need, uidoc.ActiveView)
            view_map = dict((k, dict(enumerate(v))) for k, v in phases.items())
            if note:
                notes.append(note)
        except Exception as error:
            notes.append(u"ceiling plan read failed: {}".format(error))
    sources.append((SOURCE_VIEW, view_map))

    need = [r for r in need if not complete(r)]
    probe_map = {}
    if need:
        try:
            phases = probe_phases(doc, need, uidoc.ActiveView)
            probe_map = dict((k, dict(enumerate(v)))
                             for k, v in phases.items())
        except Exception as error:
            notes.append(u"dimension probe failed: {}".format(error))
        notes.append(u"Dimension probe: {} of {} ceiling face(s) "
                     u"read.".format(len(probe_map), len(need)))
    sources.append((SOURCE_DIM, probe_map))

    unresolved = []
    for region in grid_regions:
        region.verified = region.user_set = region.assumed = False
        phases = {}
        labels = []
        for label, mapping in sources:
            got = mapping.get(region.key, {})
            for index in range(len(region.grids)):
                if index not in phases and index in got:
                    phases[index] = got[index]
                    if label not in labels:
                        labels.append(label)
        if len(phases) == len(region.grids):
            for index, grid in enumerate(region.grids):
                grid.phase = phases[index]
            region.origin_source = u" + ".join(labels)
            region.verified = True
            region.user_set = all(l in USER_SOURCES for l in labels)
        elif region.fixtures:
            unresolved.append(region)

    for region in unresolved:
        if options.pick_same_type:
            twin = None
            for other in grid_regions:
                if (other.user_set and other.name == region.name
                        and same_grid_layout(other, region)):
                    twin = other
                    break
            if twin is not None:
                for grid, source in zip(region.grids, twin.grids):
                    grid.phase = source.phase
                region.origin_source = SOURCE_PICK_TYPE
                region.verified = True
                continue
        if options.origin == "fit" and len(region.fixtures) >= 2:
            phases = []
            for grid in region.grids:
                values = [grid.n[0] * f.cx + grid.n[1] * f.cy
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
                region.origin_source = SOURCE_FIT
                continue
        # Ceiling grid set out from the middle of the room / ceiling.
        mode = options.origin if options.origin in ("tile", "line") \
            else "balanced"
        for grid in region.grids:
            grid.phase = centred_phase(region, grid, mode)
        region.origin_source = SOURCE_CENTRE + (
            u" (tile at centre)" if mode == "tile" else
            u" (line at centre)" if mode == "line" else u"")
        region.verified = True
        region.assumed = True
    return notes


def plan_targets(items, options):
    for item in items:
        item.tx = item.ty = item.tz = None
        item.tcx = item.tcy = None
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
        tcx, tcy = item.cx, item.cy
        if region.is_grid:
            if options.rotate:
                grid_angle = math.atan2(region.grids[0].d[1],
                                        region.grids[0].d[0])
                rotation = angle_to_grid(item.angle, grid_angle)
                if abs(math.degrees(rotation)) > ROTATION_TOL_DEG:
                    item.rotation = rotation
            constraints = []
            for grid in region.grids:
                value = grid.n[0] * item.cx + grid.n[1] * item.cy
                constraints.append((grid.n, snap_scalar(
                    value, grid.phase, grid.s, grid_offset(options, grid))))
            tcx, tcy = solve_target(item.cx, item.cy, constraints)
        # The insertion point follows the centre; a rotation (about the
        # insertion point) turns the centre offset with it.
        cos_r = math.cos(item.rotation)
        sin_r = math.sin(item.rotation)
        rox = item.ox * cos_r - item.oy * sin_r
        roy = item.ox * sin_r + item.oy * cos_r
        tx, ty = tcx - rox, tcy - roy
        item.tcx, item.tcy = tcx, tcy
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
        elif region.is_grid and not region.contains(tcx, tcy):
            item.status = ST_OUTSIDE
        elif (item.move_xy < mm(ALIGNED_MM) and abs(item.dz) < mm(ALIGNED_MM)
              and item.rotation == 0.0):
            item.status = ST_ALIGNED
            if region.is_grid and region.assumed:
                item.note = u"aligned to the room-centred grid"
        elif region.is_grid:
            if region.verified:
                item.status = ST_MOVE
                if region.assumed:
                    item.note = (u"grid centred in the room (real grid not "
                                 u"read) - check the preview")
            else:
                item.status = ST_UNVERIFIED
                item.note = (u"grid position not read - check the preview "
                             u"or use Pick grid intersection")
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
        if item.status not in (ST_MOVE, ST_UNVERIFIED, ST_ALIGNED,
                               ST_PINNED, ST_GROUP):
            continue
        if item.region is None or not item.region.is_grid:
            continue
        key = (item.region.key, int(round(to_mm(item.tcx))),
               int(round(to_mm(item.tcy))))
        claimed.setdefault(key, []).append(item)
    for group in claimed.values():
        if len(group) < 2:
            continue
        keeper = None
        for item in group:
            if item.status not in (ST_MOVE, ST_UNVERIFIED):  # stays put
                keeper = item
                break
        if keeper is None:
            keeper = min(group, key=lambda f: f.move_xy)
        for item in group:
            if item is not keeper and item.status in (ST_MOVE,
                                                      ST_UNVERIFIED):
                item.status = ST_TAKEN
                item.note = u"tile used by #{}".format(keeper.id)


def reference_points(doc, ids, use_centre):
    """(x, y, z) of the centre of each reference fixture - fixtures you have
    put in a tile centre yourself; the grid is read from them."""
    points = []
    for value in ids:
        element = doc.GetElement(make_element_id(value))
        if element is None or not isinstance(element.Location,
                                             DB.LocationPoint):
            continue
        item = FixtureItem()
        point = element.Location.Point
        item.x, item.y, item.z = point.X, point.Y, point.Z
        try:
            hand = element.HandOrientation
            item.angle = math.atan2(hand.Y, hand.X)
        except Exception:
            pass
        item.size = fixture_size(element, item.angle)
        if use_centre:
            item.ox, item.oy = geometric_offset(element, item)
        points.append((item.cx, item.cy, item.z, value))
    return points


def build_plan(doc, uidoc, options, picks):
    links = loaded_links(doc)
    if options.link_id is not None:
        links = [link for link in links
                 if element_id_value(link.Id) == options.link_id]
        if not links:
            raise Exception("The chosen Revit link is no longer loaded - "
                            "select the link again.")
    regions, notes = read_regions(doc, links)
    items = collect_fixtures(doc, uidoc, options.scope, options.use_centre,
                             options, notes)
    assign_regions(items, regions, options.vertical)
    options.references = reference_points(doc, options.reference_ids,
                                          options.use_centre)
    notes.extend(resolve_origins(doc, uidoc, regions, options, picks))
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
    "guess": rgb(245, 158, 11),
    "assumed": rgb(56, 189, 248),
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
            xs.append(item.cx)
            ys.append(item.cy)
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
                            batch("assumed" if region.assumed
                                  else "grid" if region.verified
                                  or not region.fixtures
                                  else "guess").add_segment(
                                self.to_scene(a[0], a[1], z),
                                self.to_scene(b[0], b[1], z), line_width)
                            segments += 1

        for item in shown_items:
            hx, hy = item.size[0] / 2.0, item.size[1] / 2.0
            hz = max(item.size[2] / 2.0, mm(20.0)) * 0.6
            hx, hy, hz = hx * 0.3048, hy * 0.3048, hz * 0.3048
            current = self.to_scene(item.cx, item.cy, item.z)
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
                target = self.to_scene(item.tcx, item.tcy, item.tz)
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
                tx, ty, tz = self.to_scene(item.tcx, item.tcy, item.tz)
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
    "geo_centre": "1",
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
              <Grid Margin="0,3,0,0">
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="*"/>
                  <ColumnDefinition Width="Auto"/>
                </Grid.ColumnDefinitions>
                <ComboBox x:Name="cbScope">
                  <ComboBoxItem Content="Visible in active view" Tag="view"/>
                  <ComboBoxItem Content="Selected / picked fixtures"
                                Tag="selection"/>
                  <ComboBoxItem Content="Whole model" Tag="model"/>
                </ComboBox>
                <Button x:Name="btnPickFix" Grid.Column="1"
                        Content="Pick fixtures..." Height="26"
                        Margin="6,0,0,0" Style="{StaticResource Btn}"
                        ToolTip="Window-select or click the fixtures in Revit, then press Finish"
                        Click="on_pick_fixtures"/>
              </Grid>
              <TextBlock x:Name="txtPicked" Style="{StaticResource Hint}"
                         Margin="0,4,0,0"
                         Text="Selected fixtures are remembered, so pressing Esc in Revit does not lose them."/>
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
              <CheckBox x:Name="cbGeoCentre"
                        Content="Snap the fixture's geometric centre (not its insertion point)"/>
              <TextBlock Style="{StaticResource Hint}" Margin="0,8,0,0"
                         Text="Only existing fixtures are moved - no new families, types or instances are created. Pinned and grouped fixtures are never touched."/>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Text="3  Ceiling grid position"
                         Style="{StaticResource CardTitle}"/>
              <Border Background="#EFF6FF" BorderBrush="#BFDBFE"
                      BorderThickness="1" CornerRadius="8" Padding="10,8"
                      Margin="0,0,0,8">
                <StackPanel>
                  <TextBlock FontWeight="SemiBold" Foreground="#1D4ED8"
                             Text="Easiest way - one correct light"/>
                  <TextBlock TextWrapping="Wrap" Margin="0,4,0,6"
                             Text="1. In Revit, move ONE light so it sits exactly in a ceiling tile (Move or Align tool).&#10;2. Click the button below and click that light.&#10;3. All lights under ceilings of the same type follow that grid - check the preview, then Align."/>
                  <Button x:Name="btnReference"
                          Content="Use a correctly placed light..."
                          Style="{StaticResource Primary}"
                          HorizontalAlignment="Left" Click="on_reference"/>
                  <TextBlock x:Name="txtReference" Style="{StaticResource Hint}"
                             Margin="0,6,0,0"
                             Text="No reference light yet."/>
                </StackPanel>
              </Border>
              <TextBlock Style="{StaticResource Hint}" Margin="0,0,0,4"
                         Text="Without a reference light the grid is read from dimensions on the grid / the ceiling plan; if that fails it is set out like this:"/>
              <ComboBox x:Name="cbOrigin">
                <ComboBoxItem Content="Centred in each room - balanced borders"
                              Tag="auto"/>
                <ComboBoxItem Content="Centred in each room - tile at centre"
                              Tag="tile"/>
                <ComboBoxItem Content="Centred in each room - grid line at centre"
                              Tag="line"/>
                <ComboBoxItem Content="Best fit to fixtures (most already on grid)"
                              Tag="fit"/>
              </ComboBox>
              <CheckBox x:Name="cbPickType" IsChecked="True"
                        Content="Reference light also sets same-type ceilings"/>
              <TextBlock Style="{StaticResource Hint}" Margin="0,8,0,0"
                         Text="Advanced: click where two ceiling grid lines cross (zoom in close)."/>
              <StackPanel Orientation="Horizontal" Margin="0,4,0,0">
                <Button x:Name="btnPick" Content="Click a grid corner..."
                        Style="{StaticResource Btn}" Click="on_pick"/>
                <Button Content="Clear" Style="{StaticResource Btn}"
                        ToolTip="Forget reference lights and grid corners"
                        Click="on_clear_picks"/>
              </StackPanel>
              <TextBlock x:Name="txtPicks" Style="{StaticResource Hint}"
                         Margin="0,6,0,0" Text=""/>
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
          <Border x:Name="bdGuess" VerticalAlignment="Top"
                  HorizontalAlignment="Right" Margin="10,44,10,10"
                  Padding="10,6" CornerRadius="6" Background="#E6B45309"
                  MaxWidth="420" Visibility="Collapsed">
            <StackPanel>
              <TextBlock x:Name="txtGuess" Foreground="White"
                         TextWrapping="Wrap"
                         Text="Amber grid = GUESSED. The real ceiling grid was not read."/>
              <Button Content="Use a correctly placed light..."
                      HorizontalAlignment="Left"
                      Margin="0,6,0,0" Padding="10,3" Background="White"
                      Foreground="#9A3412" FontWeight="SemiBold"
                      Click="on_reference"/>
            </StackPanel>
          </Border>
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
        self.stored_ids = []
        self.reference_ids = []
        self.wait_timer = DispatcherTimer()
        self.wait_timer.Interval = System.TimeSpan.FromSeconds(2.5)
        self.wait_timer.Tick += self.on_wait_tick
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
        self.select_tag(self.cbOrigin, settings["origin"])  # old -> auto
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
        self.cbGeoCentre.IsChecked = settings.get("geo_centre", "1") == "1"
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
        options.pick_same_type = bool(self.cbPickType.IsChecked)
        options.reference_ids = list(self.reference_ids)
        options.align_z = bool(self.cbAlignZ.IsChecked)
        options.plain = bool(self.cbPlain.IsChecked)
        options.rotate = bool(self.cbRotate.IsChecked)
        options.use_centre = bool(self.cbGeoCentre.IsChecked)
        options.scope = self.selected_tag(self.cbScope) or "view"
        options.stored_ids = self.stored_ids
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
            "geo_centre": "1" if options.use_centre else "0",
            "scope": options.scope,
            "link_name": remembered_link,
        })
        return options

    def set_status(self, text):
        self.txtStatus.Text = text

    def set_busy(self, busy):
        """Called when Revit has run a request. The buttons are never
        disabled: while Revit runs a request this window is frozen anyway,
        and a request that is still waiting can simply be sent again."""
        self.busy = busy
        if not busy:
            self.wait_timer.Stop()

    def run(self, action, message):
        """Queue an action for Revit's API context (modeless-safe). A newer
        request replaces one that Revit has not started yet."""
        self.bridge.action = action
        self.busy = True
        self.set_status(message)
        try:
            result = self.event.Raise()
        except Exception as error:
            self.busy = False
            self.set_status(u"Revit refused the request: {}".format(error))
            return
        if result not in (UI.ExternalEventRequest.Accepted,
                          UI.ExternalEventRequest.Pending):
            self.busy = False
            self.set_status(u"Revit refused the request ({}). Close the "
                            u"window and start the tool again.".format(result))
            return
        self.wait_timer.Stop()
        self.wait_timer.Start()

    def on_wait_tick(self, sender, args):
        self.wait_timer.Stop()
        if self.busy:
            self.set_status(
                u"Waiting for Revit... finish or cancel any active command "
                u"in Revit, then move the mouse over the Revit view. "
                u"You can press the button again at any time.")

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
        order = {ST_MOVE: 0, ST_UNVERIFIED: 0, ST_HEIGHT: 1, ST_TAKEN: 2, ST_RADIUS: 3,
                 ST_OUTSIDE: 4, ST_PINNED: 5, ST_GROUP: 6, ST_ALIGNED: 7,
                 ST_NOCEIL: 8, ST_NESTED: 9}
        for item in sorted(items, key=lambda i: (order.get(i.status, 99),
                                                 -i.move_xy)):
            row = table.NewRow()
            applicable = item.status in (ST_MOVE, ST_HEIGHT)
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
        for status in (ST_MOVE, ST_UNVERIFIED, ST_HEIGHT, ST_ALIGNED, ST_RADIUS, ST_TAKEN,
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
        other = [n for n in notes
                 if not n.startswith(u"Sloped")
                 and not n.startswith(u"Grid pattern")]
        if other:
            lines.append(u"")
            lines.extend(u"Note: " + n for n in other[:3])
        if counts.get(ST_UNVERIFIED):
            lines.append(u"")
            lines.append(u"'Move?' = the ceiling grid could not be read, so "
                         u"those fixtures are NOT ticked. Open a ceiling plan "
                         u"showing the link and press Scan, or use 'Pick "
                         u"grid intersection' on that ceiling.")
        if not regions:
            lines.append(u"No ceilings found in the chosen link(s).")
        self.txtSummary.Text = u"\n".join(lines)

    def redraw(self, fit=False):
        self.preview.build(self.regions, self.items,
                           show_grid=bool(self.cbShowGrid.IsChecked),
                           show_ceilings=bool(self.cbShowCeil.IsChecked),
                           moves_only=bool(self.cbMovesOnly.IsChecked))
        guessed = [r for r in self.regions
                   if r.is_grid and r.fixtures
                   and (not r.verified or r.assumed)]
        self.bdGuess.Visibility = (Visibility.Visible if guessed
                                   else Visibility.Collapsed)
        if guessed:
            self.txtGuess.Text = (
                u"Blue grid on {} ceiling(s) is ASSUMED (set out from the middle "
                u"of the room) - the real grid could not be read. To make it "
                u"exact: in Revit move ONE light into a tile, click the "
                u"button below and click that light.".format(len(guessed)))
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
                if self.doc_key is not None:
                    self.stored_ids[:] = []     # ids of the other model
                    self.reference_ids = []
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
            if options.scope == "selection":
                self.update_picked_text()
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
            prompt = (u"Click a ceiling GRID INTERSECTION (zoom in so it "
                      u"snaps) - one per ceiling type / room. Esc when done.")
            added = []
            work_plane_set = False
            on_element = False      # fallback: click on the linked ceiling
            while True:
                try:
                    if on_element:
                        reference = uidoc.Selection.PickObject(
                            ObjectType.LinkedElement,
                            u"Click ON a grid intersection of the linked "
                            u"ceiling (zoom in close). Esc when done.")
                        point = reference.GlobalPoint
                    else:
                        point = uidoc.Selection.PickPoint(snaps, prompt)
                except OperationCanceledException:
                    break
                except Exception:
                    # No work plane in this ceiling plan: give it one, or
                    # pick on the linked ceiling element instead.
                    if not work_plane_set:
                        work_plane_set = True
                        if ensure_work_plane(uidoc.Document, view):
                            continue
                    if on_element:
                        raise
                    on_element = True
                    continue
                if point is None:
                    continue
                self.picks.append((point.X, point.Y, point.Z))
                added.append((point.X, point.Y, point.Z))
            if not added:
                self.set_status("Pick cancelled - no grid point added.")
                return
            self.doc_key = self.document_key(uidoc.Document)
            self.update_picks_text()
            self.scan_action(self.ticked_ids() or None, None)(uiapp)
            # Say where every click landed.
            lines = []
            for pick in added:
                hit = pick_region(self.regions, pick)
                if hit is not None:
                    lines.append(u"- on {}".format(hit.label()))
                else:
                    lines.append(u"- NOT on a grid ceiling of the chosen "
                                 u"link (ignored)")
            self.set_status(u"{} grid point(s) picked: {}".format(
                len(added), u"; ".join(lines)))
            if any(u"NOT on" in line for line in lines):
                forms.alert(u"Picked grid points:\n" + u"\n".join(lines)
                            + u"\n\nClick inside a ceiling that has a grid "
                            u"pattern, in a ceiling plan of this model.",
                            title=TITLE)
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

    def on_pick_fixtures(self, sender, args):
        def action(uiapp):
            uidoc = uiapp.ActiveUIDocument
            try:
                references = uidoc.Selection.PickObjects(
                    ObjectType.Element, FixturePickFilter(),
                    "Select the light fixtures (window-select allowed), "
                    "then press Finish")
            except OperationCanceledException:
                self.set_status("Fixture pick cancelled.")
                return
            self.stored_ids[:] = [element_id_value(r.ElementId)
                                  for r in references]
            self.doc_key = self.document_key(uidoc.Document)
            self.select_tag(self.cbScope, "selection")
            self.update_picked_text()
            self.scan_action(None, u"{} fixture(s) picked - preview "
                             u"updated.".format(len(self.stored_ids)))(uiapp)
        self.run(action, "Select the fixtures in Revit, then press Finish...")

    def update_picked_text(self):
        if self.stored_ids:
            self.txtPicked.Text = (u"{} fixture(s) remembered for 'Selected / "
                                   u"picked fixtures'.".format(
                                       len(self.stored_ids)))

    def remember_links(self, links):
        self.link_names = dict((element_id_value(link.Id), link_name(link))
                               for link in links)

    def on_reference(self, sender, args):
        def action(uiapp):
            uidoc = uiapp.ActiveUIDocument
            added = []
            while True:
                try:
                    reference = uidoc.Selection.PickObject(
                        ObjectType.Element, FixturePickFilter(),
                        u"Click a light that already sits exactly in a "
                        u"ceiling tile (one per ceiling type / room). "
                        u"Esc when done.")
                except OperationCanceledException:
                    break
                value = element_id_value(reference.ElementId)
                if value not in self.reference_ids:
                    self.reference_ids.append(value)
                    added.append(value)
            if not added:
                self.set_status("No reference light picked.")
                return
            self.doc_key = self.document_key(uidoc.Document)
            self.update_picks_text()
            self.scan_action(None, None)(uiapp)
            used = [r for r in self.regions
                    if r.is_grid and SOURCE_REF in r.origin_source]
            self.set_status(u"{} reference light(s) set - {} ceiling(s) now "
                            u"use the grid of a reference light (incl. same "
                            u"type). Check the preview, then Align.".format(
                                len(added), len(used)))
        self.run(action, u"Click the correctly placed light in Revit "
                         u"(Esc when done)...")

    def on_clear_picks(self, sender, args):
        self.picks = []
        self.reference_ids = []
        self.update_picks_text()
        self.set_status("Reference lights and grid corners cleared - press "
                        "Scan to update.")

    def update_picks_text(self):
        self.txtReference.Text = (
            u"{} reference light(s) in use: #{}".format(
                len(self.reference_ids),
                u", #".join(str(i) for i in self.reference_ids))
            if self.reference_ids else u"No reference light yet.")
        self.txtPicks.Text = (u"{} grid corner(s) clicked.".format(
            len(self.picks)) if self.picks else u"")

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
            row["Apply"] = bool(value) and row["Status"] in (ST_MOVE,
                                                             ST_HEIGHT)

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
            self.wait_timer.Stop()
        except Exception:
            pass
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

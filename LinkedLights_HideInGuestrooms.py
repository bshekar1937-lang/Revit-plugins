# -*- coding: utf-8 -*-
__title__ = "Hide Linked\nGuestroom Lights"
__doc__ = (
    "Hide linked light fixtures and lighting devices - also those inside "
    "model groups - that sit inside rooms whose Short Name parameter has "
    "any value. Fully automatic: every room with a Short Name is found by "
    "itself, and every parent AND dependent view of the ticked levels is "
    "opened and hidden in.\n"
    "Ctrl+Click: TEST - only select the items in the active view."
)

# =============================================================================
# HIDE LINKED GUESTROOM LIGHTS  -  automatic, room by room
# -----------------------------------------------------------------------------
# What it does
#   1. Finds EVERY room (and space) whose "Short Name" parameter has a value,
#      in the host model and in every loaded link (also links inside links).
#      Nothing to pick, nothing to type.
#   2. For each such room it takes the room's own OUTLINE (room boundary;
#      if Revit gives none: its bounding box; if none: Revit's own
#      IsPointInRoom check) and its HEIGHT (room level + room height).
#   3. Every Lighting Fixture and Lighting Device of every loaded link
#      (also model-group members) whose position is inside such a room
#      outline is hidden. Lights with a level must also be at the room's
#      height; lights WITHOUT a level count by plan position only.
#      When ALL the lighting of a model group is inside such rooms, the
#      whole group is hidden as well.
#      Lights that the view SHOWS are matched to the guestrooms of the
#      view's floor by PLAN position only - the light's own level does not
#      matter (a light on "Level 08" of the lighting model that shows in
#      the Level 09 view is hidden there).
#      ONLY lights that are really SHOWN in the view are selected (Revit
#      lists the linked elements visible in a view): Revit's Hide command
#      does nothing when the selection holds elements the view does not
#      show, e.g. the same guestroom's lights on the floors above / below.
#   4. You tick the LEVELS once (the active view's level and the same floor
#      of the other towers are ticked already). The views used are the
#      PARENT views of the same series as the active view, for all towers,
#      PLUS all their DEPENDENT views. In each view only the rooms inside
#      the view's VIEW RANGE (height) and crop region are used - so the
#      floor is found from the real heights, whatever the levels are called.
#   5. The script opens each view, selects the items and runs Revit's
#      "Hide in View > Elements", then the next view, then returns to the
#      view you started in. Leave Revit alone until "Finished" appears.
#
#   CTRL+CLICK = TEST: active view only, the items are SELECTED, not hidden.
#
#   Why it opens every view
#     The Revit API cannot hide linked elements directly. The only way is
#     to select them and run Revit's "Hide in View > Elements", which works
#     in the ACTIVE view only, and Revit switches views only between
#     commands. So the views are processed one after the other from Revit's
#     Idling event.
#
# Does NOT modify the linked files. The hide is a normal view-level hide:
# undo with "Reveal Hidden Elements".
#
# Revit versions: 2024, 2025, 2026, 2027 (pyRevit, IronPython engine).
# =============================================================================

# keep the IronPython engine alive after the script ends: the views are
# processed from Revit's Idling event
__persistentengine__ = True

import math
import re

from pyrevit import forms, script

from Autodesk.Revit.DB import (
    BuiltInCategory,
    BuiltInParameter,
    ElementId,
    ElementMulticategoryFilter,
    FilteredElementCollector,
    Group,
    Level,
    LocationPoint,
    PlanViewPlane,
    Reference,
    RevitLinkInstance,
    SpatialElement,
    SpatialElementBoundaryLocation,
    SpatialElementBoundaryOptions,
    StorageType,
    View,
    ViewType,
    XYZ,
)
from Autodesk.Revit.UI import PostableCommand, RevitCommandId
from Autodesk.Revit.UI.Events import IdlingEventArgs
from System import DateTime, EventHandler, AppDomain
from System.Collections.Generic import List

uiapp = __revit__  # noqa: F821  (pyRevit global)
uidoc = uiapp.ActiveUIDocument
doc = uidoc.Document
output = script.get_output()

try:
    # Ctrl+Click: TEST mode - only SELECT the items in the active view
    SELECT_ONLY = __forceddebugmode__  # noqa: F821  (pyRevit global)
except NameError:
    SELECT_ONLY = False

VERSION = "v21 (2026-12-12)"

# Room parameter(s) holding the short name. Any room where one of these has
# a value is treated as a guestroom - no values need to be typed in.
ROOM_SHORT_NAME_PARAMS = ["Short Name"]

# Categories collected from the links.
LIGHTING_CATEGORIES = (BuiltInCategory.OST_LightingFixtures,
                       BuiltInCategory.OST_LightingDevices)

# Small height differences between models / rooms (feet).
LEVEL_TOLERANCE = 1.0

PLAN_TYPES = (ViewType.FloorPlan, ViewType.CeilingPlan,
              ViewType.EngineeringPlan, ViewType.AreaPlan)


# -----------------------------------------------------------------------------
# helpers
# -----------------------------------------------------------------------------
def element_id_value(eid):
    try:
        return eid.Value          # Revit 2024+
    except AttributeError:
        return eid.IntegerValue   # older


def param_text(p):
    if p is None or not p.HasValue:
        return ""
    if p.StorageType == StorageType.String:
        return (p.AsString() or "").strip()
    return (p.AsValueString() or "").strip()


def room_name(room):
    p = room.get_Parameter(BuiltInParameter.ROOM_NAME)
    return param_text(p) or (room.Name or "")


def room_number(room):
    return param_text(room.get_Parameter(BuiltInParameter.ROOM_NUMBER))


def room_short_name(room):
    """Value of the room's short-name parameter: the exact names in
    ROOM_SHORT_NAME_PARAMS first, then any parameter whose name ENDS with
    'Short Name' (e.g. 'Unit Short Name', 'Short_Name', 'ShortName').
    Others such as 'Floor Short value with project number' are ignored."""
    if not isinstance(room, SpatialElement):
        return ""
    for name in ROOM_SHORT_NAME_PARAMS:
        val = param_text(room.LookupParameter(name))
        if val:
            return val
    for p in room.Parameters:
        try:
            pname = p.Definition.Name
        except Exception:
            continue
        key = pname.upper().replace(" ", "").replace("_", "")
        if key.endswith("SHORTNAME"):
            val = param_text(p)
            if val:
                return val
    return ""


def element_point(elem):
    loc = elem.Location
    if isinstance(loc, LocationPoint):
        return loc.Point
    bb = elem.get_BoundingBox(None)
    if bb is not None:
        return (bb.Min + bb.Max) * 0.5
    return None


def lighting_filter():
    cats = List[BuiltInCategory]()
    for c in LIGHTING_CATEGORIES:
        cats.Add(c)
    return ElementMulticategoryFilter(cats)


def top_group(elem, link_doc):
    """Outermost model group the element belongs to (or None)."""
    grp = None
    gid = elem.GroupId
    while gid is not None and gid != ElementId.InvalidElementId:
        g = link_doc.GetElement(gid)
        if not isinstance(g, Group):
            break
        grp = g
        gid = g.GroupId
    return grp


LEVEL_PARAMS = (BuiltInParameter.FAMILY_LEVEL_PARAM,
                BuiltInParameter.INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM,
                BuiltInParameter.SCHEDULE_LEVEL_PARAM,
                BuiltInParameter.INSTANCE_REFERENCE_LEVEL_PARAM)


def own_level(elem, link_doc):
    lid = elem.LevelId
    if lid is None or lid == ElementId.InvalidElementId:
        lid = None
        for bip in LEVEL_PARAMS:
            try:
                p = elem.get_Parameter(bip)
            except Exception:
                p = None
            if p is not None and p.StorageType == StorageType.ElementId:
                v = p.AsElementId()
                if v is not None and v != ElementId.InvalidElementId:
                    lid = v
                    break
    if lid is None:
        return None
    lvl = link_doc.GetElement(lid)
    return lvl if isinstance(lvl, Level) else None


def item_level(elem, link_doc, grp):
    """Element's level; group members without one use the group's level."""
    lvl = own_level(elem, link_doc)
    if lvl is None and grp is not None:
        lvl = own_level(grp, link_doc)
    return lvl


def floor_key(name):
    """Floor of a level NAME: ('L', n) for L05 / LEVEL 05 / T2-L05 /
    FLOOR 5, ('B', n) for B1 / BASEMENT 1, ('L', 0) for GROUND / GF,
    ('M', n) for a mezzanine; None when the name has no floor number."""
    if not name:
        return None
    up = name.upper()
    mezz = "MEZZ" in up
    m = re.search(r"(?:\bLEVEL|\bLVL|\bFLOOR|\bFL|\bL)\s*-?\s*(\d+)", up)
    if m:
        return ("M" if mezz else "L", int(m.group(1)))
    m = re.search(r"(?:\bBASEMENT|\bB)\s*-?\s*(\d+)", up)
    if m:
        return ("B", int(m.group(1)))
    if "GROUND" in up or re.search(r"\bGF\b", up):
        return ("L", 0)
    nums = re.findall(r"\d+", up)
    if nums:
        return ("M" if mezz else "L", int(nums[-1]))
    return None



# -----------------------------------------------------------------------------
# views
# -----------------------------------------------------------------------------
class LevelItem(forms.TemplateListItem):
    """A host level and the views (parents + dependents) used on it."""
    @property
    def name(self):
        lvl, views = self.item
        parents = [v for v in views if not is_dependent(v)]
        n_dep = len(views) - len(parents)
        text = "  |  ".join(v.Name for v in parents)
        if n_dep:
            text += "   (+{} dependent view{})".format(
                n_dep, "s" if n_dep > 1 else "")
        return "{}   ->   {}".format(lvl.Name, text)


def series_key(v):
    """View name without its level AND tower code, so all floors of all
    towers of one drawing series give the same key:
    'HOTEL AND BRANDED RESIDENCE C1 - ... LAYOUT - LEVEL 09' and
    'HOTEL AND BRANDED RESIDENCE D1 - ... LAYOUT - L05' ->
    'HOTEL AND BRANDED RESIDENCE ~ - ... LAYOUT - #'."""
    name = v.Name.upper()
    if v.GenLevel is not None:
        name = name.replace(v.GenLevel.Name.upper(), "#")
    # level words: LEVEL 09, L09, FLOOR 9, B1, BASEMENT 1, GROUND, GF
    name = re.sub(r"(?:\bLEVEL|\bLVL|\bFLOOR|\bFL|\bL|\bBASEMENT|\bB)"
                  r"\s*-?\s*\d+", "#", name)
    name = re.sub(r"\bGROUND(\s+FLOOR)?\b|\bGF\b", "#", name)
    # tower / block codes: A1, C1, D1, T2 ...
    name = re.sub(r"\b[A-Z]\d{1,2}\b", "~", name)
    return " ".join(name.split())


def primary_view(v):
    """The parent view of a dependent view, else the view itself."""
    try:
        pid = v.GetPrimaryViewId()
    except Exception:
        return v
    if pid is None or pid == ElementId.InvalidElementId:
        return v
    parent = doc.GetElement(pid)
    return parent if isinstance(parent, View) else v


def is_dependent(v):
    return primary_view(v).Id != v.Id


def dependents_of(v):
    out = []
    try:
        ids = v.GetDependentViewIds()
    except Exception:
        ids = []
    for vid in ids:
        dv = doc.GetElement(vid)
        if isinstance(dv, View) and not dv.IsTemplate:
            out.append(dv)
    out.sort(key=lambda x: x.Name)
    return out


def parents_like_active():
    """PARENT plan views of the same series as the active view, any level:
    same name apart from the level name, else the same view template."""
    active = primary_view(doc.ActiveView)
    vtype = active.ViewType if active.ViewType in PLAN_TYPES \
        else ViewType.FloorPlan
    plans = [v for v in FilteredElementCollector(doc).OfClass(View)
             if not v.IsTemplate and v.ViewType == vtype
             and v.GenLevel is not None and not is_dependent(v)]
    if active.ViewType in PLAN_TYPES and active.GenLevel is not None:
        # same series name (any tower, any level) OR same view template
        key = series_key(active)
        tid = active.ViewTemplateId
        has_tid = tid is not None and tid != ElementId.InvalidElementId
        same = [v for v in plans if series_key(v) == key or
                (has_tid and v.ViewTemplateId == tid)]
        if len(same) > 1:
            return same
    return plans


def pick_views():
    """Tick levels; returns the parent + dependent views of those levels."""
    active = primary_view(doc.ActiveView)
    by_level = {}
    for v in parents_like_active():
        by_level.setdefault(element_id_value(v.GenLevel.Id),
                            (v.GenLevel, []))[1].append(v)
    if not by_level:
        forms.alert("No plan views found.", exitscript=True)
    entries = []
    for lvl, parents in sorted(by_level.values(),
                               key=lambda e: e[0].ProjectElevation):
        views = []
        for pv in sorted(parents, key=lambda x: x.Name):
            views.append(pv)
            views.extend(dependents_of(pv))
        entries.append((lvl, views))
    act_lvl = active.GenLevel if active.GenLevel is not None else None
    act_key = floor_key(act_lvl.Name) if act_lvl is not None else None

    def tick(lvl):
        """Active view's level, and the same floor of the other tower(s)."""
        if act_lvl is None:
            return False
        if lvl.Id == act_lvl.Id:
            return True
        return act_key is not None and floor_key(lvl.Name) == act_key

    picked = forms.SelectFromList.show(
        [LevelItem(e, checked=tick(e[0])) for e in entries],
        title="Levels to hide in - all towers (parent + dependent views)",
        multiselect=True, button_name="Start")
    if not picked:
        script.exit()
    picked = [c.item if isinstance(c, LevelItem) else c for c in picked]
    return [v for _lvl, vs in picked for v in vs]


def in_crop(view, pt, margin=3.0):
    """True when the point is inside the view's active crop box (plan)."""
    if pt is None:
        return True
    try:
        if not view.CropBoxActive:
            return True
        cb = view.CropBox
        q = cb.Transform.Inverse.OfPoint(pt)
        return (cb.Min.X - margin <= q.X <= cb.Max.X + margin and
                cb.Min.Y - margin <= q.Y <= cb.Max.Y + margin)
    except Exception:
        return True


# -----------------------------------------------------------------------------
# rooms with a Short Name - outline + height of each, in HOST coordinates
# -----------------------------------------------------------------------------
BOUNDARY_LOCATIONS = ("Finish", "Center", "CoreBoundary", "CoreCenter")


class RoomShape(object):
    """Plan outline (host coordinates) and height range of one room.
    Outline: room boundary (every boundary location is tried), else the
    room's bounding box, else a square around the room point checked with
    Revit's IsPointInRoom."""

    def __init__(self, rm, tf, label):
        self.rm = rm
        self.tf = tf                       # room model -> host (None: host)
        self.inv = tf.Inverse if tf is not None else None
        self.label = label
        self.api_check = False
        self.method = None
        loops = []
        for name in BOUNDARY_LOCATIONS:
            loops = self._boundary(name)
            if loops:
                self.method = "boundary"
                break
        if not loops:
            bb = rm.get_BoundingBox(None)
            if bb is not None:
                loops = [[(bb.Min.X, bb.Min.Y), (bb.Max.X, bb.Min.Y),
                          (bb.Max.X, bb.Max.Y), (bb.Min.X, bb.Max.Y)]]
                self.method = "bounding box"
        if not loops:
            loc = rm.Location
            area = getattr(rm, "Area", 0.0) or 0.0
            if isinstance(loc, LocationPoint) and area > 0:
                c = loc.Point
                r = math.sqrt(area) * 1.5
                loops = [[(c.X - r, c.Y - r), (c.X + r, c.Y - r),
                          (c.X + r, c.Y + r), (c.X - r, c.Y + r)]]
                self.api_check = True
                self.method = "IsPointInRoom"
        self.loops = [[self._host_xy(x, y) for x, y in pts] for pts in loops]
        if self.loops:
            xs = [q[0] for pts in self.loops for q in pts]
            ys = [q[1] for pts in self.loops for q in pts]
            self.ext = (min(xs), min(ys), max(xs), max(ys))
        else:
            self.ext = None
        # height (base in the room's model, range in host feet)
        self.base = self._base()
        try:
            height = rm.UnboundedHeight
        except Exception:
            height = 0.0
        if not height or height <= 0:
            height = 10.0
        hb = self._host_z(self.base)
        self.zbase = hb
        self.zmin = hb - LEVEL_TOLERANCE
        self.zmax = hb + height + LEVEL_TOLERANCE * 3

    def _boundary(self, name):
        loops = []
        try:
            opts = SpatialElementBoundaryOptions()
            opts.SpatialElementBoundaryLocation = getattr(
                SpatialElementBoundaryLocation, name)
            for loop in self.rm.GetBoundarySegments(opts):
                pts = []
                for seg in loop:
                    for q in seg.GetCurve().Tessellate():
                        pts.append((q.X, q.Y))
                if len(pts) >= 3:
                    loops.append(pts)
        except Exception:
            return []
        return loops

    def _base(self):
        lvl = self.rm.Document.GetElement(self.rm.LevelId)
        if isinstance(lvl, Level):
            off = 0.0
            try:
                p = self.rm.get_Parameter(BuiltInParameter.ROOM_LOWER_OFFSET)
                if p is not None and p.HasValue:
                    off = p.AsDouble()
            except Exception:
                pass
            return lvl.ProjectElevation + off
        loc = self.rm.Location
        if isinstance(loc, LocationPoint):
            return loc.Point.Z
        return 0.0

    def _host_xy(self, x, y):
        if self.tf is None:
            return (x, y)
        p = self.tf.OfPoint(XYZ(x, y, 0.0))
        return (p.X, p.Y)

    def _host_z(self, z):
        if self.tf is None:
            return z
        return self.tf.OfPoint(XYZ(0.0, 0.0, z)).Z

    def contains_xy(self, hp):
        """Host point inside the room outline in PLAN."""
        e = self.ext
        if e is None or not (e[0] <= hp.X <= e[2] and e[1] <= hp.Y <= e[3]):
            return False
        if self.api_check:
            p = self.inv.OfPoint(hp) if self.inv is not None else hp
            for dz in (1.0, 4.0, 8.0):
                try:
                    if self.rm.IsPointInRoom(XYZ(p.X, p.Y, self.base + dz)):
                        return True
                except Exception:
                    return False
            return False
        inside = False
        for pts in self.loops:
            n = len(pts)
            for k in range(n):
                x1, y1 = pts[k]
                x2, y2 = pts[(k + 1) % n]
                if (y1 > hp.Y) != (y2 > hp.Y):
                    xc = x1 + (hp.Y - y1) * (x2 - x1) / (y2 - y1)
                    if xc > hp.X:
                        inside = not inside
        return inside

    def height_ok(self, hp):
        return self.zmin <= hp.Z <= self.zmax


ROOM_STATS = {"models": [], "short": 0, "no_outline": 0, "methods": {}}


def collect_rooms():
    """RoomShape of every placed room / space with a Short Name in the host
    and every loaded link, including links nested inside links."""
    shapes = []
    seen = set()

    def add_doc(sdoc, tf, label):
        n = 0
        for cat in (BuiltInCategory.OST_Rooms, BuiltInCategory.OST_MEPSpaces):
            for rm in (FilteredElementCollector(sdoc).OfCategory(cat)
                       .WhereElementIsNotElementType()):
                try:
                    if rm.Area <= 0:
                        continue          # not placed / not enclosed
                except Exception:
                    continue
                if not room_short_name(rm):
                    continue
                n += 1
                sh = RoomShape(rm, tf, label)
                if sh.ext is None:
                    ROOM_STATS["no_outline"] += 1
                    continue
                ROOM_STATS["methods"][sh.method] = \
                    ROOM_STATS["methods"].get(sh.method, 0) + 1
                shapes.append(sh)
        ROOM_STATS["models"].append("{} ({})".format(label, n))
        ROOM_STATS["short"] += n

    def add_links(parent_doc, parent_tf, depth):
        for li in FilteredElementCollector(parent_doc) \
                .OfClass(RevitLinkInstance):
            ldoc = li.GetLinkDocument()
            if ldoc is None:
                continue
            tf = li.GetTotalTransform()
            if parent_tf is not None:
                tf = parent_tf.Multiply(tf)
            o = tf.Origin
            key = (ldoc.Title, round(o.X, 2), round(o.Y, 2), round(o.Z, 2))
            if key in seen:
                continue
            seen.add(key)
            add_doc(ldoc, tf, ldoc.Title if depth == 0 else
                    "{} (in {})".format(ldoc.Title, parent_doc.Title))
            if depth < 2:
                add_links(ldoc, tf, depth + 1)

    with forms.ProgressBar(title="Reading rooms with a Short Name...") as pb:
        pb.update_progress(0, 1)
        add_doc(doc, None, "Host")
        add_links(doc, None, 0)
    return shapes


# -----------------------------------------------------------------------------
# lighting of every loaded link - read once
# -----------------------------------------------------------------------------
GROUP_TOTAL = {}       # (link id, group id) -> lighting items in the group


def collect_lights():
    out = []
    for link in FilteredElementCollector(doc).OfClass(RevitLinkInstance):
        ldoc = link.GetLinkDocument()
        if ldoc is None:
            continue
        tf = link.GetTotalTransform()
        for el in (FilteredElementCollector(ldoc)
                   .WherePasses(lighting_filter())
                   .WhereElementIsNotElementType()):
            grp = top_group(el, ldoc)
            if grp is not None:
                gk = (element_id_value(link.Id), element_id_value(grp.Id))
                GROUP_TOTAL[gk] = GROUP_TOTAL.get(gk, 0) + 1
            pt = element_point(el)
            if pt is None:
                continue
            out.append({"link": link, "ldoc": ldoc, "el": el, "grp": grp,
                        "hpt": tf.OfPoint(pt),
                        "has_level": item_level(el, ldoc, grp) is not None})
    return out


# -----------------------------------------------------------------------------
# which rooms belong to a view: by HEIGHT (view range), not by level names
# -----------------------------------------------------------------------------
def view_z_range(view):
    """(bottom, top) host feet of the view's view range, None for views
    without one (3D, sections: every room)."""
    gl = view.GenLevel
    if gl is None:
        return None
    lz = gl.ProjectElevation
    bottom, top = lz - LEVEL_TOLERANCE, lz + 15.0
    try:
        vr = view.GetViewRange()
    except Exception:
        return bottom, top
    zs = []
    for plane in (PlanViewPlane.TopClipPlane, PlanViewPlane.CutPlane,
                  PlanViewPlane.BottomClipPlane,
                  PlanViewPlane.ViewDepthPlane):
        try:
            lvl = doc.GetElement(vr.GetLevelId(plane))
            if isinstance(lvl, Level):
                zs.append(lvl.ProjectElevation + vr.GetOffset(plane))
        except Exception:
            pass
    if zs:
        bottom = min(bottom, min(zs) - LEVEL_TOLERANCE)
        top = max(zs)
        if top < lz + 6.0:
            top = lz + 15.0          # top not usable: one storey
    return bottom, top


def rooms_for_view(shapes, zr):
    """Rooms whose floor lies inside the view range."""
    if zr is None:
        return list(shapes)
    bottom, top = zr
    return [sh for sh in shapes if bottom <= sh.zbase < top - LEVEL_TOLERANCE]


CELL = 10.0     # feet


def cell(v):
    return int(math.floor(v / CELL))


def room_grid(rooms):
    grid = {}
    for sh in rooms:
        e = sh.ext
        for i in range(cell(e[0]), cell(e[2]) + 1):
            for j in range(cell(e[1]), cell(e[3]) + 1):
                grid.setdefault((i, j), []).append(sh)
    return grid


def room_of(grid, it):
    """The short-name room the light is in (or None)."""
    hp = it["hpt"]
    xy_hit = None
    for sh in grid.get((cell(hp.X), cell(hp.Y)), ()):
        if not sh.contains_xy(hp):
            continue
        if sh.height_ok(hp):
            return sh
        if xy_hit is None:
            xy_hit = sh
    # lights without a level: their height is not reliable - plan only
    if xy_hit is not None and not it["has_level"]:
        return xy_hit
    return None


def room_of_xy(grid, it):
    """Short-name room containing the light in PLAN - level and height of
    the light ignored (used for lights the view really shows: e.g. a light
    on Level 08 of the lighting model that shows in the Level 09 view)."""
    hp = it["hpt"]
    for sh in grid.get((cell(hp.X), cell(hp.Y)), ()):
        if sh.contains_xy(hp):
            return sh
    return None


ALL_GRID = []      # grid of every short-name room (any floor), built once


ITEM_COLUMNS = ["Link", "Category", "Element Id", "Family", "Model Group",
                "Room in", "Room No", "Room Name", "Short Name"]


def visible_light_ids(view, lights):
    """{link id: set of lighting element ids SHOWN in the view} - Revit 2024+
    can list the linked elements visible in a host view. None if not
    available (then crop + view range are used instead)."""
    links = {}
    for it in lights:
        links[element_id_value(it["link"].Id)] = it["link"]
    out = {}
    for lk, link in links.items():
        try:
            col = FilteredElementCollector(doc, view.Id, link.Id)
        except Exception:
            return None
        try:
            out[lk] = set(element_id_value(e.Id) for e in
                          col.WherePasses(lighting_filter())
                          .WhereElementIsNotElementType())
        except Exception:
            return None
    return out


def items_for_view(view, shapes, lights):
    """[(Reference, row, host point)] to hide in the view, and stats.
    ONLY items that are really shown in the view are taken: Revit's Hide
    command does nothing when the selection holds elements the view does
    not show (e.g. the same guestroom's lights on other floors)."""
    zr = view_z_range(view)
    rooms = rooms_for_view(shapes, zr)
    grid = room_grid(rooms)
    visible = visible_light_ids(view, lights)
    result = []
    per_room = {}
    group_hit = {}
    shown = 0
    for it in lights:
        if visible is not None:
            ids = visible.get(element_id_value(it["link"].Id), ())
            if element_id_value(it["el"].Id) not in ids:
                continue
        else:
            if not in_crop(view, it["hpt"]):
                continue
            if zr is not None and not (zr[0] - LEVEL_TOLERANCE <=
                                       it["hpt"].Z <= zr[1] + 5.0):
                continue
        shown += 1
        if visible is not None:
            # shown in this view: the guestrooms of the view's floor by
            # plan position, whatever level the light itself is on
            sh = room_of_xy(grid, it)
            if sh is None:
                if not ALL_GRID:
                    ALL_GRID.append(room_grid(shapes))
                sh = room_of(ALL_GRID[0], it)
        else:
            sh = room_of(grid, it)
        if sh is None:
            continue
        el, link, grp = it["el"], it["link"], it["grp"]
        per_room[id(sh)] = per_room.get(id(sh), 0) + 1
        sym = getattr(el, "Symbol", None)
        row = [it["ldoc"].Title,
               el.Category.Name if el.Category is not None else "",
               str(element_id_value(el.Id)),
               sym.Family.Name if sym is not None else "",
               grp.Name if grp is not None else "",
               sh.label, room_number(sh.rm), room_name(sh.rm),
               room_short_name(sh.rm)]
        result.append((Reference(el).CreateLinkReference(link), row,
                       it["hpt"]))
        if grp is not None:
            gk = (element_id_value(link.Id), element_id_value(grp.Id))
            group_hit.setdefault(gk, [link, grp, 0, it["hpt"]])[2] += 1
    groups = 0
    for gk, (link, grp, n, gpt) in group_hit.items():
        if visible is not None and n == GROUP_TOTAL.get(gk, 0):
            groups += 1
            result.append((Reference(grp).CreateLinkReference(link),
                           ["", "Model Group", str(element_id_value(grp.Id)),
                            grp.Name, grp.Name, "", "", "",
                            "(all its lights)"], gpt))
    stats = {"shown": shown if visible is not None else
             "{} (crop/height)".format(shown),
             "rooms": len(rooms), "rooms_with_lights": len(per_room),
             "lights": len(result) - groups, "groups": groups}
    return result, stats


def print_room_summary(shapes, lights):
    output.print_md(
        "Rooms with a Short Name: **{}** ({}) | without any outline (cannot "
        "be used): {} | outline from: {} | linked lighting items: **{}**"
        .format(ROOM_STATS["short"], ", ".join(ROOM_STATS["models"]),
                ROOM_STATS["no_outline"],
                ", ".join("{} {}".format(k, v) for k, v in
                          sorted(ROOM_STATS["methods"].items())) or "-",
                len(lights)))


def print_stats(label, stats):
    output.print_md(
        "**{}**: linked lights shown in the view {shown} | guestrooms in "
        "the view range {rooms} | guestrooms with "
        "lights {rooms_with_lights} | lights to hide **{lights}** | whole "
        "groups {groups}".format(label, **stats))


# -----------------------------------------------------------------------------
# view-by-view runner (Idling event)
# -----------------------------------------------------------------------------
RUN_KEY = "HideLinkedGuestroomLights.running"


def log(msg):
    try:
        output.print_md("{}  {}".format(DateTime.Now.ToString("HH:mm:ss"),
                                         msg))
    except Exception:
        pass


class Runner(object):
    """open view -> select -> Hide in View -> wait -> next view ... -> home.
    Waits are measured in seconds, not in Idling ticks."""
    OPEN_TIMEOUT = 90.0      # s to wait for a view to open
    REREQUEST = 10.0         # s before asking again for the view
    HIDE_WAIT = 15.0         # s max for the posted Hide to run

    def __init__(self, jobs, home):
        self.jobs = jobs      # [(view, List[Reference])]
        self.home = home
        self.i = 0
        self.state = "open"
        self.t0 = DateTime.Now
        self.asked = None
        self.done = []
        self.handler = EventHandler[IdlingEventArgs](self.on_idling)

    def start(self):
        AppDomain.CurrentDomain.SetData(RUN_KEY, DateTime.Now.Ticks)
        uiapp.Idling += self.handler
        log("Started - {} views to do. Leave Revit alone until "
            "**Finished**.".format(len(self.jobs)))

    def stop(self, app, msg):
        try:
            app.Idling -= self.handler
        except Exception:
            pass
        AppDomain.CurrentDomain.SetData(RUN_KEY, None)
        log(msg)
        for line in self.done:
            log("- " + line)

    def secs(self):
        return (DateTime.Now - self.t0).TotalSeconds

    def set_state(self, state):
        self.state = state
        self.t0 = DateTime.Now
        self.asked = None

    def open_view(self, ui, view):
        """True once the view is active; asks for it otherwise."""
        if ui.ActiveView.Id == view.Id:
            return True
        if self.asked is None or \
                (DateTime.Now - self.asked).TotalSeconds > self.REREQUEST:
            try:
                ui.ActiveView = view
            except Exception:
                ui.RequestViewChange(view)
            self.asked = DateTime.Now
        return ui.ActiveView.Id == view.Id

    def keep_going(self, args):
        """Ask for the next Idling call right away - except in the first 2 s
        after a view was requested, so Revit has time to switch views."""
        if self.asked is None or \
                (DateTime.Now - self.asked).TotalSeconds > 2.0:
            args.SetRaiseWithoutDelay()

    def on_idling(self, sender, args):
        app = sender
        try:
            ui = app.ActiveUIDocument
            if ui is None or not ui.Document.Equals(doc):
                self.stop(app, "Stopped: another model became active.")
                return

            if self.state == "home":
                if self.open_view(ui, self.home) or \
                        self.secs() > self.OPEN_TIMEOUT:
                    self.stop(app, "**Finished.**")
                else:
                    self.keep_going(args)
                return

            if self.i >= len(self.jobs):
                self.set_state("home")
                args.SetRaiseWithoutDelay()
                return

            view, refs = self.jobs[self.i]

            if self.state == "open":
                if self.open_view(ui, view):
                    self.set_state("hide")
                    args.SetRaiseWithoutDelay()
                elif self.secs() > self.OPEN_TIMEOUT:
                    self.done.append("{}: SKIPPED (view did not open)"
                                     .format(view.Name))
                    self.i += 1
                    self.set_state("open")
                else:
                    self.keep_going(args)
                return

            if self.state == "hide":
                ui.Selection.SetReferences(refs)
                try:
                    n = ui.Selection.GetReferences().Count
                except Exception:
                    n = refs.Count
                if app.CanPostCommand(hide_cmd):
                    app.PostCommand(hide_cmd)
                    self.done.append("{}: {} items hidden".format(view.Name,
                                                                 n))
                    log("{}: hiding {} items".format(view.Name, n))
                else:
                    self.done.append("{}: SKIPPED (Hide command not "
                                     "available)".format(view.Name))
                self.set_state("wait")
                args.SetRaiseWithoutDelay()
                return

            if self.state == "wait":
                # the posted Hide has run once the selection is empty
                try:
                    busy = ui.Selection.GetReferences().Count > 0
                except Exception:
                    busy = False
                if self.secs() < 0.5 or (busy and
                                         self.secs() < self.HIDE_WAIT):
                    args.SetRaiseWithoutDelay()
                    return
                self.i += 1
                self.set_state("open")
                args.SetRaiseWithoutDelay()
                return
        except Exception as err:
            self.stop(app, "Stopped with error: {}".format(err))


# -----------------------------------------------------------------------------
# main
# -----------------------------------------------------------------------------
hide_cmd = RevitCommandId.LookupPostableCommandId(PostableCommand.HideElements)
if hide_cmd is None:
    forms.alert("Revit's 'Hide in View > Elements' command is not "
                "available (needs Revit 2024+).", exitscript=True)

if SELECT_ONLY:
    # TEST mode: active view only, select without hiding
    output.print_md("*Hide Linked Guestroom Lights - {} - TEST (select "
                    "only)*".format(VERSION))
    shapes = collect_rooms()
    lights = collect_lights()
    print_room_summary(shapes, lights)
    items, stats = items_for_view(doc.ActiveView, shapes, lights)
    print_stats(doc.ActiveView.Name, stats)
    if not items:
        forms.alert("Nothing found in this view - see the output window.",
                    exitscript=True)
    output.print_table([it[1] for it in items], columns=ITEM_COLUMNS)
    test_refs = List[Reference]()
    for it in items:
        test_refs.Add(it[0])
    uidoc.Selection.SetReferences(test_refs)
    output.print_md("The items are now SELECTED (blue). Press **EH** to "
                    "hide them by hand.")
    script.exit()

# a run still going? (started less than 15 minutes ago)
running = AppDomain.CurrentDomain.GetData(RUN_KEY)
if running is not None and \
        (DateTime.Now.Ticks - running) < 15 * 60 * 10000000:
    if not forms.alert("A previous run is still busy. Start a new one "
                       "anyway?", yes=True, no=True):
        script.exit()

output.print_md("*Hide Linked Guestroom Lights - {}*".format(VERSION))
views = pick_views()
shapes = collect_rooms()
lights = collect_lights()
print_room_summary(shapes, lights)
if not shapes:
    forms.alert("No room with a value in 'Short Name' was found in the host "
                "or in any loaded link.", exitscript=True)

# each view on its own: only what that view (or dependent) really shows
jobs = []
summary = []
for v in views:
    items, stats = items_for_view(v, shapes, lights)
    print_stats(v.Name, stats)
    refs = List[Reference]()
    for it in items:
        refs.Add(it[0])
    summary.append([v.Name, "dependent" if is_dependent(v) else "parent",
                    str(refs.Count)])
    if refs.Count:
        jobs.append((v, refs))

output.print_table(summary, columns=["View", "Type", "Items to hide"])

if not jobs:
    forms.alert("Nothing to hide in the chosen views - see the output "
                "window.", exitscript=True)

Runner(jobs, doc.ActiveView).start()

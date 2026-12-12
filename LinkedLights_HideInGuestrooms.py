# -*- coding: utf-8 -*-
__title__ = "Hide Linked\nGuestroom Lights"
__doc__ = (
    "Hide linked light fixtures and lighting devices - also those inside "
    "model groups - that sit inside rooms whose Short Name parameter has "
    "any value. Fully automatic: tick the levels once and the script opens "
    "every parent AND dependent view of those levels and hides in each.\n"
    "PICK ROOMS: pick (or pre-select with Tab) linked rooms - every light "
    "and device inside them is hidden in the active view.\n"
    "Ctrl+Click: TEST - only select the items in the active view."
)

# =============================================================================
# HIDE LINKED GUESTROOM LIGHTS  -  fully automatic, all levels in one click
# -----------------------------------------------------------------------------
# Two modes (chosen when the script starts):
#
#   PICK ROOMS (this view) - the direct way
#     Pick the guestroom(s) in the linked architectural model (or select
#     them BEFORE starting: hover the room, press TAB until the room is
#     highlighted, click; Ctrl+Tab-click for more). Then choose:
#       - Only the room(s) I picked, or
#       - All rooms with a Short Name on the same level of that model.
#     Every Lighting Fixture / Lighting Device of ALL loaded links (also
#     model-group members) inside those rooms is hidden in the ACTIVE view.
#     The outline comes from the picked room itself (room boundary, else its
#     bounding box, else Revit's IsPointInRoom); the height from the room's
#     level and height. Lights without a level count by plan position only.
#     A table shows how many lights were found per room.
#
#   ALL LEVELS - automatic (all views), described below.
#
# What it does (ALL LEVELS mode)
#   1. You choose the linked model(s) that hold the lighting.
#   2. You tick the LEVELS. Next to each level the views that will be used
#      are shown: the PARENT views of the same series as the active view -
#      for ALL TOWERS (same name apart from the level and the tower code,
#      e.g. "HOTEL AND BRANDED RESIDENCE C1/D1 - ... LIGHTING LAYOUT -
#      LEVEL 09", or the same view template) PLUS all their DEPENDENT views.
#      The active view's level and the same floor of the other towers are
#      ticked by default.
#   3. The script then works through those views by itself: it opens each
#      view, selects the matching linked items and runs Revit's "Hide in
#      View > Elements", then goes on to the next view and finally returns
#      to the view you started in. Every step is written to the output
#      window. Leave Revit alone until "Finished" appears.
#
#   Which items are hidden in a view
#     - Every Lighting Fixture and Lighting Device of the chosen links,
#       INCLUDING the ones inside model groups (each member on its own; the
#       rest of the group, e.g. corridor lights, stays visible). When ALL the
#       lighting of a model group is in short-name rooms, the whole group is
#       hidden as well.
#     - It must be on the view's FLOOR. The floor is taken from the
#       ARCHITECTURAL LEVEL of the room the item sits in: the floor number
#       in the level name ("L05", "LEVEL 05", "T2-L05", "FLOOR 5" -> 5;
#       "B1"/"BASEMENT 1" are basements; "GROUND"/"GF" is 0) must equal the
#       floor number of the view's level. So with TWO TOWERS whose levels
#       differ in height by any amount, both towers' lights are hidden in
#       that floor's view. Without a number in the name: the item's own
#       level name, else by height (nearest floor of the view series,
#       looking above AND below). Group members without a level of their
#       own use their group's level.
#     - Items WITHOUT ANY LEVEL (no own level, no group level, work plane
#       "not associated"): their height is not used. The rooms that contain
#       them in PLAN are looked up, and in each view only the rooms on that
#       view's floor count - same region = hidden.
#     - Views with an active crop region only get the items inside it.
#     - It must sit in a room / space whose "Short Name" parameter has any
#       value (see ROOM_SHORT_NAME_PARAMS). Rooms are searched in the
#       item's own link, every other loaded link (architectural model) and
#       the host (rooms and spaces) by PLAN position: the item is inside the
#       room's outline, on the storey just below it. Phases and the room's
#       height do not matter.
#
#   CTRL+CLICK = TEST: active view only, the items are SELECTED, not hidden.
#
#   Why it opens every view
#     The Revit API cannot hide linked elements directly. The only way is
#     to select them and run Revit's "Hide in View > Elements", which works
#     in the ACTIVE view only, and Revit switches views only between
#     commands. So the views are processed one after the other from Revit's
#     Idling event (with time-based waits, so slow views are not skipped).
#
# Does NOT modify the linked files. The hide is a normal view-level hide:
# undo with "Reveal Hidden Elements".
#
# Revit versions: 2024, 2025, 2026, 2027 (pyRevit, IronPython engine).
#   Selecting linked elements uses Selection.SetReferences (Revit 2023+);
#   hiding linked elements in a view needs Revit 2024+.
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
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType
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

VERSION = "v18 (2026-12-12)"

# Room parameter(s) holding the short name. Any room where one of these has
# a value is treated as a guestroom - no values need to be typed in.
ROOM_SHORT_NAME_PARAMS = ["Short Name"]

# Categories collected from the links.
LIGHTING_CATEGORIES = (BuiltInCategory.OST_LightingFixtures,
                       BuiltInCategory.OST_LightingDevices)

# Small height differences between models / rooms (feet).
LEVEL_TOLERANCE = 1.0

# TWO TOWERS: each item's level is given to the NEAREST floor of the
# lighting view series, looking above and below (any offset up to half a
# storey). Levels closer together than this (mm) count as ONE floor.
SAME_FLOOR_GAP = 2000 / 304.8                 # feet
# Items without any level: their own height may be up to this far (mm)
# above the view's level (ceiling lights).
NO_LEVEL_RANGE = 4500 / 304.8                 # feet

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


# rooms met while searching - listed in the output when nothing matches
SEEN_ROOMS = {}


def remember_room(room, src):
    try:
        key = (room.Document.Title, element_id_value(room.Id))
    except Exception:
        return
    if key not in SEEN_ROOMS:
        SEEN_ROOMS[key] = (room, src)


def interesting_params(room):
    """'name = value' of the room's parameters that look like names/codes."""
    out = []
    for p in room.Parameters:
        try:
            pname = p.Definition.Name
        except Exception:
            continue
        up = pname.upper()
        if "NAME" in up or "SHORT" in up or "CODE" in up or "TYPE" in up:
            out.append("{} = {}".format(pname, param_text(p) or "(empty)"))
    return "; ".join(sorted(out))


def own_room(elem, link_doc):
    """Room of the element in its own model, for the element's phase.
    FamilyInstance.Room is an indexed property in IronPython (Room[phase])."""
    try:
        phase = link_doc.GetElement(elem.CreatedPhaseId)
        if phase is None:
            return None
        rm = elem.Room[phase]
    except Exception:
        return None
    return rm if isinstance(rm, SpatialElement) else None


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


# -----------------------------------------------------------------------------
# rooms - found by PLAN position on the right storey (no GetRoomAtPoint:
# that uses the model's last phase and the room's height, and missed the
# architectural rooms)
# -----------------------------------------------------------------------------
class RoomIndex(object):
    """Rooms and spaces of one model, bucketed on a plan grid."""
    CELL = 10.0          # feet
    STOREY_MAX = 25.0    # feet: an item belongs to rooms up to this far below

    def __init__(self, sdoc, inv_tf, label):
        self.doc = sdoc
        self.inv = inv_tf        # host -> this model
        self.label = label
        self.grid = {}
        self._loops = {}
        self.count = 0
        for cat, suffix in ((BuiltInCategory.OST_Rooms, ""),
                            (BuiltInCategory.OST_MEPSpaces, " (space)")):
            for rm in (FilteredElementCollector(sdoc).OfCategory(cat)
                       .WhereElementIsNotElementType()):
                try:
                    if rm.Area <= 0:
                        continue          # not placed / not enclosed
                except Exception:
                    continue
                ext = self.extents(rm)
                if ext is None:
                    continue
                lvl = sdoc.GetElement(rm.LevelId)
                if isinstance(lvl, Level):
                    base = lvl.ProjectElevation
                else:
                    bb = rm.get_BoundingBox(None)
                    if bb is None:
                        continue
                    base = bb.Min.Z
                entry = (rm, ext, base, label + suffix)
                for i in range(self._c(ext[0]), self._c(ext[2]) + 1):
                    for j in range(self._c(ext[1]), self._c(ext[3]) + 1):
                        self.grid.setdefault((i, j), []).append(entry)
                self.count += 1

    def _c(self, v):
        return int(math.floor(v / self.CELL))

    def extents(self, rm):
        """(xmin, ymin, xmax, ymax) in plan: from the boundary outline, else
        from the bounding box (rooms without computed volume may have none)."""
        loops = self.outline(rm)
        if loops:
            xs = [q[0] for pts in loops for q in pts]
            ys = [q[1] for pts in loops for q in pts]
            return min(xs), min(ys), max(xs), max(ys)
        bb = rm.get_BoundingBox(None)
        if bb is None:
            return None
        return bb.Min.X, bb.Min.Y, bb.Max.X, bb.Max.Y

    def outline(self, rm):
        """Room boundary loops as lists of (x, y), cached."""
        key = element_id_value(rm.Id)
        if key not in self._loops:
            loops = []
            try:
                for loop in rm.GetBoundarySegments(
                        SpatialElementBoundaryOptions()):
                    pts = []
                    for seg in loop:
                        for q in seg.GetCurve().Tessellate():
                            pts.append((q.X, q.Y))
                    if len(pts) >= 3:
                        loops.append(pts)
            except Exception:
                loops = []
            self._loops[key] = loops
        return self._loops[key]

    def inside(self, rm, p, base):
        """2D test against the room's boundary (even-odd over all loops, so
        holes count); falls back to IsPointInRoom / IsPointInSpace."""
        loops = self.outline(rm)
        if loops:
            x, y = p.X, p.Y
            inside = False
            for pts in loops:
                n = len(pts)
                for k in range(n):
                    x1, y1 = pts[k]
                    x2, y2 = pts[(k + 1) % n]
                    if (y1 > y) != (y2 > y):
                        xc = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
                        if xc > x:
                            inside = not inside
            return inside
        test = XYZ(p.X, p.Y, base + 1.0)
        try:
            if hasattr(rm, "IsPointInRoom"):
                return rm.IsPointInRoom(test)
            return rm.IsPointInSpace(test)
        except Exception:
            return False

    def find(self, host_pt):
        """Rooms/spaces whose outline contains the point in plan, on the
        storey just below the point (highest room level at or below it)."""
        p = self.inv.OfPoint(host_pt) if self.inv is not None else host_pt
        hits = []
        for rm, ext, base, label in self.grid.get((self._c(p.X),
                                                   self._c(p.Y)), ()):
            if not (ext[0] <= p.X <= ext[2] and ext[1] <= p.Y <= ext[3]):
                continue
            if not (base - LEVEL_TOLERANCE <= p.Z <= base + self.STOREY_MAX):
                continue
            if self.inside(rm, p, base):
                hits.append((base, rm, label))
        if not hits:
            return []
        top = max(h[0] for h in hits)
        return [(rm, label) for base, rm, label in hits
                if base >= top - LEVEL_TOLERANCE]

    def find_xy(self, host_pt):
        """ALL rooms/spaces whose outline contains the point in PLAN, on any
        floor (height ignored): [(room, label, base height in host feet)].
        Used for lights without a level."""
        p = self.inv.OfPoint(host_pt) if self.inv is not None else host_pt
        fwd = self.inv.Inverse if self.inv is not None else None
        out = []
        for rm, ext, base, label in self.grid.get((self._c(p.X),
                                                   self._c(p.Y)), ()):
            if not (ext[0] <= p.X <= ext[2] and ext[1] <= p.Y <= ext[3]):
                continue
            if self.inside(rm, p, base):
                hb = fwd.OfPoint(XYZ(p.X, p.Y, base)).Z if fwd is not None \
                    else base
                out.append((rm, label, hb))
        return out


def build_room_sources():
    """RoomIndex for the host and every loaded link that has rooms -
    including links NESTED inside links (e.g. a tower model linked into the
    architectural model)."""
    sources = [RoomIndex(doc, None, "Host")]
    seen = set()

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
            label = ldoc.Title if depth == 0 else \
                "{} (in {})".format(ldoc.Title, parent_doc.Title)
            idx = RoomIndex(ldoc, tf.Inverse, label)
            if idx.count:
                sources.append(idx)
            if depth < 2:
                add_links(ldoc, tf, depth + 1)

    add_links(doc, None, 0)
    return sources


def rooms_at(host_pt, sources):
    """Rooms first (they carry Short Name), then spaces."""
    found = []
    for idx in sources:
        found.extend(idx.find(host_pt))
    found.sort(key=lambda h: 1 if h[1].endswith("(space)") else 0)
    return found


def find_short_name_room(elem, ldoc, tf, sources):
    """(room, short name, source, any_room_found)."""
    any_room = False
    own = own_room(elem, ldoc)
    if own is not None:
        any_room = True
        remember_room(own, ldoc.Title)
        short = room_short_name(own)
        if short:
            return own, short, ldoc.Title, True
    pt = element_point(elem)
    if pt is not None:
        for rm, src in rooms_at(tf.OfPoint(pt), sources):
            any_room = True
            remember_room(rm, src)
            short = room_short_name(rm)
            if short:
                return rm, short, src, True
    return None, "", "", any_room


# -----------------------------------------------------------------------------
# levels by height
# -----------------------------------------------------------------------------
def item_height(elem, ldoc, tf, grp):
    """(height in host feet or None, link level name). The height of the
    item's level (group members: their group's level), else its own Z."""
    lvl = item_level(elem, ldoc, grp)
    if lvl is not None:
        return tf.OfPoint(XYZ(0, 0, lvl.ProjectElevation)).Z, lvl.Name
    pt = element_point(elem)
    if pt is not None:
        return tf.OfPoint(pt).Z, "<no level>"
    return None, "<no level>"


def view_level_height(target):
    """Height (host feet) of the view's level, or None for views without a
    level (3D, sections: they take every level)."""
    gl = target.GenLevel
    return gl.ProjectElevation if gl is not None else None


# FLOORS: list of (low, high) heights in host feet. Built from the levels of
# the lighting view series (Level 01, 02, 03 ...); levels closer together
# than SAME_FLOOR_GAP are one floor (e.g. Tower A L01 and Tower B L01).
FLOORS = []


def build_floors(heights):
    floors = []
    for h in sorted(set(heights)):
        if floors and h - floors[-1][1] <= SAME_FLOOR_GAP:
            floors[-1][1] = h
        else:
            floors.append([h, h])
    return [tuple(f) for f in floors]


def set_floors():
    """Floors from the active view's series; if that has fewer than two
    floors, from all host levels."""
    heights = [v.GenLevel.ProjectElevation for v in parents_like_active()]
    floors = build_floors(heights)
    if len(floors) < 2:
        floors = build_floors([l.ProjectElevation for l in
                               FilteredElementCollector(doc).OfClass(Level)])
    FLOORS[:] = floors


def nearest_floor(z):
    """Index of the floor nearest to height z - looking ABOVE and BELOW."""
    best, best_d = None, None
    for i, (lo, hi) in enumerate(FLOORS):
        d = 0.0 if lo <= z <= hi else min(abs(z - lo), abs(z - hi))
        if best_d is None or d < best_d:
            best, best_d = i, d
    return best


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


def room_level_name(room):
    """Name of the room's level in its own (architectural) model."""
    try:
        lvl = room.Document.GetElement(room.LevelId)
        return lvl.Name if isinstance(lvl, Level) else ""
    except Exception:
        return ""


def matches_view_level(z, has_level, view_z):
    """Does an item at height z belong to the view whose level is at view_z?
    Items with a level: their level's NEAREST floor (above or below, any
    distance) is the view's floor - so the other tower's level of the same
    floor matches even when it is much higher or lower, and the floors
    above and below do not. Items without a level (own Z is used): from just
    below the view's level up to NO_LEVEL_RANGE above."""
    if view_z is None or z is None:
        return True
    if not has_level:
        d = z - view_z
        return -LEVEL_TOLERANCE <= d <= NO_LEVEL_RANGE
    if not FLOORS:
        return abs(z - view_z) <= SAME_FLOOR_GAP
    return nearest_floor(z) == nearest_floor(view_z)


# -----------------------------------------------------------------------------
# dialogs
# -----------------------------------------------------------------------------
class LinkItem(forms.TemplateListItem):
    @property
    def name(self):
        return "{}  [{}]".format(self.item.GetLinkDocument().Title,
                                 self.item.Name)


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


def pick_links():
    all_links = [li for li in FilteredElementCollector(doc)
                 .OfClass(RevitLinkInstance)
                 if li.GetLinkDocument() is not None]
    if not all_links:
        forms.alert("No loaded Revit links found in this model.",
                    exitscript=True)
    chosen = forms.SelectFromList.show(
        [LinkItem(li, checked=True) for li in all_links],
        title="Linked model(s) holding the lighting (all ticked - untick "
              "the ones without lighting)",
        multiselect=True, button_name="Next")
    if not chosen:
        script.exit()
    return [c if isinstance(c, RevitLinkInstance) else c.item
            for c in chosen]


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


# -----------------------------------------------------------------------------
# items for one level
# -----------------------------------------------------------------------------
ALL_ITEMS = []      # every lighting item of the chosen links, worked out once


def collect_items(links, sources):
    """Room, short name and floor of every lighting item - once per run."""
    out = []
    with forms.ProgressBar(title="Finding rooms of linked lighting...",
                           cancellable=True) as pb:
        elements = []
        for link in links:
            ldoc = link.GetLinkDocument()
            if ldoc is None:
                continue
            tf = link.GetTotalTransform()
            for el in (FilteredElementCollector(ldoc)
                       .WherePasses(lighting_filter())
                       .WhereElementIsNotElementType()):
                elements.append((link, ldoc, tf, el))
        n = max(len(elements), 1)
        for i, (link, ldoc, tf, el) in enumerate(elements):
            if pb.cancelled:
                script.exit()
            if i % 50 == 0:
                pb.update_progress(i, n)
            grp = top_group(el, ldoc)
            z, lname = item_height(el, ldoc, tf, grp)
            has_level = lname != "<no level>"
            pt = element_point(el)
            hpt = tf.OfPoint(pt) if pt is not None else None
            if not has_level:
                # NO LEVEL (own or group): its height is not reliable, so
                # only its PLAN position counts - the rooms containing it on
                # every floor are kept and the view's floor picks one later
                xy_rooms = []
                if hpt is not None:
                    for idx in sources:
                        xy_rooms.extend(idx.find_xy(hpt))
                out.append({"link": link, "ldoc": ldoc, "el": el,
                            "grp": grp, "z": z, "has_level": False,
                            "lname": lname, "levelless": True,
                            "xy_rooms": xy_rooms, "hpt": hpt})
                continue
            rm, short, src, any_room = find_short_name_room(el, ldoc, tf,
                                                            sources)
            rlvl = room_level_name(rm) if rm is not None else ""
            key = floor_key(rlvl) or floor_key(lname)
            row = None
            if rm is not None:
                sym = getattr(el, "Symbol", None)
                row = [ldoc.Title, lname,
                       el.Category.Name if el.Category is not None else "",
                       str(element_id_value(el.Id)),
                       sym.Family.Name if sym is not None else "",
                       grp.Name if grp is not None else "",
                       room_number(rm), room_name(rm), short, src]
            out.append({"link": link, "ldoc": ldoc, "el": el, "grp": grp,
                        "z": z, "has_level": has_level, "lname": lname,
                        "levelless": False,
                        "rm": rm, "any_room": any_room, "rlvl": rlvl,
                        "key": key, "row": row, "hpt": hpt})
    return out


def on_view_floor(it, view_key, view_z):
    """Same floor as the view: by the floor NUMBER of the architectural
    room level (or the item's own level), OR by HEIGHT (nearest floor,
    above or below). Either is enough, so towers that differ in height or
    in numbering are both caught."""
    if view_z is None:
        return True                       # 3D / section: every floor
    if view_key is not None and it["key"] is not None and \
            it["key"] == view_key:
        return True
    return matches_view_level(it["z"], it["has_level"], view_z)


def room_on_view_floor(room, base_z, view_key, view_z):
    """Is this room on the view's floor? By the floor number of the room's
    (architectural) level, else by the height of its level."""
    if view_z is None:
        return True
    key = floor_key(room_level_name(room))
    if view_key is not None and key is not None:
        return key == view_key
    if FLOORS:
        return nearest_floor(base_z) == nearest_floor(view_z)
    return abs(base_z - view_z) <= SAME_FLOOR_GAP


def resolve_levelless(it, view_key, view_z):
    """Light WITHOUT a level: look only at the rooms on the view's floor
    that contain it in plan. Fills it["rm"], ["row"] etc. for this view.
    Returns False when no room of this floor contains it."""
    on_floor = [(rm, label) for rm, label, bz in it["xy_rooms"]
                if room_on_view_floor(rm, bz, view_key, view_z)]
    if not on_floor:
        return False
    it["any_room"] = True
    it["rm"], it["rlvl"], it["row"] = None, "", None
    for rm, label in on_floor:
        remember_room(rm, label)
        short = room_short_name(rm)
        if short:
            el, grp = it["el"], it["grp"]
            sym = getattr(el, "Symbol", None)
            it["rm"], it["rlvl"] = rm, room_level_name(rm)
            it["row"] = [it["ldoc"].Title, "<no level>",
                         el.Category.Name if el.Category is not None else "",
                         str(element_id_value(el.Id)),
                         sym.Family.Name if sym is not None else "",
                         grp.Name if grp is not None else "",
                         room_number(rm), room_name(rm), short,
                         label + " (plan position)"]
            break
    if it["rm"] is None:
        it["rlvl"] = room_level_name(on_floor[0][0])
    return True


def items_for_view(target, links, sources):
    """List of (Reference, row, host point) to hide on the target's floor."""
    if not ALL_ITEMS:
        ALL_ITEMS.extend(collect_items(links, sources))
    view_z = view_level_height(target)
    view_key = floor_key(target.GenLevel.Name) \
        if target.GenLevel is not None else None
    result = []
    stats = {"checked": 0, "no_room": 0, "no_short": 0, "groups": 0,
             "link_levels": set(), "room_levels": set(), "per_link": {}}
    group_info = {}   # key -> [link, group, total, matched, point]
    for it in ALL_ITEMS:
        if it["levelless"]:
            if not resolve_levelless(it, view_key, view_z):
                continue          # no room of this floor contains it
        elif not on_view_floor(it, view_key, view_z):
            continue
        link, grp = it["link"], it["grp"]
        stats["checked"] += 1
        stats["link_levels"].add(it["lname"])
        if it["rlvl"]:
            stats["room_levels"].add(it["rlvl"])
        if grp is not None:
            gkey = (element_id_value(link.Id), element_id_value(grp.Id))
            gi = group_info.setdefault(gkey, [link, grp, 0, 0, None])
            gi[2] += 1
        if it["rm"] is None:
            stats["no_short" if it["any_room"] else "no_room"] += 1
            continue
        title = it["ldoc"].Title
        stats["per_link"][title] = stats["per_link"].get(title, 0) + 1
        result.append((Reference(it["el"]).CreateLinkReference(link),
                       it["row"], it["hpt"]))
        if grp is not None:
            gi[3] += 1
            if gi[4] is None:
                gi[4] = it["hpt"]
    # model groups whose lighting is ALL in short-name rooms: hide the whole
    # group as well (in case Revit does not hide single group members)
    for link, grp, total, matched, gpt in group_info.values():
        if matched and matched == total:
            stats["groups"] += 1
            row = ["", "", "Model Group", str(element_id_value(grp.Id)),
                   grp.Name, grp.Name, "", "", "",
                   "all {} items in short-name rooms".format(total)]
            result.append((Reference(grp).CreateLinkReference(link), row,
                           gpt))
    return result, stats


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
# diagnostics when nothing matches
# -----------------------------------------------------------------------------
def print_diagnostics(sources, links):
    output.print_md("### Why nothing was hidden")
    output.print_md("Lighting links: " + ", ".join(
        l.GetLinkDocument().Title for l in links))
    output.print_md("Models searched for rooms / spaces: " + ", ".join(
        "{} ({} rooms/spaces)".format(idx.label, idx.count)
        for idx in sources))
    if TOTAL_CHECKED[0] == 0:
        output.print_md(
            "**No lighting item of the link was on the level of the chosen "
            "view(s).** Check that the right link was picked and that the "
            "views are on the floors where the lights are.")
        return
    if not SEEN_ROOMS:
        output.print_md(
            "**No room or space was found at any light position.** The "
            "rooms are not in the host or in any loaded link, are not placed, "
            "or are on another phase.")
        return
    output.print_md(
        "**{} rooms were found at light positions, but none has a value in "
        "a parameter called 'Short Name' (or containing 'short').** Their "
        "name / code parameters are below - find the one holding values "
        "like 3BA-C and put its exact name in ROOM_SHORT_NAME_PARAMS at the "
        "top of the script.".format(len(SEEN_ROOMS)))
    rows = []
    for (title, rid), (room, src) in list(SEEN_ROOMS.items())[:15]:
        rows.append([src, room_number(room), room_name(room),
                     interesting_params(room)])
    output.print_table(rows, columns=["Found in", "Room No", "Room Name",
                                      "Name / code parameters"])


# -----------------------------------------------------------------------------
# PICK ROOMS mode - you pick the linked room(s), every light / device inside
# them is hidden in the active view. No level or floor logic at all: the
# outline and height come straight from the room you picked.
# -----------------------------------------------------------------------------
PICK_MODE = "Pick rooms - hide lights inside them (this view)"
AUTO_MODE = "All levels - automatic (all views)"
SCOPE_PICKED = "Only the room(s) I picked"
SCOPE_LEVEL = "All rooms with a Short Name on the same level (same model)"


class LinkedRoomFilter(ISelectionFilter):
    """Only rooms of linked models can be picked."""
    def AllowElement(self, elem):
        return True

    def AllowReference(self, ref, pt):
        try:
            return linked_room(ref) is not None
        except Exception:
            return False


def linked_room(ref):
    """(link instance, room) of a reference to a room in a link, or None."""
    if ref is None or ref.LinkedElementId == ElementId.InvalidElementId:
        return None
    link = doc.GetElement(ref.ElementId)
    if not isinstance(link, RevitLinkInstance):
        return None
    ldoc = link.GetLinkDocument()
    if ldoc is None:
        return None
    rm = ldoc.GetElement(ref.LinkedElementId)
    if not isinstance(rm, SpatialElement) or rm.Category is None or \
            element_id_value(rm.Category.Id) != \
            int(BuiltInCategory.OST_Rooms):
        return None
    return link, rm


def preselected_rooms():
    out = []
    try:
        for ref in uidoc.Selection.GetReferences():
            lr = linked_room(ref)
            if lr is not None:
                out.append(lr)
    except Exception:
        pass
    return out


def pick_rooms():
    try:
        refs = uidoc.Selection.PickObjects(
            ObjectType.LinkedElement, LinkedRoomFilter(),
            "Pick the guestroom(s) in the linked model, then click FINISH "
            "(top left). TIP: hover a room edge or its tag and press TAB "
            "until the room is highlighted.")
    except Exception:
        return []         # Esc
    out = []
    for ref in refs:
        lr = linked_room(ref)
        if lr is not None:
            out.append(lr)
    return out


BOUNDARY_LOCATIONS = ("Finish", "Center", "CoreBoundary", "CoreCenter")


class RoomShape(object):
    """Outline (in the room's own link coordinates) and height range of one
    picked room. Tries every boundary location, then the bounding box, then
    Revit's IsPointInRoom."""

    def __init__(self, link, rm):
        self.link = link
        self.rm = rm
        self.inv = link.GetTotalTransform().Inverse     # host -> link
        self.loops = []
        self.method = "IsPointInRoom"
        for name in BOUNDARY_LOCATIONS:
            self.loops = self._loops(name)
            if self.loops:
                self.method = "boundary ({})".format(name)
                break
        bb = rm.get_BoundingBox(None)
        if not self.loops and bb is not None:
            self.loops = [[(bb.Min.X, bb.Min.Y), (bb.Max.X, bb.Min.Y),
                           (bb.Max.X, bb.Max.Y), (bb.Min.X, bb.Max.Y)]]
            self.method = "bounding box"
        if self.loops:
            xs = [q[0] for pts in self.loops for q in pts]
            ys = [q[1] for pts in self.loops for q in pts]
            self.ext = (min(xs), min(ys), max(xs), max(ys))
        else:
            self.ext = None
        # height range (link coordinates)
        base = None
        loc = rm.Location
        if isinstance(loc, LocationPoint):
            base = loc.Point.Z
        if base is None:
            lvl = rm.Document.GetElement(rm.LevelId)
            base = lvl.ProjectElevation if isinstance(lvl, Level) else 0.0
        try:
            height = rm.UnboundedHeight
        except Exception:
            height = 0.0
        if not height or height <= 0:
            height = 10.0
        self.base = base
        self.zmin = base - LEVEL_TOLERANCE * 3
        self.zmax = base + height + LEVEL_TOLERANCE * 3

    def _loops(self, name):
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

    def contains_xy(self, host_pt):
        """True when the point is inside the room outline in PLAN."""
        p = self.inv.OfPoint(host_pt)
        if self.loops:
            e = self.ext
            if not (e[0] <= p.X <= e[2] and e[1] <= p.Y <= e[3]):
                return False
            inside = False
            for pts in self.loops:
                n = len(pts)
                for k in range(n):
                    x1, y1 = pts[k]
                    x2, y2 = pts[(k + 1) % n]
                    if (y1 > p.Y) != (y2 > p.Y):
                        xc = x1 + (p.Y - y1) * (x2 - x1) / (y2 - y1)
                        if xc > p.X:
                            inside = not inside
            return inside
        for dz in (1.0, 4.0, 8.0):
            try:
                if self.rm.IsPointInRoom(XYZ(p.X, p.Y, self.base + dz)):
                    return True
            except Exception:
                return False
        return False

    def height_ok(self, host_pt):
        z = self.inv.OfPoint(host_pt).Z
        return self.zmin <= z <= self.zmax


def level_short_name_rooms(link, rm):
    """All placed rooms with a Short Name on the same level of the same
    linked model as the picked room."""
    out = []
    for r in (FilteredElementCollector(rm.Document)
              .OfCategory(BuiltInCategory.OST_Rooms)
              .WhereElementIsNotElementType()):
        try:
            if r.LevelId != rm.LevelId or r.Area <= 0:
                continue
        except Exception:
            continue
        if room_short_name(r):
            out.append((link, r))
    return out


def lights_in_shapes(shapes, view):
    """(refs, per-shape counts, notes) of every linked lighting item inside
    one of the room shapes. Height is checked for items with a level;
    items without a level count by plan position only."""
    all_links = [li for li in FilteredElementCollector(doc)
                 .OfClass(RevitLinkInstance)
                 if li.GetLinkDocument() is not None]
    counts = [0] * len(shapes)
    by_xy = []          # inside in plan, any height
    by_z = []           # inside in plan AND in the room's height
    group_total = {}
    for link in all_links:
        ldoc = link.GetLinkDocument()
        tf = link.GetTotalTransform()
        for el in (FilteredElementCollector(ldoc)
                   .WherePasses(lighting_filter())
                   .WhereElementIsNotElementType()):
            grp = top_group(el, ldoc)
            if grp is not None:
                gk = (element_id_value(link.Id), element_id_value(grp.Id))
                group_total[gk] = group_total.get(gk, 0) + 1
            pt = element_point(el)
            if pt is None:
                continue
            hpt = tf.OfPoint(pt)
            if not in_crop(view, hpt):
                continue
            has_level = item_level(el, ldoc, grp) is not None
            for k, sh in enumerate(shapes):
                if not sh.contains_xy(hpt):
                    continue
                rec = (link, el, grp, k, ldoc)
                by_xy.append(rec)
                if not has_level or sh.height_ok(hpt):
                    by_z.append(rec)
                break
    notes = []
    chosen = by_z
    if not by_z and by_xy:
        chosen = by_xy
        notes.append("No item was at the room's height - the {} item(s) "
                     "inside the room outline (any height) are used."
                     .format(len(by_xy)))
    elif len(by_xy) > len(by_z):
        notes.append("{} item(s) inside the outline but on another floor "
                     "were left alone.".format(len(by_xy) - len(by_z)))
    refs = List[Reference]()
    rows = []
    group_hit = {}
    for link, el, grp, k, ldoc in chosen:
        counts[k] += 1
        refs.Add(Reference(el).CreateLinkReference(link))
        sym = getattr(el, "Symbol", None)
        rows.append([ldoc.Title,
                     el.Category.Name if el.Category is not None else "",
                     str(element_id_value(el.Id)),
                     sym.Family.Name if sym is not None else "",
                     grp.Name if grp is not None else "",
                     room_number(shapes[k].rm), room_short_name(shapes[k].rm)])
        if grp is not None:
            gk = (element_id_value(link.Id), element_id_value(grp.Id))
            group_hit.setdefault(gk, [link, grp, 0])[2] += 1
    for gk, (link, grp, n) in group_hit.items():
        if n == group_total.get(gk, 0):
            refs.Add(Reference(grp).CreateLinkReference(link))
            rows.append(["", "Model Group", str(element_id_value(grp.Id)),
                         grp.Name, grp.Name, "", "(whole group)"])
    return refs, counts, rows, notes


def run_pick_mode(picked):
    """Hide (or in TEST mode select) the lighting inside the picked rooms."""
    view = doc.ActiveView
    output.print_md("*Hide Linked Guestroom Lights - {} - PICK ROOMS{}*"
                    .format(VERSION, " - TEST (select only)"
                            if SELECT_ONLY else ""))
    if not picked:
        picked = pick_rooms()
    if not picked:
        script.exit()
    scope = forms.CommandSwitchWindow.show(
        [SCOPE_PICKED, SCOPE_LEVEL],
        message="{} room(s) picked. Hide the lights in:".format(len(picked)))
    if not scope:
        script.exit()
    rooms = []
    seen = set()
    for link, rm in picked:
        group = level_short_name_rooms(link, rm) \
            if scope == SCOPE_LEVEL else [(link, rm)]
        if scope == SCOPE_LEVEL and not group:
            group = [(link, rm)]
        for lr in group:
            key = (element_id_value(lr[0].Id), element_id_value(lr[1].Id))
            if key not in seen:
                seen.add(key)
                rooms.append(lr)
    shapes = [RoomShape(link, rm) for link, rm in rooms]
    refs, counts, rows, notes = lights_in_shapes(shapes, view)
    output.print_table(
        [[sh.link.GetLinkDocument().Title, room_number(sh.rm),
          room_name(sh.rm), room_short_name(sh.rm) or "(none)",
          sh.method, str(counts[k])] for k, sh in enumerate(shapes)],
        columns=["Room in link", "Room No", "Room Name", "Short Name",
                 "Outline from", "Lights inside"])
    for n in notes:
        output.print_md("*{}*".format(n))
    if refs.Count == 0:
        forms.alert("No linked light fixture / lighting device was found "
                    "inside the picked room(s) in this view.",
                    exitscript=True)
    output.print_table(rows, columns=["Link", "Category", "Element Id",
                                      "Family", "Model Group", "Room No",
                                      "Short Name"])
    uidoc.Selection.SetReferences(refs)
    if SELECT_ONLY:
        output.print_md("**{} items SELECTED** (TEST). Press **EH** to hide "
                        "them by hand.".format(refs.Count))
    else:
        uiapp.PostCommand(hide_cmd)
        output.print_md("**Hiding {} items in '{}'.** If they are still "
                        "visible, they stay selected - press **EH**."
                        .format(refs.Count, view.Name))
    script.exit()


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

# rooms already selected (Tab-click a linked room before starting)?
# -> straight to PICK ROOMS mode; otherwise ask which mode
PRESELECTED = preselected_rooms()
if PRESELECTED:
    run_pick_mode(PRESELECTED)
mode = forms.CommandSwitchWindow.show(
    [PICK_MODE, AUTO_MODE], message="Hide linked guestroom lights:")
if not mode:
    script.exit()
if mode == PICK_MODE:
    run_pick_mode([])

TOTAL_CHECKED = [0]
ITEM_COLUMNS = ["Link", "Link Level", "Category", "Element Id", "Family",
                "Model Group", "Room No", "Room Name", "Room Short Name",
                "Room found in"]

if SELECT_ONLY:
    # TEST mode: active view only, select without hiding
    output.print_md("*Hide Linked Guestroom Lights - {} - TEST (select "
                    "only)*".format(VERSION))
    sources = build_room_sources()
    links = pick_links()
    set_floors()
    items, stats = items_for_view(doc.ActiveView, links, sources)
    items = [it for it in items if in_crop(doc.ActiveView, it[2])]
    output.print_md(
        "Items on this level: **{checked}** | no room found: {no_room} | "
        "room has no Short Name value: {no_short} | whole groups: {groups}"
        " | architectural room levels: {rl} | lighting link levels: {lv}"
        .format(rl=", ".join(sorted(stats["room_levels"])) or "-",
                lv=", ".join(sorted(stats["link_levels"])) or "-",
                **stats))
    output.print_md("**Selected: {}**".format(len(items)))
    if items:
        output.print_table([it[1] for it in items], columns=ITEM_COLUMNS)
        test_refs = List[Reference]()
        for it in items:
            test_refs.Add(it[0])
        uidoc.Selection.SetReferences(test_refs)
        output.print_md("The items are now SELECTED (blue). Press **EH** to "
                        "try hiding them by hand.")
    else:
        TOTAL_CHECKED[0] = stats["checked"]
        print_diagnostics(sources, links)
    script.exit()

# a run still going? (started less than 15 minutes ago)
running = AppDomain.CurrentDomain.GetData(RUN_KEY)
if running is not None and \
        (DateTime.Now.Ticks - running) < 15 * 60 * 10000000:
    if not forms.alert("A previous run is still busy. Start a new one "
                       "anyway?", yes=True, no=True):
        script.exit()

output.print_md("*Hide Linked Guestroom Lights - {}*".format(VERSION))
links = pick_links()
views = pick_views()
set_floors()
sources = build_room_sources()
output.print_md("Rooms / spaces searched in: " + ", ".join(
    "{} ({})".format(idx.label, idx.count) for idx in sources))

# items per level (parent and dependents of a level share them)
level_items = {}
jobs = []
summary = []
for v in views:
    key = element_id_value(v.GenLevel.Id) if v.GenLevel is not None else -1
    if key not in level_items:
        items, stats = items_for_view(v, links, sources)
        TOTAL_CHECKED[0] += stats["checked"]
        level_items[key] = (items, stats)
        output.print_md(
            "**{}**: items on this level {checked} | no room found "
            "{no_room} | room has no Short Name value {no_short} | to hide "
            "**{n}** (whole groups {groups}) | architectural room levels: "
            "{rl} | lighting link levels: {lv} | to hide per link: {pl}"
            .format(
                v.GenLevel.Name if v.GenLevel is not None else v.Name,
                n=len(items),
                rl=", ".join(sorted(stats["room_levels"])) or "-",
                lv=", ".join(sorted(stats["link_levels"])) or "-",
                pl=", ".join("{} {}".format(k, c) for k, c in
                             sorted(stats["per_link"].items())) or "-",
                **stats))
    items, stats = level_items[key]
    refs = List[Reference]()
    for it in items:
        if in_crop(v, it[2]):
            refs.Add(it[0])
    summary.append([v.Name, "dependent" if is_dependent(v) else "parent",
                    str(refs.Count)])
    if refs.Count:
        jobs.append((v, refs))

output.print_table(summary, columns=["View", "Type", "Items to hide"])

if not jobs:
    print_diagnostics(sources, links)
    forms.alert("Nothing to hide in the chosen views - see the output "
                "window for the reason.", exitscript=True)

Runner(jobs, doc.ActiveView).start()

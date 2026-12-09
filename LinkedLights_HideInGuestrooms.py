# -*- coding: utf-8 -*-
__title__ = "Hide Linked\nGuestroom Lights"
__doc__ = (
    "Hide linked light fixtures and lighting devices - also those inside "
    "model groups - that sit inside rooms whose Short Name parameter has "
    "any value, in several level views.\n"
    "Click: first time choose the link and the levels; every next click "
    "opens the next view and hides there.\n"
    "Shift+Click: start a new list of levels.\n"
    "Ctrl+Click: TEST - only select the items in the active view."
)

# =============================================================================
# HIDE LINKED GUESTROOM LIGHTS  -  multi-view, one click per view
# -----------------------------------------------------------------------------
# What it does
#   FIRST CLICK (or Shift+Click to start again)
#     1. You choose the linked model(s) that hold the lighting.
#     2. You tick the LEVELS to hide in. Next to each level the view that
#        will be used is shown: the view of the same series as the active
#        view (same name apart from the level name, e.g. "... LIGHTING
#        LAYOUT - LEVEL 01/02/03", else the same view template). The active
#        view's level is ticked by default. Start in a view of the series
#        you want, e.g. the Level 01 lighting layout. Only PARENT views are
#        used: dependent views share the parent's hidden elements, so each
#        level needs one click (a dependent active view means its parent).
#     The list is saved, the first level's view is opened and its items are
#     hidden.
#   EVERY NEXT CLICK
#     No dialogs: the items of the next view on the list are hidden. After
#     each hide the script opens the following view by itself, so ONE click
#     per view is enough. The output window says how many views are left.
#     When the last view is done the list is cleared.
#
#   Which items are hidden in a view
#     - Every Lighting Fixture and Lighting Device of the chosen links,
#       INCLUDING the ones inside model groups (each member on its own; the
#       rest of the group, e.g. corridor lights, stays visible). When ALL the
#       lighting of a model group is in short-name rooms, the whole group is
#       hidden as well.
#     - It must be on the view's storey: from the view's level up to the
#       next clearly higher host level, compared by HEIGHT (not by name, so
#       link level "L01" matches host level "LEVEL 01", and duplicate host
#       levels at the same height do not matter). Group
#       members without a level of their own use their group's level.
#       3D views / sections (no level) take every level.
#     - It must sit in a room / space whose "Short Name" parameter has any
#       value (see ROOM_SHORT_NAME_PARAMS). Rooms are searched in the
#       item's own link, every other loaded link (architectural model) and
#       the host (rooms and spaces) by PLAN position: the item is inside the
#       room's outline, on the storey just below it. Phases and the room's
#       height do not matter.
#
#   CTRL+CLICK = TEST: active view only, the items are SELECTED but not
#     hidden and the list of views is not touched.
#
#   Why one click per view
#     The Revit API cannot hide linked elements directly. The only way is
#     to select them and run Revit's "Hide in View > Elements", and Revit
#     runs that command once, after the script ends, in the ACTIVE view.
#     So each click opens one view, selects its items and runs the hide.
#
# Does NOT modify the linked files. The hide is a normal view-level hide:
# undo with "Reveal Hidden Elements".
#
# Revit versions: 2024, 2025, 2026, 2027 (pyRevit, IronPython engine).
#   Selecting linked elements uses Selection.SetReferences (Revit 2023+);
#   hiding linked elements in a view needs Revit 2024+.
# =============================================================================

# keep the IronPython engine alive after the script ends: the hide and the
# opening of the next view run from Revit's Idling event
__persistentengine__ = True

import json
import math
import os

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
    SpatialElementBoundaryOptions,
    StorageType,
    View,
    ViewType,
    XYZ,
)
from Autodesk.Revit.UI import PostableCommand, RevitCommandId
from Autodesk.Revit.UI.Events import IdlingEventArgs
from System import EventHandler
from System.Collections.Generic import List

uiapp = __revit__  # noqa: F821  (pyRevit global)
uidoc = uiapp.ActiveUIDocument
doc = uidoc.Document
output = script.get_output()

try:
    SHIFT_CLICK = __shiftclick__  # noqa: F821  (pyRevit global)
except NameError:
    SHIFT_CLICK = False
try:
    # Ctrl+Click: TEST mode - only SELECT the items in the active view
    SELECT_ONLY = __forceddebugmode__  # noqa: F821  (pyRevit global)
except NameError:
    SELECT_ONLY = False

VERSION = "v10 (2026-12-09)"

# Room parameter(s) holding the short name. Any room where one of these has
# a value is treated as a guestroom - no values need to be typed in.
ROOM_SHORT_NAME_PARAMS = ["Short Name"]

# Categories collected from the links.
LIGHTING_CATEGORIES = (BuiltInCategory.OST_LightingFixtures,
                       BuiltInCategory.OST_LightingDevices)

# An item belongs to the highest host level at or below its own level
# (+ this tolerance, feet), so small level differences between models are OK.
LEVEL_TOLERANCE = 1.0

PLAN_TYPES = (ViewType.FloorPlan, ViewType.CeilingPlan,
              ViewType.EngineeringPlan, ViewType.AreaPlan)

QUEUE_FILE = script.get_document_data_file("hide_linked_lights_queue",
                                           "json")


# -----------------------------------------------------------------------------
# helpers
# -----------------------------------------------------------------------------
def element_id_value(eid):
    try:
        return eid.Value          # Revit 2024+
    except AttributeError:
        return eid.IntegerValue   # older


def to_element_id(value):
    value = str(value).rstrip("Ll")
    try:
        return ElementId(long(value))   # noqa: F821  (IronPython 2)
    except NameError:
        return ElementId(int(value))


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


def build_room_sources():
    """RoomIndex for the host and for every loaded link that has rooms."""
    sources = [RoomIndex(doc, None, "Host")]
    for li in FilteredElementCollector(doc).OfClass(RevitLinkInstance):
        ldoc = li.GetLinkDocument()
        if ldoc is None:
            continue
        idx = RoomIndex(ldoc, li.GetTotalTransform().Inverse, ldoc.Title)
        if idx.count:
            sources.append(idx)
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
host_levels = sorted(FilteredElementCollector(doc).OfClass(Level),
                     key=lambda l: l.ProjectElevation)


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


def view_height_band(target):
    """(bottom, top) heights of the view's storey in host feet, or None for
    views without a level (3D, sections: everything). The storey runs from
    the view's level up to the next host level that is clearly higher, so
    duplicate levels at the same height do not matter."""
    gl = target.GenLevel
    if gl is None:
        return None
    bottom = gl.ProjectElevation - LEVEL_TOLERANCE
    higher = [l.ProjectElevation for l in host_levels
              if l.ProjectElevation > gl.ProjectElevation + LEVEL_TOLERANCE]
    top = (min(higher) - LEVEL_TOLERANCE) if higher else 1e9
    return bottom, top


# -----------------------------------------------------------------------------
# queue file
# -----------------------------------------------------------------------------
def load_queue():
    if not os.path.exists(QUEUE_FILE):
        return None
    try:
        with open(QUEUE_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return None


def save_queue(q):
    with open(QUEUE_FILE, "w") as f:
        json.dump(q, f)


def clear_queue():
    if os.path.exists(QUEUE_FILE):
        try:
            os.remove(QUEUE_FILE)
        except Exception:
            pass


# -----------------------------------------------------------------------------
# dialogs (first click / Shift+Click)
# -----------------------------------------------------------------------------
class LinkItem(forms.TemplateListItem):
    @property
    def name(self):
        return "{}  [{}]".format(self.item.GetLinkDocument().Title,
                                 self.item.Name)


class LevelItem(forms.TemplateListItem):
    """A host level and the view(s) that will be used on it."""
    @property
    def name(self):
        lvl, views = self.item
        return "{}   ->   {}".format(lvl.Name,
                                     "  |  ".join(v.Name for v in views))


def series_key(v):
    """View name without its level name: 'LAYOUT - LEVEL 01' and
    'LAYOUT - LEVEL 02' give the same key."""
    name = v.Name.upper()
    if v.GenLevel is not None:
        name = name.replace(v.GenLevel.Name.upper(), "#")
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


def views_like_active():
    """PARENT plan views of the same series as the active view, on any
    level: same name apart from the level name, else the same view template.
    Dependent views are left out - what is hidden in the parent view is
    hidden in its dependent views too."""
    active = primary_view(doc.ActiveView)
    vtype = active.ViewType if active.ViewType in PLAN_TYPES \
        else ViewType.FloorPlan
    plans = [v for v in FilteredElementCollector(doc).OfClass(View)
             if not v.IsTemplate and v.ViewType == vtype
             and v.GenLevel is not None and not is_dependent(v)]
    if active.ViewType in PLAN_TYPES and active.GenLevel is not None:
        key = series_key(active)
        same = [v for v in plans if series_key(v) == key]
        if len(same) > 1:
            return same
        tid = active.ViewTemplateId
        if tid is not None and tid != ElementId.InvalidElementId:
            same = [v for v in plans if v.ViewTemplateId == tid]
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
        [LinkItem(li) for li in all_links],
        title="Linked model(s) holding the lighting",
        multiselect=True, button_name="Next")
    if not chosen:
        script.exit()
    return [c if isinstance(c, RevitLinkInstance) else c.item
            for c in chosen]


def new_queue():
    links = pick_links()

    active = primary_view(doc.ActiveView)
    by_level = {}
    for v in views_like_active():
        by_level.setdefault(element_id_value(v.GenLevel.Id),
                            (v.GenLevel, []))[1].append(v)
    if not by_level:
        forms.alert("No plan views found.", exitscript=True)
    entries = sorted(by_level.values(),
                     key=lambda e: e[0].ProjectElevation)
    for _lvl, vs in entries:
        vs.sort(key=lambda v: v.Name)
    act_lvl = active.GenLevel.Id if active.GenLevel is not None else None

    picked = forms.SelectFromList.show(
        [LevelItem(e, checked=(e[0].Id == act_lvl)) for e in entries],
        title="Levels to hide in (the view used on each level is shown)",
        multiselect=True, button_name="Start")
    if not picked:
        script.exit()
    picked = [c.item if isinstance(c, LevelItem) else c for c in picked]
    picked = [v for _lvl, vs in picked for v in vs]

    # ids stored as text: ElementId.Value is a .NET Int64, which IronPython's
    # json module cannot write
    q = {"links": [str(element_id_value(l.Id)) for l in links],
         "views": [str(element_id_value(v.Id)) for v in picked],
         "next": 0}
    save_queue(q)
    return q


# -----------------------------------------------------------------------------
# items for one view
# -----------------------------------------------------------------------------
def items_for_view(target, links, sources):
    """List of (Reference, row) to hide in the target view."""
    band = view_height_band(target)
    result = []
    stats = {"checked": 0, "no_room": 0, "no_short": 0, "groups": 0}
    group_info = {}   # (link id, group id) -> [link, group, total, matched]
    for link in links:
        ldoc = link.GetLinkDocument()
        if ldoc is None:
            continue
        tf = link.GetTotalTransform()
        for el in (FilteredElementCollector(ldoc)
                   .WherePasses(lighting_filter())
                   .WhereElementIsNotElementType()):
            grp = top_group(el, ldoc)
            z, lname = item_height(el, ldoc, tf, grp)
            if band is not None and z is not None \
                    and not (band[0] <= z < band[1]):
                continue
            stats["checked"] += 1
            if grp is not None:
                gkey = (element_id_value(link.Id), element_id_value(grp.Id))
                gi = group_info.setdefault(gkey, [link, grp, 0, None])
                gi[2] += 1
            rm, short, src, any_room = find_short_name_room(el, ldoc, tf,
                                                            sources)
            if rm is None:
                stats["no_short" if any_room else "no_room"] += 1
                continue
            sym = getattr(el, "Symbol", None)
            row = [ldoc.Title, lname,
                   el.Category.Name if el.Category is not None else "",
                   str(element_id_value(el.Id)),
                   sym.Family.Name if sym is not None else "",
                   grp.Name if grp is not None else "",
                   room_number(rm), room_name(rm), short, src]
            result.append((Reference(el).CreateLinkReference(link), row))
            if grp is not None:
                gi[3] = (gi[3] or 0) + 1
    # model groups whose lighting is ALL in short-name rooms: hide the whole
    # group as well (in case Revit does not hide single group members)
    for link, grp, total, matched in group_info.values():
        if matched and matched == total:
            stats["groups"] += 1
            row = ["", "", "Model Group", str(element_id_value(grp.Id)),
                   grp.Name, grp.Name, "", "", "", "all {} items in short-name "
                   "rooms".format(total)]
            result.append((Reference(grp).CreateLinkReference(link), row))
    return result, stats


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
# main
# -----------------------------------------------------------------------------
hide_cmd = RevitCommandId.LookupPostableCommandId(PostableCommand.HideElements)
if hide_cmd is None:
    forms.alert("Revit's 'Hide in View > Elements' command is not "
                "available (needs Revit 2024+).", exitscript=True)

if SELECT_ONLY:
    # TEST mode: active view only, select without hiding, queue untouched
    output.print_md("*Hide Linked Guestroom Lights - {} - TEST (select "
                    "only)*".format(VERSION))
    sources = build_room_sources()
    links = pick_links()
    items, stats = items_for_view(doc.ActiveView, links, sources)
    output.print_md(
        "Items on this level: **{checked}** | no room found: {no_room} | "
        "room has no Short Name value: {no_short} | whole groups: {groups}"
        .format(**stats))
    output.print_md("**Selected: {}**".format(len(items)))
    if items:
        output.print_table([row for _r, row in items],
                           columns=["Link", "Link Level", "Category",
                                    "Element Id", "Family", "Model Group",
                                    "Room No", "Room Name",
                                    "Room Short Name", "Room found in"])
        test_refs = List[Reference]()
        for ref, _row in items:
            test_refs.Add(ref)
        uidoc.Selection.SetReferences(test_refs)
        output.print_md("The items are now SELECTED (blue). Press **EH** to "
                        "try hiding them by hand.")
    else:
        TOTAL_CHECKED = [stats["checked"]]
        print_diagnostics(sources, links)
    script.exit()

queue = None if SHIFT_CLICK else load_queue()
if queue is None or queue.get("next", 0) >= len(queue.get("views", [])):
    queue = new_queue()

links = []
for lid in queue["links"]:
    li = doc.GetElement(to_element_id(lid))
    if isinstance(li, RevitLinkInstance) and li.GetLinkDocument() is not None:
        links.append(li)
if not links:
    clear_queue()
    forms.alert("The saved link(s) are no longer loaded - click again to "
                "start a new list.", exitscript=True)

output.print_md("*Hide Linked Guestroom Lights - {}*".format(VERSION))
sources = build_room_sources()
total_views = len(queue["views"])

# find the next view that has something to hide
target, items, stats = None, [], None
TOTAL_CHECKED = [0]
while queue["next"] < total_views:
    v = doc.GetElement(to_element_id(queue["views"][queue["next"]]))
    queue["next"] += 1
    if not isinstance(v, View):
        continue
    items, stats = items_for_view(v, links, sources)
    TOTAL_CHECKED[0] += stats["checked"]
    if items:
        target = v
        break
    output.print_md(
        "- **{}**: nothing to hide, skipped (items on this level: {checked}"
        " | no room found: {no_room} | room has no Short Name value: "
        "{no_short})".format(v.Name, **stats))

if queue["next"] >= total_views:
    clear_queue()
else:
    save_queue(queue)

if target is None:
    print_diagnostics(sources, links)
    forms.alert("Nothing (more) to hide in the chosen views.\n"
                "See the output window: it lists the rooms that were found "
                "and their name / code parameters.", exitscript=True)

refs = List[Reference]()
for ref, _row in items:
    refs.Add(ref)

output.print_md("## {}  ({} of {})".format(target.Name, queue["next"],
                                           total_views))
output.print_md(
    "Items on this level: **{checked}** | no room found: {no_room} | room "
    "has no Short Name value: {no_short}".format(**stats))
in_groups = len([1 for _r, row in items
                 if row[5] and row[2] != "Model Group"])
output.print_md("**Hidden: {}** (items inside model groups: {} | whole "
                "model groups: {})".format(len(items), in_groups,
                                           stats["groups"]))
output.print_table([row for _r, row in items],
                   columns=["Link", "Link Level", "Category", "Element Id",
                            "Family", "Model Group", "Room No", "Room Name",
                            "Room Short Name", "Room found in"])

# the view the NEXT click will work on - opened right after this hide
next_view = None
if queue["next"] < total_views:
    nv = doc.GetElement(to_element_id(queue["views"][queue["next"]]))
    if isinstance(nv, View):
        next_view = nv

remaining = total_views - queue["next"]
if remaining > 0:
    output.print_md("**{} view(s) left - the next view opens by itself; "
                    "click the button again to hide there.**"
                    .format(remaining))
else:
    output.print_md("**All views done.**")


# -----------------------------------------------------------------------------
# Revit switches views only after the script ends, and the switch clears the
# selection. So the steps after the script are done from the Idling event,
# one per idle moment:  [open target view] -> select + Hide in View ->
# wait for the hide -> open the next view (ready for the next click).
# -----------------------------------------------------------------------------
class AfterScript(object):
    MAX_TICKS = 300

    def __init__(self, target, refs, next_view):
        self.target = target
        self.refs = refs
        self.next_view = next_view
        self.step = "open" if doc.ActiveView.Id != target.Id else "hide"
        self.requested = False
        self.ticks = 0
        self.handler = EventHandler[IdlingEventArgs](self.on_idling)

    def start(self):
        uiapp.Idling += self.handler

    def stop(self, app):
        try:
            app.Idling -= self.handler
        except Exception:
            pass

    def go_to(self, ui, view):
        if ui.ActiveView.Id == view.Id:
            self.requested = False
            return True
        if not self.requested:
            ui.RequestViewChange(view)
            self.requested = True
        return False

    def on_idling(self, sender, args):
        app = sender
        try:
            ui = app.ActiveUIDocument
            if ui is None or not ui.Document.Equals(doc):
                self.stop(app)
                return
            args.SetRaiseWithoutDelay()
            self.ticks += 1
            if self.ticks > self.MAX_TICKS:
                self.stop(app)
                return
            if self.step == "open":
                if self.go_to(ui, self.target):
                    self.step = "hide"
                return
            if self.step == "hide":
                ui.Selection.SetReferences(self.refs)
                if app.CanPostCommand(hide_cmd):
                    app.PostCommand(hide_cmd)
                self.step = "wait"
                self.ticks = 0
                return
            if self.step == "wait":
                # the posted Hide has run once the selection is empty
                try:
                    busy = ui.Selection.GetReferences().Count > 0
                except Exception:
                    busy = False
                if busy and self.ticks < 50:
                    return
                if self.next_view is None:
                    self.stop(app)
                    return
                self.step = "next"
                self.ticks = 0
                return
            if self.step == "next":
                if self.go_to(ui, self.next_view):
                    self.stop(app)
        except Exception:
            self.stop(app)


AfterScript(target, refs, next_view).start()

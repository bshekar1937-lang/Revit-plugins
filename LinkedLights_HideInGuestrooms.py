# -*- coding: utf-8 -*-
__title__ = "Hide Linked\nGuestroom Lights"
__doc__ = (
    "Automatically hide linked light fixtures, lighting devices and the "
    "model groups that hold them, when they sit inside rooms whose Short "
    "Name parameter has any value (e.g. guestrooms). Works on several "
    "views / levels in one run."
)
# Keep the IronPython engine alive after the script ends: the hide runs view
# by view from Revit's Idling event.
__persistentengine__ = True

# =============================================================================
# HIDE LINKED GUESTROOM LIGHTS
# -----------------------------------------------------------------------------
# What it does
#   1. You choose the linked model(s) that hold the lighting.
#   2. You tick the VIEWS to hide in (floor / ceiling plans of any levels;
#      the active view is ticked by default).
#   3. Every Lighting Fixture and Lighting Device in the chosen links is
#      located in a room / space. The room is searched in: the element's own
#      link, every other loaded link (architectural model) and the host
#      model (rooms and spaces). Ceiling items above the room's upper limit
#      are caught by also testing points 1, 3 and 6 ft below them.
#      An element matches when that room's "Short Name" parameter has any
#      value - nothing has to be typed in (see ROOM_SHORT_NAME_PARAMS).
#   4. MODEL GROUPS: when every lighting element of a linked model group
#      (e.g. "SQ-A HL") matches, the whole group is hidden. In a group that
#      also has lights outside short-name rooms, only the matching members
#      are hidden.
#   5. Each element is given to the host level it sits on by HEIGHT (not by
#      level name, so "L05" in the link matches "LEVEL 05" in the host), and
#      is hidden only in the chosen views of that level. 3D views and
#      sections get everything.
#   6. The Revit API cannot hide linked elements directly; the only way is
#      to select them and run "Hide in View > Elements", which works on the
#      ACTIVE view only. So the script opens each chosen view in turn,
#      selects the elements and runs the hide, then returns to the view you
#      started in. Leave Revit alone until it is back.
#
# Does NOT modify the linked files. The hide is a normal view-level hide:
# undo with "Reveal Hidden Elements".
#
# Revit versions: 2024, 2025, 2026, 2027 (pyRevit, IronPython engine).
#   Selecting linked elements uses Selection.SetReferences (Revit 2023+);
#   hiding linked elements in a view needs Revit 2024+.
# =============================================================================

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
active_view = doc.ActiveView
output = script.get_output()

# Room parameter(s) holding the short name. Any room where one of these has
# a value is treated as a guestroom - no values need to be typed in.
ROOM_SHORT_NAME_PARAMS = ["Short Name"]

# Categories collected from the links.
LIGHTING_CATEGORIES = (BuiltInCategory.OST_LightingFixtures,
                       BuiltInCategory.OST_LightingDevices)

# Test points below the element (feet) - ceiling lights often sit above the
# room's upper limit, so points straight below them are tested as well.
Z_DROPS = (0.0, 1.0, 3.0, 6.0)

# An element belongs to the highest host level at or below its own level
# (+ this tolerance, feet), so small level differences between models are OK.
LEVEL_TOLERANCE = 1.0

PLAN_TYPES = (ViewType.FloorPlan, ViewType.CeilingPlan,
              ViewType.EngineeringPlan, ViewType.AreaPlan)
VIEW_TYPES_OK = PLAN_TYPES + (ViewType.ThreeD, ViewType.Section,
                              ViewType.Elevation, ViewType.Detail)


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
    if not isinstance(room, SpatialElement):
        return ""
    for name in ROOM_SHORT_NAME_PARAMS:
        val = param_text(room.LookupParameter(name))
        if val:
            return val
    return ""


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


LEVEL_PARAMS = (BuiltInParameter.FAMILY_LEVEL_PARAM,
                BuiltInParameter.INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM,
                BuiltInParameter.SCHEDULE_LEVEL_PARAM,
                BuiltInParameter.INSTANCE_REFERENCE_LEVEL_PARAM)


def element_level(elem, link_doc):
    """Return the element's Level (or None)."""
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


def placed_room_count(d):
    return (FilteredElementCollector(d)
            .OfCategory(BuiltInCategory.OST_Rooms)
            .WhereElementIsNotElementType()
            .GetElementCount())


# -----------------------------------------------------------------------------
# room sources: (document, transform host->that doc, label)
# -----------------------------------------------------------------------------
def build_room_sources(all_links):
    sources = [(doc, None, "Host")]
    for li in all_links:
        ldoc = li.GetLinkDocument()
        if ldoc is None or placed_room_count(ldoc) == 0:
            continue
        sources.append((ldoc, li.GetTotalTransform().Inverse, ldoc.Title))
    return sources


def rooms_at(host_pt, sources):
    """Yield (room/space, source label) found at the point or below it."""
    for drop in Z_DROPS:
        pt = XYZ(host_pt.X, host_pt.Y, host_pt.Z - drop)
        for sdoc, inv_tf, label in sources:
            local = inv_tf.OfPoint(pt) if inv_tf is not None else pt
            try:
                rm = sdoc.GetRoomAtPoint(local)
            except Exception:
                rm = None
            if rm is not None:
                yield rm, label
            try:
                sp = sdoc.GetSpaceAtPoint(local)
            except Exception:
                sp = None
            if sp is not None:
                yield sp, label + " (space)"


def find_short_name_room(elem, ldoc, tf, sources):
    """Return (room, short name, source label) or (None, '', '') and a flag
    telling whether any room was found at all."""
    any_room = False
    own = own_room(elem, ldoc)
    if own is not None:
        any_room = True
        short = room_short_name(own)
        if short:
            return own, short, ldoc.Title, True
    pt = element_point(elem)
    if pt is not None:
        for rm, src in rooms_at(tf.OfPoint(pt), sources):
            any_room = True
            short = room_short_name(rm)
            if short:
                return rm, short, src, True
    return None, "", "", any_room


# -----------------------------------------------------------------------------
# host levels (sorted by height) and level lookup by height
# -----------------------------------------------------------------------------
host_levels = sorted(FilteredElementCollector(doc).OfClass(Level),
                     key=lambda l: l.ProjectElevation)


def host_level_at(z):
    """Highest host level at or below height z (host internal feet)."""
    if not host_levels:
        return None
    best = host_levels[0]
    for lvl in host_levels:
        if lvl.ProjectElevation <= z + LEVEL_TOLERANCE:
            best = lvl
        else:
            break
    return best


def element_height(elem, ldoc, tf):
    """Height (host internal feet) used to pick the element's host level."""
    lvl = element_level(elem, ldoc)
    if lvl is not None:
        return tf.OfPoint(XYZ(0, 0, lvl.ProjectElevation)).Z, lvl.Name
    pt = element_point(elem)
    if pt is not None:
        return tf.OfPoint(pt).Z, "<no level>"
    return None, "<no level>"


# -----------------------------------------------------------------------------
# checks
# -----------------------------------------------------------------------------
all_links = [li for li in FilteredElementCollector(doc)
             .OfClass(RevitLinkInstance)
             if li.GetLinkDocument() is not None]
if not all_links:
    forms.alert("No loaded Revit links found in this model.", exitscript=True)


class LinkItem(forms.TemplateListItem):
    @property
    def name(self):
        return "{}  [{}]".format(self.item.GetLinkDocument().Title,
                                 self.item.Name)


class ViewItem(forms.TemplateListItem):
    @property
    def name(self):
        v = self.item
        lvl = v.GenLevel.Name if v.GenLevel is not None else "all levels"
        return "{}   [{} - {}]".format(v.Name, v.ViewType, lvl)


# -----------------------------------------------------------------------------
# user input: links and views
# -----------------------------------------------------------------------------
chosen = forms.SelectFromList.show(
    [LinkItem(li) for li in all_links],
    title="Linked model(s) holding the lighting",
    multiselect=True,
    button_name="Next")
if not chosen:
    script.exit()
chosen_links = [c if isinstance(c, RevitLinkInstance) else c.item
                for c in chosen]

candidate_views = [v for v in FilteredElementCollector(doc).OfClass(View)
                   if not v.IsTemplate and v.ViewType in VIEW_TYPES_OK
                   and (v.ViewType in PLAN_TYPES or v.Id == active_view.Id)]


def view_sort_key(v):
    elev = v.GenLevel.ProjectElevation if v.GenLevel is not None else 1e9
    return (elev, v.Name)


candidate_views.sort(key=view_sort_key)
if not candidate_views:
    forms.alert("No plan views found.", exitscript=True)

chosen_views = forms.SelectFromList.show(
    [ViewItem(v, checked=(v.Id == active_view.Id)) for v in candidate_views],
    title="Views to hide in (any levels - active view is ticked)",
    multiselect=True,
    button_name="Hide")
if not chosen_views:
    script.exit()
chosen_views = [c if isinstance(c, View) else c.item for c in chosen_views]

# -----------------------------------------------------------------------------
# collect matching elements
# -----------------------------------------------------------------------------
room_sources = build_room_sources(all_links)
stats = {"total": 0, "no_room": 0, "no_match": 0}

hide_items = []     # dict(link, elem, host_level_id, row)
groups = {}         # (link id, group id) -> info dict

elements = []
for link in chosen_links:
    ldoc = link.GetLinkDocument()
    for el in (FilteredElementCollector(ldoc).WherePasses(lighting_filter())
               .WhereElementIsNotElementType()):
        elements.append((link, ldoc, link.GetTotalTransform(), el))

if not elements:
    forms.alert("No lighting fixtures or devices found in the chosen "
                "link(s).", exitscript=True)

with forms.ProgressBar(title="Checking linked lighting...",
                       cancellable=True) as pb:
    n = len(elements)
    for i, (link, ldoc, tf, el) in enumerate(elements):
        if pb.cancelled:
            script.exit()
        pb.update_progress(i + 1, max(n, 1))
        stats["total"] += 1

        rm, short, src, any_room = find_short_name_room(el, ldoc, tf,
                                                        room_sources)
        grp = top_group(el, ldoc)
        if grp is not None:
            key = (element_id_value(link.Id), element_id_value(grp.Id))
            info = groups.setdefault(key, {"link": link, "ldoc": ldoc,
                                           "tf": tf, "group": grp,
                                           "total": 0, "matched": []})
            info["total"] += 1

        if rm is None:
            stats["no_match" if any_room else "no_room"] += 1
            continue

        z, lname = element_height(el, ldoc, tf)
        hlvl = host_level_at(z) if z is not None else None
        cat = el.Category.Name if el.Category is not None else ""
        sym = getattr(el, "Symbol", None)
        fam = sym.Family.Name if sym is not None else ""
        item = {"link": link, "elem": el,
                "host_level_id": hlvl.Id if hlvl is not None else None,
                "row": [ldoc.Title, lname, cat,
                        str(element_id_value(el.Id)), fam,
                        room_number(rm), room_name(rm), short, src]}
        if grp is not None:
            info["matched"].append(item)
        else:
            item["row"].append("element")
            hide_items.append(item)

# groups: hide the whole group when all its lighting matched, else members
groups_hidden = 0
for info in groups.values():
    matched = info["matched"]
    if not matched:
        continue
    grp = info["group"]
    if len(matched) == info["total"]:
        groups_hidden += 1
        first = matched[0]
        row = list(first["row"])
        row[2] = "Model Group"
        row[3] = str(element_id_value(grp.Id))
        row[4] = grp.Name
        row.append("whole group ({} items)".format(info["total"]))
        hide_items.append({"link": info["link"], "elem": grp,
                           "host_level_id": first["host_level_id"],
                           "row": row})
    else:
        for item in matched:
            item["row"].append("member of " + grp.Name)
            hide_items.append(item)

# -----------------------------------------------------------------------------
# jobs per view
# -----------------------------------------------------------------------------
jobs = []           # (view, List[Reference], count)
view_rows = []
for v in chosen_views:
    refs = List[Reference]()
    for it in hide_items:
        if v.GenLevel is not None and it["host_level_id"] is not None \
                and it["host_level_id"] != v.GenLevel.Id:
            continue
        refs.Add(Reference(it["elem"]).CreateLinkReference(it["link"]))
    lvl = v.GenLevel.Name if v.GenLevel is not None else "all levels"
    view_rows.append([v.Name, lvl, str(refs.Count)])
    if refs.Count:
        jobs.append((v, refs))

# -----------------------------------------------------------------------------
# report
# -----------------------------------------------------------------------------
output.print_md("## Hide linked lighting in short-name rooms")
output.print_md(
    "Elements checked: **{total}** | no room found: {no_room} | "
    "room has no Short Name value: {no_match}".format(**stats))
output.print_md("**Items to hide: {}** (whole model groups: {})".format(
    len(hide_items), groups_hidden))
output.print_table(view_rows, columns=["View", "Level", "Items to hide"])
if hide_items:
    output.print_table(
        [it["row"] for it in hide_items],
        columns=["Link", "Link Level", "Category", "Element Id",
                 "Family / Group", "Room No", "Room Name", "Room Short Name",
                 "Room found in", "Hidden as"])

if not jobs:
    forms.alert("Nothing to hide in the chosen views.\n"
                "Check that the rooms (or spaces) are placed, that their "
                "'Short Name' parameter has a value, and that the views are "
                "on the levels of the lighting.", exitscript=True)

hide_cmd = RevitCommandId.LookupPostableCommandId(PostableCommand.HideElements)
if hide_cmd is None or not uiapp.CanPostCommand(hide_cmd):
    forms.alert("Revit's 'Hide in View > Elements' command cannot be run "
                "from here (needs Revit 2024+).", exitscript=True)


# -----------------------------------------------------------------------------
# hide view by view (Idling event): open view -> select -> Hide in View
# -----------------------------------------------------------------------------
class HideRunner(object):
    MAX_WAIT = 400   # idling ticks before a stuck step is skipped

    def __init__(self, jobs, home_view):
        self.jobs = jobs
        self.home = home_view
        self.i = 0
        self.state = "open"     # open -> posted -> (next job) ... -> home
        self.requested = None
        self.wait = 0
        self.log = []
        self.handler = EventHandler[IdlingEventArgs](self.on_idling)

    def start(self):
        uiapp.Idling += self.handler

    def stop(self, app, msg=None):
        try:
            app.Idling -= self.handler
        except Exception:
            pass
        if msg:
            self.log.append(msg)
        try:
            output.print_md("### Done")
            for line in self.log:
                output.print_md("- " + line)
        except Exception:
            pass

    def go_to(self, ui, view):
        """True when view is active; otherwise ask for it (once)."""
        if ui.ActiveView.Id == view.Id:
            self.requested = None
            self.wait = 0
            return True
        if self.requested != view.Id:
            ui.RequestViewChange(view)
            self.requested = view.Id
        self.wait += 1
        return False

    def on_idling(self, sender, args):
        app = sender
        try:
            args.SetRaiseWithoutDelay()
            ui = app.ActiveUIDocument
            if ui is None or not ui.Document.Equals(doc):
                self.stop(app, "Stopped: the active model changed.")
                return

            if self.state == "home":
                if self.go_to(ui, self.home) or self.wait > self.MAX_WAIT:
                    self.stop(app)
                return

            if self.state == "posted":
                # the posted Hide command has run when the selection is empty
                self.wait += 1
                try:
                    still = ui.Selection.GetReferences().Count > 0
                except Exception:
                    still = False
                if still and self.wait < self.MAX_WAIT:
                    return
                self.i += 1
                self.state = "open"
                self.wait = 0

            if self.i >= len(self.jobs):
                self.state = "home"
                return

            view, refs = self.jobs[self.i]
            if not self.go_to(ui, view):
                if self.wait > self.MAX_WAIT:
                    self.log.append("Skipped {} (could not open it)"
                                    .format(view.Name))
                    self.i += 1
                    self.requested = None
                    self.wait = 0
                return

            ui.Selection.SetReferences(refs)
            if app.CanPostCommand(hide_cmd):
                app.PostCommand(hide_cmd)
                self.log.append("{}: {} items hidden".format(view.Name,
                                                            refs.Count))
                self.state = "posted"
                self.wait = 0
            else:
                self.log.append("Skipped {} (Hide command not available)"
                                .format(view.Name))
                self.i += 1
        except Exception as err:
            self.stop(app, "Stopped with error: {}".format(err))


if len(jobs) == 1 and jobs[0][0].Id == active_view.Id:
    # simple case: only the active view
    uidoc.Selection.SetReferences(jobs[0][1])
    uiapp.PostCommand(hide_cmd)
    output.print_md("Hidden **{}** items in the active view. Use *Reveal "
                    "Hidden Elements* to bring them back."
                    .format(jobs[0][1].Count))
else:
    output.print_md("Hiding in **{}** views - Revit will open each view in "
                    "turn and return here. Please wait until it is back."
                    .format(len(jobs)))
    HideRunner(jobs, active_view).start()

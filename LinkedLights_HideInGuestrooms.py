# -*- coding: utf-8 -*-
__title__ = "Hide Linked\nGuestroom Lights"
__doc__ = (
    "Automatically hide linked light fixtures and lighting devices - also "
    "those inside model groups - that sit inside rooms whose Short Name "
    "parameter has any value (e.g. guestrooms). The rooms can come from "
    "the fixture's own link, any other link (e.g. the architectural model) "
    "or the host model's rooms / MEP spaces."
)

# =============================================================================
# HIDE LINKED GUESTROOM LIGHTS
# -----------------------------------------------------------------------------
# What it does
#   1. You choose the linked model(s) that hold the lighting.
#   2. You tick the level(s) to process. The list shows every level of the
#      chosen link(s) that has lighting elements, with their count; the
#      active view's level is ticked by default (matched by name or by
#      height, so link level "L05" ticks for host level "LEVEL 05").
#   3. Every Lighting Fixture and Lighting Device (switch, sensor ...) on
#      the chosen levels is located in a room /
#      space. The room is searched in: the fixture's own link, every other
#      loaded link (architectural model) and the host model (rooms and
#      spaces). Ceiling fixtures above the room's upper limit are caught by
#      also testing points 1, 3 and 6 ft below the fixture.
#      A fixture matches when that room's "Short Name" parameter has any
#      value - nothing has to be typed in (see ROOM_SHORT_NAME_PARAMS).
#      MODEL GROUPS: fixtures / devices inside linked model groups are
#      checked one by one and hidden individually (the rest of the group,
#      e.g. corridor lights, stays visible). Group members without a level
#      of their own use the level of their group.
#   4. The matching linked fixtures are selected in the active view and
#      Revit's "Hide in View > Elements" command is posted, so they are
#      hidden as soon as the script finishes (Revit 2024+ can hide linked
#      elements).
#      Run it once in each view where the fixtures must be hidden.
#
# Does NOT modify the linked files. The hide is a normal view-level hide:
# undo with "Reveal Hidden Elements" or Ctrl+Z.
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
    ViewType,
    XYZ,
)
from Autodesk.Revit.UI import PostableCommand, RevitCommandId
from System.Collections.Generic import List

uiapp = __revit__  # noqa: F821  (pyRevit global)
uidoc = uiapp.ActiveUIDocument
doc = uidoc.Document
view = doc.ActiveView
output = script.get_output()

# Room parameter(s) holding the short name. Any room where one of these has
# a value is treated as a guestroom - no values need to be typed in.
ROOM_SHORT_NAME_PARAMS = ["Short Name"]

# Test points below the fixture (feet) - ceiling lights often sit above the
# room's upper limit, so points straight below them are tested as well.
Z_DROPS = (0.0, 1.0, 3.0, 6.0)


# -----------------------------------------------------------------------------
# helpers
# -----------------------------------------------------------------------------
def element_id_value(eid):
    try:
        return eid.Value          # Revit 2024+
    except AttributeError:
        return eid.IntegerValue   # older


def split_list(text):
    return [t.strip() for t in (text or "").replace(";", ",").split(",")
            if t.strip()]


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


def own_room(fx, link_doc):
    """Room of the fixture in its own model, for the fixture's phase.
    FamilyInstance.Room is an indexed property in IronPython (Room[phase]),
    so the phase must be given explicitly."""
    try:
        phase = link_doc.GetElement(fx.CreatedPhaseId)
        if phase is None:
            return None
        rm = fx.Room[phase]
    except Exception:
        return None
    return rm if isinstance(rm, SpatialElement) else None


def room_short_name(room, param_names):
    for name in param_names:
        val = param_text(room.LookupParameter(name))
        if val:
            return val
    return ""


def fixture_point(elem):
    loc = elem.Location
    if isinstance(loc, LocationPoint):
        return loc.Point
    bb = elem.get_BoundingBox(None)
    if bb is not None:
        return (bb.Min + bb.Max) * 0.5
    return None


# Categories collected from the links: light fixtures AND lighting devices
# (switches, sensors, dimmers ...).
LIGHTING_CATEGORIES = (BuiltInCategory.OST_LightingFixtures,
                       BuiltInCategory.OST_LightingDevices)


def lighting_filter():
    cats = List[BuiltInCategory]()
    for c in LIGHTING_CATEGORIES:
        cats.Add(c)
    return ElementMulticategoryFilter(cats)


LEVEL_PARAMS = (BuiltInParameter.FAMILY_LEVEL_PARAM,
                BuiltInParameter.INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM,
                BuiltInParameter.SCHEDULE_LEVEL_PARAM,
                BuiltInParameter.INSTANCE_REFERENCE_LEVEL_PARAM)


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


def fixture_level(elem, link_doc, grp=None):
    """Return the fixture's Level element (or None). Model group members
    without a level of their own get the level of their group."""
    lvl = _own_level(elem, link_doc)
    if lvl is None and grp is not None:
        lvl = _own_level(grp, link_doc)
    return lvl


def _own_level(elem, link_doc):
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


NO_LEVEL = "<no level>"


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
    """Yield (room/space, source label) for every room or space found at the
    point or below it, nearest first."""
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


class Matcher(object):
    def __init__(self, param_names, wanted_values, keywords):
        self.param_names = param_names
        self.wanted = wanted_values
        self.keywords = keywords

    def check(self, room):
        """Return the room's short name if the room qualifies, else ''."""
        if not isinstance(room, SpatialElement):
            return ""
        short = room_short_name(room, self.param_names)
        if not short:
            return ""
        if self.wanted and short.upper() not in self.wanted:
            return ""
        if self.keywords:
            up = room_name(room).upper()
            if not any(k in up for k in self.keywords):
                return ""
        return short


# -----------------------------------------------------------------------------
# checks
# -----------------------------------------------------------------------------
if view.IsTemplate or view.ViewType in (ViewType.Schedule,
                                        ViewType.DrawingSheet,
                                        ViewType.ProjectBrowser,
                                        ViewType.SystemBrowser,
                                        ViewType.Legend):
    forms.alert("Open a plan, ceiling plan, section or 3D view first.",
                exitscript=True)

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


# -----------------------------------------------------------------------------
# user input
# -----------------------------------------------------------------------------
chosen = forms.SelectFromList.show(
    [LinkItem(li) for li in all_links],
    title="Linked model(s) holding the lighting fixtures / devices",
    multiselect=True,
    button_name="Next")
if not chosen:
    script.exit()
chosen_links = [c if isinstance(c, RevitLinkInstance) else c.item
                for c in chosen]

# --- gather fixtures and their levels --------------------------------------
# entries: (link, link doc, transform, fixture, level name, group)
# Lighting inside MODEL GROUPS is collected too (each member on its own).
entries = []
level_info = {}    # level name -> [host elevation, fixture count]
for link in chosen_links:
    ldoc = link.GetLinkDocument()
    tf = link.GetTotalTransform()
    for fx in (FilteredElementCollector(ldoc)
               .WherePasses(lighting_filter())
               .WhereElementIsNotElementType()):
        grp = top_group(fx, ldoc)
        lvl = fixture_level(fx, ldoc, grp)
        if lvl is not None:
            lname = lvl.Name
            elev = lvl.ProjectElevation + tf.Origin.Z
        else:
            lname, elev = NO_LEVEL, -1e9
        entries.append((link, ldoc, tf, fx, lname, grp))
        info = level_info.setdefault(lname, [elev, 0])
        info[0] = min(info[0], elev)
        info[1] += 1

if not entries:
    forms.alert("No lighting fixtures or devices found in the chosen "
                "link(s).",
                exitscript=True)


class LevelItem(forms.TemplateListItem):
    @property
    def name(self):
        return "{}   ({} lighting elements)".format(self.item,
                                           level_info[self.item][1])


level_names = sorted(level_info, key=lambda n: level_info[n][0])


def is_view_level(name):
    """Tick the link level that matches the active view's level by name OR
    by height (link "L05" = host "LEVEL 05"). No level in view = tick all."""
    gl = view.GenLevel
    if gl is None:
        return True
    if name.upper() == gl.Name.upper():
        return True
    return abs(level_info[name][0] - gl.ProjectElevation) <= 1.0  # feet


level_items = [LevelItem(n, checked=is_view_level(n)) for n in level_names]

chosen_levels = forms.SelectFromList.show(
    level_items,
    title="Levels to process (active view level is ticked)",
    multiselect=True,
    button_name="Next")
if not chosen_levels:
    script.exit()
chosen_levels = set(c if not hasattr(c, "item") else c.item
                    for c in chosen_levels)
entries = [e for e in entries if e[4] in chosen_levels]

matcher = Matcher(ROOM_SHORT_NAME_PARAMS, set(), [])

# -----------------------------------------------------------------------------
# collect
# -----------------------------------------------------------------------------
room_sources = build_room_sources(all_links)
refs = List[Reference]()
rows = []
stats = {"total": 0, "no_room": 0, "no_match": 0}
cat_count = {}
in_group = 0

with forms.ProgressBar(title="Checking linked lighting...",
                       cancellable=True) as pb:
    n = len(entries)
    for i, (link, ldoc, tf, fx, lname, grp) in enumerate(entries):
        if pb.cancelled:
            script.exit()
        pb.update_progress(i + 1, max(n, 1))
        stats["total"] += 1

        # candidate rooms: the fixture's own Room first, then every
        # room / space at (or below) the fixture in the host and links
        found = None
        any_room = False
        own = own_room(fx, ldoc)
        if own is not None:
            any_room = True
            if matcher.check(own):
                found = (own, ldoc.Title)
        if found is None:
            pt = fixture_point(fx)
            if pt is not None:
                for rm, src in rooms_at(tf.OfPoint(pt), room_sources):
                    any_room = True
                    if matcher.check(rm):
                        found = (rm, src)
                        break

        if found is None:
            stats["no_match" if any_room else "no_room"] += 1
            continue

        rm, src = found
        refs.Add(Reference(fx).CreateLinkReference(link))
        sym = getattr(fx, "Symbol", None)
        fam = sym.Family.Name if sym is not None else ""
        cat = fx.Category.Name if fx.Category is not None else ""
        cat_count[cat] = cat_count.get(cat, 0) + 1
        if grp is not None:
            in_group += 1
        rows.append([ldoc.Title, lname, cat, str(element_id_value(fx.Id)),
                     fam, grp.Name if grp is not None else "",
                     room_number(rm), room_name(rm),
                     matcher.check(rm), src])

# -----------------------------------------------------------------------------
# report
# -----------------------------------------------------------------------------
output.print_md("## Linked lights in short-name rooms - view: **{}**"
                .format(view.Name))
output.print_md("Levels: **{}**".format(", ".join(
    n for n in level_names if n in chosen_levels)))
output.print_md(
    "Elements checked: **{total}** | no room found: {no_room} | "
    "room has no Short Name value: {no_match}".format(**stats))
output.print_md("**Matching elements: {}**  ({})".format(
    len(rows), ", ".join("{}: {}".format(k, v)
                         for k, v in sorted(cat_count.items()))))
output.print_md("Of these, inside model groups: **{}**".format(in_group))
if rows:
    output.print_table(rows, columns=["Link", "Level", "Category",
                                      "Element Id", "Family",
                                      "Model Group",
                                      "Room No", "Room Name",
                                      "Room Short Name", "Room found in"])

if not rows:
    forms.alert("No linked lighting fixtures / devices matched.\n"
                "Check that the rooms (or spaces) are placed and that their "
                "'Short Name' parameter has a value.", exitscript=True)

try:
    uidoc.Selection.SetReferences(refs)
except Exception as err:
    forms.alert("Could not select linked elements (needs Revit 2023+):\n{}"
                .format(err), exitscript=True)

cmd = RevitCommandId.LookupPostableCommandId(PostableCommand.HideElements)
if cmd is not None and uiapp.CanPostCommand(cmd):
    # runs right after this script ends, on the current selection
    uiapp.PostCommand(cmd)
    output.print_md("Hide in View > Elements posted for **{}** elements. "
                    "Use *Reveal Hidden Elements* to bring them back."
                    .format(len(rows)))
else:
    forms.alert("The fixtures are selected - press EH (Hide in View > "
                "Elements) to hide them.")

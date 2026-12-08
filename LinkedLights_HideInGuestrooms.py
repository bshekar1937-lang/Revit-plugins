# -*- coding: utf-8 -*-
__title__ = "Hide Linked\nGuestroom Lights"
__doc__ = (
    "Hide linked light fixtures that sit inside rooms whose Short Name "
    "parameter has a value (e.g. guestrooms). The rooms can come from the "
    "fixture's own link, any other link (e.g. the architectural model) or "
    "the host model's rooms / MEP spaces."
)

# =============================================================================
# HIDE LINKED GUESTROOM LIGHTS
# -----------------------------------------------------------------------------
# What it does
#   1. You choose the linked model(s) that hold the light fixtures.
#   2. You tick the level(s) to process. The list shows every level of the
#      chosen link(s) that has light fixtures, with the fixture count; the
#      active view's level is ticked by default.
#   3. You enter the ROOM parameter that holds the short name
#      (default: Short Name) and, optionally, the exact short-name values
#      to hide (e.g. 3BA-C, 1BA-A). Blank = any room whose short name is
#      filled in.
#   4. Optionally you also limit by room-name keywords (blank = any room).
#   5. Every Lighting Fixture on the chosen levels is located in a room /
#      space. The room is searched in: the fixture's own link, every other
#      loaded link (architectural model) and the host model (rooms and
#      spaces). Ceiling fixtures above the room's upper limit are caught by
#      also testing points 1, 3 and 6 ft below the fixture.
#      A fixture matches when that room's short name is filled in / is one
#      of your values.
#   6. The matching linked fixtures are selected in the active view and
#      Revit's "Hide in View > Elements" command is posted, so they are
#      hidden as soon as the script finishes (Revit 2024+ can hide linked
#      elements). You can instead choose "Select only".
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
    FilteredElementCollector,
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


LEVEL_PARAMS = (BuiltInParameter.FAMILY_LEVEL_PARAM,
                BuiltInParameter.INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM,
                BuiltInParameter.SCHEDULE_LEVEL_PARAM,
                BuiltInParameter.INSTANCE_REFERENCE_LEVEL_PARAM)


def fixture_level(elem, link_doc):
    """Return the fixture's Level element (or None)."""
    lid = elem.LevelId
    if lid is None or lid == ElementId.InvalidElementId:
        lid = None
        for bip in LEVEL_PARAMS:
            p = elem.get_Parameter(bip)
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
    title="Linked model(s) holding the light fixtures",
    multiselect=True,
    button_name="Next")
if not chosen:
    script.exit()
chosen_links = [c if isinstance(c, RevitLinkInstance) else c.item
                for c in chosen]

# --- gather fixtures and their levels --------------------------------------
# entries: (link, link doc, transform, fixture, level name)
entries = []
level_info = {}    # level name -> [host elevation, fixture count]
for link in chosen_links:
    ldoc = link.GetLinkDocument()
    tf = link.GetTotalTransform()
    for fx in (FilteredElementCollector(ldoc)
               .OfCategory(BuiltInCategory.OST_LightingFixtures)
               .WhereElementIsNotElementType()):
        lvl = fixture_level(fx, ldoc)
        if lvl is not None:
            lname = lvl.Name
            elev = lvl.ProjectElevation + tf.Origin.Z
        else:
            lname, elev = NO_LEVEL, -1e9
        entries.append((link, ldoc, tf, fx, lname))
        info = level_info.setdefault(lname, [elev, 0])
        info[0] = min(info[0], elev)
        info[1] += 1

if not entries:
    forms.alert("No light fixtures found in the chosen link(s).",
                exitscript=True)


class LevelItem(forms.TemplateListItem):
    @property
    def name(self):
        return "{}   ({} fixtures)".format(self.item,
                                           level_info[self.item][1])


view_level = view.GenLevel.Name if view.GenLevel is not None else None
level_names = sorted(level_info, key=lambda n: level_info[n][0])
level_items = [LevelItem(n, checked=(view_level is None
                                     or n.upper() == view_level.upper()))
               for n in level_names]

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

pn_text = forms.ask_for_string(
    default="Short Name",
    prompt="ROOM parameter that holds the short name\n"
           "(several names allowed, comma separated):",
    title="Room short name parameter")
if pn_text is None:
    script.exit()
param_names = split_list(pn_text)
if not param_names:
    forms.alert("The parameter name cannot be empty.", exitscript=True)

val_text = forms.ask_for_string(
    default="",
    prompt="Room short-name values to hide, comma separated "
           "(e.g. 3BA-C, 1BA-A).\n"
           "Leave BLANK = every room whose short name is filled in:",
    title="Room short name values")
if val_text is None:
    script.exit()
wanted_values = set(v.upper() for v in split_list(val_text))

kw_text = forms.ask_for_string(
    default="",
    prompt="Optional: room NAME must also contain one of these words\n"
           "(e.g. GUEST, BEDROOM). Leave BLANK = any room name:",
    title="Room name keywords (optional)")
if kw_text is None:
    script.exit()
keywords = [k.upper() for k in split_list(kw_text)]

matcher = Matcher(param_names, wanted_values, keywords)

# -----------------------------------------------------------------------------
# collect
# -----------------------------------------------------------------------------
room_sources = build_room_sources(all_links)
refs = List[Reference]()
rows = []
stats = {"total": 0, "no_room": 0, "no_match": 0}

with forms.ProgressBar(title="Checking linked light fixtures...",
                       cancellable=True) as pb:
    n = len(entries)
    for i, (link, ldoc, tf, fx, lname) in enumerate(entries):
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
        fam = fx.Symbol.Family.Name if fx.Symbol else ""
        rows.append([ldoc.Title, lname, str(element_id_value(fx.Id)), fam,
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
    "Fixtures checked: **{total}** | no room found: {no_room} | "
    "room without matching short name: {no_match}".format(**stats))
output.print_md("**Matching fixtures: {}**".format(len(rows)))
if rows:
    output.print_table(rows, columns=["Link", "Level", "Element Id", "Family",
                                      "Room No", "Room Name",
                                      "Room Short Name", "Room found in"])

if not rows:
    forms.alert("No linked light fixtures matched.\n"
                "Check the parameter name / values and that the rooms "
                "(or spaces) exist and are placed.", exitscript=True)

action = forms.CommandSwitchWindow.show(
    ["Hide in active view", "Select only"],
    message="{} linked fixtures found. What next?".format(len(rows)))
if not action:
    script.exit()

try:
    uidoc.Selection.SetReferences(refs)
except Exception as err:
    forms.alert("Could not select linked elements (needs Revit 2023+):\n{}"
                .format(err), exitscript=True)

if action == "Hide in active view":
    cmd = RevitCommandId.LookupPostableCommandId(PostableCommand.HideElements)
    if cmd is not None and uiapp.CanPostCommand(cmd):
        # runs right after this script ends, on the current selection
        uiapp.PostCommand(cmd)
        output.print_md("Hide in View > Elements posted for **{}** fixtures. "
                        "Use *Reveal Hidden Elements* to bring them back."
                        .format(len(rows)))
    else:
        forms.alert("The fixtures are selected - press EH (Hide in View > "
                    "Elements) to hide them.")
else:
    output.print_md("**{}** linked fixtures selected.".format(len(rows)))

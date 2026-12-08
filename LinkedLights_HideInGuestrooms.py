# -*- coding: utf-8 -*-
__title__ = "Hide Linked\nGuestroom Lights"
__doc__ = (
    "Find light fixtures inside linked models that sit in guestrooms and "
    "carry a Short Name value, then hide them in the active view. The room "
    "can come from the same link, any other link (e.g. the architectural "
    "model) or the host model's rooms / MEP spaces."
)

# =============================================================================
# HIDE LINKED GUESTROOM LIGHTS
# -----------------------------------------------------------------------------
# What it does
#   1. You choose the linked model(s) that hold the light fixtures.
#   2. You enter the room-name keywords that mean "guestroom"
#      (default: GUEST, BEDROOM, APARTMENT, SUITE, KING, QUEEN) and the
#      words that must NOT match (default: CORRIDOR, LOBBY, BOH, STAIR).
#   3. You enter the "short name" parameter name(s) (default: Short Name)
#      and, optionally, the exact short-name values to hide (e.g. L5, EM1).
#      Blank values = any fixture whose short name is filled in.
#   4. Every Lighting Fixture in the chosen links is tested:
#        - short name parameter (instance first, then type) is filled in /
#          matches one of your values, AND
#        - it is inside a room / space whose name contains a keyword.
#      The room is searched in: the fixture's own link, every other loaded
#      link (architectural model) and the host model (rooms and spaces).
#      Ceiling fixtures above the room's upper limit are caught by also
#      testing points 1, 3 and 6 ft below the fixture.
#   5. The matching linked fixtures are selected in the active view and
#      Revit's "Hide in View > Elements" command is posted, so they are
#      hidden as soon as the script finishes (Revit 2024+ can hide linked
#      elements). You can instead choose "Select only" and hide/override
#      them yourself.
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
    FilteredElementCollector,
    LocationPoint,
    PostableCommand,
    Reference,
    RevitLinkInstance,
    StorageType,
    ViewType,
    XYZ,
)
from Autodesk.Revit.UI import RevitCommandId
from System.Collections.Generic import List

uiapp = __revit__  # noqa: F821  (pyRevit global)
uidoc = uiapp.ActiveUIDocument
doc = uidoc.Document
view = doc.ActiveView
output = script.get_output()

# Test points below the fixture (feet) - ceiling lights often sit above the
# room's upper limit, so a point straight below them is tested as well.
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


def get_short_name(elem, link_doc, param_names):
    """Instance parameter first, then type parameter."""
    for name in param_names:
        val = param_text(elem.LookupParameter(name))
        if val:
            return val
    etype = link_doc.GetElement(elem.GetTypeId())
    if etype is not None:
        for name in param_names:
            val = param_text(etype.LookupParameter(name))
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


def room_name(room):
    if room is None:
        return ""
    p = room.get_Parameter(BuiltInParameter.ROOM_NAME)
    name = param_text(p) or (room.Name or "")
    return name


def is_guestroom(name, keywords, excludes):
    up = name.upper()
    if not up:
        return False
    if any(x in up for x in excludes):
        return False
    return any(k in up for k in keywords)


def placed_room_count(d):
    return (FilteredElementCollector(d)
            .OfCategory(BuiltInCategory.OST_Rooms)
            .WhereElementIsNotElementType()
            .GetElementCount())


# -----------------------------------------------------------------------------
# room sources: (document, transform host->that doc, label)
# -----------------------------------------------------------------------------
def build_room_sources(all_links):
    sources = []
    # host model rooms / spaces (identity transform)
    sources.append((doc, None, "Host"))
    for li in all_links:
        ldoc = li.GetLinkDocument()
        if ldoc is None:
            continue
        if placed_room_count(ldoc) == 0:
            continue
        # host -> link coordinates
        sources.append((ldoc, li.GetTotalTransform().Inverse, ldoc.Title))
    return sources


def find_room(host_pt, sources):
    """Return (room name, source label) of the first room/space found."""
    for drop in Z_DROPS:
        pt = XYZ(host_pt.X, host_pt.Y, host_pt.Z - drop)
        for sdoc, inv_tf, label in sources:
            local = inv_tf.OfPoint(pt) if inv_tf is not None else pt
            try:
                rm = sdoc.GetRoomAtPoint(local)
            except Exception:
                rm = None
            if rm is not None:
                return room_name(rm), label
            try:
                sp = sdoc.GetSpaceAtPoint(local)
            except Exception:
                sp = None
            if sp is not None:
                return room_name(sp), label + " (space)"
    return "", ""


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

kw_text = forms.ask_for_string(
    default="GUEST, BEDROOM, APARTMENT, SUITE, KING, QUEEN",
    prompt="Room name keywords that mean GUESTROOM (comma separated):",
    title="Guestroom keywords")
if kw_text is None:
    script.exit()
keywords = [k.upper() for k in split_list(kw_text)]

ex_text = forms.ask_for_string(
    default="CORRIDOR, LOBBY, BOH, STAIR, SHAFT",
    prompt="Room name words to EXCLUDE (comma separated, blank = none):",
    title="Exclude rooms")
if ex_text is None:
    script.exit()
excludes = [k.upper() for k in split_list(ex_text)]

pn_text = forms.ask_for_string(
    default="Short Name",
    prompt="Short-name parameter name(s), comma separated\n"
           "(instance checked first, then type):",
    title="Short name parameter")
if pn_text is None:
    script.exit()
param_names = split_list(pn_text)

val_text = forms.ask_for_string(
    default="",
    prompt="Short-name values to hide, comma separated (e.g. L5, EM1).\n"
           "Leave BLANK to hide every fixture whose short name is filled in:",
    title="Short name values")
if val_text is None:
    script.exit()
wanted_values = set(v.upper() for v in split_list(val_text))

if not keywords or not param_names:
    forms.alert("Keywords and parameter name cannot be empty.",
                exitscript=True)

# -----------------------------------------------------------------------------
# collect
# -----------------------------------------------------------------------------
room_sources = build_room_sources(all_links)
refs = List[Reference]()
rows = []
stats = {"total": 0, "no_short": 0, "value_skip": 0, "no_room": 0,
         "not_guest": 0}

with forms.ProgressBar(title="Checking linked light fixtures...",
                       cancellable=True) as pb:
    for li_item in chosen:
        link = li_item if isinstance(li_item, RevitLinkInstance) \
            else li_item.item
        ldoc = link.GetLinkDocument()
        tf = link.GetTotalTransform()
        fixtures = list(FilteredElementCollector(ldoc)
                        .OfCategory(BuiltInCategory.OST_LightingFixtures)
                        .WhereElementIsNotElementType())
        n = len(fixtures)
        for i, fx in enumerate(fixtures):
            if pb.cancelled:
                script.exit()
            pb.update_progress(i + 1, max(n, 1))
            stats["total"] += 1

            short = get_short_name(fx, ldoc, param_names)
            if not short:
                stats["no_short"] += 1
                continue
            if wanted_values and short.upper() not in wanted_values:
                stats["value_skip"] += 1
                continue

            # room: own Room property first (same link), then point search
            rname, src = "", ""
            try:
                own = fx.Room
            except Exception:
                own = None
            if own is not None:
                rname, src = room_name(own), ldoc.Title
            if not is_guestroom(rname, keywords, excludes):
                pt = fixture_point(fx)
                if pt is None:
                    stats["no_room"] += 1
                    continue
                rname, src = find_room(tf.OfPoint(pt), room_sources)
            if not rname:
                stats["no_room"] += 1
                continue
            if not is_guestroom(rname, keywords, excludes):
                stats["not_guest"] += 1
                continue

            refs.Add(Reference(fx).CreateLinkReference(link))
            fam = fx.Symbol.Family.Name if fx.Symbol else ""
            rows.append([ldoc.Title, str(element_id_value(fx.Id)), short,
                         fam, rname, src])

# -----------------------------------------------------------------------------
# report
# -----------------------------------------------------------------------------
output.print_md("## Linked guestroom lights - view: **{}**".format(view.Name))
output.print_md(
    "Fixtures checked: **{total}** | no short name: {no_short} | "
    "short name not in list: {value_skip} | no room found: {no_room} | "
    "room not a guestroom: {not_guest}".format(**stats))
output.print_md("**Matching fixtures: {}**".format(len(rows)))
if rows:
    output.print_table(rows, columns=["Link", "Element Id", "Short Name",
                                      "Family", "Room", "Room found in"])

if not rows:
    forms.alert("No linked light fixtures matched.\n"
                "Check the keywords, the parameter name and that the rooms "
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

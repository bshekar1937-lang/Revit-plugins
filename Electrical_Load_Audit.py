# -*- coding: utf-8 -*-
__title__ = "Electrical Load Audit"
__doc__ = (
    "Walks the electrical hierarchy (panel > circuit > element > sub-panel) "
    "and lists every connected element whose power connector has no "
    "Apparent Load or no Load Classification. Each element is reported with "
    "its room (host model, linked model or MEP space). Results appear as a "
    "preview panel (summary, searchable tree, live schematic, fix list, "
    "issues by room, select / zoom in Revit), and a 2D schematic can be "
    "drawn in a new drafting view with the problem elements in red."
)

# =============================================================================
# ELECTRICAL LOAD AUDIT  -  missing load values / load classifications
# -----------------------------------------------------------------------------
# What it does
#   1. You pick the panels to audit (Revit selection is used if it already
#      holds electrical equipment; otherwise a list is shown - [ROOT] panels
#      are main sources that are not fed by any other panel).
#   2. The tool walks the hierarchy exactly as Revit circuits it:
#         Panel
#           +- Circuit (number, load name, circuit load, classifications)
#                +- Element  (family : type, room, load, classification)
#                +- Sub-panel / transformer  -> walked the same way
#   3. Every element's POWER connector(s) are read (Apparent Load and Load
#      Classification are connector parameters set in the family). An
#      element is flagged when:
#         - its total apparent load is 0 VA            -> "NO LOAD"
#         - its load classification is <None>          -> "NO CLASSIFICATION"
#         - (optional) its classification is "Other"   -> also flagged
#         - its classification is not project standard, i.e. does not
#           start with an approved prefix (default "JAC_EL", asked at
#           start, comma separated)        -> "NON-STANDARD CLASSIFICATION"
#           Own card "Not JAC_EL classification" + Issue filter; the bulk
#           fix lists the approved (JAC_EL_...) classifications first.
#      Sub-panels / transformers that feed circuits are not flagged: their
#      load is calculated by Revit from the elements downstream.
#   4. Circuits are flagged when the circuit load is 0 VA or the circuit has
#      no load classification.
#   5. Room names come from (in order): the host model room, a room in any
#      loaded linked model, then an MEP space. Ceiling-mounted items above a
#      room's upper limit are also tested 300 mm above their level.
#   6. Optional: elements with a power connector that are NOT on any circuit
#      are listed in their own group, sorted by room.
#
# Preview panel - MODELESS: it stays open while you keep working in Revit
# (select, edit, run other commands). Every model action from the panel
# (select, zoom, write comments, bulk fix, draw, re-run) is queued through
# a Revit ExternalEvent and runs as soon as Revit is idle - finish or Esc
# out of any running command first. "Re-run audit" reads the model again
# after your manual fixes; "Find Revit selection" locates the element you
# picked in Revit in the tree and schematic.
#
#   - Summary cards: panels, elements checked, issues, no load, no
#     classification, not on a circuit.
#   - Hierarchy tree with search box and "show only branches with issues";
#     issue chips on every row, "n below" counts on panels / circuits.
#   - Details card for the picked item with Select in model / Zoom to
#     element / Select issues below (whole panel or circuit at once).
#   - Tabs: SCHEMATIC PREVIEW (exactly the layout the drafting view will
#     get; zoom slider, Fit, Ctrl + wheel, click a box to pick it,
#     double-click to zoom to it in Revit), FIX LIST (sortable by
#     hierarchy / room / issue / category / element) and ISSUES BY ROOM
#     (double-click a room to select its problem elements).
#   - Footer: select all problem elements, report to the pyRevit output
#     window (clickable tree + tables), CSV export, and "Create drafting
#     view schematic".
#
# Drafting view schematic
#   - Left-to-right tree in a NEW drafting view, problem boxes and text in
#     red, panels in blue, room names in every element box. Uses the same
#     "issues only" filter as the preview.
#
# 3D preview  (tab next to the schematic preview)
#   - Fast WPF 3D view of the audited fixtures at their real positions:
#     issues red, OK elements grey (optional), panels blue, the picked item
#     yellow with lines from its panel to every element on its circuit(s).
#     Follows the Level / Category / Issue filters. Left-drag rotate,
#     right-drag pan, wheel zoom, click to pick (syncs tree / details),
#     double-click to zoom to it in Revit; Fit all / Focus selected / Iso /
#     Top buttons.
#   - "Show in Revit 3D view": opens a "Load Audit 3D" view section-boxed
#     (+1 m) around the picked element / branch (or the filtered problems)
#     with the filtered problem elements in solid red.
#   - "Assign classification (one shot)...": picks categories (Lighting
#     Fixtures, Electrical Fixtures, Electrical Equipment...), a scope
#     (whole model / audited / problems only) and ONE load classification
#     (or creates a new one, e.g. JAC_EL_Lighting, if it is not in the
#     project). Writes it to the power connector's Load Classification
#     (per family type, families linked + reloaded as in the bulk fix) and
#     to the project parameter 'JAC_EL_Load Classsification' (any spelling
#     starting 'JAC_EL_Load Class...'); the parameter is created as an
#     instance text parameter (group Electrical) on those categories if the
#     project does not have it - taken from the current shared parameter
#     file when it is defined there, otherwise from a small file of its own.
#     Different classifications per fixture (e.g. Electrical Fixtures):
#     pick "= Each fixture's own JAC_EL_Load Classsification value" in step
#     3 - every fixture's connector gets the classification named in its own
#     parameter (missing classifications are created; per family type when
#     all its fixtures agree, per instance when they differ). Or use "Fix
#     loads in bulk" (a classification per type / instance row): "Fill class
#     from JAC_EL parameter" pre-fills the rows and "Also fill JAC_EL_Load
#     Classsification" writes the parameter with what you pick.
#   - "Standardise classification (2 steps)...":
#     STEP 1 checks every family type of the chosen categories for the
#     'JAC_EL_Load Classsification' parameter, lists the types without it
#     and adds it to them (project parameter on the categories, re-using the
#     GUID of the shared parameter already in some families so no duplicate
#     appears). STEP 2 opens the bulk fix list with only the fixtures whose
#     connector classification or JAC_EL parameter is missing / not
#     JAC_EL: rows are pre-filled from a correct JAC_EL value; pick a
#     JAC_EL classification per type (or per instance) and both the
#     connector and the parameter are written.
#   - "3D view on click": clicking one element (tree, schematic, 3D preview,
#     fix list) opens a "Load Audit 3D - Element" view in Revit, section-boxed
#     tightly around just that element (ELEMENT_3D_PAD_MM), the element in
#     red, zoomed to fit. "Isolate element" hides everything else.
#     Clicking a circuit / panel boxes its problem elements together.
#
# Level filter
#   - Every fixture gets a level (its own level, its level parameters, or
#     the nearest level below it) shown in boxes, details, fix list, rooms,
#     CSV and report.
#   - The "Level" drop-down in the preview (with issue / fixture counts per
#     level) filters the tree, schematic preview, summary cards, fix list,
#     issues by room, comment writing, bulk fix, select all, the output
#     report and the drafting view (its name and title carry the level).
#     Panels / circuits stay visible when they feed fixtures on that level.
#
# Category filter
#   - "Category" drop-down: All categories / Electrical Fixtures /
#     Electrical Equipment / Lighting Fixtures / Lighting Devices / ...
#     (only categories present, with issue counts, sorted by issues). It
#     filters like Level and Issue; all three combine.
#   - Every element box shows its category, Mark, level and Comments, and
#     the fix list has a Category column, so fixtures are easy to identify.
#   - Comment tokens include {category}, {level} and {mark}; the default
#     note is "LOAD AUDIT: {category} - {issue} - {room} - {circuit}".
#
# Excel export
#   - "Export Excel..." (footer and Fix list tab) writes a formatted .xlsx
#     (no Excel needed): Summary, Fix list (current filters + sort, with
#     empty "Fixed?" / "Remarks" columns for the team), By room and By
#     family type, frozen header rows and auto-filters.
#
# Issue filter / selection
#   - "Issue" drop-down: All issues / No apparent load / No load
#     classification / Not on any circuit (counts for the current level).
#     It filters everything the Level filter does; "Select these in Revit"
#     selects every element matching both filters.
#   - The summary cards are clickable: e.g. click "No apparent load" to
#     show ONLY those elements (tree, schematic, fix list, rooms) AND select
#     them in Revit at once. The active card is highlighted and a banner
#     above the tabs says what is shown ("Show all issues" clears it).
#     "No load classification" and "Classification = Other" are separate.
#
# Comments
#   - Every fixture's Comments parameter is read and shown in the tree,
#     details card, schematic boxes, fix list, CSV and output report (a
#     load note left in Comments is visible next to the missing load).
#   - Fix list tab: "Write comments" stamps a fix note on problem fixtures
#     (all / issues below the selected panel or circuit / selected rows),
#     e.g. "LOAD AUDIT: {issue} - {room} - {circuit}". Tokens: {issue}
#     {room} {circuit} {panel} {load} {class} {family} {id} {date}.
#     "Add to existing" keeps other comment text and replaces an older
#     audit note; "Replace existing" overwrites Comments. "Remove audit
#     notes" deletes only notes starting with the fixed text before the
#     first token (e.g. "LOAD AUDIT:"). Filter / schedule / tag on Comments
#     to work through the fixes.
#
# Fix loads in bulk  (button in the preview footer)
#   - Lists the family TYPES of the problem fixtures (all / below the picked
#     panel or circuit / selected fix-list rows) with count, issue, current
#     load / class and Comments. Type a load (VA) and pick a classification
#     per row, or use "Set all rows", or "Fill load from Comments" (reads
#     '1.2 kW', '150 VA', '60W' ...; kW is taken as kVA).
#   - Apparent Load / Load Classification belong to the family's power
#     connector, so each family is opened, its connector is linked to TYPE
#     parameters "Apparent Load" / "Load Classification" (an existing link
#     is reused; nothing is reloaded then) and loaded back keeping project
#     values. The values are then written to each type in one transaction.
#   - "Write to": FAMILY TYPE (one row per type, every instance of it) or
#     EACH INSTANCE (one row per fixture with level / room / mark; load and
#     classification written on that instance only, in the same step).
#     Instance mode links unlinked connectors to INSTANCE parameters; a
#     family already linked to a type parameter is reported instead.
#   - New parameters start at the connector's current value in every
#     family type, so fixtures that were already right keep their values.
#   - The audit runs again and the preview reopens with the new state.
#     In-place families, formula-driven and unbalanced connectors are
#     reported instead of changed.
#
# MODIFIES THE MODEL ONLY WHEN YOU ASK:
#   - "Fix loads": the affected families (connector linked to type
#     parameters, reloaded) and those types' load / classification values.
#   - "Write comments" / "Remove audit notes": the Comments parameter of
#     the chosen problem fixtures (one transaction each, one Undo).
#   - "Create drafting view schematic": one drafting view, its detail
#     lines / text notes and up to four "LoadAudit" text types.
#
# Revit versions: 2023, 2024, 2025, 2026, 2027 (pyRevit, IronPython engine).
# =============================================================================

# Keeps this script's engine alive after it returns, so the FLOATING
# preview panel (and its Revit actions) keep working while you use Revit.
# INSTALL: name this file  script.py  inside the .pushbutton folder and put
# a  bundle.yaml  next to it containing:
#     engine:
#       persistent: true
# Without a persistent engine the floating panel opens but stops reacting
# to clicks; untick "Floating panel" at start to use the classic panel.
__persistentengine__ = True

import codecs
import datetime
import re

from Autodesk.Revit import DB, UI
from Autodesk.Revit.DB.Electrical import (
    ElectricalLoadClassification, ElectricalSystem, ElectricalSystemType
)
from pyrevit import forms, revit, script

from System.Collections.Generic import List

# WPF - preview panel built partly in code.
import clr
import System
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
try:
    clr.AddReference("WindowsFormsIntegration")
    from System.Windows.Forms.Integration import ElementHost
except Exception:
    ElementHost = None
from System.Windows import (
    CornerRadius, FontWeights, SystemParameters, TextWrapping, Thickness
)
from System.Windows.Controls import (
    Border, Canvas, ColumnDefinition, ComboBoxItem, Grid, ListViewItem,
    Orientation,
    StackPanel, TextBlock, TreeViewItem
)
from System.Windows.Documents import LineBreak, Run
from System.Windows.Input import Cursors, Keyboard, ModifierKeys, Mouse
# Int32Collection lives in System.Windows.Media (NOT Media3D).
from System.Windows.Media import (
    BrushConverter, Color as WpfColor, Int32Collection, ScaleTransform,
    SolidColorBrush, VisualTreeHelper
)
from System.Windows.Media.Media3D import (
    AmbientLight, DiffuseMaterial, DirectionalLight, EmissiveMaterial,
    GeometryModel3D, MaterialGroup, MeshGeometry3D,
    Model3DGroup, ModelVisual3D, PerspectiveCamera, Point3D,
    Point3DCollection, RayMeshGeometry3DHitTestResult, Vector3D
)
import math
from System.Windows.Shapes import Line as WpfLine


doc = revit.doc
uidoc = revit.uidoc
output = script.get_output()

TITLE = "Electrical Load Audit"
ZERO_LOAD_VA = 0.01             # loads below this are treated as missing

# Schematic layout - all sizes are PAPER millimetres; they are multiplied by
# the view scale so the drawing prints at these sizes on a sheet.
VIEW_SCALE = 50
TEXT_MM = 2.0                   # text height
TITLE_TEXT_MM = 3.5
LINE_PITCH_MM = 3.6             # text line spacing used to size the boxes
BOX_PAD_MM = 1.5
BOX_W_MM = 66.0
COL_PITCH_MM = 86.0             # left edge to left edge of tree columns
ROW_GAP_MM = 3.0
MAX_CHARS = 42                  # longer text lines are shortened
LARGE_SCHEMATIC = 1500          # ask before drawing more boxes than this

# Project-standard load classifications: a fixture whose classification does
# not start with one of these prefixes is flagged "NON-STANDARD
# CLASSIFICATION" (the prefixes can be changed when the tool starts).
DEFAULT_APPROVED_PREFIXES = u"JAC_EL"
APPROVED_PREFIXES = []          # filled from the options at start-up


def is_approved_class(name):
    if not APPROVED_PREFIXES:
        return True
    text = (name or u"").strip().lower()
    return any(text.startswith(prefix.lower())
               for prefix in APPROVED_PREFIXES)


def approved_label():
    return u" / ".join(APPROVED_PREFIXES) or u"approved"


# Comments written on problem fixtures from the preview panel.
COMMENT_TEMPLATE = u"LOAD AUDIT: {category} - {issue} - {room} - {circuit}"
COMMENT_SEPARATOR = u" | "
COMMENT_TOKENS = (u"{category} {issue} {room} {level} {circuit} {panel} "
                  u"{load} {class} {family} {mark} {id} {date}")

POWER_SYSTEM_TYPES = set()
for _name in ("PowerCircuit", "PowerBalanced", "PowerUnBalanced"):
    _value = getattr(ElectricalSystemType, _name, None)
    if _value is not None:
        POWER_SYSTEM_TYPES.add(_value)

# Categories searched for elements that are not on any circuit.
UNCONNECTED_CATEGORY_NAMES = (
    "OST_ElectricalFixtures", "OST_LightingFixtures", "OST_LightingDevices",
    "OST_ElectricalEquipment", "OST_MechanicalEquipment",
    "OST_CommunicationDevices", "OST_DataDevices", "OST_FireAlarmDevices",
    "OST_SecurityDevices", "OST_NurseCallDevices", "OST_TelephoneDevices",
    "OST_SpecialityEquipment", "OST_PlumbingFixtures", "OST_GenericModel",
)


# =============================================================================
# Small helpers
# =============================================================================
def element_id_value(element_id):
    """ElementId -> integer (ElementId.IntegerValue was removed in 2026)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def mm_to_internal(value):
    try:
        unit_id = DB.UnitTypeId.Millimeters
    except AttributeError:
        return DB.UnitUtils.ConvertToInternalUnits(
            value, DB.DisplayUnitType.DUT_MILLIMETERS
        )
    return DB.UnitUtils.ConvertToInternalUnits(value, unit_id)


def internal_to_va(value):
    try:
        return DB.UnitUtils.ConvertFromInternalUnits(
            value, DB.UnitTypeId.VoltAmperes
        )
    except Exception:
        try:
            return DB.UnitUtils.ConvertFromInternalUnits(
                value, DB.DisplayUnitType.DUT_VOLT_AMPERES
            )
        except Exception:
            return value


def bip(name):
    """BuiltInParameter by name, or None on versions that lack it."""
    return getattr(DB.BuiltInParameter, name, None)


def param_string(element, built_in_name, fallback=""):
    if element is None:
        return fallback
    built_in = bip(built_in_name)
    if built_in is None:
        return fallback
    parameter = element.get_Parameter(built_in)
    if parameter is None or not parameter.HasValue:
        return fallback
    text = parameter.AsString() or parameter.AsValueString()
    return text or fallback


def shorten(text, limit=MAX_CHARS):
    text = (text or "").replace("\r", " ").replace("\n", " ")
    if len(text) <= limit:
        return text
    return text[:limit - 3] + "..."


def natural_key(text):
    return [int(part) if part.isdigit() else part.lower()
            for part in re.split(r"(\d+)", text or "")]


def html_escape(text):
    return (u"{}".format(text or "").replace("&", "&amp;")
            .replace("<", "&lt;").replace(">", "&gt;"))


def family_type_name(element):
    try:
        symbol = element.Symbol
        return u"{} : {}".format(symbol.Family.Name, element.Name)
    except Exception:
        try:
            return element.Name
        except Exception:
            return "Element"


def category_name(element):
    try:
        return element.Category.Name
    except Exception:
        return ""


def is_equipment(element):
    try:
        return (element_id_value(element.Category.Id)
                == int(DB.BuiltInCategory.OST_ElectricalEquipment))
    except Exception:
        return False


def panel_name(element):
    name = param_string(element, "RBS_ELEC_PANEL_NAME")
    return name or family_type_name(element)


def format_va(value):
    if value is None:
        return "?"
    if value >= 1000.0:
        return "{:,.2f} kVA".format(value / 1000.0)
    return "{:,.0f} VA".format(value)


# =============================================================================
# Connector reading  (Apparent Load / Load Classification)
# =============================================================================
def power_connectors(element):
    try:
        manager = element.MEPModel.ConnectorManager
    except Exception:
        return []
    if manager is None:
        return []
    found = []
    for connector in manager.Connectors:
        try:
            if connector.Domain != DB.Domain.DomainElectrical:
                continue
            if connector.ElectricalSystemType in POWER_SYSTEM_TYPES:
                found.append(connector)
        except Exception:
            continue
    return found


def connector_value(info, built_in_name):
    built_in = bip(built_in_name)
    if info is None or built_in is None:
        return None
    try:
        value = info.GetConnectorParameterValue(DB.ElementId(built_in))
    except Exception:
        return None
    if value is None:
        return None
    return getattr(value, "Value", None)


def lookup_parameter(element, names):
    """Instance parameter first, then type parameter, by name."""
    holders = [element]
    try:
        holders.append(doc.GetElement(element.GetTypeId()))
    except Exception:
        pass
    for holder in holders:
        if holder is None:
            continue
        for name in names:
            parameter = holder.LookupParameter(name)
            if parameter is not None and parameter.HasValue:
                return parameter
    return None


def read_element_load(element):
    """Returns dict(load_va, class_name, class_ok, load_ok, source)."""
    total = 0.0
    any_load_read = False
    class_names = []
    class_missing = False       # a connector explicitly has <None>
    connectors = power_connectors(element)

    for connector in connectors:
        try:
            info = connector.GetMEPConnectorInfo()
        except Exception:
            info = None
        load = connector_value(info, "RBS_ELEC_APPARENT_LOAD")
        phase_total = 0.0
        phase_read = False
        for phase in ("RBS_ELEC_APPARENT_LOAD_PHASE1",
                      "RBS_ELEC_APPARENT_LOAD_PHASE2",
                      "RBS_ELEC_APPARENT_LOAD_PHASE3"):
            value = connector_value(info, phase)
            if value is not None:
                phase_total += value
                phase_read = True
        if load is not None or phase_read:
            any_load_read = True
            total += max(load or 0.0, phase_total)

        class_id = connector_value(info, "RBS_ELEC_LOAD_CLASSIFICATION")
        if isinstance(class_id, DB.ElementId):
            if class_id == DB.ElementId.InvalidElementId:
                class_missing = True
            else:
                classification = doc.GetElement(class_id)
                if classification is None:
                    class_missing = True
                else:
                    class_names.append(classification.Name)

    source = "connector"
    # Fallback: parameters by name (families that expose the values).
    if not any_load_read:
        parameter = lookup_parameter(element, ("Apparent Load",))
        if parameter is not None:
            any_load_read = True
            total = parameter.AsDouble()
            source = "parameter"
    if not class_names and not class_missing:
        parameter = lookup_parameter(element, ("Load Classification",))
        if parameter is not None:
            if parameter.StorageType == DB.StorageType.ElementId:
                classification = doc.GetElement(parameter.AsElementId())
                if classification is not None:
                    class_names.append(classification.Name)
                    class_missing = False
                else:
                    class_missing = True
            else:
                text = parameter.AsString() or parameter.AsValueString()
                if text:
                    class_names.append(text)
                    class_missing = False
                else:
                    class_missing = True

    load_va = internal_to_va(total) if any_load_read else None
    unique_classes = []
    for name in class_names:
        if name not in unique_classes:
            unique_classes.append(name)
    return {
        "connectors": len(connectors),
        "load_va": load_va,
        "load_read": any_load_read,
        "classes": unique_classes,
        "class_missing": class_missing or not unique_classes,
        "source": source,
    }


# =============================================================================
# Room lookup  (host room -> linked room -> MEP space)
# =============================================================================
class RoomFinder(object):
    def __init__(self, document):
        self.doc = document
        self.links = []
        for link in DB.FilteredElementCollector(document).OfClass(
                DB.RevitLinkInstance):
            try:
                link_doc = link.GetLinkDocument()
            except Exception:
                link_doc = None
            if link_doc is None:
                continue
            try:
                transform = link.GetTotalTransform().Inverse
            except Exception:
                continue
            self.links.append((link_doc, transform, link_doc.Title))
        self.cache = {}

    @staticmethod
    def element_point(element):
        location = element.Location
        if isinstance(location, DB.LocationPoint):
            return location.Point
        if isinstance(location, DB.LocationCurve):
            return location.Curve.Evaluate(0.5, True)
        box = element.get_BoundingBox(None)
        if box is not None:
            return (box.Min + box.Max).Multiply(0.5)
        return None

    def candidate_points(self, element, point):
        points = [point]
        level = None
        try:
            level = self.doc.GetElement(element.LevelId)
        except Exception:
            pass
        if level is not None and hasattr(level, "ProjectElevation"):
            points.append(DB.XYZ(point.X, point.Y,
                                 level.ProjectElevation + mm_to_internal(300)))
        return points

    @staticmethod
    def room_label(room, prefix=""):
        name = param_string(room, "ROOM_NAME") or getattr(room, "Name", "")
        number = getattr(room, "Number", "") or ""
        label = u"{} {}".format(number, name).strip() if number else name
        return prefix + (label or "Unnamed room")

    @staticmethod
    def space_label(space):
        name = param_string(space, "ROOM_NAME") or getattr(space, "Name", "")
        number = getattr(space, "Number", "") or ""
        label = u"{} {}".format(number, name).strip() if number else name
        return u"Space: " + (label or "Unnamed")

    def find(self, element):
        key = element_id_value(element.Id)
        if key in self.cache:
            return self.cache[key]
        label = self._find(element)
        self.cache[key] = label
        return label

    def _find(self, element):
        try:
            room = element.Room
            if room is not None:
                return self.room_label(room)
        except Exception:
            pass
        point = self.element_point(element)
        if point is None:
            return "No location"
        points = self.candidate_points(element, point)
        for test in points:
            try:
                room = self.doc.GetRoomAtPoint(test)
            except Exception:
                room = None
            if room is not None:
                return self.room_label(room)
        for link_doc, transform, _title in self.links:
            for test in points:
                try:
                    room = link_doc.GetRoomAtPoint(transform.OfPoint(test))
                except Exception:
                    room = None
                if room is not None:
                    return self.room_label(room)
        try:
            space = element.Space
            if space is not None:
                return self.space_label(space)
        except Exception:
            pass
        for test in points:
            try:
                space = self.doc.GetSpaceAtPoint(test)
            except Exception:
                space = None
            if space is not None:
                return self.space_label(space)
        return "No room"


# =============================================================================
# Electrical hierarchy
# =============================================================================
# =============================================================================
# Levels
# =============================================================================
LEVEL_FILTER = None             # level name shown, None = all levels
LEVEL_ELEVATION = {}            # level name -> elevation (for sorting)
NO_LEVEL = u"No level"
_LEVELS = []


def project_levels():
    if not _LEVELS:
        for level in DB.FilteredElementCollector(doc).OfClass(DB.Level):
            elevation = getattr(level, "ProjectElevation", level.Elevation)
            _LEVELS.append((elevation, level))
        _LEVELS.sort(key=lambda pair: pair[0])
    return _LEVELS


def element_level_name(element):
    """Level of an element: its own level, its level parameters, or the
    nearest level below its location."""
    level = None
    try:
        if element.LevelId != DB.ElementId.InvalidElementId:
            level = doc.GetElement(element.LevelId)
    except Exception:
        level = None
    if not isinstance(level, DB.Level):
        level = None
        for name in ("FAMILY_LEVEL_PARAM", "INSTANCE_REFERENCE_LEVEL_PARAM",
                     "INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM",
                     "SCHEDULE_LEVEL_PARAM"):
            built_in = bip(name)
            parameter = element.get_Parameter(built_in) if built_in else None
            if (parameter is None
                    or parameter.StorageType != DB.StorageType.ElementId):
                continue
            candidate = doc.GetElement(parameter.AsElementId())
            if isinstance(candidate, DB.Level):
                level = candidate
                break
    if level is None:
        point = RoomFinder.element_point(element)
        levels = project_levels()
        if point is not None and levels:
            below = [lvl for elevation, lvl in levels
                     if elevation <= point.Z + mm_to_internal(10)]
            level = below[-1] if below else levels[0][1]
    if level is None:
        LEVEL_ELEVATION.setdefault(NO_LEVEL, 1e9)
        return NO_LEVEL
    LEVEL_ELEVATION[level.Name] = getattr(level, "ProjectElevation",
                                          level.Elevation)
    return level.Name


def level_sort_key(name):
    return (LEVEL_ELEVATION.get(name, 1e9), natural_key(name))


def level_ok(node):
    return LEVEL_FILTER is None or node.level == LEVEL_FILTER


# Issue-type filter: None = every issue, otherwise text in the issue flag.
ISSUE_FILTER = None
# Each element issue is one exact flag, so every filter shows ONLY that
# issue type (an element with two issues appears under both).
ISSUE_FILTERS = (
    (None, u"All issues"),
    (u"NO LOAD", u"No apparent load"),
    (u"NO CLASSIFICATION", u"No load classification"),
    (u"NON-STANDARD CLASSIFICATION", u"Not project-standard classification"),
    (u"CLASSIFICATION = OTHER", u"Classification = Other"),
    (u"NOT ON A CIRCUIT", u"Not on any circuit"),
    (u"*CLASS", u"Any classification issue (none / non-standard / Other)"),
)
ANY_CLASS = u"*CLASS"


def has_flag(record_or_node, flag):
    issues = (record_or_node.issues if isinstance(record_or_node, Node)
              else record_or_node["issue"].split(u" + "))
    if flag == ANY_CLASS:
        return any(u"CLASSIFICATION" in issue for issue in issues)
    return flag in issues


def issue_ok(node):
    """True when the node has an issue of the filtered type."""
    if not node.issues:
        return False
    if ISSUE_FILTER is None:
        return True
    return has_flag(node, ISSUE_FILTER)


def level_records(records):
    """Problem records matching the Level, Category AND Issue filters."""
    return [record for record in records
            if level_ok(record["node"]) and category_ok(record["node"])
            and issue_ok(record["node"])]


def level_only_records(records):
    """Records on the filtered level and category (cards / counts)."""
    return [record for record in records
            if level_ok(record["node"]) and category_ok(record["node"])]


def set_issue_filter(roots, flag):
    global ISSUE_FILTER
    ISSUE_FILTER = flag
    for root in roots:
        annotate(root)


CATEGORY_FILTER = None          # category name shown, None = all


def category_ok(node):
    return CATEGORY_FILTER is None or node.category == CATEGORY_FILTER


def set_category_filter(roots, name):
    global CATEGORY_FILTER
    CATEGORY_FILTER = name
    for root in roots:
        annotate(root)


def categories_in(roots):
    """{category: [fixtures, issues]} over element nodes on the level."""
    found = {}

    def walk(node):
        if node.kind == "element" and level_ok(node):
            entry = found.setdefault(node.category, [0, 0])
            entry[0] += 1
            if node.issues:
                entry[1] += 1
        for child in node.children:
            walk(child)

    for root in roots:
        walk(root)
    return found


def filter_label():
    parts = [LEVEL_FILTER or u"All levels"]
    if CATEGORY_FILTER is not None:
        parts.append(CATEGORY_FILTER)
    if ISSUE_FILTER is not None:
        parts.append(dict(ISSUE_FILTERS)[ISSUE_FILTER])
    return u"  /  ".join(parts)


def set_level_filter(roots, level_name):
    global LEVEL_FILTER
    LEVEL_FILTER = level_name
    for root in roots:
        annotate(root)


def levels_in(roots):
    """{level name: [fixtures, issues]} over every element node."""
    found = {}

    def walk(node):
        if node.kind == "element":
            entry = found.setdefault(node.level, [0, 0])
            entry[0] += 1
            if node.issues:
                entry[1] += 1
        for child in node.children:
            walk(child)

    for root in roots:
        walk(root)
    return found


class Node(object):
    """One box of the tree: kind is panel / circuit / element / group."""

    def __init__(self, kind, element=None):
        self.kind = kind
        self.element = element
        self.children = []
        self.issues = []          # text flags of THIS node
        self.title = ""
        self.lines = []           # extra text lines (schematic + output)
        self.room = ""
        self.load_text = ""
        self.class_text = ""
        self.path = ""            # "MDB > DB-1 > 12" style path
        self.circuit = ""
        self.pt = None            # (x, y, z) feet - for the 3D preview
        self.panel = ""           # panel feeding the element's circuit
        self.mark = ""
        self.level = ""
        self.category = ""
        self.level_count = 0      # elements below on the filtered level
        self.comments = ""        # the element's Comments parameter
        self.issue_below = 0      # element issues in the subtree
        self.visible = []         # children shown in the current layout
        # layout
        self.x = 0.0
        self.y = 0.0
        self.h = 0.0

    @property
    def has_issue(self):
        return bool(self.issues)

    def subtree_issue_count(self):
        count = 1 if (self.kind == "element" and self.issues) else 0
        for child in self.children:
            count += child.subtree_issue_count()
        return count


def system_elements(system):
    found = []
    try:
        for element in system.Elements:
            found.append(element)
    except Exception:
        pass
    return found


def circuit_kind_ok(system):
    """Skip spare / space circuits."""
    circuit_type = getattr(system, "CircuitType", None)
    if circuit_type is None:
        return True
    return str(circuit_type) == "Circuit"


def collect_systems():
    by_panel = {}
    fed_by = {}
    circuited = set()
    for system in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        try:
            if system.SystemType not in POWER_SYSTEM_TYPES:
                continue
        except Exception:
            continue
        base = system.BaseEquipment
        members = system_elements(system)
        for member in members:
            circuited.add(element_id_value(member.Id))
            if base is not None:
                fed_by.setdefault(element_id_value(member.Id), base)
        if base is None:
            continue
        if not circuit_kind_ok(system):
            continue
        by_panel.setdefault(element_id_value(base.Id), []).append(system)
    return by_panel, fed_by, circuited


def node_point(element):
    try:
        point = RoomFinder.element_point(element)
    except Exception:
        point = None
    if point is None:
        return None
    return (point.X, point.Y, point.Z)


def read_comments(element):
    parameter = element.get_Parameter(
        DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
    if parameter is None:
        return u""
    return parameter.AsString() or u""


def set_element_lines(node):
    """Text lines of an element box (schematic, preview and tooltips)."""
    element = node.element
    node.lines = [
        shorten(u"Room: " + node.room),
        shorten(u"Load: {}  |  Class: {}".format(node.load_text,
                                                 node.class_text)),
        shorten(u"{}{}".format(
            node.category, u"  |  Mark " + node.mark if node.mark else u"")),
        shorten(u"Id {}  |  {}".format(element_id_value(element.Id),
                                       node.level)),
        shorten(u"Comments: " + (node.comments or u"-")),
    ]
    if node.issues:
        node.lines.append(shorten(u"!! " + " + ".join(node.issues)))


class Auditor(object):
    def __init__(self, options):
        self.options = options
        self.rooms = RoomFinder(doc)
        self.by_panel, self.fed_by, self.circuited = AUDIT_SYSTEMS
        self.records = []           # flat fix list
        self.checked = 0
        self.visited_panels = set()

    # ---- element ----------------------------------------------------------
    def element_issues(self, element, data):
        issues = []
        if data["connectors"] == 0 and not data["load_read"]:
            issues.append("NO POWER CONNECTOR")
            return issues
        if (data["load_va"] is None) or data["load_va"] < ZERO_LOAD_VA:
            issues.append("NO LOAD")
        if data["class_missing"]:
            issues.append("NO CLASSIFICATION")
        elif (self.options["other_is_missing"]
              and all(name.strip().lower() == "other"
                      for name in data["classes"])):
            issues.append("CLASSIFICATION = OTHER")
        elif not all(is_approved_class(name) for name in data["classes"]):
            issues.append("NON-STANDARD CLASSIFICATION")
        return issues

    def element_node(self, element, path, circuit_label, panel_label=""):
        node = Node("element", element)
        data = read_element_load(element)
        self.checked += 1
        node.title = shorten(family_type_name(element))
        node.room = self.rooms.find(element)
        node.pt = node_point(element)
        node.load_text = format_va(data["load_va"]) if data["load_read"] \
            else "not read"
        node.class_text = ", ".join(data["classes"]) or "<None>"
        node.issues = self.element_issues(element, data)
        node.path = path
        node.circuit = circuit_label
        node.panel = panel_label
        node.mark = param_string(element, "ALL_MODEL_MARK")
        node.level = element_level_name(element)
        node.category = category_name(element) or u"Other category"
        node.comments = read_comments(element)
        set_element_lines(node)
        if node.issues:
            self.add_record(node)
        return node

    def add_record(self, node):
        self.records.append({
            "node": node,
            "path": node.path,
            "circuit": node.circuit,
            "category": category_name(node.element),
            "name": family_type_name(node.element),
            "id": element_id_value(node.element.Id),
            "room": node.room,
            "load": node.load_text,
            "classification": node.class_text,
            "issue": " + ".join(node.issues),
            "comments": node.comments,
            "mark": node.mark,
            "panel": node.panel,
            "level": node.level,
        })

    # ---- circuit ----------------------------------------------------------
    def circuit_node(self, system, panel_label, path):
        node = Node("circuit", system)
        number = system.CircuitNumber or "?"
        load_name = system.LoadName or ""
        node.title = shorten(u"CKT {}-{}".format(panel_label, number))
        try:
            circuit_load = internal_to_va(system.ApparentLoad)
        except Exception:
            circuit_load = None
        try:
            classes = system.LoadClassifications or ""
        except Exception:
            classes = ""
        node.load_text = format_va(circuit_load)
        node.class_text = classes or "<None>"
        node.lines = [
            shorten(load_name or "(no load name)"),
            shorten(u"Load: {}  |  {}".format(node.load_text,
                                              node.class_text)),
        ]
        if circuit_load is not None and circuit_load < ZERO_LOAD_VA:
            node.issues.append("CIRCUIT LOAD 0")
        if not classes:
            node.issues.append("CIRCUIT NOT CLASSIFIED")
        if node.issues:
            node.lines.append(shorten(u"!! " + " + ".join(node.issues)))
        child_path = u"{} > {}".format(path, number)
        members = sorted(system_elements(system),
                         key=lambda item: natural_key(family_type_name(item)))
        for member in members:
            if (is_equipment(member)
                    and element_id_value(member.Id) in self.by_panel):
                node.children.append(self.panel_node(member, child_path))
            else:
                node.children.append(
                    self.element_node(member, child_path, node.title,
                                      panel_label))
        return node

    # ---- panel ------------------------------------------------------------
    def panel_node(self, panel, parent_path=""):
        node = Node("panel", panel)
        label = panel_name(panel)
        key = element_id_value(panel.Id)
        node.title = shorten(u"PANEL: " + label)
        node.room = self.rooms.find(panel)
        node.pt = node_point(panel)
        node.level = element_level_name(panel)
        node.path = u"{} > {}".format(parent_path, label) if parent_path \
            else label
        try:
            panel_load = internal_to_va(
                panel.get_Parameter(DB.BuiltInParameter
                                    .RBS_ELEC_PANEL_TOTALLOAD_PARAM)
                .AsDouble())
        except Exception:
            panel_load = None
        node.lines = [
            shorten(family_type_name(panel)),
            shorten(u"Room: {}  |  {}".format(node.room, node.level)),
            u"Id {}  |  Total {}".format(key, format_va(panel_load)),
        ]
        if key in self.visited_panels:
            node.lines.append("(already listed - loop in feed)")
            return node
        self.visited_panels.add(key)
        systems = sorted(self.by_panel.get(key, []),
                         key=lambda item: natural_key(item.CircuitNumber))
        for system in systems:
            node.children.append(self.circuit_node(system, label, node.path))
        return node

    # ---- unconnected ------------------------------------------------------
    def unconnected_node(self):
        categories = List[DB.BuiltInCategory]()
        for name in UNCONNECTED_CATEGORY_NAMES:
            value = getattr(DB.BuiltInCategory, name, None)
            if value is not None:
                categories.Add(value)
        collector = (DB.FilteredElementCollector(doc)
                     .OfClass(DB.FamilyInstance)
                     .WherePasses(DB.ElementMulticategoryFilter(categories)))
        by_room = {}
        for element in collector:
            key = element_id_value(element.Id)
            if key in self.circuited or key in self.by_panel:
                continue
            if not power_connectors(element):
                continue
            node = self.element_node(element, "NOT CONNECTED", "-")
            if node.issues:
                self.records.pop()          # re-added below with the flag
            node.issues.insert(0, "NOT ON A CIRCUIT")
            set_element_lines(node)
            self.add_record(node)
            by_room.setdefault((node.level, node.room), []).append(node)
        if not by_room:
            return None
        root = Node("group")
        root.title = "NOT CONNECTED TO ANY PANEL"
        root.lines = ["Elements with a power connector",
                      "that are not on any circuit"]
        for key in sorted(by_room, key=lambda pair: (
                level_sort_key(pair[0]), natural_key(pair[1]))):
            level_name, room = key
            group = Node("group")
            group.title = shorten(u"Room: " + room)
            group.room = room
            group.level = level_name
            group.lines = [u"{}  |  {} element(s)".format(
                level_name, len(by_room[key]))]
            group.children = sorted(by_room[key],
                                    key=lambda item: natural_key(item.title))
            root.children.append(group)
        return root


def annotate(node):
    """Stores, for every node, the element issues and the elements below
    it that are on the filtered level (all levels when no filter)."""
    total = 0
    count = 0
    for child in node.children:
        annotate(child)
        total += child.issue_below
        count += child.level_count
        if (child.kind == "element" and level_ok(child)
                and category_ok(child)):
            count += 1
            if issue_ok(child):
                total += 1
    node.issue_below = total
    node.level_count = count
    return total


def shows(node, issues_only):
    """With an issue-type filter active only that issue is shown, whatever
    the 'issues only' tick box says."""
    if node.kind == "element":
        if not (level_ok(node) and category_ok(node)):
            return False
        if ISSUE_FILTER is not None:
            return issue_ok(node)
        return (not issues_only) or issue_ok(node)
    if ISSUE_FILTER is not None:
        return node.issue_below > 0
    if ((LEVEL_FILTER is not None or CATEGORY_FILTER is not None)
            and node.level_count == 0):
        return False
    return (not issues_only) or node.has_issue or node.issue_below > 0


def visible_children(node, issues_only):
    return [child for child in node.children if shows(child, issues_only)]


def visible_roots(roots, issues_only):
    return [root for root in roots if shows(root, issues_only)]


def count_visible(node, issues_only):
    return 1 + sum(count_visible(child, issues_only)
                   for child in visible_children(node, issues_only))


# =============================================================================
# Panel / option selection
# =============================================================================
class PanelItem(forms.TemplateListItem):
    @property
    def name(self):
        panel = self.item
        label = panel_name(panel)
        fed = AUDIT_SYSTEMS[1].get(element_id_value(panel.Id))
        circuits = len(AUDIT_SYSTEMS[0].get(element_id_value(panel.Id), []))
        if fed is None:
            return u"[ROOT] {}   ({} circuits)".format(label, circuits)
        return u"{}   ({} circuits, fed from {})".format(
            label, circuits, panel_name(fed))


class OptionItem(forms.TemplateListItem):
    @property
    def name(self):
        return OPTION_LABELS[self.item]


OPTION_ORDER = ("floating", "approved_only", "unconnected",
                "other_is_missing")
OPTION_LABELS = {
    "floating": "Floating panel - keep working in Revit while it is open "
                "(untick if the panel does not react to clicks)",
    "approved_only": "Flag classifications that are not project standard "
                     "(e.g. not starting with JAC_EL)",
    "unconnected": "Also list elements not connected to any circuit",
    "other_is_missing": "Treat classification 'Other' as missing",
}
OPTION_DEFAULTS = ("floating", "approved_only", "unconnected")

AUDIT_SYSTEMS = collect_systems()


def pick_panels():
    by_panel, fed_by = AUDIT_SYSTEMS[0], AUDIT_SYSTEMS[1]
    selected = [doc.GetElement(element_id)
                for element_id in uidoc.Selection.GetElementIds()]
    selected = [element for element in selected
                if element is not None and is_equipment(element)
                and element_id_value(element.Id) in by_panel]
    if selected:
        return selected
    panels = [element for element in
              DB.FilteredElementCollector(doc)
              .OfCategory(DB.BuiltInCategory.OST_ElectricalEquipment)
              .WhereElementIsNotElementType()
              if element_id_value(element.Id) in by_panel]
    if not panels:
        forms.alert("No electrical equipment with power circuits was found "
                    "in this model.", title=TITLE, exitscript=True)
    panels.sort(key=lambda item: (
        element_id_value(item.Id) in fed_by, natural_key(panel_name(item))))
    items = [PanelItem(panel, checked=element_id_value(panel.Id) not in fed_by)
             for panel in panels]
    chosen = forms.SelectFromList.show(
        items, title=TITLE + " - panels to audit (ROOT = main source)",
        multiselect=True, button_name="Next", width=640, height=560)
    if not chosen:
        raise SystemExit
    return chosen


def pick_options():
    items = [OptionItem(key, checked=key in OPTION_DEFAULTS)
             for key in OPTION_ORDER]
    chosen = forms.SelectFromList.show(
        items, title=TITLE + " - options", multiselect=True,
        button_name="Run audit", width=520, height=300)
    if chosen is None:
        raise SystemExit
    chosen = set(chosen)
    options = dict((key, key in chosen) for key in OPTION_LABELS)
    del APPROVED_PREFIXES[:]
    if options["approved_only"]:
        text = forms.ask_for_string(
            default=DEFAULT_APPROVED_PREFIXES,
            prompt=u"Approved load classification prefix(es), comma "
                   u"separated. Fixtures whose classification does not "
                   u"start with one of them are flagged.",
            title=TITLE + " - project standard classifications")
        if text is None:
            raise SystemExit
        APPROVED_PREFIXES.extend(
            part.strip() for part in text.split(",") if part.strip())
    return options


# =============================================================================
# Output window
# =============================================================================
KIND_COLOURS = {"panel": "#1f4e9c", "circuit": "#555555",
                "element": "#222222", "group": "#7a4b00"}


def node_html(node, depth, issues_only):
    if not shows(node, issues_only):
        return []
    colour = "#c00000" if node.has_issue else KIND_COLOURS[node.kind]
    pad = depth * 22
    if node.element is not None and node.kind != "circuit":
        link = output.linkify(node.element.Id)
    elif node.element is not None:
        link = output.linkify(node.element.Id, "circuit")
    else:
        link = ""
    details = u""
    if node.kind == "element":
        details = u" &nbsp;|&nbsp; " + html_escape(node.level) + \
                  u" &nbsp;|&nbsp; Room: <b>{}</b> &nbsp;|&nbsp; Load: {} " \
                  u"&nbsp;|&nbsp; Class: {}".format(
                      html_escape(node.room), html_escape(node.load_text),
                      html_escape(node.class_text))
        if node.comments:
            details += u" &nbsp;|&nbsp; <i>Comments: {}</i>".format(
                html_escape(node.comments))
    elif node.kind == "circuit":
        details = u" &nbsp;|&nbsp; {} &nbsp;|&nbsp; {} &nbsp;|&nbsp; {}" \
            .format(html_escape(node.lines[0]), html_escape(node.load_text),
                    html_escape(node.class_text))
    elif node.kind == "panel":
        details = u" &nbsp;|&nbsp; Room: {}".format(html_escape(node.room))
        below = node.issue_below
        if below:
            details += u" &nbsp;<span style='color:#c00000'>({} element " \
                       u"issue(s) below)</span>".format(below)
    flags = u""
    if node.issues:
        flags = u" &nbsp;<b style='color:#c00000'>[{}]</b>".format(
            html_escape(" + ".join(node.issues)))
    weight = "bold" if node.kind in ("panel", "group") else "normal"
    rows = [u"<div style='margin-left:{}px;color:{};font-weight:{};"
            u"font-family:Consolas,monospace;font-size:12px'>"
            u"{} {}{}{} {}</div>".format(
                pad, colour, weight, u"&#9492;&#9472;" if depth else u"",
                html_escape(node.title), details, flags, link)]
    for child in node.children:
        rows.extend(node_html(child, depth + 1, issues_only))
    return rows


def report(roots, auditor, issues_only):
    output.set_width(1300)
    output.print_md("# {}".format(TITLE))
    records = level_records(auditor.records)
    no_load = sum(1 for r in records if "NO LOAD" in r["issue"])
    no_class = sum(1 for r in records
                   if "CLASSIFICATION" in r["issue"])
    not_on = sum(1 for r in records if "NOT ON A CIRCUIT" in r["issue"])
    output.print_md(
        "**Model:** {}  \n**Level:** {}  \n**Date:** {}  \n"
        "**Elements checked:** {}  \n"
        "**Elements with issues:** {}  \n"
        "- No apparent load: **{}**  \n"
        "- No / unwanted load classification: **{}**  \n"
        "- Not connected to any circuit: **{}**".format(
            doc.Title, filter_label(),
            datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            auditor.checked, len(records), no_load, no_class, not_on))
    output.print_md("## Hierarchy")
    if issues_only:
        output.print_md("_Only branches that contain issues are shown._")
    html = []
    for root in roots:
        html.extend(node_html(root, 0, issues_only))
    if html:
        output.print_html(u"".join(html))
    else:
        output.print_md("_No issues - every element has a load and a "
                        "classification._")

    if records:
        output.print_md("## Fix list")
        rows = [[r["path"], r["circuit"],
                 output.linkify(r["node"].element.Id, r["name"]),
                 r["category"], r["level"], r["room"], r["load"],
                 r["classification"], r["issue"], r["comments"]]
                for r in records]
        output.print_table(
            rows, columns=["Path", "Circuit", "Element", "Category", "Level",
                           "Room", "Load", "Classification", "Issue",
                           "Comments"])

        output.print_md("## Issues per room")
        per_room = {}
        for record in records:
            per_room.setdefault((record["level"], record["room"]),
                                []).append(record)
        room_rows = []
        for key in sorted(per_room, key=lambda pair: (
                level_sort_key(pair[0]), natural_key(pair[1]))):
            group = per_room[key]
            ids = List[DB.ElementId]([r["node"].element.Id for r in group])
            room_rows.append([key[0], key[1], len(group), output.linkify(
                ids, "select {} element(s)".format(len(group)))])
        output.print_table(room_rows,
                           columns=["Level", "Room", "Issues", "Select"])

        output.print_md(
            "## How to fix\n"
            "- **No load / no classification** - open the family "
            "(Edit Family), select the power connector and set *Apparent "
            "Load* and *Load Classification* (or link them to type "
            "parameters so they can be set per type in the project), then "
            "load the family back.\n"
            "- **Circuit not classified / load 0** - clears automatically "
            "once the elements on it have load data.\n"
            "- **Not on a circuit** - select the element and use "
            "*Create Power Circuit*, then *Select Panel*.")


# =============================================================================
# Excel (.xlsx) export - written directly (Office Open XML), so Excel does
# not need to be installed on the machine running Revit.
# =============================================================================
_XML_BAD = re.compile(u"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def xml_text(value):
    text = _XML_BAD.sub(u"", u"{}".format(value if value is not None
                                          else u""))
    return (text.replace(u"&", u"&amp;").replace(u"<", u"&lt;")
            .replace(u">", u"&gt;").replace(u'"', u"&quot;"))


def column_letter(index):
    letters = u""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def sheet_xml(columns, rows, widths, issue_column=None):
    """columns: header texts; rows: lists of values (int/float -> number)."""
    out = [u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           u'<worksheet xmlns="http://schemas.openxmlformats.org/'
           u'spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats'
           u'.org/officeDocument/2006/relationships">'
           u'<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" '
           u'topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
           u'</sheetView></sheetViews><cols>']
    for index, width in enumerate(widths):
        out.append(u'<col min="{0}" max="{0}" width="{1}" customWidth="1"/>'
                   .format(index + 1, width))
    out.append(u'</cols><sheetData>')
    for row_index, values in enumerate([columns] + list(rows)):
        number = row_index + 1
        out.append(u'<row r="{}">'.format(number))
        for col_index, value in enumerate(values):
            ref = u"{}{}".format(column_letter(col_index), number)
            if row_index == 0:
                style = 1
            elif issue_column is not None and col_index == issue_column:
                style = 2
            else:
                style = 0
            if (row_index > 0 and isinstance(value, (int, float))
                    and not isinstance(value, bool)):
                out.append(u'<c r="{}" s="{}"><v>{}</v></c>'.format(
                    ref, style, value))
            else:
                out.append(u'<c r="{}" s="{}" t="inlineStr"><is><t '
                           u'xml:space="preserve">{}</t></is></c>'.format(
                               ref, style, xml_text(value)))
        out.append(u'</row>')
    out.append(u'</sheetData>')
    if rows:
        out.append(u'<autoFilter ref="A1:{}{}"/>'.format(
            column_letter(len(columns) - 1), len(rows) + 1))
    out.append(u'</worksheet>')
    return u"".join(out)


XLSX_STYLES = (
    u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    u'<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/'
    u'2006/main"><fonts count="3"><font><sz val="10"/><name val="Calibri"/>'
    u'</font><font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name '
    u'val="Calibri"/></font><font><b/><sz val="10"/><color rgb="FFC00000"/>'
    u'<name val="Calibri"/></font></fonts><fills count="3"><fill>'
    u'<patternFill patternType="none"/></fill><fill><patternFill '
    u'patternType="gray125"/></fill><fill><patternFill patternType="solid">'
    u'<fgColor rgb="FF1F4E9C"/><bgColor indexed="64"/></patternFill></fill>'
    u'</fills><borders count="1"><border><left/><right/><top/><bottom/>'
    u'<diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0"'
    u' fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs '
    u'count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" '
    u'xfId="0"/><xf numFmtId="0" fontId="1" fillId="2" borderId="0" '
    u'xfId="0" applyFont="1" applyFill="1"/><xf numFmtId="0" fontId="2" '
    u'fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
    u'<cellStyles count="1"><cellStyle name="Normal" xfId="0" '
    u'builtinId="0"/></cellStyles></styleSheet>')


def write_xlsx(path, sheets):
    """sheets: [(name, columns, rows, widths, issue_column_or_None)]"""
    import zipfile
    count = len(sheets)
    types = [u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             u'<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
             u'content-types"><Default Extension="rels" ContentType='
             u'"application/vnd.openxmlformats-package.relationships+xml"/>'
             u'<Default Extension="xml" ContentType="application/xml"/>'
             u'<Override PartName="/xl/workbook.xml" ContentType="application/'
             u'vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"'
             u'/><Override PartName="/xl/styles.xml" ContentType="application/'
             u'vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>']
    workbook = [u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                u'<workbook xmlns="http://schemas.openxmlformats.org/'
                u'spreadsheetml/2006/main" xmlns:r="http://schemas.'
                u'openxmlformats.org/officeDocument/2006/relationships">'
                u'<sheets>']
    rels = [u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            u'<Relationships xmlns="http://schemas.openxmlformats.org/'
            u'package/2006/relationships">']
    used = set()
    archive = zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED)
    try:
        for index, (name, columns, rows, widths, issue_column) in \
                enumerate(sheets):
            number = index + 1
            clean = re.sub(u"[\\[\\]:*?/\\\\]", u"-", name)[:31] or \
                u"Sheet{}".format(number)
            while clean in used:
                clean = clean[:28] + u"_{}".format(number)
            used.add(clean)
            types.append(u'<Override PartName="/xl/worksheets/sheet{}.xml" '
                         u'ContentType="application/vnd.openxmlformats-'
                         u'officedocument.spreadsheetml.worksheet+xml"/>'
                         .format(number))
            workbook.append(u'<sheet name="{}" sheetId="{}" r:id="rId{}"/>'
                            .format(xml_text(clean), number, number))
            rels.append(u'<Relationship Id="rId{0}" Type="http://schemas.'
                        u'openxmlformats.org/officeDocument/2006/'
                        u'relationships/worksheet" Target="worksheets/'
                        u'sheet{0}.xml"/>'.format(number))
            archive.writestr(
                "xl/worksheets/sheet{}.xml".format(number),
                sheet_xml(columns, rows, widths, issue_column)
                .encode("utf-8"))
        types.append(u'</Types>')
        workbook.append(u'</sheets></workbook>')
        rels.append(u'<Relationship Id="rId{}" Type="http://schemas.'
                    u'openxmlformats.org/officeDocument/2006/relationships/'
                    u'styles" Target="styles.xml"/></Relationships>'
                    .format(count + 1))
        archive.writestr("[Content_Types].xml",
                         u"".join(types).encode("utf-8"))
        archive.writestr("_rels/.rels", (
            u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            u'<Relationships xmlns="http://schemas.openxmlformats.org/'
            u'package/2006/relationships"><Relationship Id="rId1" Type='
            u'"http://schemas.openxmlformats.org/officeDocument/2006/'
            u'relationships/officeDocument" Target="xl/workbook.xml"/>'
            u'</Relationships>').encode("utf-8"))
        archive.writestr("xl/workbook.xml",
                         u"".join(workbook).encode("utf-8"))
        archive.writestr("xl/_rels/workbook.xml.rels",
                         u"".join(rels).encode("utf-8"))
        archive.writestr("xl/styles.xml", XLSX_STYLES.encode("utf-8"))
    finally:
        archive.close()


def export_excel(path, records, auditor):
    """Fix list (as filtered / sorted in the panel) + summary sheets."""
    fix_columns = [u"Issue", u"Category", u"Family : Type", u"Element Id",
                   u"Mark", u"Level", u"Room", u"Load", u"Classification",
                   u"Comments", u"Circuit", u"Panel", u"Path", u"Fixed?",
                   u"Remarks"]
    fix_rows = [[r["issue"], r["category"], r["name"], int(r["id"]),
                 r.get("mark", u""), r.get("level", u""), r["room"],
                 r["load"], r["classification"], r["comments"],
                 r["circuit"], r.get("panel", u""), r["path"], u"", u""]
                for r in records]
    fix_widths = [30, 20, 48, 12, 10, 12, 30, 12, 26, 36, 22, 16, 40, 9, 30]

    def count(group, flag):
        return sum(1 for r in group if has_flag(r, flag))

    flags = [flag for flag, _label in ISSUE_FILTERS
             if flag is not None and flag != ANY_CLASS]
    labels = dict(ISSUE_FILTERS)

    summary_rows = [
        [u"Model", doc.Title],
        [u"Exported", datetime.datetime.now().strftime("%Y-%m-%d %H:%M")],
        [u"Filters", filter_label()],
        [u"Approved classification prefix", approved_label()
         if APPROVED_PREFIXES else u"(check off)"],
        [u"Elements checked (whole audit)", auditor.checked],
        [u"Problem elements in this export", len(records)],
    ] + [[labels[flag], count(records, flag)] for flag in flags]

    per_room = {}
    for record in records:
        per_room.setdefault((record.get("level", u""), record["room"]),
                            []).append(record)
    room_rows = []
    for key in sorted(per_room, key=lambda pair: (
            level_sort_key(pair[0]), natural_key(pair[1]))):
        group = per_room[key]
        room_rows.append([key[0], key[1], len(group)]
                         + [count(group, flag) for flag in flags])

    per_type = {}
    for record in records:
        per_type.setdefault((record["category"], record["name"]),
                            []).append(record)
    type_rows = []
    for key in sorted(per_type, key=lambda pair: (
            pair[0], natural_key(pair[1]))):
        group = per_type[key]
        classes = sorted(set(r["classification"] for r in group))
        type_rows.append([key[0], key[1], len(group)]
                         + [count(group, flag) for flag in flags]
                         + [u", ".join(classes)])

    flag_headers = [labels[flag] for flag in flags]
    write_xlsx(path, [
        (u"Summary", [u"Item", u"Value"], summary_rows, [40, 60], None),
        (u"Fix list", fix_columns, fix_rows, fix_widths, 0),
        (u"By room", [u"Level", u"Room", u"Issues"] + flag_headers,
         room_rows, [14, 40, 9] + [18] * len(flags), None),
        (u"By family type", [u"Category", u"Family : Type", u"Fixtures"]
         + flag_headers + [u"Current classification(s)"], type_rows,
         [20, 50, 9] + [18] * len(flags) + [40], None),
    ])


def export_csv(records):
    path = forms.save_file(file_ext="csv", default_name="load_audit")
    if not path:
        return None
    columns = ["path", "circuit", "category", "name", "id", "level", "room",
               "load", "classification", "issue", "comments"]
    with codecs.open(path, "w", "utf-8-sig") as handle:
        handle.write(u",".join(columns) + u"\r\n")
        for record in records:
            cells = []
            for column in columns:
                text = u"{}".format(record[column]).replace(u'"', u'""')
                cells.append(u'"{}"'.format(text))
            handle.write(u",".join(cells) + u"\r\n")
    return path


# =============================================================================
# 2D schematic (drafting view)
# =============================================================================
def paper(value_mm):
    """Paper mm -> model internal units at the schematic view scale."""
    return mm_to_internal(value_mm * VIEW_SCALE)


def colour_int(red, green, blue):
    return red + green * 256 + blue * 65536


def text_type(name, size_mm, colour, bold=False):
    for existing in DB.FilteredElementCollector(doc).OfClass(
            DB.TextNoteType):
        parameter = existing.get_Parameter(
            DB.BuiltInParameter.SYMBOL_NAME_PARAM)
        if parameter is not None and parameter.AsString() == name:
            return existing
    base = doc.GetElement(
        doc.GetDefaultElementTypeId(DB.ElementTypeGroup.TextNoteType))
    new_type = base.Duplicate(name)
    new_type.get_Parameter(DB.BuiltInParameter.TEXT_SIZE).Set(
        mm_to_internal(size_mm))
    new_type.get_Parameter(DB.BuiltInParameter.LINE_COLOR).Set(colour)
    background = new_type.get_Parameter(DB.BuiltInParameter.TEXT_BACKGROUND)
    if background is not None and not background.IsReadOnly:
        background.Set(1)      # transparent
    bold_param = new_type.get_Parameter(DB.BuiltInParameter.TEXT_STYLE_BOLD)
    if bold_param is not None and not bold_param.IsReadOnly:
        bold_param.Set(1 if bold else 0)
    return new_type


def unique_view_name(base):
    existing = set(view.Name for view in
                   DB.FilteredElementCollector(doc).OfClass(DB.View))
    name = base
    index = 2
    while name in existing:
        name = u"{} ({})".format(base, index)
        index += 1
    return name


def layout(node, depth, cursor, issues_only):
    """Places boxes left-to-right; returns the next free y (paper mm).
    Shared by the preview panel and the drafting view, so both match."""
    node.x = depth * COL_PITCH_MM
    node.h = (1 + len(node.lines)) * LINE_PITCH_MM + 2 * BOX_PAD_MM
    node.y = cursor
    node.visible = visible_children(node, issues_only)
    if not node.visible:
        return cursor + node.h + ROW_GAP_MM
    child_cursor = cursor
    for child in node.visible:
        child_cursor = layout(child, depth + 1, child_cursor, issues_only)
    return max(child_cursor, cursor + node.h + ROW_GAP_MM)


def layout_all(roots, issues_only):
    """Lays out every root; returns (shown roots, width mm, height mm)."""
    shown = visible_roots(roots, issues_only)
    cursor = 0.0
    width = 0.0

    def widest(node):
        right = node.x + BOX_W_MM
        for child in node.visible:
            right = max(right, widest(child))
        return right

    for root in shown:
        cursor = layout(root, 0, cursor, issues_only) + ROW_GAP_MM * 3
        width = max(width, widest(root))
    return shown, width, cursor


def anchor_y(node):
    """Height (paper mm) where tree lines meet a box - its title line."""
    return node.y + BOX_PAD_MM + LINE_PITCH_MM * 0.5


class Drawer(object):
    def __init__(self, view):
        self.view = view
        self.tolerance = doc.Application.ShortCurveTolerance
        self.red = DB.OverrideGraphicSettings()
        self.red.SetProjectionLineColor(DB.Color(200, 0, 0))
        self.red.SetProjectionLineWeight(5)
        self.blue = DB.OverrideGraphicSettings()
        self.blue.SetProjectionLineColor(DB.Color(31, 78, 156))
        self.blue.SetProjectionLineWeight(4)
        self.grey = DB.OverrideGraphicSettings()
        self.grey.SetProjectionLineColor(DB.Color(128, 128, 128))
        self.types = {
            "black": text_type("LoadAudit 2mm Black", TEXT_MM,
                               colour_int(0, 0, 0)),
            "red": text_type("LoadAudit 2mm Red", TEXT_MM,
                             colour_int(200, 0, 0), bold=True),
            "blue": text_type("LoadAudit 2mm Blue", TEXT_MM,
                              colour_int(31, 78, 156), bold=True),
            "title": text_type("LoadAudit 3.5mm Title", TITLE_TEXT_MM,
                               colour_int(0, 0, 0), bold=True),
        }

    def point(self, x_mm, y_mm):
        return DB.XYZ(paper(x_mm), -paper(y_mm), 0.0)

    def line(self, x1, y1, x2, y2, overrides=None):
        start = self.point(x1, y1)
        end = self.point(x2, y2)
        if start.DistanceTo(end) <= self.tolerance:
            return
        curve = doc.Create.NewDetailCurve(
            self.view, DB.Line.CreateBound(start, end))
        if overrides is not None:
            self.view.SetElementOverrides(curve.Id, overrides)

    def rectangle(self, x, y, width, height, overrides=None):
        self.line(x, y, x + width, y, overrides)
        self.line(x + width, y, x + width, y + height, overrides)
        self.line(x + width, y + height, x, y + height, overrides)
        self.line(x, y + height, x, y, overrides)

    def text(self, x, y, content, style):
        options = DB.TextNoteOptions(self.types[style].Id)
        options.HorizontalAlignment = DB.HorizontalTextAlignment.Left
        try:
            options.VerticalAlignment = DB.VerticalTextAlignment.Top
        except Exception:
            pass
        DB.TextNote.Create(doc, self.view.Id, self.point(x, y), content,
                           options)

    def draw_node(self, node, top_offset):
        y = node.y + top_offset
        if node.has_issue:
            box_style, text_style = self.red, "red"
        elif node.kind == "panel":
            box_style, text_style = self.blue, "blue"
        elif node.kind == "group":
            box_style, text_style = self.grey, "black"
        else:
            box_style, text_style = None, "black"
        self.rectangle(node.x, y, BOX_W_MM, node.h, box_style)
        self.text(node.x + BOX_PAD_MM, y + BOX_PAD_MM,
                  u"\r".join([node.title] + node.lines), text_style)
        if node.visible:
            bus_x = node.x + BOX_W_MM + (COL_PITCH_MM - BOX_W_MM) / 2.0
            parent_y = anchor_y(node) + top_offset
            last_y = anchor_y(node.visible[-1]) + top_offset
            self.line(node.x + BOX_W_MM, parent_y, bus_x, parent_y)
            self.line(bus_x, parent_y, bus_x, last_y)
            for child in node.visible:
                child_y = anchor_y(child) + top_offset
                self.line(bus_x, child_y, child.x, child_y)
                self.draw_node(child, top_offset)


def draw_schematic(roots, auditor, issues_only):
    drafting_type = None
    for view_type in DB.FilteredElementCollector(doc).OfClass(
            DB.ViewFamilyType):
        if view_type.ViewFamily == DB.ViewFamily.Drafting:
            drafting_type = view_type
            break
    if drafting_type is None:
        forms.alert("No drafting view type found - schematic skipped.",
                    title=TITLE)
        return None

    roots = layout_all(roots, issues_only)[0]

    with revit.Transaction("Electrical Load Audit - schematic"):
        view = DB.ViewDrafting.Create(doc, drafting_type.Id)
        view.Name = unique_view_name(u"Load Audit Schematic - {}{}".format(
            LEVEL_FILTER + u" - " if LEVEL_FILTER else u"",
            datetime.datetime.now().strftime("%Y-%m-%d %H%M")))
        view.Scale = VIEW_SCALE
        drawer = Drawer(view)

        records = level_records(auditor.records)
        header = [
            u"ELECTRICAL LOAD AUDIT - {}  -  {}".format(
                doc.Title, filter_label()),
            u"{}   |   {} elements checked   |   {} with issues".format(
                datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                auditor.checked, len(records)),
        ]
        drawer.text(0.0, 0.0, u"\r".join(header), "title")
        legend_x = 0.0
        legend_y = 2 * TITLE_TEXT_MM * 1.7 + 3.0
        for label, style, overrides in (
                (u"Panel / equipment", "blue", drawer.blue),
                (u"OK element / circuit", "black", None),
                (u"MISSING load or classification", "red", drawer.red)):
            drawer.rectangle(legend_x, legend_y, 8.0, 4.0, overrides)
            drawer.text(legend_x + 10.0, legend_y + 0.6, label, style)
            legend_x += 70.0
        top_offset = legend_y + 12.0
        for root in roots:
            drawer.draw_node(root, top_offset)
    return view


# =============================================================================
# Preview panel
# =============================================================================
PX_PER_MM = 4.0                 # preview pixels per paper millimetre
PREVIEW_LIMIT = 4000            # boxes drawn in the preview at most

PREVIEW_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Electrical Load Audit - Preview" Width="1440" Height="900"
        MinWidth="1000" MinHeight="620"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B" UseLayoutRounding="True">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="8"/>
      <Setter Property="Padding" Value="12,10"/>
    </Style>
    <Style x:Key="StatValue" TargetType="TextBlock">
      <Setter Property="FontSize" Value="24"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
    </Style>
    <Style x:Key="StatLabel" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="FontSize" Value="11"/>
    </Style>
    <Style x:Key="Btn" TargetType="Button">
      <Setter Property="Padding" Value="14,6"/>
      <Setter Property="Margin" Value="0,0,8,0"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="Cursor" Value="Hand"/>
    </Style>
    <Style x:Key="PrimaryBtn" TargetType="Button" BasedOn="{StaticResource Btn}">
      <Setter Property="Background" Value="#1F4E9C"/>
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="BorderBrush" Value="#1F4E9C"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
    </Style>
    <Style x:Key="DetLabel" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="Margin" Value="0,2,10,2"/>
    </Style>
    <Style x:Key="DetValue" TargetType="TextBlock">
      <Setter Property="Margin" Value="0,2,0,2"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
    </Style>
  </Window.Resources>

  <Grid Margin="14">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <!-- Summary cards -->
    <UniformGrid Grid.Row="0" Columns="8" Margin="0,0,0,10">
      <Border Style="{StaticResource Card}" Margin="0,0,8,0">
        <StackPanel>
          <TextBlock x:Name="txtPanels" Style="{StaticResource StatValue}" Foreground="#1F4E9C" Text="0"/>
          <TextBlock Style="{StaticResource StatLabel}" Text="Panels audited"/>
        </StackPanel>
      </Border>
      <Border Style="{StaticResource Card}" Margin="0,0,8,0">
        <StackPanel>
          <TextBlock x:Name="txtChecked" Style="{StaticResource StatValue}" Text="0"/>
          <TextBlock Style="{StaticResource StatLabel}" Text="Elements checked"/>
        </StackPanel>
      </Border>
      <Border x:Name="cardIssues" Style="{StaticResource Card}" Margin="0,0,8,0" Background="#FFF5F5" BorderBrush="#FCA5A5"
              Cursor="Hand" ToolTip="Click: show all issues and select them in Revit">
        <StackPanel>
          <TextBlock x:Name="txtIssues" Style="{StaticResource StatValue}" Foreground="#C00000" Text="0"/>
          <TextBlock Style="{StaticResource StatLabel}" Text="Elements with issues"/>
        </StackPanel>
      </Border>
      <Border x:Name="cardNoLoad" Style="{StaticResource Card}" Margin="0,0,8,0"
              Cursor="Hand" ToolTip="Click: show only elements with no apparent load and select them in Revit">
        <StackPanel>
          <TextBlock x:Name="txtNoLoad" Style="{StaticResource StatValue}" Foreground="#C2410C" Text="0"/>
          <TextBlock Style="{StaticResource StatLabel}" Text="No apparent load"/>
        </StackPanel>
      </Border>
      <Border x:Name="cardNoClass" Style="{StaticResource Card}" Margin="0,0,8,0"
              Cursor="Hand" ToolTip="Click: show only elements with no load classification and select them in Revit">
        <StackPanel>
          <TextBlock x:Name="txtNoClass" Style="{StaticResource StatValue}" Foreground="#A16207" Text="0"/>
          <TextBlock Style="{StaticResource StatLabel}" Text="No load classification"/>
        </StackPanel>
      </Border>
      <Border x:Name="cardNonStd" Style="{StaticResource Card}" Margin="0,0,8,0" Background="#FFF7ED" BorderBrush="#FDBA74"
              Cursor="Hand" ToolTip="Click: show only elements whose load classification is not project standard (e.g. not JAC_EL_...) and select them in Revit">
        <StackPanel>
          <TextBlock x:Name="txtNonStd" Style="{StaticResource StatValue}" Foreground="#C2410C" Text="0"/>
          <TextBlock x:Name="txtNonStdLabel" Style="{StaticResource StatLabel}" Text="Not JAC_EL classification"/>
        </StackPanel>
      </Border>
      <Border x:Name="cardOther" Style="{StaticResource Card}" Margin="0,0,8,0"
              Cursor="Hand" ToolTip="Click: show only elements classified 'Other' and select them in Revit (only flagged when that option was ticked)">
        <StackPanel>
          <TextBlock x:Name="txtOther" Style="{StaticResource StatValue}" Foreground="#0F766E" Text="0"/>
          <TextBlock Style="{StaticResource StatLabel}" Text="Classification = Other"/>
        </StackPanel>
      </Border>
      <Border x:Name="cardNotOn" Style="{StaticResource Card}"
              Cursor="Hand" ToolTip="Click: show only elements not on any circuit and select them in Revit">
        <StackPanel>
          <TextBlock x:Name="txtNotOn" Style="{StaticResource StatValue}" Foreground="#6D28D9" Text="0"/>
          <TextBlock Style="{StaticResource StatLabel}" Text="Not on any circuit"/>
        </StackPanel>
      </Border>
    </UniformGrid>

    <!-- Toolbar -->
    <Border Grid.Row="1" Style="{StaticResource Card}" Margin="0,0,0,10" Padding="10,8">
      <WrapPanel>
        <Grid DockPanel.Dock="Left" Width="320">
          <TextBox x:Name="txtSearch" Padding="6,4" VerticalContentAlignment="Center"/>
          <TextBlock x:Name="txtSearchHint" Text="Search element, room, panel, circuit..."
                     Foreground="#94A3B8" Margin="9,0,0,0" VerticalAlignment="Center"
                     IsHitTestVisible="False"/>
        </Grid>
        <CheckBox x:Name="chkIssuesOnly" DockPanel.Dock="Left" IsChecked="True"
                  Margin="16,0,0,0" VerticalAlignment="Center"
                  Content="Show only branches with issues"/>
        <TextBlock DockPanel.Dock="Left" Text="Level" Margin="20,0,8,0"
                   VerticalAlignment="Center" FontWeight="SemiBold"/>
        <ComboBox x:Name="cbLevel" DockPanel.Dock="Left" Width="260"
                  VerticalAlignment="Center"/>
        <TextBlock DockPanel.Dock="Left" Text="Category" Margin="16,0,8,0"
                   VerticalAlignment="Center" FontWeight="SemiBold"/>
        <ComboBox x:Name="cbCategory" DockPanel.Dock="Left" Width="250"
                  VerticalAlignment="Center"/>
        <TextBlock DockPanel.Dock="Left" Text="Issue" Margin="16,0,8,0"
                   VerticalAlignment="Center" FontWeight="SemiBold"/>
        <ComboBox x:Name="cbIssue" DockPanel.Dock="Left" Width="230"
                  VerticalAlignment="Center"/>
        <CheckBox x:Name="chkAutoSelect" DockPanel.Dock="Left" IsChecked="True"
                  Margin="12,0,0,0" VerticalAlignment="Center"
                  Content="Auto-select in Revit"
                  ToolTip="Changing Level / Category / Issue or clicking a card selects the matching elements in Revit"/>
        <Button x:Name="btnSelectFiltered" DockPanel.Dock="Left" Style="{StaticResource Btn}"
                Margin="8,0,0,0" Padding="10,3" Content="Select these in Revit"
                ToolTip="Selects every element matching the Level and Issue filters"/>
        <StackPanel Orientation="Horizontal" VerticalAlignment="Center" Margin="20,6,0,6">
          <Border Width="14" Height="10" Background="#EAF1FB" BorderBrush="#1F4E9C" BorderThickness="1.5" CornerRadius="2"/>
          <TextBlock Text="Panel" Margin="5,0,14,0"/>
          <Border Width="14" Height="10" Background="#F8FAFC" BorderBrush="#94A3B8" BorderThickness="1" CornerRadius="2"/>
          <TextBlock Text="Circuit" Margin="5,0,14,0"/>
          <Border Width="14" Height="10" Background="White" BorderBrush="#94A3B8" BorderThickness="1" CornerRadius="2"/>
          <TextBlock Text="OK element" Margin="5,0,14,0"/>
          <Border Width="14" Height="10" Background="#FFF1F1" BorderBrush="#C00000" BorderThickness="2" CornerRadius="2"/>
          <TextBlock Text="Missing load / classification" Margin="5,0,14,0"/>
          <Border Width="14" Height="10" Background="#FFF7E6" BorderBrush="#B7791F" BorderThickness="1.5" CornerRadius="2"/>
          <TextBlock Text="Room group" Margin="5,0,0,0"/>
        </StackPanel>
      </WrapPanel>
    </Border>

    <!-- Main area -->
    <Grid Grid.Row="2">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="430" MinWidth="260"/>
        <ColumnDefinition Width="8"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <Border Grid.Column="0" Style="{StaticResource Card}" Padding="4">
        <DockPanel>
          <TextBlock DockPanel.Dock="Top" Text="HIERARCHY" FontWeight="SemiBold"
                     Foreground="#64748B" Margin="8,6,0,6"/>
          <TreeView x:Name="tree" BorderThickness="0"/>
        </DockPanel>
      </Border>

      <GridSplitter Grid.Column="1" Width="8" HorizontalAlignment="Stretch"
                    Background="Transparent"/>

      <Grid Grid.Column="2">
        <Grid.RowDefinitions>
          <RowDefinition Height="Auto"/>
          <RowDefinition Height="*"/>
        </Grid.RowDefinitions>

        <!-- Details -->
        <Border Grid.Row="0" Style="{StaticResource Card}" Margin="0,0,0,10">
          <Grid>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="*"/>
              <ColumnDefinition Width="Auto"/>
            </Grid.ColumnDefinitions>
            <StackPanel Grid.Column="0">
              <StackPanel Orientation="Horizontal">
                <Border x:Name="detKindBadge" CornerRadius="3" Padding="6,1" Background="#E2E8F0" VerticalAlignment="Center">
                  <TextBlock x:Name="detKind" Text="SELECT AN ITEM" FontSize="10" FontWeight="SemiBold"/>
                </Border>
                <TextBlock x:Name="detTitle" Text="Click a row in the tree, a box in the schematic or a line in the fix list"
                           FontSize="15" FontWeight="SemiBold" Margin="10,0,0,0" VerticalAlignment="Center"/>
              </StackPanel>
              <Grid Margin="0,8,0,0">
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="Auto"/>
                  <ColumnDefinition Width="*"/>
                  <ColumnDefinition Width="Auto"/>
                  <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <Grid.RowDefinitions>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="Auto"/>
                </Grid.RowDefinitions>
                <TextBlock Grid.Row="0" Grid.Column="0" Style="{StaticResource DetLabel}" Text="Room"/>
                <TextBlock Grid.Row="0" Grid.Column="1" Style="{StaticResource DetValue}" x:Name="detRoom" FontWeight="SemiBold" Text="-"/>
                <TextBlock Grid.Row="0" Grid.Column="2" Style="{StaticResource DetLabel}" Text="Path"/>
                <TextBlock Grid.Row="0" Grid.Column="3" Style="{StaticResource DetValue}" x:Name="detPath" Text="-"/>
                <TextBlock Grid.Row="1" Grid.Column="0" Style="{StaticResource DetLabel}" Text="Load"/>
                <TextBlock Grid.Row="1" Grid.Column="1" Style="{StaticResource DetValue}" x:Name="detLoad" Text="-"/>
                <TextBlock Grid.Row="1" Grid.Column="2" Style="{StaticResource DetLabel}" Text="Classification"/>
                <TextBlock Grid.Row="1" Grid.Column="3" Style="{StaticResource DetValue}" x:Name="detClass" Text="-"/>
                <TextBlock Grid.Row="2" Grid.Column="0" Style="{StaticResource DetLabel}" Text="Element"/>
                <TextBlock Grid.Row="2" Grid.Column="1" Style="{StaticResource DetValue}" x:Name="detId" Text="-"/>
                <TextBlock Grid.Row="2" Grid.Column="2" Style="{StaticResource DetLabel}" Text="Issues"/>
                <TextBlock Grid.Row="2" Grid.Column="3" Style="{StaticResource DetValue}" x:Name="detIssue" Foreground="#C00000" FontWeight="SemiBold" Text="-"/>
                <TextBlock Grid.Row="3" Grid.Column="0" Style="{StaticResource DetLabel}" Text="Comments"/>
                <TextBlock Grid.Row="3" Grid.Column="1" Grid.ColumnSpan="3" Style="{StaticResource DetValue}" x:Name="detComments" FontStyle="Italic" Text="-"/>
              </Grid>
            </StackPanel>
            <StackPanel Grid.Column="1" VerticalAlignment="Center" Margin="12,0,0,0">
              <Button x:Name="btnSelect" Style="{StaticResource Btn}" Margin="0,0,0,6" Content="Select in model"/>
              <Button x:Name="btnZoomTo" Style="{StaticResource Btn}" Margin="0,0,0,6" Content="Zoom to element"/>
              <Button x:Name="btnSelectBranch" Style="{StaticResource Btn}" Margin="0,0,0,6" Content="Select issues below"/>
              <Button x:Name="btnFromRevit" Style="{StaticResource Btn}" Margin="0,0,0,6"
                      Content="Find Revit selection"
                      ToolTip="Select an element in Revit, then click to find it in the tree and schematic"/>
              <Button x:Name="btnElement3d" Style="{StaticResource PrimaryBtn}" Margin="0,0,0,6"
                      Content="3D view of element"
                      ToolTip="Opens a Revit 3D view section-boxed around just this element (or the problems of this circuit / panel)"/>
              <CheckBox x:Name="chkFollow" IsChecked="True" Content="Show in Revit on click"
                        ToolTip="Clicking an item (tree, schematic, 3D, fix list) selects it and zooms to it in Revit"/>
              <CheckBox x:Name="chkClick3d" IsChecked="True" Margin="0,4,0,0" Content="3D view on click"
                        ToolTip="With 'Show in Revit on click': clicking an item opens its own Revit 3D view (section box around that element) instead of zooming in the current view"/>
              <CheckBox x:Name="chkIsolate3d" IsChecked="False" Margin="0,4,0,0" Content="Isolate element"
                        ToolTip="In the element 3D view, temporarily hide everything except the element(s)"/>
            </StackPanel>
          </Grid>
        </Border>

        <!-- Tabs -->
        <Border Grid.Row="1" Style="{StaticResource Card}" Padding="4">
          <DockPanel>
          <Border DockPanel.Dock="Top" x:Name="filterBanner" CornerRadius="5"
                  Background="#EEF2FF" Padding="10,6" Margin="2,2,2,4">
            <DockPanel>
              <Button x:Name="btnClearFilter" DockPanel.Dock="Right" Style="{StaticResource Btn}"
                      Margin="8,0,0,0" Padding="10,2" Content="Clear issue / category filter"/>
              <TextBlock x:Name="txtFilterBanner" VerticalAlignment="Center"
                         FontWeight="SemiBold" Foreground="#3730A3"/>
            </DockPanel>
          </Border>
          <TabControl x:Name="tabs" BorderThickness="0" Background="White">
            <TabItem Header="  Schematic preview  ">
              <DockPanel>
                <StackPanel DockPanel.Dock="Top" Orientation="Horizontal" Margin="6,6,6,6">
                  <TextBlock Text="Zoom" VerticalAlignment="Center" Margin="0,0,8,0"/>
                  <Slider x:Name="sldZoom" Width="200" Minimum="0.1" Maximum="3"
                          Value="1" VerticalAlignment="Center"/>
                  <TextBlock x:Name="txtZoom" Text="100 %" Width="50" Margin="8,0,8,0" VerticalAlignment="Center"/>
                  <Button x:Name="btnFit" Style="{StaticResource Btn}" Padding="10,3" Content="Fit"/>
                  <Button x:Name="btn100" Style="{StaticResource Btn}" Padding="10,3" Content="100 %"/>
                  <TextBlock Text="Ctrl + mouse wheel zooms  -  double-click a box to zoom to the element in Revit"
                             Foreground="#94A3B8" VerticalAlignment="Center" Margin="8,0,0,0"/>
                </StackPanel>
                <ScrollViewer x:Name="scroll" HorizontalScrollBarVisibility="Auto"
                              VerticalScrollBarVisibility="Auto" Background="#FAFBFD">
                  <Canvas x:Name="canvas" Background="#FAFBFD"/>
                </ScrollViewer>
              </DockPanel>
            </TabItem>
            <TabItem x:Name="tab3d" Header="  3D preview  ">
              <DockPanel>
                <WrapPanel DockPanel.Dock="Top" Margin="6,6,6,6">
                  <Button x:Name="btn3dFit" Style="{StaticResource Btn}" Padding="10,3" Content="Fit all"/>
                  <Button x:Name="btn3dFocus" Style="{StaticResource Btn}" Padding="10,3" Content="Focus selected"/>
                  <Button x:Name="btn3dIso" Style="{StaticResource Btn}" Padding="10,3" Content="Iso"/>
                  <Button x:Name="btn3dTop" Style="{StaticResource Btn}" Padding="10,3" Content="Top"/>
                  <CheckBox x:Name="chk3dOk" Content="Show OK elements" VerticalAlignment="Center" Margin="6,0,12,0"/>
                  <CheckBox x:Name="chk3dLines" Content="Circuit lines of selection" IsChecked="True"
                            VerticalAlignment="Center" Margin="0,0,12,0"/>
                  <Button x:Name="btnRevit3d" Style="{StaticResource PrimaryBtn}" Padding="10,3"
                          Content="Show in Revit 3D view"
                          ToolTip="Opens a 'Load Audit 3D' view section-boxed to the selected item (or the filtered problems) with problem elements in red"/>
                </WrapPanel>
                <Grid>
                  <Border x:Name="host3d" Background="#0F172A" ClipToBounds="True" Cursor="Cross">
                    <Viewport3D x:Name="view3d"/>
                  </Border>
                  <Border HorizontalAlignment="Left" VerticalAlignment="Top" Margin="8"
                          Background="#CC0F172A" CornerRadius="4" Padding="8,5" IsHitTestVisible="False">
                    <StackPanel>
                      <TextBlock Foreground="#F87171" Text="&#9632; Issue (current filters)"/>
                      <TextBlock Foreground="#CBD5E1" Text="&#9632; OK element"/>
                      <TextBlock Foreground="#60A5FA" Text="&#9632; Panel / equipment"/>
                      <TextBlock Foreground="#FACC15" Text="&#9632; Selected + its circuit"/>
                    </StackPanel>
                  </Border>
                  <TextBlock x:Name="txt3dInfo" HorizontalAlignment="Right" VerticalAlignment="Bottom"
                             Margin="8" Foreground="#94A3B8" IsHitTestVisible="False"
                             Text="Left-drag: rotate   Right-drag: pan   Wheel: zoom   Click: pick   Double-click: zoom in Revit"/>
                </Grid>
              </DockPanel>
            </TabItem>
            <TabItem Header="  Fix list  ">
              <DockPanel>
                <Border DockPanel.Dock="Top" Background="#F8FAFC" BorderBrush="#E2E8F0"
                        BorderThickness="1" CornerRadius="6" Padding="10,8" Margin="6,6,6,0">
                  <StackPanel>
                    <TextBlock Text="WRITE A FIX NOTE INTO THE COMMENTS OF PROBLEM FIXTURES"
                               FontWeight="SemiBold" Foreground="#64748B" FontSize="11"/>
                    <DockPanel Margin="0,6,0,0">
                      <TextBlock DockPanel.Dock="Left" Text="Text" VerticalAlignment="Center" Margin="0,0,8,0"/>
                      <Button x:Name="btnRemoveComments" DockPanel.Dock="Right" Style="{StaticResource Btn}"
                              Margin="8,0,0,0" Padding="10,4" Content="Remove audit notes"/>
                      <Button x:Name="btnWriteComments" DockPanel.Dock="Right" Style="{StaticResource PrimaryBtn}"
                              Margin="8,0,0,0" Padding="10,4" Content="Write comments"/>
                      <ComboBox x:Name="cbCommentMode" DockPanel.Dock="Right" Width="150" Margin="8,0,0,0"/>
                      <ComboBox x:Name="cbCommentScope" DockPanel.Dock="Right" Width="230" Margin="8,0,0,0"/>
                      <TextBox x:Name="txtCommentTemplate" Padding="6,3" VerticalContentAlignment="Center"/>
                    </DockPanel>
                    <TextBlock x:Name="txtCommentPreview" Margin="0,6,0,0" Foreground="#475569" TextWrapping="Wrap"/>
                  </StackPanel>
                </Border>
                <StackPanel DockPanel.Dock="Top" Orientation="Horizontal" Margin="6">
                  <TextBlock Text="Sort by" VerticalAlignment="Center" Margin="0,0,8,0"/>
                  <ComboBox x:Name="cbSort" Width="160"/>
                  <Button x:Name="btnExcel2" Style="{StaticResource Btn}" Margin="12,0,0,0" Padding="10,3"
                          Background="#E8F5E9" BorderBrush="#16A34A" Content="Export Excel..."/>
                  <TextBlock Text="Double-click a row to zoom to the element"
                             Foreground="#94A3B8" VerticalAlignment="Center" Margin="12,0,0,0"/>
                </StackPanel>
                <Border DockPanel.Dock="Top" x:Name="fixHeader" Background="#F1F5F9" Padding="6,5"/>
                <ListView x:Name="fixList" BorderThickness="0"/>
              </DockPanel>
            </TabItem>
            <TabItem Header="  Issues by room  ">
              <DockPanel>
                <TextBlock DockPanel.Dock="Top" Margin="6" Foreground="#94A3B8"
                           Text="Double-click a room to select all of its problem elements in Revit"/>
                <Border DockPanel.Dock="Top" x:Name="roomHeader" Background="#F1F5F9" Padding="6,5"/>
                <ListView x:Name="roomList" BorderThickness="0"/>
              </DockPanel>
            </TabItem>
          </TabControl>
          </DockPanel>
        </Border>
      </Grid>
    </Grid>

    <!-- Footer -->
    <DockPanel Grid.Row="3" Margin="0,10,0,0" LastChildFill="False">
      <Button x:Name="btnBulkFix" DockPanel.Dock="Left" Style="{StaticResource Btn}"
              Background="#FEF3C7" BorderBrush="#F59E0B" FontWeight="SemiBold"
              Content="Fix loads in bulk..."/>
      <Button x:Name="btnStandardise" DockPanel.Dock="Left" Style="{StaticResource Btn}"
              Background="#DCFCE7" BorderBrush="#16A34A" FontWeight="SemiBold"
              Content="Standardise class (2 steps)..."
              ToolTip="Step 1: add JAC_EL_Load Classsification to family types that miss it.  Step 2: fix every fixture whose classification is not JAC_EL"/>
      <Button x:Name="btnAssignClass" DockPanel.Dock="Left" Style="{StaticResource Btn}"
              Background="#EDE9FE" BorderBrush="#7C3AED" FontWeight="SemiBold"
              Content="Assign class (one shot)..."
              ToolTip="One load classification for every fixture of chosen categories (e.g. all Lighting Fixtures = JAC_EL_Lighting); creates the classification and the JAC_EL_Load Classsification parameter when missing"/>
      <Button x:Name="btnSelectAll" DockPanel.Dock="Left" Style="{StaticResource Btn}" Content="Select filtered problem elements"/>
      <Button x:Name="btnReport" DockPanel.Dock="Left" Style="{StaticResource Btn}" Content="Report to output window"/>
      <Button x:Name="btnExcel" DockPanel.Dock="Left" Style="{StaticResource Btn}"
              Background="#E8F5E9" BorderBrush="#16A34A" FontWeight="SemiBold"
              Content="Export Excel..."
              ToolTip="Fix list (current filters and sort) + summary, rooms and family types as a formatted .xlsx"/>
      <Button x:Name="btnCsv" DockPanel.Dock="Left" Style="{StaticResource Btn}" Content="Export CSV..."/>
      <TextBlock x:Name="txtStatus" DockPanel.Dock="Left" VerticalAlignment="Center"
                 Foreground="#64748B" Margin="8,0,0,0"/>
      <Button x:Name="btnClose" DockPanel.Dock="Right" Style="{StaticResource Btn}" Margin="0" Content="Close"/>
      <Button x:Name="btnRerun" DockPanel.Dock="Right" Style="{StaticResource Btn}"
              Content="Re-run audit"
              ToolTip="Read the model again after changes made in Revit"/>
      <Button x:Name="btnDraw" DockPanel.Dock="Right" Style="{StaticResource PrimaryBtn}"
              Content="Create drafting view schematic"/>
      <CheckBox x:Name="chkSelectAfter" DockPanel.Dock="Right" IsChecked="True"
                VerticalAlignment="Center" Margin="0,0,12,0"
                Content="Select problem elements after drawing"/>
    </DockPanel>
  </Grid>
</Window>
"""

_BRUSHES = {}


def brush(hex_value):
    if hex_value not in _BRUSHES:
        _BRUSHES[hex_value] = BrushConverter().ConvertFromString(hex_value)
    return _BRUSHES[hex_value]


# kind -> (background, border, title colour, badge text)
NODE_STYLE = {
    "panel": ("#EAF1FB", "#1F4E9C", "#1F4E9C", "PANEL"),
    "circuit": ("#F8FAFC", "#94A3B8", "#334155", "CIRCUIT"),
    "element": ("#FFFFFF", "#94A3B8", "#1E293B", "ELEMENT"),
    "group": ("#FFF7E6", "#B7791F", "#7A4B00", "GROUP"),
}
ISSUE_STYLE = ("#FFF1F1", "#C00000", "#C00000")
FIX_COLUMNS = (("Issue", 190), ("Category", 140), ("Element", 260),
               ("Level", 110),
               ("Room", 170),
               ("Load", 85), ("Classification", 120), ("Comments", 260),
               ("Circuit", 120), ("Path", 300))
ROOM_COLUMNS = (("Level", 130), ("Room", 300), ("Issues", 80),
                ("No load", 90),
                ("No classification", 130), ("Not on circuit", 120))
SORT_MODES = ("Hierarchy", "Level", "Room", "Issue", "Category", "Element")


def row_grid(values, columns, colour="#1E293B", bold=False):
    grid = Grid()
    for index, (_label, width) in enumerate(columns):
        column = ColumnDefinition()
        column.Width = System.Windows.GridLength(width)
        grid.ColumnDefinitions.Add(column)
        block = TextBlock()
        block.Text = u"{}".format(values[index])
        block.TextTrimming = System.Windows.TextTrimming.CharacterEllipsis
        block.Margin = Thickness(0, 0, 8, 0)
        block.Foreground = brush(colour)
        block.ToolTip = block.Text
        if bold:
            block.FontWeight = FontWeights.SemiBold
        Grid.SetColumn(block, index)
        grid.Children.Add(block)
    return grid


def node_ids(node):
    if node is None or node.element is None:
        return []
    return [node.element.Id]


def issue_ids_below(node):
    found = []
    if node.kind == "element" and node.issues:
        found.append(node.element.Id)
    for child in node.children:
        found.extend(issue_ids_below(child))
    return found


def node_search_text(node):
    parts = [node.title, node.room, node.path, node.class_text, node.comments,
             node.load_text, " ".join(node.issues)] + list(node.lines)
    if node.element is not None:
        parts.append(str(element_id_value(node.element.Id)))
    return u" ".join(u"{}".format(part) for part in parts).lower()


COMMENT_SCOPES = ("All problem fixtures", "Issues below selected item",
                  "Selected rows in fix list")
COMMENT_MODES = ("Add to existing", "Replace existing")


def issue_nodes_below(node):
    found = []
    if node.kind == "element" and issue_ok(node):
        found.append(node)
    for child in node.children:
        found.extend(issue_nodes_below(child))
    return found


def render_comment(template, node):
    values = {
        "issue": u" + ".join(node.issues),
        "room": node.room,
        "circuit": node.circuit,
        "panel": node.panel or u"-",
        "load": node.load_text,
        "class": node.class_text,
        "family": family_type_name(node.element),
        "category": node.category,
        "level": node.level,
        "mark": node.mark or u"-",
        "id": str(element_id_value(node.element.Id)),
        "date": datetime.date.today().isoformat(),
    }
    text = template
    for key, value in values.items():
        text = text.replace(u"{" + key + u"}", u"{}".format(value))
    return text


def comment_prefix(template):
    """Fixed text before the first token - identifies notes we wrote."""
    return template.split(u"{", 1)[0].strip()


def comments_parameter(element):
    parameter = element.get_Parameter(
        DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
    if parameter is None or parameter.IsReadOnly:
        return None
    return parameter


def strip_notes(text, prefix):
    """Removes earlier audit notes, keeps any other comment text."""
    parts = [part.strip() for part in
             (text or u"").split(COMMENT_SEPARATOR.strip())]
    kept = [part for part in parts if part and not part.startswith(prefix)]
    return COMMENT_SEPARATOR.join(kept)


def write_comments(nodes, template, mode):
    written = failed = 0
    prefix = comment_prefix(template)
    with revit.Transaction("Electrical Load Audit - write comments"):
        for node in nodes:
            parameter = comments_parameter(node.element)
            if parameter is None:
                failed += 1
                continue
            note = render_comment(template, node)
            if mode == COMMENT_MODES[1]:
                new_text = note
            else:
                existing = parameter.AsString() or u""
                # An older audit note is replaced, not stacked.
                kept = strip_notes(existing, prefix) if prefix else existing
                new_text = (kept + COMMENT_SEPARATOR + note) if kept \
                    else note
            try:
                parameter.Set(new_text)
                node.comments = new_text
                written += 1
            except Exception:
                failed += 1
    return written, failed


def remove_comments(nodes, prefix):
    removed = failed = 0
    with revit.Transaction("Electrical Load Audit - remove comments"):
        for node in nodes:
            parameter = comments_parameter(node.element)
            if parameter is None:
                failed += 1
                continue
            new_text = strip_notes(parameter.AsString(), prefix)
            try:
                parameter.Set(new_text)
                node.comments = new_text
                removed += 1
            except Exception:
                failed += 1
    return removed, failed


AUDIT_3D_VIEW_NAME = u"Load Audit 3D"


def solid_fill_pattern_id():
    for pattern in DB.FilteredElementCollector(doc).OfClass(
            DB.FillPatternElement):
        try:
            if pattern.GetFillPattern().IsSolidFill:
                return pattern.Id
        except Exception:
            continue
    return DB.ElementId.InvalidElementId


def show_in_revit_3d(focus_ids, problem_ids, red_ids):
    """Finds / makes the 'Load Audit 3D' view, section-boxes it around the
    focus elements (+1 m) and colours the filtered problems red."""
    view = None
    for candidate in DB.FilteredElementCollector(doc).OfClass(DB.View3D):
        if not candidate.IsTemplate and candidate.Name == AUDIT_3D_VIEW_NAME:
            view = candidate
            break
    with revit.Transaction("Electrical Load Audit - 3D view"):
        if view is None:
            view_type = next(
                vt for vt in DB.FilteredElementCollector(doc).OfClass(
                    DB.ViewFamilyType)
                if vt.ViewFamily == DB.ViewFamily.ThreeDimensional)
            view = DB.View3D.CreateIsometric(doc, view_type.Id)
            view.Name = unique_view_name(AUDIT_3D_VIEW_NAME)
        if view.ViewTemplateId != DB.ElementId.InvalidElementId:
            view.ViewTemplateId = DB.ElementId.InvalidElementId
        try:
            view.DisplayStyle = DB.DisplayStyle.ShadingWithEdges
        except Exception:
            pass
        minimum = None
        maximum = None
        for element_id in focus_ids:
            element = doc.GetElement(element_id)
            box = element.get_BoundingBox(None) if element else None
            if box is None:
                continue
            if minimum is None:
                minimum, maximum = box.Min, box.Max
            else:
                minimum = DB.XYZ(min(minimum.X, box.Min.X),
                                 min(minimum.Y, box.Min.Y),
                                 min(minimum.Z, box.Min.Z))
                maximum = DB.XYZ(max(maximum.X, box.Max.X),
                                 max(maximum.Y, box.Max.Y),
                                 max(maximum.Z, box.Max.Z))
        if minimum is not None:
            pad = mm_to_internal(1000)
            section = DB.BoundingBoxXYZ()
            section.Min = DB.XYZ(minimum.X - pad, minimum.Y - pad,
                                 minimum.Z - pad)
            section.Max = DB.XYZ(maximum.X + pad, maximum.Y + pad,
                                 maximum.Z + pad)
            view.IsSectionBoxActive = True
            view.SetSectionBox(section)
        red = DB.OverrideGraphicSettings()
        red.SetProjectionLineColor(DB.Color(220, 0, 0))
        red.SetProjectionLineWeight(6)
        pattern = solid_fill_pattern_id()
        if pattern != DB.ElementId.InvalidElementId:
            try:
                red.SetSurfaceForegroundPatternId(pattern)
                red.SetSurfaceForegroundPatternColor(DB.Color(230, 30, 30))
            except Exception:
                pass
        plain = DB.OverrideGraphicSettings()
        for element_id in problem_ids:
            try:
                view.SetElementOverrides(
                    element_id, red if element_id_value(element_id) in red_ids
                    else plain)
            except Exception:
                pass
    return view


ELEMENT_3D_VIEW_NAME = u"Load Audit 3D - Element"
ELEMENT_3D_PAD_MM = 1000      # section box margin around the element(s)
ELEMENT_3D_MAX = 300          # more ids than this: box the first ones only
_ELEMENT_3D_LAST = []         # ids coloured red last time (reset next time)


def element_3d_view():
    for candidate in DB.FilteredElementCollector(doc).OfClass(DB.View3D):
        if not candidate.IsTemplate and candidate.Name == ELEMENT_3D_VIEW_NAME:
            return candidate
    return None


def show_element_3d(element_ids, isolate):
    """Finds / makes the 'Load Audit 3D - Element' view, section-boxes it
    around just these elements and colours them red."""
    element_ids = list(element_ids)[:ELEMENT_3D_MAX]
    view = element_3d_view()
    with revit.Transaction("Electrical Load Audit - element 3D view"):
        if view is None:
            view_type = next(
                vt for vt in DB.FilteredElementCollector(doc).OfClass(
                    DB.ViewFamilyType)
                if vt.ViewFamily == DB.ViewFamily.ThreeDimensional)
            view = DB.View3D.CreateIsometric(doc, view_type.Id)
            view.Name = unique_view_name(ELEMENT_3D_VIEW_NAME)
        if view.ViewTemplateId != DB.ElementId.InvalidElementId:
            view.ViewTemplateId = DB.ElementId.InvalidElementId
        try:
            view.DisplayStyle = DB.DisplayStyle.ShadingWithEdges
        except Exception:
            pass
        try:
            view.DetailLevel = DB.ViewDetailLevel.Fine
        except Exception:
            pass
        minimum = None
        maximum = None
        for element_id in element_ids:
            element = doc.GetElement(element_id)
            box = element.get_BoundingBox(None) if element else None
            if box is None:
                continue
            if minimum is None:
                minimum, maximum = box.Min, box.Max
            else:
                minimum = DB.XYZ(min(minimum.X, box.Min.X),
                                 min(minimum.Y, box.Min.Y),
                                 min(minimum.Z, box.Min.Z))
                maximum = DB.XYZ(max(maximum.X, box.Max.X),
                                 max(maximum.Y, box.Max.Y),
                                 max(maximum.Z, box.Max.Z))
        if minimum is None:
            raise Exception(u"the element has no 3D geometry to show")
        pad = mm_to_internal(ELEMENT_3D_PAD_MM)
        section = DB.BoundingBoxXYZ()
        section.Min = DB.XYZ(minimum.X - pad, minimum.Y - pad,
                             minimum.Z - pad)
        section.Max = DB.XYZ(maximum.X + pad, maximum.Y + pad,
                             maximum.Z + pad)
        view.IsSectionBoxActive = True
        view.SetSectionBox(section)
        # Previous element back to normal, the new one(s) red.
        plain = DB.OverrideGraphicSettings()
        for element_id in _ELEMENT_3D_LAST:
            try:
                view.SetElementOverrides(element_id, plain)
            except Exception:
                pass
        red = DB.OverrideGraphicSettings()
        red.SetProjectionLineColor(DB.Color(220, 0, 0))
        red.SetProjectionLineWeight(6)
        pattern = solid_fill_pattern_id()
        if pattern != DB.ElementId.InvalidElementId:
            try:
                red.SetSurfaceForegroundPatternId(pattern)
                red.SetSurfaceForegroundPatternColor(DB.Color(230, 30, 30))
            except Exception:
                pass
        for element_id in element_ids:
            try:
                view.SetElementOverrides(element_id, red)
            except Exception:
                pass
        del _ELEMENT_3D_LAST[:]
        _ELEMENT_3D_LAST.extend(element_ids)
        try:
            if view.IsInTemporaryViewMode(
                    DB.TemporaryViewMode.TemporaryHideIsolate):
                view.DisableTemporaryViewMode(
                    DB.TemporaryViewMode.TemporaryHideIsolate)
            if isolate:
                view.IsolateElementsTemporary(
                    List[DB.ElementId](element_ids))
        except Exception:
            pass
    return view, element_ids


def zoom_view_to_fit(active_uidoc, view):
    for ui_view in active_uidoc.GetOpenUIViews():
        if ui_view.ViewId == view.Id:
            ui_view.ZoomToFit()
            return True
    return False


class RevitActionHandler(UI.IExternalEventHandler):
    """Runs queued work inside Revit's API context. The modeless panel may
    not touch the model directly; it queues a function and raises the event,
    and Revit calls Execute() as soon as it is idle."""

    def __init__(self):
        self.queue = []
        self.later = []           # work for the NEXT Execute (after a view
                                  # change requested now has happened)

    def Execute(self, uiapp):
        self.queue.extend(self.later)
        del self.later[:]
        while self.queue:
            work, on_error = self.queue.pop(0)
            try:
                active = uiapp.ActiveUIDocument
                if active is None or not active.Document.Equals(doc):
                    raise Exception(u"switch back to the model '{}' - the "
                                    u"panel works on that model".format(
                                        doc.Title))
                work(active)
            except Exception as error:
                on_error(error)

    def GetName(self):
        return TITLE


class _NoProgressBar(object):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def update_progress(self, *args):
        pass


def progress_bar(title):
    try:
        return forms.ProgressBar(title=title)
    except Exception:
        return _NoProgressBar()


class PreviewWindow(forms.WPFWindow):
    def __init__(self, roots, auditor, panels, options, message=u""):
        forms.WPFWindow.__init__(self, PREVIEW_XAML, literal_string=True)
        self.panels = panels          # audited panels (for re-runs)
        self.options = options
        self.roots = roots
        self.auditor = auditor
        self.loading = True
        # Floating (modeless) panels reach the model through an
        # ExternalEvent, created here inside the API context as Revit
        # requires. A classic (modal) panel calls the API directly.
        self.modal = not options.get("floating", True)
        self.handler = RevitActionHandler()
        self.revit_event = (None if self.modal
                            else UI.ExternalEvent.Create(self.handler))
        self.last_followed = None
        self.issues_only = True
        self.select_after = True
        self.current = None
        self.items = {}           # id(node) -> TreeViewItem
        self.boxes = {}           # id(node) -> Border
        self.highlighted = None
        self.syncing = False
        try:
            area = SystemParameters.WorkArea
            self.Width = min(self.Width, area.Width - 20)
            self.Height = min(self.Height, area.Height - 20)
        except Exception:
            pass

        self.fill_summary()
        for mode in SORT_MODES:
            self.cbSort.Items.Add(mode)
        self.cbSort.SelectedIndex = 0
        self.fixHeader.Child = row_grid([c[0] for c in FIX_COLUMNS],
                                        FIX_COLUMNS, "#475569", True)
        self.roomHeader.Child = row_grid([c[0] for c in ROOM_COLUMNS],
                                         ROOM_COLUMNS, "#475569", True)
        self.zoom = ScaleTransform(1.0, 1.0)
        self.canvas.LayoutTransform = self.zoom

        self.txtSearch.TextChanged += self.on_search
        self.chkIssuesOnly.Checked += self.on_filter
        self.chkIssuesOnly.Unchecked += self.on_filter
        self.tree.SelectedItemChanged += self.on_tree_select
        self.tree.MouseDoubleClick += self.on_tree_double
        self.sldZoom.ValueChanged += self.on_zoom
        self.scroll.PreviewMouseWheel += self.on_wheel
        self.btnFit.Click += self.on_fit
        self.btn100.Click += lambda sender, args: self.set_zoom(1.0)
        self.cbSort.SelectionChanged += lambda sender, args: self.fill_fix()
        self.fixList.SelectionChanged += self.on_fix_select
        self.fixList.MouseDoubleClick += self.on_fix_double
        self.roomList.MouseDoubleClick += self.on_room_double
        self.btnSelect.Click += self.on_select
        self.btnZoomTo.Click += self.on_zoom_to
        self.btnElement3d.Click += self.on_element_3d
        self.btnSelectBranch.Click += self.on_select_branch
        self.btnSelectAll.Click += self.on_select_all
        self.btnReport.Click += self.on_report
        self.btnCsv.Click += self.on_csv
        self.btnExcel.Click += self.on_excel
        self.btnExcel2.Click += self.on_excel
        self.btnDraw.Click += self.on_draw
        self.btnBulkFix.Click += self.on_bulk_fix
        self.btnAssignClass.Click += self.on_assign_class
        self.btnStandardise.Click += self.on_standardise
        self.btnRerun.Click += self.on_rerun
        self.btnFromRevit.Click += self.on_from_revit
        self.init_3d()
        self.btnClose.Click += lambda sender, args: self.Close()

        for scope in COMMENT_SCOPES:
            self.cbCommentScope.Items.Add(scope)
        self.cbCommentScope.SelectedIndex = 0
        for mode in COMMENT_MODES:
            self.cbCommentMode.Items.Add(mode)
        self.cbCommentMode.SelectedIndex = 0
        self.txtCommentTemplate.Text = COMMENT_TEMPLATE
        self.txtCommentTemplate.TextChanged += self.on_comment_preview
        self.cbCommentScope.SelectionChanged += self.on_comment_preview
        self.fixList.SelectionChanged += self.on_comment_preview
        self.btnWriteComments.Click += self.on_write_comments
        self.btnRemoveComments.Click += self.on_remove_comments

        self.cbLevel.SelectionChanged += self.on_level
        self.cbIssue.SelectionChanged += self.on_issue
        self.cbCategory.SelectionChanged += self.on_category
        for combo in (self.cbIssue, self.cbLevel, self.cbCategory):
            combo.DropDownClosed += self.on_dropdown_closed
        # Modeless window inside Revit: let text boxes receive keystrokes.
        if ElementHost is not None:
            try:
                ElementHost.EnableModelessKeyboardInterop(self)
            except Exception:
                pass
        self.btnSelectFiltered.Click += self.on_select_all
        self.cards = [self.cardIssues, self.cardNoLoad, self.cardNoClass,
                      self.cardNonStd, self.cardOther, self.cardNotOn]
        if APPROVED_PREFIXES:
            self.txtNonStdLabel.Text = u"Not {} classification".format(
                approved_label())
        else:
            self.txtNonStdLabel.Text = u"Non-standard class (check off)"
        self.card_style = [(card.Background, card.BorderBrush)
                           for card in self.cards]
        for index, card in enumerate(self.cards):
            card.MouseLeftButtonUp += self.card_handler(index)
        self.btnClearFilter.Click += self.on_clear_filter
        self.load_data(roots, auditor, message)

    def load_data(self, roots, auditor, message=u""):
        """Fills the panel - first time and after every re-run."""
        self.loading = True
        try:
            self.roots = roots
            self.auditor = auditor
            self.current = None
            for node in roots:
                annotate(node)
            self.level_names = [None]
            self.fill_levels()
            self.fill_category_filter()
            self.fill_issue_filter()
        finally:
            self.loading = False
        self.mark_card()
        self.fill_summary()
        self.refresh()
        self.fill_fix()
        self.fill_rooms()
        self.on_comment_preview(None, None)
        if not auditor.records:
            self.status(u"No issues found - every element has a load and "
                        u"a classification.")
        if message:
            self.status(message)

    # ---- Revit actions (modeless: always through the external event) ------
    def run_in_revit(self, work, busy_text):
        """Runs work(uidoc) inside Revit's API context: directly in a
        classic (modal) panel, queued through the ExternalEvent in a
        floating one."""
        if self.modal:
            self.status(busy_text)
            try:
                work(uidoc)
            except Exception as error:
                self.on_revit_error(error)
            return
        self.handler.queue.append((work, self.on_revit_error))
        self.status(busy_text + u"  (runs when Revit is idle - finish any "
                                u"command you are in)")
        self.revit_event.Raise()

    def on_revit_error(self, error):
        self.status(u"Revit action failed: {}".format(error))

    def on_rerun(self, sender, args):
        def work(active_uidoc):
            nodes, auditor = run_audit(self.panels, self.options)
            self.load_data(nodes, auditor, u"Audit re-run at {} - {} "
                           u"problem element(s).".format(
                               datetime.datetime.now().strftime("%H:%M"),
                               len(auditor.records)))
        self.run_in_revit(work, u"Re-running the audit...")

    def on_from_revit(self, sender, args):
        """Finds the element selected in Revit in the tree / schematic."""
        def work(active_uidoc):
            ids = set(element_id_value(i) for i in
                      active_uidoc.Selection.GetElementIds())
            if not ids:
                self.status(u"Nothing is selected in Revit.")
                return
            found = []

            def walk(node):
                if (node.element is not None
                        and element_id_value(node.element.Id) in ids):
                    found.append(node)
                for child in node.children:
                    walk(child)

            for root in self.roots:
                walk(root)
            if not found:
                self.status(u"The Revit selection is not in this audit "
                            u"(re-run the audit if it was just added).")
                return
            self.select_node(found[0])
            self.status(u"Found {} of {} selected element(s) in the audit."
                        .format(len(found), len(ids)))
        self.run_in_revit(work, u"Reading the Revit selection...")

    # ---- summary ----------------------------------------------------------
    def fill_summary(self):
        records = level_only_records(self.auditor.records)
        self.txtPanels.Text = str(len(self.auditor.visited_panels))
        self.txtChecked.Text = str(self.auditor.checked)
        self.txtIssues.Text = str(len(records))
        self.txtNoLoad.Text = str(sum(
            1 for r in records if has_flag(r, u"NO LOAD")))
        self.txtNoClass.Text = str(sum(
            1 for r in records if has_flag(r, u"NO CLASSIFICATION")))
        self.txtOther.Text = str(sum(
            1 for r in records if has_flag(r, u"CLASSIFICATION = OTHER")))
        self.txtNonStd.Text = str(sum(
            1 for r in records
            if has_flag(r, u"NON-STANDARD CLASSIFICATION")))
        self.txtNotOn.Text = str(sum(
            1 for r in records if has_flag(r, u"NOT ON A CIRCUIT")))

    def status(self, text):
        self.txtStatus.Text = text

    def records(self):
        """Problem records on the level picked in the Level filter."""
        return level_records(self.auditor.records)

    def fill_levels(self):
        self.cbLevel.Items.Clear()
        found = levels_in(self.roots)
        self.level_names = [None]
        total_fixtures = sum(entry[0] for entry in found.values())
        total_issues = sum(entry[1] for entry in found.values())
        self.cbLevel.Items.Add(u"All levels   ({} issues / {} fixtures)"
                               .format(total_issues, total_fixtures))
        selected = 0
        for name in sorted(found, key=level_sort_key):
            fixtures, issues = found[name]
            self.cbLevel.Items.Add(u"{}   ({} issues / {} fixtures)".format(
                name, issues, fixtures))
            self.level_names.append(name)
            if name == LEVEL_FILTER:
                selected = len(self.level_names) - 1
        if selected == 0:
            set_level_filter(self.roots, None)
        self.cbLevel.SelectedIndex = selected

    def mark_card(self):
        """Highlights the card of the active issue filter + banner text."""
        index = max(self.cbIssue.SelectedIndex, 0)
        for position, card in enumerate(self.cards):
            background, border = self.card_style[position]
            if position == index:
                card.BorderBrush = brush("#1F4E9C")
                card.BorderThickness = Thickness(2.5)
                card.Background = brush("#EEF2FF")
            else:
                card.BorderBrush = border
                card.BorderThickness = Thickness(1)
                card.Background = background
        label = ISSUE_FILTERS[index][1]
        self.txtFilterBanner.Text = u"SHOWING:  {}   -   {}   -   {}   -   " \
            u"{} element(s)".format(
                label.upper(), CATEGORY_FILTER or u"All categories",
                LEVEL_FILTER or u"All levels", len(self.records()))
        self.btnClearFilter.Visibility = (
            System.Windows.Visibility.Collapsed
            if index == 0 and CATEGORY_FILTER is None
            else System.Windows.Visibility.Visible)

    def on_clear_filter(self, sender, args):
        self.cbCategory.SelectedIndex = 0
        self.cbIssue.SelectedIndex = 0

    def refresh_filtered(self):
        if self.loading:
            return
        Mouse.OverrideCursor = Cursors.Wait     # big models take a moment
        try:
            self._refresh_filtered()
        finally:
            Mouse.OverrideCursor = None

    def _refresh_filtered(self):
        if hasattr(self, "cards"):
            self.mark_card()
        self.fill_summary()
        self.update_issue_counts()
        self.refresh()
        self.fill_fix()
        self.fill_rooms()
        self.on_comment_preview(None, None)
        self.status(u"Showing: {}  -  {} problem element(s)".format(
            filter_label(), len(self.records())))
        if self.chkAutoSelect.IsChecked == True:
            self.on_select_all(None, None)

    def on_level(self, sender, args):
        if self.loading:
            return
        index = max(self.cbLevel.SelectedIndex, 0)
        set_level_filter(self.roots, self.level_names[index])
        self.fill_category_filter()
        self.refresh_filtered()

    def fill_category_filter(self):
        """Category drop-down with counts for the current level."""
        found = categories_in(self.roots)
        self.category_names = [None]
        self.cbCategory.Items.Clear()
        self.cbCategory.Items.Add(u"All categories   ({} issues / {})".format(
            sum(e[1] for e in found.values()),
            sum(e[0] for e in found.values())))
        selected = 0
        for name in sorted(found, key=lambda n: (-found[n][1], n)):
            fixtures, issues = found[name]
            self.cbCategory.Items.Add(u"{}   ({} issues / {})".format(
                name, issues, fixtures))
            self.category_names.append(name)
            if name == CATEGORY_FILTER:
                selected = len(self.category_names) - 1
        if selected == 0:
            set_category_filter(self.roots, None)
        self.updating_category = True
        self.cbCategory.SelectedIndex = selected
        self.updating_category = False

    def on_category(self, sender, args):
        if self.loading or getattr(self, "updating_category", False):
            return
        if self.cbCategory.SelectedIndex < 0:
            return              # list being refilled
        index = self.cbCategory.SelectedIndex
        set_category_filter(self.roots, self.category_names[index])
        self.refresh_filtered()

    def fill_issue_filter(self):
        self.cbIssue.Items.Clear()
        selected = 0
        for index, (flag, _label) in enumerate(ISSUE_FILTERS):
            self.cbIssue.Items.Add(ComboBoxItem())
            if flag == ISSUE_FILTER:
                selected = index
        self.update_issue_counts()
        if selected == 0:
            set_issue_filter(self.roots, None)
        self.cbIssue.SelectedIndex = selected

    def update_issue_counts(self):
        """Issue drop-down labels carry counts for the current level."""
        records = level_only_records(self.auditor.records)
        for index, (flag, label) in enumerate(ISSUE_FILTERS):
            count = sum(1 for r in records
                        if flag is None or has_flag(r, flag))
            self.cbIssue.Items[index].Content = u"{}   ({})".format(label,
                                                                 count)

    def on_issue(self, sender, args):
        index = self.cbIssue.SelectedIndex
        if self.loading or index < 0:
            return
        flag = ISSUE_FILTERS[index][0]
        if flag == ISSUE_FILTER and sender is not None \
                and getattr(self, "issue_applied", False):
            return
        set_issue_filter(self.roots, flag)
        self.issue_applied = True
        self.refresh_filtered()

    def on_dropdown_closed(self, sender, args):
        """Backup: apply the picked option when the list closes, in case
        the selection event did not get through."""
        if self.loading:
            return
        if sender.Equals(self.cbIssue):
            index = self.cbIssue.SelectedIndex
            if index >= 0 and ISSUE_FILTERS[index][0] != ISSUE_FILTER:
                self.issue_applied = False
                self.on_issue(None, None)
        elif sender.Equals(self.cbLevel):
            index = max(self.cbLevel.SelectedIndex, 0)
            if self.level_names[index] != LEVEL_FILTER:
                self.on_level(None, None)
        elif sender.Equals(self.cbCategory):
            index = max(self.cbCategory.SelectedIndex, 0)
            if index < len(self.category_names) and \
                    self.category_names[index] != CATEGORY_FILTER:
                self.on_category(None, None)

    def card_handler(self, index):
        def handler(sender, args):
            if self.cbIssue.SelectedIndex != index:
                self.cbIssue.SelectedIndex = index      # runs on_issue
            if ISSUE_FILTERS[index][0] != ISSUE_FILTER:
                self.on_issue(None, None)
            if self.chkAutoSelect.IsChecked != True:
                self.on_select_all(None, None)
        return handler

    # ---- tree -------------------------------------------------------------
    def refresh(self):
        self.issues_only = self.chkIssuesOnly.IsChecked == True
        self.build_tree()
        self.build_canvas()
        self.scene_dirty = True
        if self.tab3d.IsSelected:
            self.build_3d(fit=False)

    def tree_header(self, node):
        style = NODE_STYLE[node.kind]
        panel = StackPanel()
        panel.Orientation = Orientation.Horizontal
        badge = Border()
        badge.CornerRadius = CornerRadius(3)
        badge.Padding = Thickness(4, 0, 4, 0)
        badge.Margin = Thickness(0, 1, 6, 1)
        badge.Background = brush(style[0])
        badge.BorderBrush = brush(style[1])
        badge.BorderThickness = Thickness(1)
        badge_text = TextBlock()
        badge_text.Text = style[3][0]
        badge_text.FontSize = 10
        badge_text.FontWeight = FontWeights.Bold
        badge_text.Foreground = brush(style[2])
        badge.Child = badge_text
        panel.Children.Add(badge)

        title = TextBlock()
        title.Text = node.title
        title.Foreground = brush(ISSUE_STYLE[2] if node.has_issue
                                 else style[2])
        if node.kind in ("panel", "group") or node.has_issue:
            title.FontWeight = FontWeights.SemiBold
        panel.Children.Add(title)

        if node.kind == "element":
            room = TextBlock()
            room.Text = u"   " + node.room
            room.Foreground = brush("#64748B")
            panel.Children.Add(room)
        elif node.kind == "circuit" and node.lines:
            name = TextBlock()
            name.Text = u"   " + node.lines[0]
            name.Foreground = brush("#64748B")
            panel.Children.Add(name)

        chip_text = None
        if node.has_issue:
            chip_text = u" + ".join(node.issues)
        elif node.issue_below:
            chip_text = u"{} below".format(node.issue_below)
        if chip_text:
            chip = Border()
            chip.CornerRadius = CornerRadius(8)
            chip.Padding = Thickness(6, 0, 6, 0)
            chip.Margin = Thickness(8, 1, 0, 1)
            chip.Background = brush("#C00000" if node.has_issue
                                    else "#FDE7E7")
            text = TextBlock()
            text.Text = chip_text
            text.FontSize = 10
            text.Foreground = brush("#FFFFFF" if node.has_issue
                                    else "#B91C1C")
            chip.Child = text
            panel.Children.Add(chip)
        return panel

    def build_item(self, node, query, forced, depth):
        """Returns a TreeViewItem, or None when the node is filtered out."""
        if not shows(node, self.issues_only):
            return None
        matched = forced or (not query) or (query in node_search_text(node))
        child_items = []
        for child in visible_children(node, self.issues_only):
            item = self.build_item(child, query, matched and bool(query)
                                   or forced, depth + 1)
            if item is not None:
                child_items.append(item)
        if not matched and not child_items:
            return None
        item = TreeViewItem()
        item.Header = self.tree_header(node)
        item.Tag = node
        for child_item in child_items:
            item.Items.Add(child_item)
        if query:
            item.IsExpanded = bool(child_items) and not forced
        else:
            item.IsExpanded = depth < 1 or (node.issue_below > 0
                                            and depth < 3)
        self.items[id(node)] = item
        return item

    def build_tree(self):
        self.items = {}
        self.tree.Items.Clear()
        query = (self.txtSearch.Text or u"").strip().lower()
        count = 0
        for root in self.roots:
            item = self.build_item(root, query, False, 0)
            if item is not None:
                self.tree.Items.Add(item)
                count += 1
        if count == 0:
            empty = TreeViewItem()
            empty.Header = (u"No match" if query
                            else u"No issues - nothing to show")
            empty.Foreground = brush("#94A3B8")
            self.tree.Items.Add(empty)

    # ---- schematic preview -----------------------------------------------
    def build_canvas(self):
        self.canvas.Children.Clear()
        self.boxes = {}
        self.highlighted = None
        shown, width, height = layout_all(self.roots, self.issues_only)
        # Too many boxes for a smooth preview: draw the first part of the
        # tree (top to bottom) and say so - pick a Level / Category to see
        # the rest. The drafting view is never cut.
        tops = []

        def collect(node):
            tops.append(node.y)
            for child in node.visible:
                collect(child)

        for root in shown:
            collect(root)
        self.y_cutoff = None
        margin = 4.0
        top_note = 0.0
        if len(tops) > PREVIEW_LIMIT:
            tops.sort()
            self.y_cutoff = tops[PREVIEW_LIMIT - 1]
            height = self.y_cutoff + 40.0
            top_note = 12.0
            note = TextBlock()
            note.Text = (u"Showing the first {} of {} boxes - pick a Level, "
                         u"Category or Issue above to see the rest (the "
                         u"drafting view always gets everything)."
                         .format(PREVIEW_LIMIT, len(tops)))
            note.Foreground = brush("#B45309")
            note.FontWeight = FontWeights.SemiBold
            Canvas.SetLeft(note, 10)
            Canvas.SetTop(note, 6)
            self.canvas.Children.Add(note)
        margin_y = margin + top_note
        self.canvas.Width = (width + 2 * margin) * PX_PER_MM
        self.canvas.Height = (height + margin + margin_y) * PX_PER_MM
        self.margin_y_extra = top_note
        for root in shown:
            self.draw_box(root, margin)

    def px(self, value_mm, margin):
        return (value_mm + margin) * PX_PER_MM

    def py(self, value_mm, margin):
        return (value_mm + margin + getattr(self, "margin_y_extra", 0.0)) \
            * PX_PER_MM

    def add_line(self, x1, y1, x2, y2, colour, margin):
        line = WpfLine()
        line.X1 = self.px(x1, margin)
        line.Y1 = self.py(y1, margin)
        line.X2 = self.px(x2, margin)
        line.Y2 = self.py(y2, margin)
        line.Stroke = brush(colour)
        line.StrokeThickness = 1.3
        self.canvas.Children.Add(line)

    def visible_in_preview(self, node):
        cutoff = getattr(self, "y_cutoff", None)
        return cutoff is None or node.y <= cutoff

    def draw_box(self, node, margin):
        if not self.visible_in_preview(node):
            return
        style = NODE_STYLE[node.kind]
        background, border_colour, title_colour = (
            ISSUE_STYLE if node.has_issue else style[:3])
        box = Border()
        box.Width = BOX_W_MM * PX_PER_MM
        box.Height = node.h * PX_PER_MM
        box.Background = brush(background)
        box.BorderBrush = brush(border_colour)
        box.BorderThickness = Thickness(2.0 if node.has_issue
                                        or node.kind == "panel" else 1.0)
        box.CornerRadius = CornerRadius(3)
        box.Cursor = Cursors.Hand
        box.Tag = (border_colour, box.BorderThickness)
        text = TextBlock()
        text.Margin = Thickness(BOX_PAD_MM * PX_PER_MM - 1,
                                BOX_PAD_MM * PX_PER_MM - 2, 2, 0)
        text.FontSize = TEXT_MM * PX_PER_MM * 1.3
        text.LineHeight = LINE_PITCH_MM * PX_PER_MM
        text.LineStackingStrategy = \
            System.Windows.LineStackingStrategy.BlockLineHeight
        text.TextWrapping = TextWrapping.NoWrap
        title = Run(node.title)
        title.FontWeight = FontWeights.Bold
        title.Foreground = brush(title_colour)
        text.Inlines.Add(title)
        for line_text in node.lines:
            text.Inlines.Add(LineBreak())
            run = Run(line_text)
            if line_text.startswith("!!"):
                run.Foreground = brush("#C00000")
                run.FontWeight = FontWeights.Bold
            else:
                run.Foreground = brush("#334155")
            text.Inlines.Add(run)
        box.Child = text
        box.ToolTip = u"\n".join([node.title] + list(node.lines)
                                 + ([u"Path: " + node.path]
                                    if node.path else []))
        box.MouseLeftButtonDown += self.box_handler(node)
        Canvas.SetLeft(box, self.px(node.x, margin))
        Canvas.SetTop(box, self.py(node.y, margin))
        self.canvas.Children.Add(box)
        self.boxes[id(node)] = box

        drawn = [child for child in node.visible
                 if self.visible_in_preview(child)]
        if drawn:
            bus_x = node.x + BOX_W_MM + (COL_PITCH_MM - BOX_W_MM) / 2.0
            parent_y = anchor_y(node)
            last_y = anchor_y(drawn[-1])
            hot = node.issue_below > 0
            colour = "#E57373" if hot else "#94A3B8"
            self.add_line(node.x + BOX_W_MM, parent_y, bus_x, parent_y,
                          colour, margin)
            self.add_line(bus_x, parent_y, bus_x, last_y, colour, margin)
            for child in drawn:
                child_hot = child.has_issue or child.issue_below > 0
                self.add_line(bus_x, anchor_y(child), child.x,
                              anchor_y(child),
                              "#E57373" if child_hot else "#94A3B8", margin)
                self.draw_box(child, margin)

    def box_handler(self, node):
        def handler(sender, args):
            self.select_node(node, from_canvas=True)
            if args.ClickCount == 2:
                self.zoom_to(node_ids(node))
        return handler

    def highlight(self, node, scroll_into_view):
        if self.highlighted is not None:
            colour, thickness = self.highlighted.Tag
            self.highlighted.BorderBrush = brush(colour)
            self.highlighted.BorderThickness = thickness
            self.highlighted = None
        box = self.boxes.get(id(node)) if node is not None else None
        if box is None:
            return
        box.BorderBrush = brush("#F59E0B")
        box.BorderThickness = Thickness(3.5)
        self.highlighted = box
        if scroll_into_view:
            box.BringIntoView()

    def set_zoom(self, value):
        self.sldZoom.Value = max(self.sldZoom.Minimum,
                                 min(self.sldZoom.Maximum, value))

    def on_zoom(self, sender, args):
        self.zoom.ScaleX = self.sldZoom.Value
        self.zoom.ScaleY = self.sldZoom.Value
        self.txtZoom.Text = u"{:.0f} %".format(self.sldZoom.Value * 100)

    def on_fit(self, sender, args):
        if not self.canvas.Width or not self.canvas.Height:
            return
        width = max(self.scroll.ViewportWidth - 10, 50)
        height = max(self.scroll.ViewportHeight - 10, 50)
        self.set_zoom(min(width / self.canvas.Width,
                          height / self.canvas.Height, 1.5))

    def on_wheel(self, sender, args):
        if ((Keyboard.Modifiers & ModifierKeys.Control)
                == ModifierKeys.Control):
            step = 1.1 if args.Delta > 0 else 1 / 1.1
            self.set_zoom(self.sldZoom.Value * step)
            args.Handled = True

    # ---- selection / details ---------------------------------------------
    def select_node(self, node, from_canvas=False):
        item = self.items.get(id(node))
        if item is not None:
            parent = item.Parent
            while isinstance(parent, TreeViewItem):
                parent.IsExpanded = True
                parent = parent.Parent
            self.syncing = from_canvas
            item.IsSelected = True
            item.BringIntoView()
            self.syncing = False
        self.show_details(node)
        self.highlight(node, not from_canvas)

    def on_tree_select(self, sender, args):
        item = self.tree.SelectedItem
        node = getattr(item, "Tag", None) if item is not None else None
        if not isinstance(node, Node):
            return
        self.show_details(node)
        if not self.syncing:
            self.highlight(node, True)

    def on_tree_double(self, sender, args):
        item = self.tree.SelectedItem
        node = getattr(item, "Tag", None) if item is not None else None
        if isinstance(node, Node):
            self.zoom_to(node_ids(node))
            args.Handled = True

    def follow_ids(self, node):
        """Elements to show in Revit for a clicked item."""
        if node.kind in ("element", "panel"):
            return node_ids(node)
        if node.kind == "circuit":
            return [child.element.Id for child in node.children
                    if child.element is not None and shows(child,
                                                           self.issues_only)]
        return [n.element.Id for n in issue_nodes_below(node)
                if level_ok(n) and category_ok(n)]

    def show_details(self, node):
        if (self.chkFollow.IsChecked == True and not self.loading
                and node is not self.last_followed):
            self.last_followed = node
            ids = self.follow_ids(node)
            if ids and self.chkClick3d.IsChecked == True:
                self.element_3d(ids)
            elif ids:
                self.zoom_to(ids)
        self.current = node
        if getattr(self, "scene_ready", False) and self.tab3d.IsSelected:
            self.update_3d_selection()
        style = NODE_STYLE[node.kind]
        self.detKind.Text = style[3]
        self.detKindBadge.Background = brush(
            ISSUE_STYLE[0] if node.has_issue else style[0])
        self.detKind.Foreground = brush(
            ISSUE_STYLE[2] if node.has_issue else style[2])
        self.detTitle.Text = node.title
        self.detRoom.Text = (u"{}   ({})".format(node.room, node.level)
                             if node.level else (node.room or u"-"))
        self.detPath.Text = node.path or u"-"
        self.detLoad.Text = node.load_text or u"-"
        self.detClass.Text = node.class_text or u"-"
        if node.element is not None:
            self.detId.Text = u"{}  ({})".format(
                element_id_value(node.element.Id),
                category_name(node.element) or node.kind)
        else:
            self.detId.Text = u"-"
        if node.issues:
            self.detIssue.Text = u" + ".join(node.issues)
        elif node.issue_below:
            self.detIssue.Text = u"{} element issue(s) below".format(
                node.issue_below)
        else:
            self.detIssue.Text = u"None"
        self.detComments.Text = node.comments or u"-"
        self.btnSelect.IsEnabled = node.element is not None
        self.btnZoomTo.IsEnabled = node.element is not None
        self.btnElement3d.IsEnabled = (node.element is not None
                                       or node.issue_below > 0)
        self.btnSelectBranch.IsEnabled = node.issue_below > 0 \
            or node.has_issue

    # ---- fix list / rooms --------------------------------------------------
    def sorted_records(self):
        records = list(self.records())
        mode = self.cbSort.SelectedItem or "Hierarchy"
        if mode == "Level":
            records.sort(key=lambda r: (level_sort_key(r["level"]),
                                        natural_key(r["room"])))
        elif mode == "Room":
            records.sort(key=lambda r: natural_key(r["room"]))
        elif mode == "Issue":
            records.sort(key=lambda r: r["issue"])
        elif mode == "Category":
            records.sort(key=lambda r: (r["category"], natural_key(r["name"])))
        elif mode == "Element":
            records.sort(key=lambda r: natural_key(r["name"]))
        return records

    def fill_fix(self):
        self.fixList.Items.Clear()
        for record in self.sorted_records():
            item = ListViewItem()
            item.Content = row_grid(
                [record["issue"], record["category"], record["name"],
                 record["level"],
                 record["room"],
                 record["load"], record["classification"],
                 record["comments"], record["circuit"], record["path"]],
                FIX_COLUMNS)
            item.Tag = record
            self.fixList.Items.Add(item)

    def fill_rooms(self):
        self.roomList.Items.Clear()
        per_room = {}
        for record in self.records():
            per_room.setdefault((record["level"], record["room"]),
                                []).append(record)
        for key in sorted(per_room, key=lambda pair: (
                level_sort_key(pair[0]), natural_key(pair[1]))):
            group = per_room[key]
            item = ListViewItem()
            item.Content = row_grid([
                key[0], key[1], len(group),
                sum(1 for r in group if "NO LOAD" in r["issue"]),
                sum(1 for r in group if "CLASSIFICATION" in r["issue"]),
                sum(1 for r in group if "NOT ON A CIRCUIT" in r["issue"]),
            ], ROOM_COLUMNS)
            item.Tag = group
            self.roomList.Items.Add(item)

    def on_fix_select(self, sender, args):
        item = self.fixList.SelectedItem
        if item is not None:
            self.select_node(item.Tag["node"])

    def on_fix_double(self, sender, args):
        item = self.fixList.SelectedItem
        if item is not None:
            self.zoom_to(node_ids(item.Tag["node"]))

    def on_room_double(self, sender, args):
        item = self.roomList.SelectedItem
        if item is not None:
            ids = [record["node"].element.Id for record in item.Tag]
            self.select_ids(ids, u"room")

    # ---- Revit actions ----------------------------------------------------
    def select_ids(self, ids, what=u"element"):
        if not ids:
            self.status(u"Nothing to select with the current filters.")
            return
        ids = list(ids)

        def work(active_uidoc):
            active_uidoc.Selection.SetElementIds(List[DB.ElementId](ids))
            self.status(u"{} {}(s) selected in Revit.".format(
                len(ids), u"element" if what == u"room" else what))
        self.run_in_revit(work, u"Selecting {} element(s)...".format(
            len(ids)))

    def zoom_to(self, ids):
        if not ids:
            return
        ids = list(ids)

        def work(active_uidoc):
            active_uidoc.Selection.SetElementIds(List[DB.ElementId](ids))
            active_uidoc.ShowElements(List[DB.ElementId](ids))
            self.status(u"Zoomed to element {}.".format(
                u", ".join(str(element_id_value(i)) for i in ids)))
        self.run_in_revit(work, u"Zooming...")

    def element_3d(self, ids):
        """Opens the element 3D view in Revit around these elements."""
        ids = list(ids)
        if not ids:
            self.status(u"Nothing to show in 3D with the current filters.")
            return
        isolate = self.chkIsolate3d.IsChecked == True
        modal = self.modal

        def finish(active_uidoc, view, shown):
            zoom_view_to_fit(active_uidoc, view)
            self.status(u"3D view '{}': element {}{}.".format(
                view.Name,
                u", ".join(str(element_id_value(i)) for i in shown[:5]),
                u" ... ({} in total)".format(len(shown))
                if len(shown) > 5 else u""))

        def work(active_uidoc):
            view, shown = show_element_3d(ids, isolate)
            active_uidoc.Selection.SetElementIds(List[DB.ElementId](shown))
            switched = active_uidoc.ActiveView.Id == view.Id
            if not switched:
                try:
                    active_uidoc.ActiveView = view
                    switched = True
                except Exception:
                    active_uidoc.RequestViewChange(view)
            if switched or modal:
                finish(active_uidoc, view, shown)
            else:
                # The view opens once Revit is idle; zoom after that.
                self.handler.later.append(
                    (lambda later: finish(later, view, shown),
                     self.on_revit_error))
                self.revit_event.Raise()
        self.run_in_revit(work, u"Opening the element 3D view...")

    def on_element_3d(self, sender, args):
        if self.current is None:
            self.status(u"Click an element first.")
            return
        self.element_3d(self.follow_ids(self.current))

    def on_select(self, sender, args):
        self.select_ids(node_ids(self.current))

    def on_zoom_to(self, sender, args):
        self.zoom_to(node_ids(self.current))

    def on_select_branch(self, sender, args):
        if self.current is not None:
            self.select_ids(issue_ids_below(self.current), u"problem element")

    def on_select_all(self, sender, args):
        self.select_ids([record["node"].element.Id
                         for record in self.records()],
                        u"problem element")

    def on_report(self, sender, args):
        report(self.roots, self.auditor, self.issues_only)
        self.status(u"Report written to the pyRevit output window.")

    def on_excel(self, sender, args):
        records = self.sorted_records()
        if not records:
            self.status(u"Nothing to export - no issues with these filters.")
            return
        path = forms.save_file(
            file_ext="xlsx", default_name=u"Load audit {}".format(
                datetime.datetime.now().strftime("%Y-%m-%d %H%M")))
        if not path:
            return
        try:
            export_excel(path, records, self.auditor)
        except Exception as error:
            forms.alert(u"Could not write the Excel file:\n{}".format(error),
                        title=TITLE)
            return
        self.status(u"Excel saved: {}".format(path))
        if forms.alert(u"Excel file saved:\n{}\n\nOpen it now?".format(path),
                       title=TITLE, yes=True, no=True):
            try:
                System.Diagnostics.Process.Start(path)
            except Exception as error:
                self.status(u"Saved, but could not open it: {}".format(error))

    def on_csv(self, sender, args):
        if not self.records():
            self.status(u"Nothing to export - no issues.")
            return
        path = export_csv(self.records())
        if path:
            self.status(u"CSV saved: {}".format(path))

    def on_search(self, sender, args):
        self.txtSearchHint.Visibility = (
            System.Windows.Visibility.Collapsed if self.txtSearch.Text
            else System.Windows.Visibility.Visible)
        self.build_tree()

    def on_filter(self, sender, args):
        self.refresh()

    # ---- comments ---------------------------------------------------------
    def comment_targets(self):
        """Problem element nodes for the chosen scope."""
        scope = self.cbCommentScope.SelectedItem or COMMENT_SCOPES[0]
        if scope == COMMENT_SCOPES[1]:
            if self.current is None:
                return []
            return [node for node in issue_nodes_below(self.current)
                    if level_ok(node) and category_ok(node)]
        if scope == COMMENT_SCOPES[2]:
            return [item.Tag["node"] for item in self.fixList.SelectedItems]
        return [record["node"] for record in self.records()]

    def on_comment_preview(self, sender, args):
        targets = self.comment_targets()
        template = self.txtCommentTemplate.Text or u""
        if targets:
            self.txtCommentPreview.Text = (
                u"{} fixture(s).  Example: \"{}\"   Tokens: {}".format(
                    len(targets), render_comment(template, targets[0]),
                    COMMENT_TOKENS))
        else:
            self.txtCommentPreview.Text = (
                u"No fixtures in this scope.   Tokens: " + COMMENT_TOKENS)

    def after_comment_change(self, changed):
        for record in self.auditor.records:
            record["comments"] = record["node"].comments
        for node in changed:
            set_element_lines(node)
        current = self.current
        self.build_tree()
        self.build_canvas()
        self.fill_fix()
        if current is not None:
            self.show_details(current)
        self.on_comment_preview(None, None)

    def on_write_comments(self, sender, args):
        targets = self.comment_targets()
        template = (self.txtCommentTemplate.Text or u"").strip()
        if not targets:
            self.status(u"No fixtures in the chosen scope.")
            return
        if not template:
            self.status(u"Enter the comment text first.")
            return
        mode = self.cbCommentMode.SelectedItem or COMMENT_MODES[0]
        if not forms.alert(
                u"Write this note into the Comments of {} fixture(s)?\n\n"
                u"{}\n\nMode: {}  (one Undo reverts it)".format(
                    len(targets), render_comment(template, targets[0]),
                    mode), title=TITLE, yes=True, no=True):
            return
        def work(active_uidoc):
            written, failed = write_comments(targets, template, mode)
            self.after_comment_change(targets)
            self.status(u"Comments written on {} fixture(s){}.".format(
                written, u", {} read-only / failed".format(failed)
                if failed else u""))
        self.run_in_revit(work, u"Writing comments...")

    def on_remove_comments(self, sender, args):
        template = (self.txtCommentTemplate.Text or u"").strip()
        prefix = comment_prefix(template)
        if not prefix:
            self.status(u"The text must start with fixed words (e.g. "
                        u"'LOAD AUDIT:') so the notes can be found again.")
            return
        hits = [record["node"] for record in self.records()
                if prefix in (record["node"].comments or u"")]
        if not hits:
            self.status(u"No fixture has a note starting with '{}'."
                        .format(prefix))
            return
        if not forms.alert(
                u"Remove notes starting with '{}' from {} fixture(s)? "
                u"Other comment text is kept.".format(prefix, len(hits)),
                title=TITLE, yes=True, no=True):
            return
        def work(active_uidoc):
            removed, failed = remove_comments(hits, prefix)
            self.after_comment_change(hits)
            self.status(u"Audit notes removed from {} fixture(s){}.".format(
                removed, u", {} failed".format(failed) if failed else u""))
        self.run_in_revit(work, u"Removing audit notes...")

    def on_bulk_fix(self, sender, args):
        load_issues = [record["node"] for record in self.records()
                       if "NO LOAD" in record["issue"]
                       or "CLASSIFICATION" in record["issue"]]
        if not load_issues:
            self.status(u"No missing loads or classifications to fix.")
            return
        below = ([node for node in issue_nodes_below(self.current)
                  if level_ok(node) and category_ok(node)]
                 if self.current is not None else [])
        selected = [item.Tag["node"] for item in self.fixList.SelectedItems]
        scopes = [(u"All problem fixtures", load_issues),
                  (u"Issues below selected item", below),
                  (u"Selected rows in fix list", selected)]
        default = 2 if selected else (1 if below else 0)
        window = BulkFixWindow(scopes, default)
        window.ShowDialog()
        if not window.plan:
            return
        plan = window.plan

        def work(active_uidoc):
            summary, results = apply_bulk_fix(plan)
            output.print_md("## Bulk load fix")
            output.print_md(summary)
            for line in results:
                output.print_md(u"- `{}`".format(line))
            failed = sum(1 for line in results if line.startswith("FAILED"))
            nodes, auditor = run_audit(self.panels, self.options)
            self.load_data(nodes, auditor, summary + (
                u"  {} failed - see the output window.".format(failed)
                if failed else u""))
        self.run_in_revit(work, u"Fixing loads...")

    def on_assign_class(self, sender, args):
        """One classification for all fixtures of chosen categories."""
        request = ask_assign_class(self)
        if request is None:
            return

        def work(active_uidoc):
            summary, results = apply_assign_class(request)
            output.print_md("## Assign load classification")
            output.print_md(summary)
            for line in results:
                output.print_md(u"- `{}`".format(line))
            failed = sum(1 for line in results if line.startswith("FAILED"))
            nodes, auditor = run_audit(self.panels, self.options)
            self.load_data(nodes, auditor, summary + (
                u"  {} failed - see the output window.".format(failed)
                if failed else u""))
        self.run_in_revit(work, u"Assigning load classification...")

    def on_standardise(self, sender, args):
        """Step 1: parameter on every family type.  Step 2: fix the
        classifications that are not the project standard."""
        picked = forms.SelectFromList.show(
            [label for label, _bic, _d in ASSIGN_CATEGORIES],
            title=u"Standardise classification - categories",
            button_name=u"Start", multiselect=True, width=420, height=330)
        if not picked:
            return
        categories = [bic for label, bic, _d in ASSIGN_CATEGORIES
                      if label in picked]

        def work(active_uidoc):
            results = []
            # ---- STEP 1 ----
            survey = survey_jac_parameter(categories)
            if survey["missing_types"]:
                listing = u"\n".join(u"  - {}  ({} element(s))".format(
                    label, count) for label, count in
                    survey["missing_types"][:25])
                if len(survey["missing_types"]) > 25:
                    listing += u"\n  ... {} more".format(
                        len(survey["missing_types"]) - 25)
                if forms.alert(
                        u"STEP 1 of 2 - parameter\n\n{} family type(s) "
                        u"({} element(s)) do not have '{}':\n\n{}\n\n"
                        u"Add the parameter to them now?".format(
                            len(survey["missing_types"]),
                            survey["missing_elements"], JAC_PARAM_NAME,
                            listing),
                        title=TITLE, yes=True, no=True):
                    with revit.Transaction(
                            "Electrical Load Audit - add JAC_EL parameter"):
                        ensure_jac_parameter(categories, results)
                    after = survey_jac_parameter(categories)
                    results.append(u"OK      step 1: {} type(s) were missing "
                                   u"the parameter, {} still missing".format(
                                       len(survey["missing_types"]),
                                       len(after["missing_types"])))
                    for label, _count in after["missing_types"][:50]:
                        results.append(u"FAILED  still no parameter: {}"
                                       .format(label))
            else:
                results.append(u"OK      step 1: every family type already "
                               u"has '{}'".format(JAC_PARAM_NAME))
            if survey["unshared"]:
                results.append(
                    u"WARNING {} family(ies) have '{}' as a plain family "
                    u"parameter (not shared) - make it the shared parameter "
                    u"in those families to avoid two parameters with the "
                    u"same name: {}".format(
                        len(survey["unshared"]), JAC_PARAM_NAME,
                        u", ".join(sorted(survey["unshared"])[:15])))
            # ---- STEP 2 ----
            nodes, auditor = run_audit(self.panels, self.options)
            self.load_data(nodes, auditor, u"Step 1 done.")
            wrong = non_standard_nodes(nodes, categories)
            output.print_md("## Standardise classification")
            for line in results:
                output.print_md(u"- `{}`".format(line))
            if not wrong:
                self.status(u"Step 1 done - every fixture already has a {} "
                            u"classification (connector and parameter)."
                            .format(approved_label()))
                return
            window = BulkFixWindow(
                [(u"STEP 2 - not {} (connector or parameter)".format(
                    approved_label()), wrong)], 0)
            window.Title = (u"Standardise classification - STEP 2 of 2: "
                            u"pick a {} classification".format(
                                approved_label()))
            window.chkJac.IsChecked = True
            window.on_from_jac(None, None)
            window.ShowDialog()
            if not window.plan:
                self.status(u"Step 2 cancelled - {} fixture(s) still not {}."
                            .format(len(wrong), approved_label()))
                return
            summary, lines = apply_bulk_fix(window.plan)
            output.print_md(summary)
            for line in lines:
                output.print_md(u"- `{}`".format(line))
            failed = sum(1 for line in lines if line.startswith("FAILED"))
            nodes, auditor = run_audit(self.panels, self.options)
            self.load_data(nodes, auditor, u"Standardised: " + summary + (
                u"  {} failed - see the output window.".format(failed)
                if failed else u""))
        self.run_in_revit(work, u"Standardising classifications...")

    # ---- 3D preview ---------------------------------------------------------
    def init_3d(self):
        self.scene_dirty = True
        self.scene_ready = False
        self.mesh_nodes = []          # [(mesh, [nodes])] for picking
        self.parents = {}
        self.yaw = math.radians(-135)
        self.pitch = math.radians(35)
        self.distance = 50.0
        self.target = (0.0, 0.0, 0.0)
        self.scene_center = (0.0, 0.0, 0.0)
        self.scene_extent = 10.0
        self.drag = None
        self.camera = PerspectiveCamera()
        self.camera.FieldOfView = 45
        self.camera.UpDirection = Vector3D(0, 0, 1)
        self.view3d.Camera = self.camera
        self.scene_visual = ModelVisual3D()
        self.select_visual = ModelVisual3D()
        self.view3d.Children.Add(self.scene_visual)
        self.view3d.Children.Add(self.select_visual)
        self.host3d.MouseLeftButtonDown += self.on_3d_down
        self.host3d.MouseRightButtonDown += self.on_3d_down
        self.host3d.MouseMove += self.on_3d_move
        self.host3d.MouseLeftButtonUp += self.on_3d_up
        self.host3d.MouseRightButtonUp += self.on_3d_up
        self.host3d.MouseWheel += self.on_3d_wheel
        self.tabs.SelectionChanged += self.on_tab_changed
        self.btn3dFit.Click += lambda s, a: self.fit_3d()
        self.btn3dFocus.Click += lambda s, a: self.focus_3d()
        self.btn3dIso.Click += lambda s, a: self.set_angles(-135, 35)
        self.btn3dTop.Click += lambda s, a: self.set_angles(-90, 89)
        self.chk3dOk.Checked += lambda s, a: self.build_3d(fit=False)
        self.chk3dOk.Unchecked += lambda s, a: self.build_3d(fit=False)
        self.chk3dLines.Checked += lambda s, a: self.update_3d_selection()
        self.chk3dLines.Unchecked += lambda s, a: self.update_3d_selection()
        self.btnRevit3d.Click += self.on_revit_3d

    def on_tab_changed(self, sender, args):
        if not self.tabs.Equals(args.OriginalSource):
            return              # a combo box inside a tab, not the tabs
        if not self.tab3d.IsSelected:
            return
        if self.scene_dirty:
            self.build_3d(fit=not self.scene_ready)
        else:
            self.update_3d_selection()

    @staticmethod
    def metres(point):
        return (point[0] * 0.3048, point[1] * 0.3048, point[2] * 0.3048)

    def shown_3d(self):
        """(issue nodes, ok nodes, panel nodes) for the current filters."""
        issues, ok, panels = [], [], []
        show_ok = self.chk3dOk.IsChecked == True
        self.parents = {}

        def walk(node, parent):
            self.parents[id(node)] = parent
            if node.pt is not None:
                if node.kind == "element":
                    if level_ok(node) and category_ok(node):
                        if issue_ok(node):
                            issues.append(node)
                        elif show_ok and ISSUE_FILTER is None:
                            ok.append(node)
                elif node.kind == "panel" and shows(node, False):
                    panels.append(node)
            for child in node.children:
                walk(child, node)

        for root in self.roots:
            walk(root, None)
        return issues, ok, panels

    @staticmethod
    def add_box(positions, indices, centre, half):
        base = positions.Count
        x, y, z = centre
        for dx, dy, dz in ((-1, -1, -1), (1, -1, -1), (1, 1, -1),
                           (-1, 1, -1), (-1, -1, 1), (1, -1, 1),
                           (1, 1, 1), (-1, 1, 1)):
            positions.Add(Point3D(x + dx * half, y + dy * half,
                                  z + dz * half))
        for a, b, c in ((0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
                        (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
                        (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)):
            indices.Add(base + a)
            indices.Add(base + b)
            indices.Add(base + c)

    @staticmethod
    def add_bar(positions, indices, start, end, half):
        """Thin square bar from start to end (a 3D 'line')."""
        dx, dy, dz = (end[0] - start[0], end[1] - start[1],
                      end[2] - start[2])
        length = math.sqrt(dx * dx + dy * dy + dz * dz)
        if length < 1e-6:
            return
        d = (dx / length, dy / length, dz / length)
        helper = (0.0, 0.0, 1.0) if abs(d[2]) < 0.9 else (1.0, 0.0, 0.0)
        u = (d[1] * helper[2] - d[2] * helper[1],
             d[2] * helper[0] - d[0] * helper[2],
             d[0] * helper[1] - d[1] * helper[0])
        ul = math.sqrt(sum(c * c for c in u))
        u = tuple(c / ul * half for c in u)
        v = (d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2],
             d[0] * u[1] - d[1] * u[0])
        base = positions.Count
        for p in (start, end):
            for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                positions.Add(Point3D(p[0] + su * u[0] + sv * v[0],
                                      p[1] + su * u[1] + sv * v[1],
                                      p[2] + su * u[2] + sv * v[2]))
        for a, b, c in ((0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
                        (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)):
            indices.Add(base + a)
            indices.Add(base + b)
            indices.Add(base + c)

    @staticmethod
    def material(red, green, blue, glow=0.35):
        colour = WpfColor.FromRgb(red, green, blue)
        group = MaterialGroup()
        group.Children.Add(DiffuseMaterial(SolidColorBrush(colour)))
        group.Children.Add(EmissiveMaterial(SolidColorBrush(
            WpfColor.FromRgb(int(red * glow), int(green * glow),
                             int(blue * glow)))))
        return group

    def mesh_model(self, nodes, half, colour):
        mesh = MeshGeometry3D()
        positions = Point3DCollection()
        indices = Int32Collection()
        for node in nodes:
            self.add_box(positions, indices, self.metres(node.pt), half)
        mesh.Positions = positions
        mesh.TriangleIndices = indices
        model = GeometryModel3D(mesh, self.material(*colour))
        model.BackMaterial = model.Material
        self.mesh_nodes.append((mesh, list(nodes)))
        return model

    def build_3d(self, fit=False):
        issues, ok, panels = self.shown_3d()
        points = [self.metres(n.pt) for n in issues + ok + panels]
        self.mesh_nodes = []
        group = Model3DGroup()
        group.Children.Add(AmbientLight(WpfColor.FromRgb(110, 110, 110)))
        group.Children.Add(DirectionalLight(WpfColor.FromRgb(200, 200, 200),
                                            Vector3D(-0.5, -0.8, -1.0)))
        if points:
            xs = [p[0] for p in points]
            ys = [p[1] for p in points]
            zs = [p[2] for p in points]
            self.scene_center = ((min(xs) + max(xs)) / 2.0,
                                 (min(ys) + max(ys)) / 2.0,
                                 (min(zs) + max(zs)) / 2.0)
            self.scene_extent = max(max(xs) - min(xs), max(ys) - min(ys),
                                    max(zs) - min(zs), 5.0)
        self.box_half = max(0.12, self.scene_extent * 0.0035)
        if ok:
            group.Children.Add(self.mesh_model(ok, self.box_half * 0.8,
                                               (148, 163, 184)))
        if issues:
            group.Children.Add(self.mesh_model(issues, self.box_half,
                                               (239, 68, 68)))
        if panels:
            group.Children.Add(self.mesh_model(panels, self.box_half * 2.2,
                                               (59, 130, 246)))
        self.scene_visual.Content = group
        self.scene_dirty = False
        self.scene_ready = True
        missing = sum(1 for r in self.records() if r["node"].pt is None)
        self.txt3dInfo.Text = (
            u"{} issue(s), {} OK, {} panel(s){}   |   Left-drag: rotate   "
            u"Right-drag: pan   Wheel: zoom   Click: pick   Double-click: "
            u"zoom in Revit".format(
                len(issues), len(ok), len(panels),
                u", {} without location".format(missing) if missing
                else u""))
        if fit or not points:
            self.fit_3d()
        self.update_3d_selection()

    def selection_nodes(self, node):
        """(highlight nodes, line segments) for the picked node."""
        if node is None:
            return [], []
        highlight = []
        lines = []
        panel = None
        circuits = []
        if node.kind == "element":
            highlight = [node]
            circuit = self.parents.get(id(node))
            if circuit is not None and circuit.kind == "circuit":
                circuits = [circuit]
                panel = self.parents.get(id(circuit))
        elif node.kind == "circuit":
            circuits = [node]
            panel = self.parents.get(id(node))
        elif node.kind == "panel":
            panel = node
            circuits = [c for c in node.children if c.kind == "circuit"]
            highlight = [node]
        elif node.kind == "group":
            highlight = [n for n in issue_nodes_below(node)
                         if n.pt is not None]
        if self.chk3dLines.IsChecked == True and panel is not None \
                and panel.pt is not None:
            start = self.metres(panel.pt)
            for circuit in circuits:
                for child in circuit.children:
                    if child.pt is not None and level_ok(child) \
                            and category_ok(child):
                        lines.append((start, self.metres(child.pt)))
                        if node.kind != "element":
                            highlight.append(child)
        return [n for n in highlight if n.pt is not None], lines

    def update_3d_selection(self):
        if not getattr(self, "scene_ready", False):
            return
        nodes, lines = self.selection_nodes(self.current)
        if not nodes and not lines:
            self.select_visual.Content = None
            return
        mesh = MeshGeometry3D()
        positions = Point3DCollection()
        indices = Int32Collection()
        for node in nodes:
            self.add_box(positions, indices, self.metres(node.pt),
                         self.box_half * 1.6)
        for start, end in lines[:3000]:
            self.add_bar(positions, indices, start, end,
                         self.box_half * 0.18)
        mesh.Positions = positions
        mesh.TriangleIndices = indices
        model = GeometryModel3D(mesh, self.material(250, 204, 21, 0.6))
        model.BackMaterial = model.Material
        self.select_visual.Content = model

    def update_camera(self):
        cp = math.cos(self.pitch)
        position = (self.target[0] + self.distance * cp * math.cos(self.yaw),
                    self.target[1] + self.distance * cp * math.sin(self.yaw),
                    self.target[2] + self.distance * math.sin(self.pitch))
        self.camera.Position = Point3D(*position)
        self.camera.LookDirection = Vector3D(self.target[0] - position[0],
                                             self.target[1] - position[1],
                                             self.target[2] - position[2])
        self.camera.NearPlaneDistance = max(self.distance * 0.005, 0.01)
        self.camera.FarPlaneDistance = self.distance * 50 + 1000

    def fit_3d(self):
        self.target = self.scene_center
        self.distance = self.scene_extent * 1.4 + 5.0
        self.update_camera()

    def focus_3d(self):
        nodes, _lines = self.selection_nodes(self.current)
        if not nodes:
            self.status(u"Pick an element, circuit or panel that has a "
                        u"location first.")
            return
        points = [self.metres(n.pt) for n in nodes]
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        zs = [p[2] for p in points]
        self.target = ((min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0,
                       (min(zs) + max(zs)) / 2.0)
        span = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))
        self.distance = max(span * 1.6, 6.0)
        self.update_camera()

    def set_angles(self, yaw_degrees, pitch_degrees):
        self.yaw = math.radians(yaw_degrees)
        self.pitch = math.radians(pitch_degrees)
        self.update_camera()

    def on_3d_down(self, sender, args):
        position = args.GetPosition(self.host3d)
        mode = ("rotate" if args.ChangedButton ==
                System.Windows.Input.MouseButton.Left else "pan")
        self.drag = (mode, position, position)
        self.host3d.CaptureMouse()
        if mode == "rotate" and args.ClickCount == 2:
            node = self.pick_3d(position)
            if node is not None:
                self.element_3d(self.follow_ids(node))

    def on_3d_move(self, sender, args):
        if self.drag is None:
            return
        mode, start, last = self.drag
        position = args.GetPosition(self.host3d)
        dx = position.X - last.X
        dy = position.Y - last.Y
        if mode == "rotate":
            self.yaw -= dx * 0.008
            self.pitch = max(-1.55, min(1.55, self.pitch + dy * 0.008))
        else:
            scale = self.distance * 0.0016
            right = (-math.sin(self.yaw), math.cos(self.yaw), 0.0)
            up = (-math.sin(self.pitch) * math.cos(self.yaw),
                  -math.sin(self.pitch) * math.sin(self.yaw),
                  math.cos(self.pitch))
            # The model follows the mouse.
            self.target = tuple(
                self.target[i] - right[i] * dx * scale
                + up[i] * dy * scale for i in range(3))
        self.drag = (mode, start, position)
        self.update_camera()

    def on_3d_up(self, sender, args):
        if self.drag is None:
            return
        mode, start, _last = self.drag
        self.drag = None
        self.host3d.ReleaseMouseCapture()
        position = args.GetPosition(self.host3d)
        moved = abs(position.X - start.X) + abs(position.Y - start.Y)
        if mode == "rotate" and moved < 4:
            node = self.pick_3d(position)
            if node is not None:
                self.select_node(node)

    def on_3d_wheel(self, sender, args):
        self.distance *= 0.88 if args.Delta > 0 else 1.0 / 0.88
        self.distance = max(self.distance, 0.5)
        self.update_camera()
        args.Handled = True

    def pick_3d(self, position):
        try:
            result = VisualTreeHelper.HitTest(self.view3d, position)
        except Exception:
            return None
        if not isinstance(result, RayMeshGeometry3DHitTestResult):
            return None
        for mesh, nodes in self.mesh_nodes:
            if mesh is result.MeshHit or mesh.Equals(result.MeshHit):
                index = result.VertexIndex1 // 8
                if 0 <= index < len(nodes):
                    return nodes[index]
        return None

    def on_revit_3d(self, sender, args):
        """Real Revit 3D view, section-boxed, problems coloured red."""
        if self.current is not None and self.current.element is not None \
                and self.current.kind == "element":
            focus = [self.current]
        elif self.current is not None:
            focus = [n for n in issue_nodes_below(self.current)
                     if level_ok(n) and category_ok(n)]
        else:
            focus = []
        if not focus:
            focus = [record["node"] for record in self.records()]
        if not focus:
            self.status(u"Nothing to show - no issues with these filters.")
            return
        focus_ids = [n.element.Id for n in focus]
        problem_ids = [record["node"].element.Id
                       for record in self.auditor.records]
        red_ids = set(element_id_value(i) for i in
                      [r["node"].element.Id for r in self.records()])

        def work(active_uidoc):
            view = show_in_revit_3d(focus_ids, problem_ids, red_ids)
            active_uidoc.RequestViewChange(view)
            active_uidoc.Selection.SetElementIds(
                List[DB.ElementId](focus_ids))
            self.status(u"Revit 3D view '{}' opened - {} element(s) in the "
                        u"section box, problems in red.".format(
                            view.Name, len(focus_ids)))
        self.run_in_revit(work, u"Preparing the Revit 3D view...")

    def on_draw(self, sender, args):
        issues_only = self.chkIssuesOnly.IsChecked == True
        select_after = self.chkSelectAfter.IsChecked == True
        shown = visible_roots(self.roots, issues_only)
        if not shown:
            self.status(u"Nothing to draw - no issues with these filters.")
            return
        total = sum(count_visible(node, issues_only) for node in shown)
        if total > LARGE_SCHEMATIC and not forms.alert(
                u"The schematic has {} boxes and may take a while to draw. "
                u"Continue?".format(total), title=TITLE, yes=True, no=True):
            return
        records = list(self.records())

        def work(active_uidoc):
            view = draw_schematic(self.roots, self.auditor, issues_only)
            if view is None:
                return
            active_uidoc.RequestViewChange(view)
            if records and select_after:
                active_uidoc.Selection.SetElementIds(List[DB.ElementId](
                    [record["node"].element.Id for record in records]))
            # The preview layout is shared with the drawing - redraw it.
            self.build_canvas()
            self.status(u"Drafting view '{}' created and opened.".format(
                view.Name))
        self.run_in_revit(work, u"Drawing the schematic...")


def _safe_handler(handler):
    """Shows any error of a panel event in the status bar and the output
    window instead of failing silently."""
    def wrapper(self, *args):
        try:
            return handler(self, *args)
        except Exception as error:
            import traceback
            try:
                self.status(u"ERROR in {}: {}  (details in the output "
                            u"window)".format(handler.__name__, error))
            except Exception:
                pass
            try:
                output.print_md(u"### {} - panel error in `{}`".format(
                    TITLE, handler.__name__))
                output.print_code(traceback.format_exc())
            except Exception:
                pass
    wrapper.__name__ = handler.__name__
    wrapper.__doc__ = handler.__doc__
    return wrapper


for _name in list(PreviewWindow.__dict__.keys()):
    if _name.startswith("on_") or _name in ("refresh_filtered",
                                            "card_handler"):
        _value = PreviewWindow.__dict__[_name]
        if callable(_value) and _name != "card_handler":
            setattr(PreviewWindow, _name, _safe_handler(_value))


# =============================================================================
# Bulk load fix
# -----------------------------------------------------------------------------
# Apparent Load and Load Classification are parameters of the family's power
# connector, so they cannot be typed in the project unless the connector is
# linked to a family parameter. For every family that needs a fix:
#   1. the family is opened (EditFamily) and its power connector's Apparent
#      Load / Load Classification are linked to TYPE parameters named
#      "Apparent Load" / "Load Classification" - only where the connector is
#      not linked to a parameter already (an existing link is reused);
#   2. the family is loaded back (project parameter values are kept);
#   3. the values entered per family type are written in the project.
# =============================================================================
LOAD_PARAM_NAME = u"Apparent Load"
CLASS_PARAM_NAME = u"Load Classification"
LEAVE = u"(leave as is)"
COMMENT_LOAD_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(kva|kw|va|w)\b", re.IGNORECASE)
POWER_CLASSIFICATION_NAMES = ("PowerCircuit", "PowerBalanced",
                              "PowerUnBalanced")


def va_to_internal(value):
    try:
        return DB.UnitUtils.ConvertToInternalUnits(
            value, DB.UnitTypeId.VoltAmperes)
    except Exception:
        return DB.UnitUtils.ConvertToInternalUnits(
            value, DB.DisplayUnitType.DUT_VOLT_AMPERES)


def load_from_text(text):
    """'1.2 kW', '150VA', '60 W' -> VA (kW taken as kVA, i.e. PF 1)."""
    match = COMMENT_LOAD_RE.search(text or u"")
    if not match:
        return None
    value = float(match.group(1).replace(",", "."))
    if match.group(2).lower() in ("kva", "kw"):
        value *= 1000.0
    return value


def project_classifications():
    found = []
    for item in DB.FilteredElementCollector(doc).OfClass(
            ElectricalLoadClassification):
        found.append((item.Name, item.Id))
    # Project-standard (e.g. JAC_EL_...) classifications first.
    found.sort(key=lambda pair: (not is_approved_class(pair[0])
                                 if APPROVED_PREFIXES else False,
                                 natural_key(pair[0])))
    return found


class FixRow(object):
    """One family type (type mode) or one fixture (instance mode)."""

    def __init__(self, symbol, instance=False):
        self.symbol = symbol
        self.instance = instance
        self.nodes = []
        self.load_box = None
        self.class_box = None

    @property
    def type_label(self):
        try:
            return u"{} : {}".format(self.symbol.Family.Name,
                                     self.symbol.get_Parameter(
                                         DB.BuiltInParameter
                                         .SYMBOL_NAME_PARAM).AsString())
        except Exception:
            return u"Type {}".format(element_id_value(self.symbol.Id))

    @property
    def label(self):
        if not self.instance:
            return self.type_label
        node = self.nodes[0]
        return u"{}  [Id {}{}]".format(
            self.type_label, element_id_value(node.element.Id),
            u", Mark " + node.mark if node.mark else u"")

    @property
    def where(self):
        """Second column: fixture count (type) or level / room."""
        if not self.instance:
            return str(len(self.nodes))
        node = self.nodes[0]
        return u"{} - {}".format(node.level, node.room)

    def needs(self, flag):
        return any(flag in u" + ".join(node.issues) for node in self.nodes)

    def comment_load(self):
        for node in self.nodes:
            value = load_from_text(node.comments)
            if value:
                return value
        return None


def fix_rows(nodes, per_instance=False):
    rows = {}
    for node in nodes:
        if node.kind != "element" or "NO POWER CONNECTOR" in node.issues:
            continue
        try:
            symbol = node.element.Symbol
        except Exception:
            continue
        if symbol is None:
            continue
        key = (element_id_value(node.element.Id) if per_instance
               else element_id_value(symbol.Id))
        if key not in rows:
            rows[key] = FixRow(symbol, per_instance)
        rows[key].nodes.append(node)
    if per_instance:
        return sorted(rows.values(), key=lambda row: (
            natural_key(row.type_label), level_sort_key(row.nodes[0].level),
            natural_key(row.nodes[0].room)))
    return sorted(rows.values(), key=lambda row: natural_key(row.label))


WRITE_MODES = (u"Family type (every instance of the type)",
               u"Each instance (only the listed fixtures)")
MODE_HELP_TYPE = (
    u"FAMILY TYPE: one row per type; load and classification are written to "
    u"the type, so every instance of that type gets them. Families whose "
    u"power connector is not linked yet get TYPE parameters 'Apparent Load' / "
    u"'Load Classification' (starting at the connector's current values, so "
    u"other types keep theirs) and are loaded back. Empty load / '(leave as "
    u"is)' skips a value. The audit runs again afterwards.")
MODE_HELP_INSTANCE = (
    u"EACH INSTANCE: one row per fixture; load and classification are written "
    u"on that instance only, in the same step. Families whose connector is "
    u"not linked yet get INSTANCE parameters 'Apparent Load' / 'Load "
    u"Classification' (starting at the current values, so other instances "
    u"keep theirs) and are loaded back. A family already linked to a TYPE "
    u"parameter is reported - use Family type mode for it. The audit runs "
    u"again afterwards.")

FIX_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Electrical Load Audit - Fix loads in bulk" Width="1180" Height="720"
        MinWidth="900" MinHeight="460"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B" UseLayoutRounding="True">
  <Grid Margin="14">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <Border Grid.Row="0" Background="White" BorderBrush="#E2E8F0" BorderThickness="1"
            CornerRadius="8" Padding="12,10" Margin="0,0,0,10">
      <StackPanel>
        <TextBlock Text="Set Apparent Load and Load Classification per family type"
                   FontSize="15" FontWeight="SemiBold"/>
        <TextBlock Margin="0,4,0,0" Foreground="#64748B" TextWrapping="Wrap"
                   x:Name="txtModeHelp"/>
      </StackPanel>
    </Border>

    <Border Grid.Row="1" Background="White" BorderBrush="#E2E8F0" BorderThickness="1"
            CornerRadius="8" Padding="12,8" Margin="0,0,0,10">
      <WrapPanel>
        <TextBlock Text="Fixtures" VerticalAlignment="Center" Margin="0,0,8,0"/>
        <ComboBox x:Name="cbScope" Width="230" Margin="0,0,18,0"/>
        <TextBlock Text="Write to" VerticalAlignment="Center" Margin="0,0,8,0" FontWeight="SemiBold"/>
        <ComboBox x:Name="cbWriteTo" Width="300" Margin="0,0,18,0"/>
        <TextBlock Text="Set all rows:  load" VerticalAlignment="Center" Margin="0,0,8,0"/>
        <TextBox x:Name="txtAllLoad" Width="80" Padding="4,3" Margin="0,0,4,0"/>
        <TextBlock Text="VA" VerticalAlignment="Center" Margin="0,0,12,0"/>
        <TextBlock Text="classification" VerticalAlignment="Center" Margin="0,0,8,0"/>
        <ComboBox x:Name="cbAllClass" Width="170" Margin="0,0,8,0"/>
        <Button x:Name="btnApplyAll" Content="Apply to empty rows" Padding="10,4" Margin="0,0,8,0" Background="White"/>
        <Button x:Name="btnApplyAllForce" Content="Apply to all rows" Padding="10,4" Margin="0,0,8,0" Background="White"/>
        <Button x:Name="btnFromComments" Content="Fill load from Comments" Padding="10,4" Background="White"
                ToolTip="Reads values such as '1.2 kW', '150 VA' or '60W' from the fixtures' Comments (kW is taken as kVA)"/>
        <Button x:Name="btnFromJac" Content="Fill class from JAC_EL parameter" Padding="10,4" Margin="8,0,0,0" Background="White"
                ToolTip="Pre-selects each row's classification from the fixtures' own JAC_EL_Load Classsification value"/>
      </WrapPanel>
    </Border>

    <Border Grid.Row="2" x:Name="rowHeader" Background="#E2E8F0" Padding="8,5" CornerRadius="6,6,0,0"/>

    <Border Grid.Row="3" Background="White" BorderBrush="#E2E8F0" BorderThickness="1,0,1,1">
      <ScrollViewer VerticalScrollBarVisibility="Auto" HorizontalScrollBarVisibility="Auto">
        <StackPanel x:Name="rowsPanel"/>
      </ScrollViewer>
    </Border>

    <DockPanel Grid.Row="4" Margin="0,10,0,0" LastChildFill="False">
      <CheckBox x:Name="chkJac" DockPanel.Dock="Left" IsChecked="True" VerticalAlignment="Center" Margin="0,0,16,0"
                Content="Also fill JAC_EL_Load Classsification parameter"
                ToolTip="Writes the chosen classification name into the project parameter too (created if missing)"/>
      <TextBlock x:Name="txtInfo" DockPanel.Dock="Left" VerticalAlignment="Center" Foreground="#64748B"/>
      <Button x:Name="btnCancel" DockPanel.Dock="Right" Content="Cancel" Padding="14,6" Background="White"/>
      <Button x:Name="btnApply" DockPanel.Dock="Right" Content="Fix loads" Padding="14,6" Margin="0,0,8,0"
              Background="#1F4E9C" Foreground="White" FontWeight="SemiBold"/>
    </DockPanel>
  </Grid>
</Window>
"""

FIX_ROW_COLUMNS = (("Family : Type", 330), ("Fixtures / Where", 150),
                   ("Issue", 170), ("Current load", 95),
                   ("Current class", 120), ("Comments", 170),
                   ("New load (VA)", 105), ("New classification", 175))


class BulkFixWindow(forms.WPFWindow):
    def __init__(self, scopes, default_scope=0):
        forms.WPFWindow.__init__(self, FIX_XAML, literal_string=True)
        self.scopes = scopes            # [(label, [nodes])]
        self.plan = None
        self.rows = []
        self.classes = project_classifications()
        try:
            area = SystemParameters.WorkArea
            self.Width = min(self.Width, area.Width - 20)
            self.Height = min(self.Height, area.Height - 20)
        except Exception:
            pass
        for label, nodes in scopes:
            self.cbScope.Items.Add(u"{}  ({})".format(label, len(nodes)))
        self.cbAllClass.Items.Add(LEAVE)
        for name, _id in self.classes:
            self.cbAllClass.Items.Add(name)
        self.cbAllClass.SelectedIndex = 0
        self.rowHeader.Child = row_grid([c[0] for c in FIX_ROW_COLUMNS],
                                        FIX_ROW_COLUMNS, "#334155", True)
        for label in WRITE_MODES:
            self.cbWriteTo.Items.Add(label)
        self.cbWriteTo.SelectedIndex = 0
        self.cbWriteTo.SelectionChanged += self.on_scope
        self.cbScope.SelectionChanged += self.on_scope
        self.btnApplyAll.Click += lambda s, a: self.apply_all(False)
        self.btnApplyAllForce.Click += lambda s, a: self.apply_all(True)
        self.btnFromComments.Click += self.on_from_comments
        self.btnFromJac.Click += self.on_from_jac
        self.btnApply.Click += self.on_apply
        self.btnCancel.Click += lambda s, a: self.Close()
        self.cbScope.SelectedIndex = default_scope

    @property
    def per_instance(self):
        return self.cbWriteTo.SelectedIndex == 1

    def on_scope(self, sender, args):
        index = max(self.cbScope.SelectedIndex, 0)
        self.txtModeHelp.Text = (MODE_HELP_INSTANCE if self.per_instance
                                 else MODE_HELP_TYPE)
        self.build_rows(self.scopes[index][1])

    def build_rows(self, nodes):
        self.rowsPanel.Children.Clear()
        self.rows = fix_rows(nodes, self.per_instance)
        if not self.rows:
            empty = TextBlock()
            empty.Text = u"No fixable fixtures in this scope."
            empty.Margin = Thickness(12)
            empty.Foreground = brush("#94A3B8")
            self.rowsPanel.Children.Add(empty)
        for index, row in enumerate(self.rows):
            self.rowsPanel.Children.Add(self.row_element(row, index))
        self.txtInfo.Text = u"{} row(s), {} fixture(s)  -  {}".format(
            len(self.rows), sum(len(row.nodes) for row in self.rows),
            WRITE_MODES[1 if self.per_instance else 0])

    def row_element(self, row, index):
        first = row.nodes[0]
        issues = []
        if row.needs("NO LOAD"):
            issues.append(u"NO LOAD")
        if row.needs("NON-STANDARD CLASSIFICATION"):
            issues.append(u"NOT {} CLASS".format(approved_label()))
        elif row.needs("CLASSIFICATION"):
            issues.append(u"NO CLASS")
        comments = [node.comments for node in row.nodes if node.comments]
        grid = row_grid([row.label, row.where, u" + ".join(issues),
                         first.load_text, first.class_text,
                         comments[0] if comments else u"", u"", u""],
                        FIX_ROW_COLUMNS,
                        "#C00000" if issues else "#1E293B")
        load_box = System.Windows.Controls.TextBox()
        load_box.Width = 90
        load_box.Padding = Thickness(3, 1, 3, 1)
        load_box.HorizontalAlignment = \
            System.Windows.HorizontalAlignment.Left
        Grid.SetColumn(load_box, 6)
        grid.Children.Add(load_box)
        class_box = System.Windows.Controls.ComboBox()
        class_box.Width = 165
        class_box.HorizontalAlignment = \
            System.Windows.HorizontalAlignment.Left
        class_box.Items.Add(LEAVE)
        for name, _id in self.classes:
            class_box.Items.Add(name)
        class_box.SelectedIndex = 0
        Grid.SetColumn(class_box, 7)
        grid.Children.Add(class_box)
        row.load_box = load_box
        row.class_box = class_box
        holder = Border()
        holder.Padding = Thickness(8, 4, 8, 4)
        holder.Background = brush("#FFFFFF" if index % 2 == 0
                                  else "#F8FAFC")
        holder.Child = grid
        return holder

    def apply_all(self, force):
        load_text = (self.txtAllLoad.Text or u"").strip()
        class_index = self.cbAllClass.SelectedIndex
        for row in self.rows:
            if load_text and (force or (row.needs("NO LOAD")
                                        and not row.load_box.Text)):
                row.load_box.Text = load_text
            if class_index > 0 and (force or (
                    row.needs("CLASSIFICATION")
                    and row.class_box.SelectedIndex == 0)):
                row.class_box.SelectedIndex = class_index

    def on_from_comments(self, sender, args):
        filled = 0
        for row in self.rows:
            value = row.comment_load()
            if value and not row.load_box.Text:
                row.load_box.Text = u"{:g}".format(value)
                filled += 1
        self.txtInfo.Text = u"Load read from Comments for {} type(s).".format(
            filled)

    def on_from_jac(self, sender, args):
        index = dict((name.strip().lower(), i + 1)
                     for i, (name, _id) in enumerate(self.classes))
        filled = 0
        mixed = 0
        unknown = set()
        for row in self.rows:
            values = set(jac_value(node.element) for node in row.nodes)
            values.discard(u"")
            if len(values) != 1:
                mixed += 1 if len(values) > 1 else 0
                continue
            value = values.pop()
            position = index.get(value.lower())
            if position is None:
                unknown.add(value)
                continue
            row.class_box.SelectedIndex = position
            filled += 1
        text = u"Classification from JAC_EL parameter: {} row(s).".format(
            filled)
        if mixed:
            text += (u"  {} type row(s) have different values per fixture - "
                     u"switch 'Write to' to Each instance.".format(mixed))
        if unknown:
            text += (u"  Not in the project: {} - create them with 'Assign "
                     u"classification' (own value option).".format(
                         u", ".join(sorted(unknown))))
        self.txtInfo.Text = text

    def on_apply(self, sender, args):
        plan = []
        for row in self.rows:
            text = (row.load_box.Text or u"").strip().replace(",", ".")
            load = None
            if text:
                try:
                    load = float(text)
                except ValueError:
                    forms.alert(u"'{}' is not a number (row {}).".format(
                        text, row.label), title=TITLE)
                    return
                if load < 0:
                    forms.alert(u"Loads cannot be negative ({}).".format(
                        row.label), title=TITLE)
                    return
            class_id = None
            if row.class_box.SelectedIndex > 0:
                class_id = self.classes[row.class_box.SelectedIndex - 1][1]
            if load is None and class_id is None:
                continue
            plan.append({"row": row, "load": load, "class_id": class_id,
                         "instance": row.instance,
                         "jac": self.chkJac.IsChecked == True})
        if not plan:
            forms.alert(u"Enter a load and / or pick a classification for "
                        u"at least one row.", title=TITLE)
            return
        families = set(element_id_value(item["row"].symbol.Family.Id)
                       for item in plan)
        if not forms.alert(
                u"Fix {} {} in {} family(ies)?\n\nWrite to: {}\n\n"
                u"Load and classification are written together. Families "
                u"whose connector is not linked yet are opened, linked to "
                u"{} parameters and loaded back.".format(
                    len(plan), u"fixture(s)" if self.per_instance
                    else u"family type(s)", len(families),
                    WRITE_MODES[1 if self.per_instance else 0],
                    u"instance" if self.per_instance else u"type"),
                title=TITLE, yes=True, no=True):
            return
        self.plan = plan
        self.Close()


class KeepValuesLoadOptions(DB.IFamilyLoadOptions):
    """Reload a family but keep the project's parameter values."""

    def OnFamilyFound(self, familyInUse, overwriteParameterValues):
        overwriteParameterValues.Value = False
        return True

    def OnSharedFamilyFound(self, sharedFamily, familyInUse, source,
                            overwriteParameterValues):
        source.Value = DB.FamilySource.Project
        overwriteParameterValues.Value = False
        return True


def family_power_connector(family_doc):
    for connector in DB.FilteredElementCollector(family_doc).OfClass(
            DB.ConnectorElement):
        try:
            if connector.Domain != DB.Domain.DomainElectrical:
                continue
            if str(connector.SystemClassification) in \
                    POWER_CLASSIFICATION_NAMES:
                return connector
        except Exception:
            continue
    return None


def add_family_parameter(manager, name, kind, instance=False):
    try:
        spec = (DB.SpecTypeId.ApparentPower if kind == "load"
                else DB.SpecTypeId.Reference.LoadClassification)
        return manager.AddParameter(name, DB.GroupTypeId.ElectricalLoads,
                                    spec, instance)
    except AttributeError:
        parameter_type = (DB.ParameterType.ElectricalApparentPower
                          if kind == "load"
                          else DB.ParameterType.LoadClassification)
        return manager.AddParameter(
            name, DB.BuiltInParameterGroup.PG_ELECTRICAL_LOADS,
            parameter_type, instance)


def seed_family_parameter(manager, parameter, element_parameter, kind):
    """Gives a NEW family parameter the connector's current value in every
    family type, so linking does not wipe loads that were already right."""
    if kind == "load":
        value = element_parameter.AsDouble()
    else:
        value = element_parameter.AsElementId()
        if value is None or value == DB.ElementId.InvalidElementId:
            return
    current = manager.CurrentType
    for family_type in list(manager.Types):
        try:
            manager.CurrentType = family_type
            manager.Set(parameter, value)
        except Exception:
            pass
    if current is not None:
        try:
            manager.CurrentType = current
        except Exception:
            pass


def parameter_matches(parameter, element_parameter):
    try:
        return (parameter.Definition.GetDataType()
                == element_parameter.Definition.GetDataType())
    except Exception:
        try:
            return (parameter.Definition.ParameterType
                    == element_parameter.Definition.ParameterType)
        except Exception:
            return False


def link_connector(manager, connector, built_in, base_name, kind,
                   instance=False):
    """Returns (family parameter name, is_instance, changed)."""
    element_parameter = connector.get_Parameter(built_in)
    if element_parameter is None:
        raise Exception("connector has no {} parameter".format(base_name))
    linked = manager.GetAssociatedFamilyParameter(element_parameter)
    if linked is not None:
        if linked.Formula:
            raise Exception("'{}' is driven by a formula in the family"
                            .format(linked.Definition.Name))
        if instance and not linked.IsInstance:
            raise Exception(
                "connector {} is linked to TYPE parameter '{}' - use "
                "'Family type' mode for this family".format(
                    base_name, linked.Definition.Name))
        return linked.Definition.Name, linked.IsInstance, False

    def usable(parameter):
        return (parameter is not None
                and parameter_matches(parameter, element_parameter)
                and parameter.IsInstance == instance
                and not parameter.Formula)

    candidates = [base_name, base_name + (u" (Instance)" if instance
                                          else u" (Type)"),
                  base_name + u" (Audit)"]
    target = None
    for name in candidates:
        existing = manager.get_Parameter(name)
        if existing is None:
            target = add_family_parameter(manager, name, kind, instance)
            seed_family_parameter(manager, target, element_parameter, kind)
            break
        if usable(existing):
            target = existing
            seed_family_parameter(manager, target, element_parameter, kind)
            break
    if target is None:
        raise Exception("no free parameter name for {}".format(base_name))
    manager.AssociateElementParameterToFamilyParameter(element_parameter,
                                                       target)
    return target.Definition.Name, target.IsInstance, True


def prepare_family(family, want_load, want_class, instance=False):
    """Opens the family and links its power connector. Returns
    {'load': (name, is_instance), 'class': (...)} for what was asked."""
    if family.IsInPlace:
        raise Exception("in-place family - fix it in the model")
    family_doc = doc.EditFamily(family)
    try:
        connector = family_power_connector(family_doc)
        if connector is None:
            raise Exception("no power connector in the family")
        if str(connector.SystemClassification) == "PowerUnBalanced":
            raise Exception("unbalanced connector (per-phase loads) - "
                            "set it in the family")
        manager = family_doc.FamilyManager
        links = {}
        changed = False
        transaction = DB.Transaction(family_doc, "Link connector loads")
        transaction.Start()
        try:
            if manager.CurrentType is None:
                manager.NewType(family.Name)
            if want_load:
                name, is_instance, new = link_connector(
                    manager, connector,
                    DB.BuiltInParameter.RBS_ELEC_APPARENT_LOAD,
                    LOAD_PARAM_NAME, "load", instance)
                links["load"] = (name, is_instance)
                changed = changed or new
            if want_class:
                name, is_instance, new = link_connector(
                    manager, connector,
                    DB.BuiltInParameter.RBS_ELEC_LOAD_CLASSIFICATION,
                    CLASS_PARAM_NAME, "class", instance)
                links["class"] = (name, is_instance)
                changed = changed or new
            transaction.Commit()
        except Exception:
            if transaction.HasStarted() and not transaction.HasEnded():
                transaction.RollBack()
            raise
        if changed:
            family_doc.LoadFamily(doc, KeepValuesLoadOptions())
        return links, changed
    finally:
        family_doc.Close(False)


def apply_bulk_fix(plan):
    """Runs the fix; returns a list of result lines."""
    results = []
    by_family = {}
    for item in plan:
        family = item["row"].symbol.Family
        entry = by_family.setdefault(element_id_value(family.Id),
                                     {"family": family, "items": []})
        entry["items"].append(item)

    family_links = {}
    reloaded = 0
    with progress_bar(TITLE + " - preparing families...") as bar:
        for index, entry in enumerate(by_family.values()):
            family = entry["family"]
            want_load = any(i["load"] is not None for i in entry["items"])
            want_class = any(i["class_id"] is not None
                             for i in entry["items"])
            want_instance = any(i.get("instance") for i in entry["items"])
            try:
                links, changed = prepare_family(family, want_load,
                                                want_class, want_instance)
                family_links[element_id_value(family.Id)] = links
                if changed:
                    reloaded += 1
            except Exception as error:
                results.append(u"FAILED  {}: {}".format(family.Name, error))
            bar.update_progress(index + 1, len(by_family))

    done_types = 0
    done_fixtures = 0
    jac_ok = set()
    with revit.Transaction("Electrical Load Audit - bulk load fix"):
        for item in plan:
            row = item["row"]
            symbol = doc.GetElement(row.symbol.Id)
            links = family_links.get(element_id_value(symbol.Family.Id))
            if links is None:
                continue
            problems = []
            for key, value in (("load", item["load"]),
                               ("class", item["class_id"])):
                if value is None or key not in links:
                    continue
                name, is_instance = links[key]
                holders = ([node.element for node in row.nodes]
                           if is_instance else [symbol])
                for holder in holders:
                    parameter = holder.LookupParameter(name)
                    if parameter is None or parameter.IsReadOnly:
                        problems.append(u"'{}' not editable".format(name))
                        break
                    try:
                        if key == "load":
                            parameter.Set(va_to_internal(value))
                        else:
                            parameter.Set(value)
                    except Exception as error:
                        problems.append(u"{}: {}".format(name, error))
                        break
            if problems:
                results.append(u"FAILED  {}: {}".format(
                    row.label, u"; ".join(problems)))
            else:
                done_types += 1
                done_fixtures += len(row.nodes)
                jac_ok.add(row.label)
                parts = []
                if item["load"] is not None:
                    parts.append(format_va(item["load"]))
                if item["class_id"] is not None:
                    parts.append(doc.GetElement(item["class_id"]).Name)
                results.append(u"OK      {}  ->  {}".format(
                    row.label, u" / ".join(parts)))
    summary = (u"{} type(s) fixed ({} problem fixtures), {} family(ies) "
               u"linked and reloaded.".format(done_types, done_fixtures,
                                              reloaded))
    jac_pairs = []
    for item in plan:
        if item.get("jac") and item["class_id"] is not None and \
                item["row"].label in jac_ok:
            classification = doc.GetElement(item["class_id"])
            jac_pairs.extend((node.element, classification)
                             for node in item["row"].nodes)
    if jac_pairs:
        written = write_jac_values(jac_pairs, results)
        summary += u" '{}' filled on {} element(s).".format(JAC_PARAM_NAME,
                                                          written)
    return summary, results


# =============================================================================
# Assign one classification to whole categories
# =============================================================================
JAC_PARAM_NAME = u"JAC_EL_Load Classsification"   # spelling used in the model
JAC_PARAM_PATTERN = re.compile(r"^\s*jac[\s_-]*el[\s_-]*load[\s_-]*clas+if",
                               re.IGNORECASE)
ASSIGN_CATEGORIES = (
    (u"Lighting Fixtures", "OST_LightingFixtures", True),
    (u"Electrical Fixtures", "OST_ElectricalFixtures", False),
    (u"Electrical Equipment", "OST_ElectricalEquipment", False),
    (u"Lighting Devices", "OST_LightingDevices", False),
    (u"Mechanical Equipment", "OST_MechanicalEquipment", False),
)
ASSIGN_SCOPES = (
    u"Every element of these categories in the model",
    u"Audited elements only (on the picked panels + not on a circuit)",
    u"Only elements with a classification issue (current filters)",
)
NEW_CLASS_LABEL = u"+ Create a new load classification..."
SYNC_CLASS_LABEL = (u"= Each fixture's own JAC_EL_Load Classsification value "
                    u"(different per fixture - sets the connector to match)")
WRITE_CONNECTOR = (u"Connector Load Classification (Revit electrical - "
                   u"per family type, families are linked + reloaded)")
WRITE_PARAMETER = (u"Parameter '{}' (as in Properties - created if the "
                   u"project does not have it)".format(JAC_PARAM_NAME))


class AssignNode(object):
    """Minimal stand-in for a Node so FixRow / apply_bulk_fix accept
    elements of the whole model."""

    def __init__(self, element):
        self.element = element
        self.kind = "element"
        self.issues = []
        self.mark = u""
        self.level = u""
        self.room = u""
        self.comments = u""


def built_in_category(name):
    return getattr(DB.BuiltInCategory, name, None)


def find_classification(name):
    wanted = (name or u"").strip().lower()
    for item in DB.FilteredElementCollector(doc).OfClass(
            ElectricalLoadClassification):
        if item.Name.strip().lower() == wanted:
            return item
    return None


def ask_assign_class(owner=None):
    """Small dialogs; returns the request dict or None."""
    picked = forms.SelectFromList.show(
        [label for label, _bic, _d in ASSIGN_CATEGORIES],
        title=u"Assign classification - 1/4  Categories",
        button_name=u"Next", multiselect=True, width=420, height=330)
    if not picked:
        return None
    scope = forms.SelectFromList.show(
        list(ASSIGN_SCOPES), title=u"Assign classification - 2/4  Which "
        u"elements", button_name=u"Next", multiselect=False, width=560,
        height=260)
    if not scope:
        return None
    names = [name for name, _id in project_classifications()]
    choice = forms.SelectFromList.show(
        [SYNC_CLASS_LABEL, NEW_CLASS_LABEL] + names,
        title=u"Assign classification - 3/4  Load classification",
        button_name=u"Next", multiselect=False, width=640, height=520)
    if not choice:
        return None
    sync = choice == SYNC_CLASS_LABEL
    if sync:
        writes = [WRITE_CONNECTOR]
    elif choice == NEW_CLASS_LABEL:
        default = u"JAC_EL_Lighting" if picked == [u"Lighting Fixtures"] \
            else u"JAC_EL_"
        choice = forms.ask_for_string(
            default=default, prompt=u"Name of the new load classification "
            u"(it is created in the project if it does not exist):",
            title=TITLE)
        if not choice or not choice.strip():
            return None
        choice = choice.strip()
    if not sync:
        writes = forms.SelectFromList.show(
            [WRITE_CONNECTOR, WRITE_PARAMETER],
            title=u"Assign classification - 4/4  Write to (tick both = "
            u"recommended)", button_name=u"Assign", multiselect=True,
            width=700, height=260)
    if not writes:
        return None
    if not sync and APPROVED_PREFIXES and not is_approved_class(choice) \
            and not \
            forms.alert(u"'{}' does not start with {} - assign it anyway?"
                        .format(choice, approved_label()), title=TITLE,
                        yes=True, no=True):
        return None
    categories = [bic for label, bic, _d in ASSIGN_CATEGORIES
                  if label in picked]
    scope_index = list(ASSIGN_SCOPES).index(scope)
    allowed = None
    if scope_index > 0 and owner is not None:
        if scope_index == 1:
            nodes = []

            def walk(node):
                if node.kind == "element" and node.element is not None:
                    nodes.append(node)
                for child in node.children:
                    walk(child)
            for root in owner.roots:
                walk(root)
        else:
            nodes = [record["node"] for record in owner.records()
                     if "CLASSIFICATION" in record["issue"]]
        allowed = set(element_id_value(n.element.Id) for n in nodes)
    return {"categories": categories, "category_labels": picked,
            "allowed": allowed, "class_name": choice, "sync": sync,
            "connector": WRITE_CONNECTOR in writes,
            "parameter": WRITE_PARAMETER in writes}


def assign_targets(request):
    found = []
    for name in request["categories"]:
        bic = built_in_category(name)
        if bic is None:
            continue
        for element in DB.FilteredElementCollector(doc).OfCategory(bic) \
                .WhereElementIsNotElementType():
            if not isinstance(element, DB.FamilyInstance):
                continue
            if request["allowed"] is not None and \
                    element_id_value(element.Id) not in request["allowed"]:
                continue
            found.append(element)
    return found


def jac_parameter(element):
    """The element's (or its type's) JAC_EL_Load Classification parameter."""
    holders = [element]
    try:
        holders.append(element.Symbol)
    except Exception:
        pass
    for holder in holders:
        if holder is None:
            continue
        exact = holder.LookupParameter(JAC_PARAM_NAME)
        if exact is not None:
            return exact
        for parameter in holder.Parameters:
            try:
                if JAC_PARAM_PATTERN.match(parameter.Definition.Name):
                    return parameter
            except Exception:
                continue
    return None


def category_set(names):
    categories = doc.Application.Create.NewCategorySet()
    for name in names:
        bic = built_in_category(name)
        if bic is None:
            continue
        try:
            category = DB.Category.GetCategory(doc, bic)
        except Exception:
            category = None
        if category is not None and category.AllowsBoundParameters:
            categories.Insert(category)
    return categories


def insert_binding(definition, binding, reinsert=False):
    method = (doc.ParameterBindings.ReInsert if reinsert
              else doc.ParameterBindings.Insert)
    try:
        return method(definition, binding, DB.GroupTypeId.Electrical)
    except Exception:
        return method(definition, binding,
                      DB.BuiltInParameterGroup.PG_ELECTRICAL)


def survey_jac_parameter(category_names):
    """Which family types of these categories lack the JAC_EL parameter."""
    by_type = {}
    unshared = set()
    for name in category_names:
        bic = built_in_category(name)
        if bic is None:
            continue
        for element in DB.FilteredElementCollector(doc).OfCategory(bic) \
                .WhereElementIsNotElementType():
            if not isinstance(element, DB.FamilyInstance):
                continue
            try:
                symbol = element.Symbol
                label = u"{} : {}".format(symbol.Family.Name, symbol.get_Parameter(
                    DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString())
            except Exception:
                label = element.Name
            parameter = jac_parameter(element)
            if parameter is not None:
                try:
                    if not parameter.IsShared:
                        unshared.add(symbol.Family.Name)
                except Exception:
                    pass
                continue
            by_type[label] = by_type.get(label, 0) + 1
    missing = sorted(by_type.items(), key=lambda pair: natural_key(pair[0]))
    return {"missing_types": missing,
            "missing_elements": sum(by_type.values()),
            "unshared": unshared}


def existing_shared_guid():
    """GUID of a JAC_EL_Load Classification shared parameter already in
    the project (e.g. loaded with families), so the new binding matches."""
    for item in DB.FilteredElementCollector(doc).OfClass(
            DB.SharedParameterElement):
        try:
            if JAC_PARAM_PATTERN.match(item.Name):
                return item.GuidValue, item.Name
        except Exception:
            continue
    return None, None


def non_standard_nodes(nodes, category_names):
    """Audited fixtures whose connector classification or JAC_EL value
    is missing / not the project standard."""
    wanted = set(category_names)
    found = []

    def walk(node):
        if node.kind == "element" and node.element is not None and \
                "NO POWER CONNECTOR" not in node.issues and \
                bic_name(node.element) in wanted:
            connector_bad = any(u"CLASSIFICATION" in issue
                                for issue in node.issues)
            value = jac_value(node.element)
            if connector_bad or not value or not is_approved_class(value):
                found.append(node)
        for child in node.children:
            walk(child)
    for root in nodes:
        walk(root)
    return found


def shared_definition(app, name):
    """Definition from the current shared parameter file, else from a
    small file of the tool's own (the user's file setting is restored).
    Re-uses the GUID of a shared parameter already in the project."""
    import os
    import tempfile
    guid, existing_name = existing_shared_guid()
    if existing_name:
        name = existing_name
    original = app.SharedParametersFilename
    try:
        if original and os.path.exists(original):
            try:
                shared = app.OpenSharedParameterFile()
                for group in shared.Groups if shared else []:
                    for definition in group.Definitions:
                        if guid is not None:
                            if definition.GUID == guid:
                                return definition
                        elif JAC_PARAM_PATTERN.match(definition.Name):
                            return definition
            except Exception:
                pass
        path = os.path.join(tempfile.gettempdir(),
                            u"LoadAudit_SharedParameters_{}.txt".format(
                                guid or u"new"))
        if not os.path.exists(path):
            codecs.open(path, "w", "utf-8").close()
        app.SharedParametersFilename = path
        shared = app.OpenSharedParameterFile()
        group = shared.Groups.get_Item(u"Load Audit") or \
            shared.Groups.Create(u"Load Audit")
        definition = group.Definitions.get_Item(name)
        if definition is None:
            try:
                options = DB.ExternalDefinitionCreationOptions(
                    name, DB.SpecTypeId.String.Text)
            except Exception:
                options = DB.ExternalDefinitionCreationOptions(
                    name, DB.ParameterType.Text)
            options.Description = u"Project load classification"
            if guid is not None:
                options.GUID = guid
            definition = group.Definitions.Create(options)
        return definition
    finally:
        try:
            app.SharedParametersFilename = original or u""
        except Exception:
            pass


def ensure_jac_parameter(category_names, results):
    """Makes sure the project parameter exists on these categories."""
    wanted = category_set(category_names)
    iterator = doc.ParameterBindings.ForwardIterator()
    iterator.Reset()
    while iterator.MoveNext():
        definition = iterator.Key
        if not JAC_PARAM_PATTERN.match(definition.Name or u""):
            continue
        binding = iterator.Current
        missing = [c for c in wanted
                   if not binding.Categories.Contains(c)]
        if missing:
            for category in missing:
                binding.Categories.Insert(category)
            insert_binding(definition, binding, reinsert=True)
            results.append(u"OK      parameter '{}' added to {}".format(
                definition.Name, u", ".join(c.Name for c in missing)))
        return definition.Name
    app = doc.Application
    definition = shared_definition(app, JAC_PARAM_NAME)
    binding = app.Create.NewInstanceBinding(wanted)
    if not insert_binding(definition, binding):
        raise Exception(u"could not add the project parameter '{}'".format(
            definition.Name))
    results.append(u"OK      project parameter '{}' created (instance, "
                   u"Electrical group) on {}".format(
                       definition.Name, u", ".join(c.Name for c in wanted)))
    return definition.Name


def jac_value(element):
    """Text of the element's JAC_EL_Load Classification parameter."""
    parameter = jac_parameter(element)
    if parameter is None or not parameter.HasValue:
        return u""
    try:
        if parameter.StorageType == DB.StorageType.ElementId:
            item = doc.GetElement(parameter.AsElementId())
            return item.Name.strip() if item is not None else u""
        return (parameter.AsString() or parameter.AsValueString()
                or u"").strip()
    except Exception:
        return u""


def bic_name(element):
    try:
        return str(System.Enum.ToObject(
            DB.BuiltInCategory, element_id_value(element.Category.Id)))
    except Exception:
        return None


def write_jac_values(pairs, results):
    """pairs: [(element, classification)]. Creates the project parameter on
    the elements' categories when needed. Returns how many were set."""
    if not pairs:
        return 0
    done = 0
    failed = 0
    done_types = set()
    with revit.Transaction("Electrical Load Audit - JAC_EL parameter"):
        missing = [e for e, _c in pairs if jac_parameter(e) is None]
        if missing:
            names = sorted(set(n for n in (bic_name(e) for e in missing)
                               if n))
            try:
                ensure_jac_parameter(names, results)
                doc.Regenerate()
            except Exception as error:
                results.append(u"FAILED  parameter '{}': {}".format(
                    JAC_PARAM_NAME, error))
        for element, classification in pairs:
            parameter = jac_parameter(element)
            if parameter is None or parameter.IsReadOnly:
                failed += 1
                continue
            if parameter.Element.Id != element.Id:
                # Type parameter: once per type is enough.
                key = (element_id_value(parameter.Element.Id),
                       element_id_value(classification.Id))
                if key in done_types:
                    done += 1
                    continue
                done_types.add(key)
            try:
                set_jac_parameter(parameter, classification)
                done += 1
            except Exception as error:
                failed += 1
                if failed <= 20:
                    results.append(u"FAILED  {} [Id {}]: {}".format(
                        element.Name, element_id_value(element.Id), error))
    if failed:
        results.append(u"FAILED  {} element(s): JAC_EL parameter missing or "
                       u"read-only".format(failed))
    return done


def set_jac_parameter(parameter, classification):
    storage = parameter.StorageType
    if storage == DB.StorageType.String:
        parameter.Set(classification.Name)
    elif storage == DB.StorageType.ElementId:
        parameter.Set(classification.Id)
    else:
        raise Exception(u"'{}' is not a text parameter".format(
            parameter.Definition.Name))


def apply_assign_class(request):
    results = []
    targets = assign_targets(request)
    if not targets:
        return u"No elements found for {}.".format(
            u", ".join(request["category_labels"])), results
    if request.get("sync"):
        return apply_sync_class(request, targets, results)

    # 1. Classification (created when missing).
    classification = find_classification(request["class_name"])
    if classification is None:
        with revit.Transaction("Electrical Load Audit - new classification"):
            classification = ElectricalLoadClassification.Create(
                doc, request["class_name"])
        results.append(u"OK      load classification '{}' created".format(
            classification.Name))
    class_id = classification.Id

    # 2. Power connector Load Classification, per family type.
    connector_done = 0
    if request["connector"]:
        nodes = [AssignNode(e) for e in targets if power_connectors(e)]
        skipped = len(targets) - len(nodes)
        if skipped:
            results.append(u"SKIPPED {} element(s) without a power connector "
                           u"(connector part only)".format(skipped))
        rows = fix_rows(nodes, False)
        plan = [{"row": row, "load": None, "class_id": class_id,
                 "instance": False} for row in rows]
        if plan:
            summary, lines = apply_bulk_fix(plan)
            results.extend(lines)
            ok_labels = set(line[8:].split(u"  ->  ")[0] for line in lines
                            if line.startswith("OK"))
            connector_done = sum(len(row.nodes) for row in rows
                                 if row.label in ok_labels)

    # 3. Project parameter JAC_EL_Load Classsification.
    parameter_done = 0
    if request["parameter"]:
        parameter_done = write_jac_values(
            [(element, classification) for element in targets], results)
    summary = (u"'{}' assigned to {} - {} element(s) found: connector set on "
               u"{}, parameter set on {}.".format(
                   classification.Name, u", ".join(request["category_labels"]),
                   len(targets), connector_done, parameter_done))
    return summary, results


def apply_sync_class(request, targets, results):
    """Connector classification = each fixture's own JAC_EL value."""
    with_value = []
    no_value = 0
    for element in targets:
        value = jac_value(element)
        if value:
            with_value.append((element, value))
        else:
            no_value += 1
    if no_value:
        results.append(u"SKIPPED {} element(s) with an empty '{}' - give them "
                       u"a value or use one classification for them".format(
                           no_value, JAC_PARAM_NAME))
    # Classifications named in the parameters (created when missing).
    by_name = {}
    created = []
    for _element, value in with_value:
        key = value.lower()
        if key in by_name:
            continue
        by_name[key] = find_classification(value)
    missing = [name for name, item in by_name.items() if item is None]
    if missing:
        originals = {}
        for _element, value in with_value:
            originals.setdefault(value.lower(), value)
        with revit.Transaction("Electrical Load Audit - new classifications"):
            for key in missing:
                by_name[key] = ElectricalLoadClassification.Create(
                    doc, originals[key])
                created.append(originals[key])
        for name in sorted(created):
            results.append(u"OK      load classification '{}' created{}"
                           .format(name, u"" if is_approved_class(name) else
                                   u"  (not {})".format(approved_label())))
    # Per family type when all its fixtures agree, else per instance.
    by_type = {}
    for element, value in with_value:
        if not power_connectors(element):
            continue
        try:
            symbol = element.Symbol
        except Exception:
            continue
        by_type.setdefault(element_id_value(symbol.Id),
                           (symbol, []))[1].append((element, value.lower()))
    plan = []
    for symbol, members in by_type.values():
        values = set(value for _e, value in members)
        if len(values) == 1:
            row = FixRow(symbol, False)
            row.nodes = [AssignNode(e) for e, _v in members]
            plan.append({"row": row, "load": None, "instance": False,
                         "class_id": by_name[values.pop()].Id})
        else:
            for element, value in members:
                row = FixRow(symbol, True)
                row.nodes = [AssignNode(element)]
                plan.append({"row": row, "load": None, "instance": True,
                             "class_id": by_name[value].Id})
    skipped = len(with_value) - sum(len(i["row"].nodes) for i in plan)
    if skipped:
        results.append(u"SKIPPED {} element(s) without a power connector"
                       .format(skipped))
    done = 0
    if plan:
        _summary, lines = apply_bulk_fix(plan)
        results.extend(lines)
        ok_labels = set(line[8:].split(u"  ->  ")[0] for line in lines
                        if line.startswith("OK"))
        done = sum(len(i["row"].nodes) for i in plan
                   if i["row"].label in ok_labels)
    summary = (u"Connector classification synced from '{}' on {} of {} "
               u"element(s) ({} classification(s) used, {} created).".format(
                   JAC_PARAM_NAME, done, len(targets), len(by_name),
                   len(created)))
    return summary, results


# =============================================================================
# Main
# =============================================================================
def audit_roots(panels):
    """Picked panels without those already below another picked panel."""
    fed_by = AUDIT_SYSTEMS[1]
    picked = set(element_id_value(panel.Id) for panel in panels)
    roots = []
    for panel in panels:
        parent = fed_by.get(element_id_value(panel.Id))
        ancestor_picked = False
        guard = set()
        while parent is not None and element_id_value(parent.Id) not in guard:
            guard.add(element_id_value(parent.Id))
            if element_id_value(parent.Id) in picked:
                ancestor_picked = True
                break
            parent = fed_by.get(element_id_value(parent.Id))
        if not ancestor_picked:
            roots.append(panel)
    return roots


def run_audit(roots, options):
    global AUDIT_SYSTEMS
    AUDIT_SYSTEMS = collect_systems()       # fresh after a bulk fix
    auditor = Auditor(options)
    with progress_bar(TITLE + " - reading circuits...") as bar:
        nodes = []
        for index, panel in enumerate(roots):
            nodes.append(auditor.panel_node(panel))
            bar.update_progress(index + 1, len(roots))
        if options["unconnected"]:
            group = auditor.unconnected_node()
            if group is not None:
                nodes.append(group)
    for node in nodes:
        annotate(node)
    return nodes, auditor


def main():
    panels = pick_panels()
    options = pick_options()
    roots = audit_roots(panels)
    nodes, auditor = run_audit(roots, options)
    preview = PreviewWindow(nodes, auditor, roots, options)
    if options.get("floating", True):
        # Floating: stays open while you keep working in Revit. Needs the
        # persistent engine (see bundle.yaml / __persistentengine__).
        preview.Show()
    else:
        # Classic: Revit waits while the panel is open; always reliable.
        preview.ShowDialog()


main()

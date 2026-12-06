# -*- coding: utf-8 -*-
__title__ = "Electrical Load Audit"
__doc__ = (
    "Walks the electrical hierarchy (panel > circuit > element > sub-panel) "
    "and lists every connected element whose power connector has no "
    "Apparent Load or no Load Classification. Each element is reported with "
    "its room (host model, linked model or MEP space). Results appear as a "
    "clickable tree in the output window, and an optional 2D schematic is "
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
# Output
#   - Output window: summary, an indented hierarchy tree (click an id to
#     select / zoom to the element), a fix list table and issues per room.
#   - Optional CSV export of the fix list.
#   - Optional 2D schematic in a NEW drafting view (left-to-right tree,
#     problem boxes and text in red, panels in blue, room names in every
#     element box).
#   - Optional: all problem elements are left selected in Revit.
#
# MODIFIES THE MODEL ONLY IF the schematic is drawn: one drafting view, its
# detail lines / text notes and up to four "LoadAudit" text types are added
# in one transaction (a single Undo removes them). Nothing else is changed.
#
# Revit versions: 2023, 2024, 2025, 2026, 2027 (pyRevit, IronPython engine).
# =============================================================================

import codecs
import datetime
import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import ElectricalSystem, ElectricalSystemType
from pyrevit import forms, revit, script

from System.Collections.Generic import List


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
        return issues

    def element_node(self, element, path, circuit_label):
        node = Node("element", element)
        data = read_element_load(element)
        self.checked += 1
        node.title = shorten(family_type_name(element))
        node.room = self.rooms.find(element)
        node.load_text = format_va(data["load_va"]) if data["load_read"] \
            else "not read"
        node.class_text = ", ".join(data["classes"]) or "<None>"
        node.issues = self.element_issues(element, data)
        node.path = path
        node.circuit = circuit_label
        mark = param_string(element, "ALL_MODEL_MARK")
        node.lines = [
            shorten(u"Room: " + node.room),
            shorten(u"Load: {}  |  Class: {}".format(node.load_text,
                                                     node.class_text)),
            u"Id {}{}".format(element_id_value(element.Id),
                              u"  Mark " + mark if mark else u""),
        ]
        if node.issues:
            node.lines.append(shorten(u"!! " + " + ".join(node.issues)))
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
                    self.element_node(member, child_path, node.title))
        return node

    # ---- panel ------------------------------------------------------------
    def panel_node(self, panel, parent_path=""):
        node = Node("panel", panel)
        label = panel_name(panel)
        key = element_id_value(panel.Id)
        node.title = shorten(u"PANEL: " + label)
        node.room = self.rooms.find(panel)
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
            shorten(u"Room: " + node.room),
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
                node.lines.pop()
            node.issues.insert(0, "NOT ON A CIRCUIT")
            node.lines.append(shorten(u"!! " + " + ".join(node.issues)))
            self.add_record(node)
            by_room.setdefault(node.room, []).append(node)
        if not by_room:
            return None
        root = Node("group")
        root.title = "NOT CONNECTED TO ANY PANEL"
        root.lines = ["Elements with a power connector",
                      "that are not on any circuit"]
        for room in sorted(by_room, key=natural_key):
            group = Node("group")
            group.title = shorten(u"Room: " + room)
            group.lines = [u"{} element(s)".format(len(by_room[room]))]
            group.children = sorted(by_room[room],
                                    key=lambda item: natural_key(item.title))
            root.children.append(group)
        return root


def prune(node):
    """Keep only branches that lead to a problem."""
    kept = []
    for child in node.children:
        if prune(child):
            kept.append(child)
    node.children = kept
    return node.has_issue or bool(kept)


def count_nodes(node):
    return 1 + sum(count_nodes(child) for child in node.children)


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


OPTION_LABELS = {
    "issues_only_tree": "Output window: show only branches with issues",
    "draw": "Draw 2D schematic in a new drafting view",
    "draw_issues_only": "Schematic: draw only branches with issues",
    "unconnected": "Also list elements not connected to any circuit",
    "other_is_missing": "Treat classification 'Other' as missing",
    "select": "Select all problem elements in Revit when done",
    "csv": "Export the fix list to CSV",
}
OPTION_DEFAULTS = ("issues_only_tree", "draw", "draw_issues_only",
                   "unconnected", "select")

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
             for key in ("issues_only_tree", "draw", "draw_issues_only",
                         "unconnected", "other_is_missing", "select", "csv")]
    chosen = forms.SelectFromList.show(
        items, title=TITLE + " - options", multiselect=True,
        button_name="Run audit", width=520, height=420)
    if chosen is None:
        raise SystemExit
    chosen = set(chosen)
    return dict((key, key in chosen) for key in OPTION_LABELS)


# =============================================================================
# Output window
# =============================================================================
KIND_COLOURS = {"panel": "#1f4e9c", "circuit": "#555555",
                "element": "#222222", "group": "#7a4b00"}


def node_html(node, depth, issues_only):
    if issues_only and not (node.has_issue or node.subtree_issue_count()):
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
        details = u" &nbsp;|&nbsp; Room: <b>{}</b> &nbsp;|&nbsp; Load: {} " \
                  u"&nbsp;|&nbsp; Class: {}".format(
                      html_escape(node.room), html_escape(node.load_text),
                      html_escape(node.class_text))
    elif node.kind == "circuit":
        details = u" &nbsp;|&nbsp; {} &nbsp;|&nbsp; {} &nbsp;|&nbsp; {}" \
            .format(html_escape(node.lines[0]), html_escape(node.load_text),
                    html_escape(node.class_text))
    elif node.kind == "panel":
        details = u" &nbsp;|&nbsp; Room: {}".format(html_escape(node.room))
        below = node.subtree_issue_count()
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


def report(roots, auditor, options):
    output.set_width(1300)
    output.print_md("# {}".format(TITLE))
    records = auditor.records
    no_load = sum(1 for r in records if "NO LOAD" in r["issue"])
    no_class = sum(1 for r in records
                   if "CLASSIFICATION" in r["issue"])
    not_on = sum(1 for r in records if "NOT ON A CIRCUIT" in r["issue"])
    output.print_md(
        "**Model:** {}  \n**Date:** {}  \n**Elements checked:** {}  \n"
        "**Elements with issues:** {}  \n"
        "- No apparent load: **{}**  \n"
        "- No / unwanted load classification: **{}**  \n"
        "- Not connected to any circuit: **{}**".format(
            doc.Title, datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            auditor.checked, len(records), no_load, no_class, not_on))
    output.print_md("## Hierarchy")
    if options["issues_only_tree"]:
        output.print_md("_Only branches that contain issues are shown._")
    html = []
    for root in roots:
        html.extend(node_html(root, 0, options["issues_only_tree"]))
    if html:
        output.print_html(u"".join(html))
    else:
        output.print_md("_No issues - every element has a load and a "
                        "classification._")

    if records:
        output.print_md("## Fix list")
        rows = [[r["path"], r["circuit"],
                 output.linkify(r["node"].element.Id, r["name"]),
                 r["category"], r["room"], r["load"], r["classification"],
                 r["issue"]] for r in records]
        output.print_table(
            rows, columns=["Path", "Circuit", "Element", "Category", "Room",
                           "Load", "Classification", "Issue"])

        output.print_md("## Issues per room")
        per_room = {}
        for record in records:
            per_room.setdefault(record["room"], []).append(record)
        room_rows = []
        for room in sorted(per_room, key=natural_key):
            group = per_room[room]
            ids = List[DB.ElementId]([r["node"].element.Id for r in group])
            room_rows.append([room, len(group), output.linkify(
                ids, "select {} element(s)".format(len(group)))])
        output.print_table(room_rows, columns=["Room", "Issues", "Select"])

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


def export_csv(records):
    path = forms.save_file(file_ext="csv", default_name="load_audit")
    if not path:
        return None
    columns = ["path", "circuit", "category", "name", "id", "room", "load",
               "classification", "issue"]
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


def layout(node, depth, cursor):
    """Places boxes left-to-right; returns the next free y (paper mm)."""
    node.x = depth * COL_PITCH_MM
    node.h = (1 + len(node.lines)) * LINE_PITCH_MM + 2 * BOX_PAD_MM
    node.y = cursor
    if not node.children:
        return cursor + node.h + ROW_GAP_MM
    child_cursor = cursor
    for child in node.children:
        child_cursor = layout(child, depth + 1, child_cursor)
    return max(child_cursor, cursor + node.h + ROW_GAP_MM)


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
        if node.children:
            bus_x = node.x + BOX_W_MM + (COL_PITCH_MM - BOX_W_MM) / 2.0
            parent_y = anchor_y(node) + top_offset
            last_y = anchor_y(node.children[-1]) + top_offset
            self.line(node.x + BOX_W_MM, parent_y, bus_x, parent_y)
            self.line(bus_x, parent_y, bus_x, last_y)
            for child in node.children:
                child_y = anchor_y(child) + top_offset
                self.line(bus_x, child_y, child.x, child_y)
                self.draw_node(child, top_offset)


def draw_schematic(roots, auditor):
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

    cursor = 0.0
    for root in roots:
        cursor = layout(root, 0, cursor) + ROW_GAP_MM * 3

    with revit.Transaction("Electrical Load Audit - schematic"):
        view = DB.ViewDrafting.Create(doc, drafting_type.Id)
        view.Name = unique_view_name(u"Load Audit Schematic - {}".format(
            datetime.datetime.now().strftime("%Y-%m-%d %H%M")))
        view.Scale = VIEW_SCALE
        drawer = Drawer(view)

        records = auditor.records
        header = [
            u"ELECTRICAL LOAD AUDIT - {}".format(doc.Title),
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
# Main
# =============================================================================
def main():
    panels = pick_panels()
    options = pick_options()

    auditor = Auditor(options)
    # Do not walk a panel twice when both it and its parent were picked.
    picked = set(element_id_value(panel.Id) for panel in panels)
    roots = []
    for panel in panels:
        parent = auditor.fed_by.get(element_id_value(panel.Id))
        ancestor_picked = False
        guard = set()
        while parent is not None and element_id_value(parent.Id) not in guard:
            guard.add(element_id_value(parent.Id))
            if element_id_value(parent.Id) in picked:
                ancestor_picked = True
                break
            parent = auditor.fed_by.get(element_id_value(parent.Id))
        if not ancestor_picked:
            roots.append(panel)
    with forms.ProgressBar(title=TITLE + " - reading circuits...") as bar:
        nodes = []
        for index, panel in enumerate(roots):
            nodes.append(auditor.panel_node(panel))
            bar.update_progress(index + 1, len(roots))
        if options["unconnected"]:
            group = auditor.unconnected_node()
            if group is not None:
                nodes.append(group)

    report(nodes, auditor, options)

    if options["csv"] and auditor.records:
        path = export_csv(auditor.records)
        if path:
            output.print_md("CSV saved: `{}`".format(path))

    view = None
    if options["draw"]:
        draw_nodes = nodes
        if options["draw_issues_only"]:
            draw_nodes = [node for node in nodes if prune(node)]
        if not draw_nodes:
            output.print_md("_Schematic not drawn - there are no issues._")
        else:
            total = sum(count_nodes(node) for node in draw_nodes)
            if total <= LARGE_SCHEMATIC or forms.alert(
                    "The schematic has {} boxes and may take a while to "
                    "draw. Continue?".format(total), title=TITLE,
                    yes=True, no=True):
                view = draw_schematic(draw_nodes, auditor)
                if view is not None:
                    output.print_md(
                        "## Schematic\nDrafting view created: {}".format(
                            output.linkify(view.Id, view.Name)))

    if options["select"] and auditor.records:
        ids = List[DB.ElementId](
            [record["node"].element.Id for record in auditor.records])
        output.print_md("Problem elements: {}".format(output.linkify(
            ids, "select all {} in the model".format(len(ids)))))

    if view is not None:
        uidoc.ActiveView = view
    if options["select"] and auditor.records:
        uidoc.Selection.SetElementIds(ids)


main()

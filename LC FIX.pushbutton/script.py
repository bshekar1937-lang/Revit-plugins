# -*- coding: utf-8 -*-
"""LC FIX - Load Classification fixer (pyRevit, Revit 2022-2026).

A separate tool, just for load classifications, in two steps:

STEP 1 - PARAMETER
  Finds every family type of the chosen categories (Lighting Fixtures,
  Electrical Fixtures, Electrical Equipment, ...) that does NOT have the
  'JAC_EL_Load Classsification' parameter as an INSTANCE parameter:
    - PARAMETER MISSING : the type has no such parameter at all
    - PARAMETER IS TYPE : it exists, but as a type parameter
  "Add parameter (instance)" binds it as an instance project parameter
  (group Electrical) to the categories, re-using the GUID of a shared
  parameter already in the model / in the current shared parameter file so
  no duplicate appears. "Convert TYPE -> INSTANCE" changes a type project
  parameter binding to instance, or opens the families that have it as a
  type family parameter, makes it instance and loads them back.

STEP 2 - CLASSIFICATION
  Every fixture is listed with level, room, panel / circuit, family / type,
  the parameter value and the power connector's Load Classification.
  Flags: NO CLASSIFICATION, NOT JAC_EL (parameter or connector), CONNECTOR
  <> PARAMETER. Filters: Level, Category, Family, Type, Panel, Status and a
  search box; clickable status cards. Pick a classification (JAC_EL first,
  "New..." creates one) and:
    - Assign to selected rows / Assign to all filtered rows
    - Connector <- parameter : connector = the fixture's own JAC_EL value
    - Parameter <- connector : parameter = the connector's JAC_EL value
  Each writes the parameter and / or the connector Load Classification
  (families whose connector is not linked yet are linked to an INSTANCE
  parameter 'Load Classification' and loaded back; a family linked to a
  TYPE parameter is written on the type and reported).

The panel floats: Revit keeps working while it is open. Clicking a row
selects + zooms to the fixture in Revit. Export Excel writes the filtered
list.

INSTALL:  <extension>.extension/<tab>.tab/<panel>.panel/LC FIX.pushbutton/
              script.py     (this file)
              bundle.yaml   (engine: persistent: true)
Restart Revit after copying.
"""
__title__ = "LC FIX"
__author__ = "JRTools"
__persistentengine__ = True

import codecs
import datetime
import re

from Autodesk.Revit import DB, UI
from Autodesk.Revit.DB.Electrical import (
    ElectricalLoadClassification, ElectricalSystemType
)
from pyrevit import forms, revit, script

from System.Collections.Generic import List
import clr
import System
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
clr.AddReference("WindowsFormsIntegration")
from System.Windows import SystemParameters, Thickness  # noqa: E402
from System.Windows.Controls import Button, TextBlock  # noqa: E402
from System.Windows.Input import Cursors, Mouse  # noqa: E402
from System.Windows.Media import BrushConverter  # noqa: E402

doc = revit.doc
uidoc = revit.uidoc
output = script.get_output()

TITLE = u"Load Classification Fix"
JAC_PARAM_NAME = u"JAC_EL_Load Classsification"   # spelling used in the model
JAC_PARAM_PATTERN = re.compile(r"^\s*jac[\s_-]*el[\s_-]*load[\s_-]*clas+if",
                               re.IGNORECASE)
APPROVED_PREFIXES = [u"JAC_EL"]
CLASS_PARAM_NAME = u"Load Classification"
ROW_LIMIT = 3000             # rows drawn in the list (actions use all)
ALL = u"(all)"

CATEGORIES = (
    (u"Lighting Fixtures", "OST_LightingFixtures", True),
    (u"Electrical Fixtures", "OST_ElectricalFixtures", True),
    (u"Electrical Equipment", "OST_ElectricalEquipment", True),
    (u"Lighting Devices", "OST_LightingDevices", False),
    (u"Mechanical Equipment", "OST_MechanicalEquipment", False),
    (u"Communication / Data / Fire / Security devices", "OST_DEVICES", False),
)
DEVICE_CATEGORIES = ("OST_CommunicationDevices", "OST_DataDevices",
                     "OST_FireAlarmDevices", "OST_SecurityDevices",
                     "OST_NurseCallDevices", "OST_TelephoneDevices")

# Status flags
S_MISSING = u"PARAMETER MISSING"
S_TYPE = u"PARAMETER IS TYPE"
S_EMPTY = u"NO CLASSIFICATION"
S_NONSTD = u"NOT JAC_EL"
S_MISMATCH = u"CONNECTOR <> PARAMETER"
S_OK = u"OK"
STATUS_ORDER = (S_MISSING, S_TYPE, S_EMPTY, S_NONSTD, S_MISMATCH, S_OK)
STATUS_COLOR = {S_MISSING: "#B91C1C", S_TYPE: "#C2410C", S_EMPTY: "#B91C1C",
                S_NONSTD: "#7C3AED", S_MISMATCH: "#0369A1", S_OK: "#15803D"}
ANY_PROBLEM = u"Any problem"
MAX_CHARS = 60

POWER_SYSTEM_TYPES = set()
for _name in ("PowerCircuit", "PowerBalanced", "PowerUnBalanced"):
    _value = getattr(ElectricalSystemType, _name, None)
    if _value is not None:
        POWER_SYSTEM_TYPES.add(_value)
POWER_CLASSIFICATION_NAMES = ("PowerCircuit", "PowerBalanced",
                              "PowerUnBalanced")
_XML_BAD = re.compile(u"[\x00-\x08\x0b\x0c\x0e-\x1f]")

LEVEL_ELEVATION = {}
NO_LEVEL = u"No level"
_LEVELS = []


def is_approved_class(name):
    if not APPROVED_PREFIXES:
        return True
    text = (name or u"").strip().lower()
    return any(text.startswith(prefix.lower())
               for prefix in APPROVED_PREFIXES)


def approved_label():
    return u" / ".join(APPROVED_PREFIXES) or u"approved"


_BRUSHES = {}


def brush(color):
    if color not in _BRUSHES:
        _BRUSHES[color] = BrushConverter().ConvertFromString(color)
    return _BRUSHES[color]


# =============================================================================
# Helpers (same as the LC & LOAD UPT audit tool)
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


def natural_key(text):
    return [int(part) if part.isdigit() else part.lower()
            for part in re.split(r"(\d+)", text or "")]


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


# =============================================================================
# Reading fixtures
# =============================================================================
def built_in_category(name):
    return getattr(DB.BuiltInCategory, name, None)


def expand_categories(names):
    found = []
    for name in names:
        if name == "OST_DEVICES":
            found.extend(DEVICE_CATEGORIES)
        else:
            found.append(name)
    return [n for n in found if built_in_category(n) is not None]


def bic_name(element):
    try:
        return str(System.Enum.ToObject(
            DB.BuiltInCategory, element_id_value(element.Category.Id)))
    except Exception:
        return None


def find_jac(holder):
    if holder is None:
        return None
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


def jac_parameter(element):
    """(parameter, 'Instance' | 'Type') or (None, 'Missing')."""
    parameter = find_jac(element)
    if parameter is not None:
        return parameter, u"Instance"
    try:
        parameter = find_jac(element.Symbol)
    except Exception:
        parameter = None
    if parameter is not None:
        return parameter, u"Type"
    return None, u"Missing"


def parameter_text(parameter):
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


def connector_classes(element):
    """(has_power_connector, [classification names])."""
    connectors = power_connectors(element)
    names = []
    for connector in connectors:
        try:
            info = connector.GetMEPConnectorInfo()
        except Exception:
            info = None
        value = connector_value(info, "RBS_ELEC_LOAD_CLASSIFICATION")
        if isinstance(value, DB.ElementId) and \
                value != DB.ElementId.InvalidElementId:
            item = doc.GetElement(value)
            if item is not None and item.Name not in names:
                names.append(item.Name)
    if connectors and not names:
        # Families that expose the value as a parameter.
        for holder in (element, getattr(element, "Symbol", None)):
            parameter = holder.LookupParameter(CLASS_PARAM_NAME) \
                if holder is not None else None
            if parameter is not None and \
                    parameter.StorageType == DB.StorageType.ElementId:
                item = doc.GetElement(parameter.AsElementId())
                if item is not None:
                    names.append(item.Name)
                    break
    return bool(connectors), names


def circuit_info(element):
    systems = None
    try:
        systems = element.MEPModel.GetElectricalSystems()
    except Exception:
        try:
            systems = element.MEPModel.ElectricalSystems
        except Exception:
            systems = None
    for system in systems or []:
        try:
            if system.SystemType in POWER_SYSTEM_TYPES:
                panel = system.BaseEquipment
                return ((panel.Name if panel is not None else u"")
                        or u"(no panel)", system.CircuitNumber or u"")
        except Exception:
            continue
    return u"(not on a circuit)", u""


# Any parameter whose name contains one of these words is shown as a
# "classification parameter" (other than the JAC_EL one).
OTHER_PARAM_WORDS = (u"clas",)
NO_SOURCE = u"(no classification parameter)"
NONE_CLASS = u"<no classification>"
KINDS = ((None, u"All fixtures"), (u"Instance", u"Instance parameter"),
         (u"Type", u"Type parameter"), (u"Missing", u"No parameter"))
_TYPE_PARAMS = {}               # type id -> [(name, value)]


def other_class_parameters(holder):
    found = []
    if holder is None:
        return found
    for parameter in holder.Parameters:
        try:
            name = parameter.Definition.Name or u""
        except Exception:
            continue
        lowered = name.lower()
        if not any(word in lowered for word in OTHER_PARAM_WORDS):
            continue
        if JAC_PARAM_PATTERN.match(name):
            continue
        found.append((name, parameter_text(parameter)))
    found.sort(key=lambda pair: natural_key(pair[0]))
    return found


def item_other_parameters(element):
    """[(name, 'I' | 'T', value)] for instance + type parameters."""
    result = [(n, u"I", v) for n, v in other_class_parameters(element)]
    try:
        symbol = element.Symbol
        key = element_id_value(symbol.Id)
        if key not in _TYPE_PARAMS:
            _TYPE_PARAMS[key] = other_class_parameters(symbol)
        result += [(n, u"T", v) for n, v in _TYPE_PARAMS[key]]
    except Exception:
        pass
    return result


class Item(object):
    """One fixture row (attributes are bound by the list columns)."""

    def __init__(self, element, room_finder):
        self.element = element
        self.id = element_id_value(element.Id)
        self.category = element.Category.Name if element.Category else u""
        try:
            symbol = element.Symbol
            self.family = symbol.Family.Name
            self.type_name = symbol.get_Parameter(
                DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString() or u""
            self.type_id = element_id_value(symbol.Id)
            self.family_id = element_id_value(symbol.Family.Id)
        except Exception:
            self.family = element.Name
            self.type_name = u""
            self.type_id = 0
            self.family_id = 0
        self.level = element_level_name(element)
        self.room = room_finder.find(element)
        self.panel, self.circuit = circuit_info(element)
        self.mark = param_string(element, "ALL_MODEL_MARK", u"")
        self.read()

    def read(self):
        parameter, self.param_kind = jac_parameter(self.element)
        self.value = parameter_text(parameter)
        self.has_connector, names = connector_classes(self.element)
        self.connector_names = names
        self.connector = (u", ".join(names) if names else
                          (u"<None>" if self.has_connector
                           else u"(no power connector)"))
        issues = []
        if self.param_kind == u"Missing":
            issues.append(S_MISSING)
        elif self.param_kind == u"Type":
            issues.append(S_TYPE)
        empty_param = self.param_kind != u"Missing" and not self.value
        empty_connector = self.has_connector and not names
        if empty_param or empty_connector:
            issues.append(S_EMPTY)
        if (self.value and not is_approved_class(self.value)) or \
                any(not is_approved_class(n) for n in names):
            issues.append(S_NONSTD)
        if self.value and names and \
                self.value.lower() not in [n.lower() for n in names]:
            issues.append(S_MISMATCH)
        self.issues = issues or [S_OK]
        self.status = u" + ".join(self.issues)
        self.color = STATUS_COLOR[self.issues[0]]
        self.type_label = u"{} : {}".format(self.family, self.type_name)
        self.others = item_other_parameters(self.element)
        self.other_names = set(n for n, _k, _v in self.others)
        values = set()
        if self.value:
            values.add(self.value)
        values.update(self.connector_names)
        values.update(v for _n, _k, v in self.others if v)
        self.class_values = values or set([NONE_CLASS])
        self.others_text = u";  ".join(
            u"{} ({}) = {}".format(n, k, v or u"<empty>")
            for n, k, v in self.others) or u"-"

    def other_value(self, name):
        for other, _kind, value in self.others:
            if other == name:
                return value
        return u""

    @property
    def problem(self):
        return self.issues != [S_OK]


def collect_items(category_names):
    finder = RoomFinder(doc)
    elements = []
    for name in category_names:
        for element in DB.FilteredElementCollector(doc).OfCategory(
                built_in_category(name)).WhereElementIsNotElementType():
            if isinstance(element, DB.FamilyInstance):
                elements.append(element)
    items = []
    with progress_bar(TITLE + u" - reading fixtures...") as bar:
        for index, element in enumerate(elements):
            try:
                items.append(Item(element, finder))
            except Exception:
                pass
            if index % 50 == 0:
                bar.update_progress(index + 1, len(elements))
    items.sort(key=lambda i: (level_sort_key(i.level), natural_key(i.family),
                              natural_key(i.type_name), natural_key(i.room)))
    return items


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


def project_classifications():
    found = [(item.Name, item.Id) for item in
             DB.FilteredElementCollector(doc).OfClass(
                 ElectricalLoadClassification)]
    found.sort(key=lambda pair: (not is_approved_class(pair[0]),
                                 natural_key(pair[0])))
    return found


def find_classification(name):
    wanted = (name or u"").strip().lower()
    for item in DB.FilteredElementCollector(doc).OfClass(
            ElectricalLoadClassification):
        if item.Name.strip().lower() == wanted:
            return item
    return None


def get_or_create_classifications(names, results):
    """{lower name: classification}; missing ones are created."""
    found = {}
    missing = []
    for name in names:
        key = name.strip().lower()
        if key in found or not key:
            continue
        item = find_classification(name)
        found[key] = item
        if item is None:
            missing.append(name.strip())
    if missing:
        with revit.Transaction(u"LC FIX - new load classifications"):
            for name in missing:
                found[name.lower()] = ElectricalLoadClassification.Create(
                    doc, name)
                results.append(u"OK      load classification '{}' created"
                               .format(name))
    return found


# =============================================================================
# STEP 1 - the parameter
# =============================================================================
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


def project_binding():
    """(definition, binding) of the JAC_EL project parameter, or (None,
    None)."""
    iterator = doc.ParameterBindings.ForwardIterator()
    iterator.Reset()
    while iterator.MoveNext():
        definition = iterator.Key
        if JAC_PARAM_PATTERN.match(definition.Name or u""):
            return definition, iterator.Current
    return None, None


def existing_shared_guid():
    for item in DB.FilteredElementCollector(doc).OfClass(
            DB.SharedParameterElement):
        try:
            if JAC_PARAM_PATTERN.match(item.Name):
                return item.GuidValue, item.Name
        except Exception:
            continue
    return None, None


def shared_definition(app):
    """Definition from the current shared parameter file (same GUID as the
    one already in the model when there is one), else from a small file of
    this tool's own. The user's shared parameter file setting is restored."""
    import os
    import tempfile
    guid, name = existing_shared_guid()
    name = name or JAC_PARAM_NAME
    original = app.SharedParametersFilename
    try:
        if original and os.path.exists(original):
            try:
                shared = app.OpenSharedParameterFile()
                for group in (shared.Groups if shared else []):
                    for definition in group.Definitions:
                        if guid is not None:
                            if definition.GUID == guid:
                                return definition
                        elif JAC_PARAM_PATTERN.match(definition.Name):
                            return definition
            except Exception:
                pass
        path = os.path.join(tempfile.gettempdir(),
                            u"LCFix_SharedParameters_{}.txt".format(
                                guid or u"new"))
        if not os.path.exists(path):
            codecs.open(path, "w", "utf-8").close()
        app.SharedParametersFilename = path
        shared = app.OpenSharedParameterFile()
        group = shared.Groups.get_Item(u"LC FIX") or \
            shared.Groups.Create(u"LC FIX")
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


def ensure_instance_parameter(category_names, results):
    """The JAC_EL parameter as an INSTANCE project parameter on these
    categories (a TYPE binding is changed to instance)."""
    wanted = category_set(category_names)
    app = doc.Application
    definition, binding = project_binding()
    if definition is not None:
        is_type = isinstance(binding, DB.TypeBinding)
        categories = app.Create.NewCategorySet()
        for category in binding.Categories:
            categories.Insert(category)
        added = [c for c in wanted if not categories.Contains(c)]
        for category in added:
            categories.Insert(category)
        if not is_type and not added:
            results.append(u"OK      '{}' is already an instance parameter "
                           u"on every chosen category".format(definition.Name))
            return definition.Name
        new_binding = app.Create.NewInstanceBinding(categories)
        if not insert_binding(definition, new_binding, reinsert=True):
            raise Exception(u"could not change the binding of '{}'".format(
                definition.Name))
        if is_type:
            results.append(u"OK      project parameter '{}' changed TYPE -> "
                           u"INSTANCE".format(definition.Name))
        if added:
            results.append(u"OK      '{}' added to {}".format(
                definition.Name, u", ".join(c.Name for c in added)))
        return definition.Name
    definition = shared_definition(app)
    if not insert_binding(definition, app.Create.NewInstanceBinding(wanted)):
        raise Exception(u"could not add the project parameter '{}'".format(
            definition.Name))
    results.append(u"OK      project parameter '{}' created (instance, "
                   u"Electrical group) on {}".format(
                       definition.Name, u", ".join(c.Name for c in wanted)))
    return definition.Name


def convert_family_parameter(family, results):
    """Type family parameter JAC_EL... -> instance, family loaded back."""
    if family.IsInPlace:
        results.append(u"FAILED  {}: in-place family".format(family.Name))
        return False
    family_doc = doc.EditFamily(family)
    try:
        manager = family_doc.FamilyManager
        target = None
        for parameter in manager.Parameters:
            if JAC_PARAM_PATTERN.match(parameter.Definition.Name or u""):
                target = parameter
                break
        if target is None:
            results.append(u"FAILED  {}: parameter not found in the family"
                           .format(family.Name))
            return False
        if target.IsInstance:
            return False
        transaction = DB.Transaction(family_doc, u"Make instance")
        transaction.Start()
        try:
            manager.MakeInstance(target)
            transaction.Commit()
        except Exception as error:
            if transaction.HasStarted() and not transaction.HasEnded():
                transaction.RollBack()
            results.append(u"FAILED  {}: {}".format(family.Name, error))
            return False
        family_doc.LoadFamily(doc, KeepValuesLoadOptions())
        results.append(u"OK      {}: '{}' is now an instance parameter"
                       .format(family.Name, target.Definition.Name))
        return True
    finally:
        family_doc.Close(False)


def convert_type_parameters(items, category_names, results):
    """TYPE -> INSTANCE; every fixture keeps the value it showed before."""
    type_items = [i for i in items if i.param_kind == u"Type"]
    if not type_items:
        results.append(u"OK      no fixture has the parameter as TYPE")
        return
    snapshot = [(i.element.Id, i.value) for i in type_items if i.value]
    definition, binding = project_binding()
    if definition is not None and isinstance(binding, DB.TypeBinding):
        with revit.Transaction(u"LC FIX - parameter type -> instance"):
            ensure_instance_parameter(category_names, results)
    families = {}
    for item in type_items:
        parameter, kind = jac_parameter(item.element)
        if kind != u"Type":
            continue
        try:
            if doc.ParameterBindings.Contains(parameter.Definition):
                continue          # project parameter - handled above
        except Exception:
            pass
        family = item.element.Symbol.Family
        families[element_id_value(family.Id)] = family
    with progress_bar(TITLE + u" - converting families...") as bar:
        for index, family in enumerate(families.values()):
            try:
                convert_family_parameter(family, results)
            except Exception as error:
                results.append(u"FAILED  {}: {}".format(family.Name, error))
            bar.update_progress(index + 1, len(families))
    restore_values(snapshot, results)


def restore_values(snapshot, results):
    """Writes the remembered values back on the (now instance) parameter."""
    if not snapshot:
        return
    restored = 0
    still_type = 0
    with revit.Transaction(u"LC FIX - restore values"):
        for element_id, value in snapshot:
            element = doc.GetElement(element_id)
            parameter, kind = jac_parameter(element) if element else \
                (None, u"Missing")
            if parameter is None or parameter.IsReadOnly:
                continue
            if kind != u"Instance":
                still_type += 1
                continue
            try:
                if parameter.StorageType == DB.StorageType.ElementId:
                    item = find_classification(value)
                    if item is None:
                        continue
                    parameter.Set(item.Id)
                else:
                    parameter.Set(value)
                restored += 1
            except Exception:
                pass
    results.append(u"OK      {} fixture(s) kept their value as an instance "
                   u"value".format(restored))
    if still_type:
        results.append(u"FAILED  {} fixture(s) still have it as TYPE".format(
            still_type))


# =============================================================================
# STEP 2 - writing classifications
# =============================================================================
def link_class_connector(family):
    """Links the family's power connector Load Classification to a family
    parameter (a new INSTANCE one when not linked yet). Returns
    ((name, is_instance), reloaded)."""
    if family.IsInPlace:
        raise Exception(u"in-place family - set it in the model")
    family_doc = doc.EditFamily(family)
    try:
        connector = family_power_connector(family_doc)
        if connector is None:
            raise Exception(u"no power connector in the family")
        manager = family_doc.FamilyManager
        element_parameter = connector.get_Parameter(
            DB.BuiltInParameter.RBS_ELEC_LOAD_CLASSIFICATION)
        if element_parameter is None:
            raise Exception(u"connector has no Load Classification")
        linked = manager.GetAssociatedFamilyParameter(element_parameter)
        if linked is not None:
            if linked.Formula:
                raise Exception(u"'{}' is driven by a formula".format(
                    linked.Definition.Name))
            if linked.IsInstance:
                return (linked.Definition.Name, True), False
            # Linked to a TYPE parameter -> moved to an instance one below.
        transaction = DB.Transaction(family_doc, u"Link Load Classification")
        transaction.Start()
        try:
            if manager.CurrentType is None:
                manager.NewType(family.Name)
            target = None
            for name in (CLASS_PARAM_NAME, CLASS_PARAM_NAME + u" (Instance)",
                         CLASS_PARAM_NAME + u" (LC FIX)"):
                existing = manager.get_Parameter(name)
                if existing is None:
                    target = add_family_parameter(manager, name, "class",
                                                  True)
                    break
                if existing.IsInstance and not existing.Formula and \
                        parameter_matches(existing, element_parameter):
                    target = existing
                    break
            if target is None:
                raise Exception(u"no free parameter name")
            if linked is not None and not linked.IsInstance:
                # Each type's value becomes the default of the new instance
                # parameter (the fixtures' own values are restored after).
                current = manager.CurrentType
                for family_type in list(manager.Types):
                    try:
                        manager.CurrentType = family_type
                        value = family_type.AsElementId(linked)
                        if value is not None:
                            manager.Set(target, value)
                    except Exception:
                        pass
                if current is not None:
                    try:
                        manager.CurrentType = current
                    except Exception:
                        pass
            else:
                seed_family_parameter(manager, target, element_parameter,
                                      "class")
            manager.AssociateElementParameterToFamilyParameter(
                element_parameter, target)
            transaction.Commit()
        except Exception:
            if transaction.HasStarted() and not transaction.HasEnded():
                transaction.RollBack()
            raise
        family_doc.LoadFamily(doc, KeepValuesLoadOptions())
        return (target.Definition.Name, True), True
    finally:
        family_doc.Close(False)


def family_connector_snapshot(family):
    """[(element id, classification id)] of every placed instance."""
    found = []
    for symbol_id in family.GetFamilySymbolIds():
        for element in DB.FilteredElementCollector(doc).WherePasses(
                DB.FamilyInstanceFilter(doc, symbol_id)):
            _has, names = connector_classes(element)
            if len(names) == 1:
                item = find_classification(names[0])
                if item is not None:
                    found.append((element.Id, item.Id))
    return found


def write_parameter(pairs, category_names, results):
    """pairs: [(item, classification)] -> JAC_EL parameter."""
    done = 0
    failed = 0
    type_written = set()
    with revit.Transaction(u"LC FIX - JAC_EL parameter"):
        if any(i.param_kind == u"Missing" for i, _c in pairs):
            try:
                ensure_instance_parameter(category_names, results)
                doc.Regenerate()
            except Exception as error:
                results.append(u"FAILED  parameter: {}".format(error))
        for item, classification in pairs:
            parameter, kind = jac_parameter(item.element)
            if parameter is None or parameter.IsReadOnly:
                failed += 1
                continue
            try:
                if parameter.StorageType == DB.StorageType.ElementId:
                    parameter.Set(classification.Id)
                else:
                    parameter.Set(classification.Name)
                done += 1
                if kind == u"Type":
                    type_written.add(item.type_label)
            except Exception as error:
                failed += 1
                if failed <= 20:
                    results.append(u"FAILED  Id {}: {}".format(item.id, error))
    if type_written:
        results.append(u"NOTE    written as TYPE parameter (all instances of "
                       u"the type): {}".format(u", ".join(
                           sorted(type_written)[:20])))
    if failed:
        results.append(u"FAILED  parameter on {} fixture(s) (missing or "
                       u"read-only)".format(failed))
    return done


def write_connector(pairs, results):
    """pairs: [(item, classification)] -> power connector Load
    Classification (through the linked family parameter)."""
    by_family = {}
    skipped = 0
    for item, classification in pairs:
        if not item.has_connector:
            skipped += 1
            continue
        try:
            family = item.element.Symbol.Family
        except Exception:
            skipped += 1
            continue
        entry = by_family.setdefault(element_id_value(family.Id),
                                     [family, []])
        entry[1].append((item, classification))
    if skipped:
        results.append(u"SKIPPED {} fixture(s) without a power connector "
                       u"(connector part)".format(skipped))
    links = {}
    keep = {}                  # family key -> [(element id, class id)]
    with progress_bar(TITLE + u" - linking families...") as bar:
        for index, (key, (family, members)) in enumerate(by_family.items()):
            before = family_connector_snapshot(family)
            try:
                link, reloaded = link_class_connector(family)
                links[key] = link
                if reloaded:
                    keep[key] = before
                    results.append(u"OK      {}: connector Load "
                                   u"Classification now on INSTANCE "
                                   u"parameter '{}'".format(family.Name,
                                                            link[0]))
            except Exception as error:
                results.append(u"FAILED  {}: {}".format(family.Name, error))
            bar.update_progress(index + 1, len(by_family))
    done = 0
    with revit.Transaction(u"LC FIX - connector Load Classification"):
        # Fixtures of relinked families keep their previous classification.
        for key, before in keep.items():
            name = links[key][0]
            for element_id, class_id in before:
                element = doc.GetElement(element_id)
                parameter = element.LookupParameter(name) if element else None
                if parameter is not None and not parameter.IsReadOnly:
                    try:
                        parameter.Set(class_id)
                    except Exception:
                        pass
        for key, (family, members) in by_family.items():
            link = links.get(key)
            if link is None:
                continue
            name, is_instance = link
            if not is_instance:
                # Linked to a type parameter: only when every fixture of the
                # type in this request gets the same value.
                by_type = {}
                for item, classification in members:
                    by_type.setdefault(item.type_id, []).append(
                        (item, classification))
                for type_id, typed in by_type.items():
                    values = set(element_id_value(c.Id) for _i, c in typed)
                    if len(values) != 1:
                        results.append(
                            u"FAILED  {}: connector is linked to TYPE "
                            u"parameter '{}' and the fixtures want different "
                            u"classifications".format(typed[0][0].type_label,
                                                      name))
                        continue
                    symbol = typed[0][0].element.Symbol
                    parameter = symbol.LookupParameter(name)
                    try:
                        parameter.Set(typed[0][1].Id)
                        done += len(typed)
                        results.append(u"NOTE    {}: set on the TYPE (all "
                                       u"its instances)".format(
                                           typed[0][0].type_label))
                    except Exception as error:
                        results.append(u"FAILED  {}: {}".format(
                            typed[0][0].type_label, error))
                continue
            for item, classification in members:
                element = doc.GetElement(item.element.Id)
                parameter = element.LookupParameter(name)
                if parameter is None or parameter.IsReadOnly:
                    results.append(u"FAILED  Id {}: '{}' not editable".format(
                        item.id, name))
                    continue
                try:
                    parameter.Set(classification.Id)
                    done += 1
                except Exception as error:
                    results.append(u"FAILED  Id {}: {}".format(item.id, error))
    return done


def apply_pairs(pairs, write_param, write_conn, category_names):
    results = []
    param_done = write_parameter(pairs, category_names, results) \
        if write_param else 0
    conn_done = write_connector(pairs, results) if write_conn else 0
    summary = u"{} fixture(s): parameter set on {}, connector set on {}." \
        .format(len(pairs), param_done, conn_done)
    return summary, results


# =============================================================================
# Revit actions from the floating window
# =============================================================================
class RevitActionHandler(UI.IExternalEventHandler):
    def __init__(self):
        self.queue = []

    def Execute(self, uiapp):
        while self.queue:
            work, on_error = self.queue.pop(0)
            try:
                active = uiapp.ActiveUIDocument
                if active is None or not active.Document.Equals(doc):
                    raise Exception(u"switch back to the model '{}'".format(
                        doc.Title))
                work(active)
            except Exception as error:
                on_error(error)

    def GetName(self):
        return TITLE


def safe(handler):
    def wrapper(self, *args):
        try:
            return handler(self, *args)
        except Exception as error:
            try:
                Mouse.OverrideCursor = None
                self.status(u"Error: {}".format(error))
            except Exception:
                pass
            output.print_md(u"**LC FIX error:** `{}`".format(error))
    wrapper.__name__ = handler.__name__
    return wrapper


XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="LC FIX - Load Classification Fix" Width="1500" Height="900"
        MinWidth="1000" MinHeight="600" WindowStartupLocation="CenterScreen"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B" UseLayoutRounding="True">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="8"/>
      <Setter Property="Padding" Value="12,10"/>
      <Setter Property="Margin" Value="0,0,0,8"/>
    </Style>
    <Style x:Key="Btn" TargetType="Button">
      <Setter Property="Padding" Value="10,4"/>
      <Setter Property="Margin" Value="0,0,6,6"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
    </Style>
    <Style x:Key="Head" TargetType="TextBlock">
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="FontSize" Value="13"/>
      <Setter Property="Margin" Value="0,0,0,6"/>
    </Style>
  </Window.Resources>
  <Grid Margin="12">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <!-- STEP 1 -->
    <Border Grid.Row="0" Style="{StaticResource Card}" Background="#FFFBEB" BorderBrush="#F59E0B">
      <DockPanel>
        <StackPanel DockPanel.Dock="Right" Orientation="Horizontal" VerticalAlignment="Center">
          <TextBlock Text="Standard prefix" VerticalAlignment="Center" Margin="0,0,6,6"/>
          <TextBox x:Name="txtPrefix" Width="110" Padding="4,3" Margin="0,0,6,6"/>
          <Button x:Name="btnPrefix" Style="{StaticResource Btn}" Content="Apply"/>
          <Button x:Name="btnRefresh" Style="{StaticResource Btn}" Content="Re-read model"/>
        </StackPanel>
        <StackPanel>
          <TextBlock Style="{StaticResource Head}" Text="STEP 1 - JAC_EL_Load Classsification as INSTANCE parameter"/>
          <TextBlock x:Name="txtStep1" TextWrapping="Wrap" Margin="0,0,0,6"/>
          <WrapPanel>
            <Button x:Name="btnShowMissing" Style="{StaticResource Btn}" Content="Show family types without it"/>
            <Button x:Name="btnAddParam" Style="{StaticResource Btn}" Background="#FEF3C7" BorderBrush="#F59E0B"
                    FontWeight="SemiBold" Content="Fix parameter: add missing + TYPE to INSTANCE"
                    ToolTip="Adds JAC_EL_Load Classsification as an instance parameter where it is missing and changes it from TYPE to INSTANCE where it is a type parameter - every fixture keeps its current value"/>
            <Button x:Name="btnConvertType" Style="{StaticResource Btn}" Content="Convert TYPE -> INSTANCE"
                    ToolTip="Type project parameter -> instance binding; type family parameter -> instance in the family (family is loaded back). Values may need re-assigning in step 2."/>
          </WrapPanel>
        </StackPanel>
      </DockPanel>
    </Border>

    <!-- Cards + filters -->
    <Border Grid.Row="1" Style="{StaticResource Card}">
      <StackPanel>
        <Border Background="#EEF2FF" CornerRadius="6" Padding="8,6" Margin="0,0,0,6">
          <StackPanel>
            <WrapPanel>
              <TextBlock Text="1  JAC_EL_Load Classsification parameter:" FontWeight="SemiBold"
                         VerticalAlignment="Center" Margin="0,0,8,6"/>
              <WrapPanel x:Name="kindPanel"/>
            </WrapPanel>
            <WrapPanel>
              <TextBlock Text="2  Classification:" FontWeight="SemiBold" VerticalAlignment="Center" Margin="0,0,8,6"/>
              <ComboBox x:Name="cbClassFilter" Width="360" Margin="0,0,8,6"
                        ToolTip="Fixtures whose JAC_EL value, connector or any other classification parameter has this classification"/>
              <TextBlock Foreground="#64748B" VerticalAlignment="Center" Margin="0,0,0,6"
                         Text="(counts follow step 1 and the other filters)"/>
            </WrapPanel>
          </StackPanel>
        </Border>
        <WrapPanel x:Name="cardsPanel" Margin="0,0,0,4"/>
        <WrapPanel>
          <TextBlock Text="Level" VerticalAlignment="Center" Margin="0,0,4,6"/>
          <ComboBox x:Name="cbLevel" Width="130" Margin="0,0,12,6"/>
          <TextBlock Text="Category" VerticalAlignment="Center" Margin="0,0,4,6"/>
          <ComboBox x:Name="cbCategory" Width="150" Margin="0,0,12,6"/>
          <TextBlock Text="Family" VerticalAlignment="Center" Margin="0,0,4,6"/>
          <ComboBox x:Name="cbFamily" Width="230" Margin="0,0,12,6"/>
          <TextBlock Text="Type" VerticalAlignment="Center" Margin="0,0,4,6"/>
          <ComboBox x:Name="cbType" Width="170" Margin="0,0,12,6"/>
          <TextBlock Text="Panel" VerticalAlignment="Center" Margin="0,0,4,6"/>
          <ComboBox x:Name="cbPanel" Width="150" Margin="0,0,12,6"/>
          <TextBlock Text="Status" VerticalAlignment="Center" Margin="0,0,4,6"/>
          <ComboBox x:Name="cbStatus" Width="190" Margin="0,0,12,6"/>
          <TextBlock Text="Has parameter" VerticalAlignment="Center" Margin="0,0,4,6"/>
          <ComboBox x:Name="cbSource" Width="220" Margin="0,0,12,6"
                    ToolTip="Show fixtures that have this classification parameter (any parameter with 'class' in its name)"/>
          <TextBlock Text="Search" VerticalAlignment="Center" Margin="0,0,4,6"/>
          <TextBox x:Name="txtSearch" Width="150" Padding="4,3" Margin="0,0,12,6"
                   ToolTip="Room, mark, id, value..."/>
          <Button x:Name="btnClear" Style="{StaticResource Btn}" Content="Clear filters"/>
        </WrapPanel>
      </StackPanel>
    </Border>

    <TextBlock Grid.Row="2" x:Name="txtCount" Margin="2,0,0,4" Foreground="#475569"/>

    <Grid Grid.Row="3">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="300"/>
      </Grid.ColumnDefinitions>
      <Border Grid.Column="0" Style="{StaticResource Card}" Padding="2" Margin="0,0,8,0">
        <ListView x:Name="list" SelectionMode="Extended" BorderThickness="0"
                  VirtualizingStackPanel.IsVirtualizing="True"
                  VirtualizingStackPanel.VirtualizationMode="Recycling">
          <ListView.View>
            <GridView>
              <GridViewColumn Header="Status" Width="210">
                <GridViewColumn.CellTemplate>
                  <DataTemplate>
                    <TextBlock Text="{Binding status}" Foreground="{Binding color}" FontWeight="SemiBold"/>
                  </DataTemplate>
                </GridViewColumn.CellTemplate>
              </GridViewColumn>
              <GridViewColumn Header="Level" Width="80" DisplayMemberBinding="{Binding level}"/>
              <GridViewColumn Header="Room" Width="150" DisplayMemberBinding="{Binding room}"/>
              <GridViewColumn Header="Category" Width="120" DisplayMemberBinding="{Binding category}"/>
              <GridViewColumn Header="Family" Width="200" DisplayMemberBinding="{Binding family}"/>
              <GridViewColumn Header="Type" Width="120" DisplayMemberBinding="{Binding type_name}"/>
              <GridViewColumn Header="Panel" Width="110" DisplayMemberBinding="{Binding panel}"/>
              <GridViewColumn Header="Ckt" Width="45" DisplayMemberBinding="{Binding circuit}"/>
              <GridViewColumn Header="Param" Width="65" DisplayMemberBinding="{Binding param_kind}"/>
              <GridViewColumn Header="JAC_EL value" Width="140" DisplayMemberBinding="{Binding value}"/>
              <GridViewColumn Header="Connector class" Width="140" DisplayMemberBinding="{Binding connector}"/>
              <GridViewColumn Header="Other classification parameters  (I = instance, T = type)" Width="360" DisplayMemberBinding="{Binding others_text}"/>
              <GridViewColumn Header="Mark" Width="60" DisplayMemberBinding="{Binding mark}"/>
              <GridViewColumn Header="Id" Width="75" DisplayMemberBinding="{Binding id}"/>
            </GridView>
          </ListView.View>
        </ListView>
      </Border>

      <!-- STEP 2 -->
      <Border Grid.Column="1" Style="{StaticResource Card}" Margin="0">
        <ScrollViewer VerticalScrollBarVisibility="Auto">
          <StackPanel>
            <TextBlock Style="{StaticResource Head}" Text="STEP 2 - Assign classification"/>
            <TextBlock Text="Load classification" Margin="0,0,0,3"/>
            <DockPanel Margin="0,0,0,6">
              <Button x:Name="btnNewClass" DockPanel.Dock="Right" Style="{StaticResource Btn}" Margin="6,0,0,0" Content="New..."/>
              <ComboBox x:Name="cbClass"/>
            </DockPanel>
            <CheckBox x:Name="chkParam" IsChecked="True" Margin="0,0,0,4" Content="Write JAC_EL_Load Classsification"/>
            <CheckBox x:Name="chkConn" IsChecked="True" Margin="0,0,0,8" Content="Write connector Load Classification"
                      ToolTip="Families whose connector is not linked yet get an INSTANCE parameter 'Load Classification' and are loaded back"/>
            <Button x:Name="btnAssignSel" Style="{StaticResource Btn}" Background="#1F4E9C" Foreground="White"
                    FontWeight="SemiBold" Content="Assign to selected rows"/>
            <Button x:Name="btnAssignAll" Style="{StaticResource Btn}" Background="#DBEAFE" BorderBrush="#3B82F6"
                    FontWeight="SemiBold" Content="Assign to ALL filtered rows"/>
            <TextBlock Style="{StaticResource Head}" Margin="0,10,0,4" Text="Copy from another parameter"/>
            <TextBlock TextWrapping="Wrap" Foreground="#64748B" Margin="0,0,0,4"
                       Text="Pick the parameter in 'Has parameter' (filters), then:"/>
            <Button x:Name="btnCopyFrom" Style="{StaticResource Btn}" Background="#EDE9FE" BorderBrush="#7C3AED"
                    FontWeight="SemiBold" Content="Copy that parameter  &#8594;  JAC_EL / connector"
                    ToolTip="Filtered rows: its value is written to the ticked targets (JAC_EL parameter / connector). Values that are not a JAC_EL classification are mapped once per value."/>
            <TextBlock Style="{StaticResource Head}" Margin="0,10,0,4" Text="Make them match"/>
            <Button x:Name="btnSyncConn" Style="{StaticResource Btn}" Content="Connector  &#8592;  JAC_EL parameter"
                    ToolTip="Filtered rows: the connector gets the classification named in the fixture's own JAC_EL value (created if missing)"/>
            <Button x:Name="btnSyncParam" Style="{StaticResource Btn}" Content="JAC_EL parameter  &#8592;  connector"
                    ToolTip="Filtered rows: the parameter gets the connector's classification when that one is standard"/>
            <TextBlock Style="{StaticResource Head}" Margin="0,10,0,4" Text="Revit"/>
            <CheckBox x:Name="chkFollow" IsChecked="True" Margin="0,0,0,6" Content="Show in Revit on click"/>
            <Button x:Name="btnSelect" Style="{StaticResource Btn}" Content="Select filtered rows in Revit"/>
            <Button x:Name="btnZoom" Style="{StaticResource Btn}" Content="Zoom to selected rows"/>
            <Button x:Name="btnExcel" Style="{StaticResource Btn}" Background="#E8F5E9" BorderBrush="#16A34A"
                    Content="Export Excel (filtered)..."/>
            <TextBlock Margin="0,10,0,0" TextWrapping="Wrap" Foreground="#64748B"
                       Text="Tip: filter (e.g. Category = Lighting Fixtures, Status = Any problem), pick JAC_EL_Lighting, Assign to ALL filtered rows. Ctrl / Shift + click selects several rows."/>
          </StackPanel>
        </ScrollViewer>
      </Border>
    </Grid>

    <Border Grid.Row="4" Background="#E2E8F0" CornerRadius="5" Padding="8,4" Margin="0,8,0,0">
      <TextBlock x:Name="txtStatus" TextWrapping="Wrap"/>
    </Border>
  </Grid>
</Window>
"""


class FixWindow(forms.WPFWindow):
    def __init__(self, category_names):
        forms.WPFWindow.__init__(self, XAML, literal_string=True)
        self.category_names = category_names
        self.handler = RevitActionHandler()
        self.revit_event = UI.ExternalEvent.Create(self.handler)
        self.filling = False
        self.status_filter = None
        self.kind_filter = None
        self.class_filter = None
        self.class_options = []
        self.items = []
        self.filtered = []
        try:
            area = SystemParameters.WorkArea
            self.Width = min(self.Width, area.Width - 20)
            self.Height = min(self.Height, area.Height - 20)
        except Exception:
            pass
        try:
            from System.Windows.Forms.Integration import ElementHost
            ElementHost.EnableModelessKeyboardInterop(self)
        except Exception:
            pass
        self.txtPrefix.Text = u", ".join(APPROVED_PREFIXES)
        for combo in (self.cbLevel, self.cbCategory, self.cbFamily,
                      self.cbType, self.cbPanel, self.cbStatus,
                      self.cbSource):
            combo.SelectionChanged += self.on_filter
            combo.DropDownClosed += self.on_filter
        self.txtSearch.TextChanged += self.on_filter
        self.btnClear.Click += self.on_clear
        self.btnPrefix.Click += self.on_prefix
        self.btnRefresh.Click += self.on_refresh
        self.btnShowMissing.Click += self.on_show_missing
        self.btnAddParam.Click += self.on_add_param
        self.btnConvertType.Click += self.on_convert_type
        self.btnNewClass.Click += self.on_new_class
        self.btnAssignSel.Click += self.on_assign_selected
        self.btnAssignAll.Click += self.on_assign_all
        self.btnSyncConn.Click += self.on_sync_connector
        self.btnSyncParam.Click += self.on_sync_parameter
        self.btnCopyFrom.Click += self.on_copy_from
        self.cbClassFilter.SelectionChanged += self.on_class_filter
        self.cbClassFilter.DropDownClosed += self.on_class_filter
        self.btnSelect.Click += self.on_select
        self.btnZoom.Click += self.on_zoom
        self.btnExcel.Click += self.on_excel
        self.list.SelectionChanged += self.on_list_select
        self.list.MouseDoubleClick += self.on_zoom

    # ---- data ---------------------------------------------------------------
    def load(self, items, message=u""):
        self.items = items
        self.fill_classes()
        self.fill_filters()
        self.refresh()
        self.status(message or u"{} fixture(s) read.".format(len(items)))

    def fill_classes(self, select=None):
        current = select or self.cbClass.SelectedItem
        self.classes = project_classifications()
        self.cbClass.Items.Clear()
        for name, _id in self.classes:
            self.cbClass.Items.Add(name)
        names = [n for n, _i in self.classes]
        if current in names:
            self.cbClass.SelectedIndex = names.index(current)
        elif names:
            self.cbClass.SelectedIndex = 0

    def status(self, text):
        self.txtStatus.Text = text

    def run_in_revit(self, work, busy):
        self.handler.queue.append((work, self.on_revit_error))
        self.status(busy + u"  (runs when Revit is idle - finish any command "
                           u"you are in)")
        self.revit_event.Raise()

    def on_revit_error(self, error):
        Mouse.OverrideCursor = None
        self.status(u"Revit action failed: {}".format(error))
        output.print_md(u"**LC FIX - Revit action failed:** `{}`".format(error))

    # ---- filters -------------------------------------------------------------
    @staticmethod
    def set_items(combo, values, keep=True):
        current = combo.SelectedItem if keep else None
        combo.Items.Clear()
        for value in values:
            combo.Items.Add(value)
        if current is not None and current in values:
            combo.SelectedIndex = list(values).index(current)
        else:
            combo.SelectedIndex = 0

    def fill_filters(self):
        self.filling = True
        try:
            levels = sorted(set(i.level for i in self.items),
                            key=level_sort_key)
            self.set_items(self.cbLevel, [ALL] + levels)
            self.set_items(self.cbCategory, [ALL] + sorted(
                set(i.category for i in self.items), key=natural_key))
            self.set_items(self.cbPanel, [ALL] + sorted(
                set(i.panel for i in self.items), key=natural_key))
            self.set_items(self.cbStatus, [ALL, ANY_PROBLEM] +
                           list(STATUS_ORDER))
            names = set()
            for item in self.items:
                names.update(item.other_names)
            self.set_items(self.cbSource, [ALL, NO_SOURCE] +
                           sorted(names, key=natural_key))
            self.fill_family_type()
        finally:
            self.filling = False

    def fill_family_type(self):
        category = self.cbCategory.SelectedItem
        pool = [i for i in self.items
                if category in (None, ALL) or i.category == category]
        self.set_items(self.cbFamily, [ALL] + sorted(
            set(i.family for i in pool), key=natural_key))
        family = self.cbFamily.SelectedItem
        self.set_items(self.cbType, [ALL] + sorted(
            set(i.type_name for i in pool
                if family in (None, ALL) or i.family == family),
            key=natural_key))

    def passes(self, item, values):
        level, category, family, type_name, panel, status, source, \
            search = values
        if self.kind_filter is not None and \
                item.param_kind != self.kind_filter:
            return False
        if self.class_filter is not None and \
                self.class_filter not in item.class_values:
            return False
        if source == NO_SOURCE and item.others:
            return False
        if source not in (None, ALL, NO_SOURCE) and \
                source not in item.other_names:
            return False
        if level not in (None, ALL) and item.level != level:
            return False
        if category not in (None, ALL) and item.category != category:
            return False
        if family not in (None, ALL) and item.family != family:
            return False
        if type_name not in (None, ALL) and item.type_name != type_name:
            return False
        if panel not in (None, ALL) and item.panel != panel:
            return False
        if status == ANY_PROBLEM and not item.problem:
            return False
        if status not in (None, ALL, ANY_PROBLEM) and \
                status not in item.issues:
            return False
        if search:
            text = u" ".join([item.room, item.mark, str(item.id), item.value,
                              item.connector, item.family, item.type_name,
                              item.circuit, item.others_text]).lower()
            if search not in text:
                return False
        return True

    @safe
    def on_filter(self, sender, args):
        if self.filling:
            return
        if sender in (self.cbCategory, self.cbFamily) and \
                sender.SelectedIndex >= 0:
            self.filling = True
            try:
                if sender is self.cbCategory:
                    self.fill_family_type()
                else:
                    family = self.cbFamily.SelectedItem
                    category = self.cbCategory.SelectedItem
                    self.set_items(self.cbType, [ALL] + sorted(
                        set(i.type_name for i in self.items
                            if (category in (None, ALL)
                                or i.category == category)
                            and (family in (None, ALL)
                                 or i.family == family)),
                        key=natural_key))
            finally:
                self.filling = False
        self.refresh()

    def refresh(self):
        Mouse.OverrideCursor = Cursors.Wait
        try:
            values = (self.cbLevel.SelectedItem, self.cbCategory.SelectedItem,
                      self.cbFamily.SelectedItem, self.cbType.SelectedItem,
                      self.cbPanel.SelectedItem, self.cbStatus.SelectedItem,
                      self.cbSource.SelectedItem,
                      (self.txtSearch.Text or u"").strip().lower())
            self.filtered = [i for i in self.items if self.passes(i, values)]
            shown = self.filtered[:ROW_LIMIT]
            self.list.ItemsSource = List[object](shown)
            self.txtCount.Text = (
                u"{} fixture(s) match the filters{}  -  {} problem(s).".format(
                    len(self.filtered),
                    u" (first {} listed - actions use all)".format(ROW_LIMIT)
                    if len(self.filtered) > ROW_LIMIT else u"",
                    sum(1 for i in self.filtered if i.problem)))
            self.fill_cards()
            self.fill_kind_and_class(values)
            self.fill_step1()
        finally:
            Mouse.OverrideCursor = None

    def fill_kind_and_class(self, values):
        # Counts for step 1 ignore the step-1 / step-2 choices themselves.
        kind, chosen = self.kind_filter, self.class_filter
        self.kind_filter = None
        self.class_filter = None
        pool = [i for i in self.items if self.passes(i, values)]
        self.kind_filter, self.class_filter = kind, chosen
        self.kindPanel.Children.Clear()
        for key, label in KINDS:
            count = len(pool) if key is None else sum(
                1 for i in pool if i.param_kind == key)
            button = Button()
            button.Margin = Thickness(0, 0, 6, 6)
            button.Padding = Thickness(10, 3, 10, 3)
            selected = key == self.kind_filter
            button.Background = brush("#1F4E9C" if selected else "#FFFFFF")
            button.Foreground = brush("#FFFFFF" if selected else "#1E293B")
            button.BorderBrush = brush("#1F4E9C")
            button.Content = u"{}   {}".format(label, count)
            button.Tag = key
            button.Click += self.on_kind
            self.kindPanel.Children.Add(button)
        # Step 2: classifications within the step-1 choice.
        pool = [i for i in pool
                if kind is None or i.param_kind == kind]
        counts = {}
        for item in pool:
            for value in item.class_values:
                counts[value] = counts.get(value, 0) + 1
        ordered = sorted(counts, key=lambda v: (
            v != NONE_CLASS, not is_approved_class(v), natural_key(v)))
        self.filling = True
        try:
            self.cbClassFilter.Items.Clear()
            self.class_options = [None] + ordered
            self.cbClassFilter.Items.Add(u"(all classifications)   {}".format(
                len(pool)))
            for value in ordered:
                tag = u"" if value == NONE_CLASS or is_approved_class(value) \
                    else u"   [not {}]".format(approved_label())
                self.cbClassFilter.Items.Add(u"{}   ({}){}".format(
                    value, counts[value], tag))
            if chosen in self.class_options:
                self.cbClassFilter.SelectedIndex = \
                    self.class_options.index(chosen)
            else:
                self.cbClassFilter.SelectedIndex = 0
        finally:
            self.filling = False

    @safe
    def on_kind(self, sender, args):
        self.kind_filter = sender.Tag
        self.class_filter = None
        self.refresh()

    @safe
    def on_class_filter(self, sender, args):
        if self.filling:
            return
        index = self.cbClassFilter.SelectedIndex
        if index < 0 or index >= len(self.class_options):
            return
        value = self.class_options[index]
        if value == self.class_filter:
            return
        self.class_filter = value
        self.refresh()

    def fill_cards(self):
        self.cardsPanel.Children.Clear()
        counts = {}
        for item in self.items:
            for issue in item.issues:
                counts[issue] = counts.get(issue, 0) + 1
        entries = [(ALL, len(self.items), "#334155"),
                   (ANY_PROBLEM, sum(1 for i in self.items if i.problem),
                    "#B91C1C")]
        entries += [(s, counts.get(s, 0), STATUS_COLOR[s])
                    for s in STATUS_ORDER]
        for label, count, color in entries:
            button = Button()
            button.Margin = Thickness(0, 0, 8, 6)
            button.Padding = Thickness(10, 4, 10, 4)
            button.Background = brush("#FFFFFF")
            button.BorderBrush = brush(color)
            block = TextBlock()
            block.Text = u"{}   {}".format(
                u"All fixtures" if label == ALL else label, count)
            block.Foreground = brush(color)
            block.FontWeight = System.Windows.FontWeights.SemiBold
            button.Content = block
            if self.cbStatus.SelectedItem == label:
                button.Background = brush("#EEF2FF")
                button.BorderThickness = Thickness(2)
            button.Tag = label
            button.Click += self.on_card
            self.cardsPanel.Children.Add(button)

    @safe
    def on_card(self, sender, args):
        label = sender.Tag
        values = list(self.cbStatus.Items)
        if label in values:
            self.cbStatus.SelectedIndex = values.index(label)

    def fill_step1(self):
        missing = {}
        typed = {}
        for item in self.items:
            if item.param_kind == u"Missing":
                missing.setdefault(item.type_label, 0)
                missing[item.type_label] += 1
            elif item.param_kind == u"Type":
                typed.setdefault(item.type_label, 0)
                typed[item.type_label] += 1
        if not missing and not typed:
            self.txtStep1.Text = (u"Every family type has '{}' as an INSTANCE "
                                  u"parameter - go to step 2.".format(
                                      JAC_PARAM_NAME))
            self.txtStep1.Foreground = brush("#15803D")
        else:
            self.txtStep1.Text = (
                u"{} family type(s) ({} fixtures) do NOT have the parameter;  "
                u"{} family type(s) ({} fixtures) have it as a TYPE "
                u"parameter.".format(len(missing), sum(missing.values()),
                                     len(typed), sum(typed.values())))
            self.txtStep1.Foreground = brush("#B91C1C")

    @safe
    def on_clear(self, sender, args):
        self.filling = True
        try:
            for combo in (self.cbLevel, self.cbCategory, self.cbPanel,
                          self.cbStatus, self.cbSource):
                combo.SelectedIndex = 0
            self.txtSearch.Text = u""
            self.kind_filter = None
            self.class_filter = None
            self.fill_family_type()
        finally:
            self.filling = False
        self.refresh()

    @safe
    def on_prefix(self, sender, args):
        text = self.txtPrefix.Text or u""
        del APPROVED_PREFIXES[:]
        APPROVED_PREFIXES.extend(p.strip() for p in re.split(u"[,;]", text)
                                 if p.strip())
        for item in self.items:
            item.read()
        self.fill_classes()
        self.refresh()
        self.status(u"Standard prefix: {}".format(approved_label()))

    @safe
    def on_refresh(self, sender, args):
        def work(active_uidoc):
            del _LEVELS[:]
            _TYPE_PARAMS.clear()
            self.load(collect_items(self.category_names),
                      u"Model re-read at {}.".format(
                          datetime.datetime.now().strftime("%H:%M")))
        self.run_in_revit(work, u"Re-reading the model...")

    # ---- STEP 1 ---------------------------------------------------------------
    @safe
    def on_show_missing(self, sender, args):
        values = list(self.cbStatus.Items)
        self.cbStatus.SelectedIndex = values.index(S_MISSING)
        if not self.filtered:
            self.cbStatus.SelectedIndex = values.index(S_TYPE)
        types = {}
        for item in self.items:
            if item.param_kind != u"Instance":
                key = (item.category, item.type_label, item.param_kind)
                types[key] = types.get(key, 0) + 1
        output.print_md(u"## Family types without '{}' as instance "
                        u"parameter".format(JAC_PARAM_NAME))
        output.print_table(
            [[c, t, k, n] for (c, t, k), n in sorted(
                types.items(), key=lambda p: (p[0][0], natural_key(p[0][1])))],
            columns=[u"Category", u"Family : Type", u"Parameter", u"Fixtures"])

    def finish(self, title, summary, results, items=None):
        _TYPE_PARAMS.clear()
        output.print_md(u"## LC FIX - {}".format(title))
        output.print_md(summary)
        for line in results:
            output.print_md(u"- `{}`".format(line))
        for item in (items if items is not None else self.items):
            try:
                item.read()
            except Exception:
                pass
        self.refresh()
        failed = sum(1 for line in results if line.startswith(u"FAILED"))
        self.status(summary + (u"  {} failed - see the output window."
                               .format(failed) if failed else u""))

    @safe
    def on_add_param(self, sender, args):
        typed = [i for i in self.items if i.param_kind == u"Type"]
        if not forms.alert(
                u"STEP 1:\n\n- add '{}' as an INSTANCE parameter (group "
                u"Electrical) to: {}\n- change it from TYPE to INSTANCE "
                u"where it is a type parameter ({} fixture(s); families are "
                u"opened and loaded back)\n\nEvery fixture keeps the value "
                u"it has now. Continue?".format(
                    JAC_PARAM_NAME, u", ".join(self.category_names),
                    len(typed)),
                title=TITLE, yes=True, no=True):
            return
        snapshot = [(i.element.Id, i.value) for i in typed if i.value]

        def work(active_uidoc):
            results = []
            with revit.Transaction(u"LC FIX - add JAC_EL parameter"):
                ensure_instance_parameter(self.category_names, results)
            for item in typed:
                item.read()
            still = [i for i in typed if i.param_kind == u"Type"]
            if still:
                convert_type_parameters(still, self.category_names, results)
            restore_values(snapshot, results)
            self.finish(u"Step 1 - parameter as INSTANCE",
                        u"Parameter step done.", results)
        self.run_in_revit(work, u"Making the parameter INSTANCE...")

    @safe
    def on_convert_type(self, sender, args):
        typed = [i for i in self.items if i.param_kind == u"Type"]
        if not typed:
            self.status(u"No fixture has the parameter as TYPE.")
            return
        families = set(i.family for i in typed)
        if not forms.alert(
                u"Convert '{}' from TYPE to INSTANCE for {} fixture(s) in {} "
                u"family(ies)?\n\nFamilies are opened, changed and loaded "
                u"back. Existing values may be reset - fill them in step 2."
                .format(JAC_PARAM_NAME, len(typed), len(families)),
                title=TITLE, yes=True, no=True):
            return

        def work(active_uidoc):
            results = []
            convert_type_parameters(typed, self.category_names, results)
            self.finish(u"Step 1 - TYPE -> INSTANCE", u"Conversion done.",
                        results)
        self.run_in_revit(work, u"Converting TYPE -> INSTANCE...")

    # ---- STEP 2 ---------------------------------------------------------------
    @safe
    def on_new_class(self, sender, args):
        name = forms.ask_for_string(
            default=u"{}_".format(APPROVED_PREFIXES[0]) if APPROVED_PREFIXES
            else u"", prompt=u"Name of the new load classification:",
            title=TITLE)
        if not name or not name.strip():
            return
        name = name.strip()

        def work(active_uidoc):
            results = []
            get_or_create_classifications([name], results)
            self.fill_classes(select=find_classification(name).Name)
            self.status(results[0] if results else
                        u"'{}' already exists - selected.".format(name))
        self.run_in_revit(work, u"Creating the classification...")

    def chosen_class(self):
        index = self.cbClass.SelectedIndex
        if index < 0 or index >= len(self.classes):
            return None
        return self.classes[index]

    def assign(self, items, label):
        chosen = self.chosen_class()
        if chosen is None:
            self.status(u"Pick a load classification first (New... creates "
                        u"one).")
            return
        if not items:
            self.status(u"No rows to assign to.")
            return
        write_param = self.chkParam.IsChecked == True
        write_conn = self.chkConn.IsChecked == True
        if not write_param and not write_conn:
            self.status(u"Tick the parameter and / or the connector.")
            return
        name, class_id = chosen
        what = u" + ".join(
            ([u"parameter"] if write_param else []) +
            ([u"connector"] if write_conn else []))
        if not is_approved_class(name) and not forms.alert(
                u"'{}' is not {} - assign it anyway?".format(
                    name, approved_label()), title=TITLE, yes=True, no=True):
            return
        if not forms.alert(
                u"Assign '{}' to {} {} ({})?".format(name, len(items), label,
                                                     what),
                title=TITLE, yes=True, no=True):
            return

        def work(active_uidoc):
            classification = doc.GetElement(class_id)
            summary, results = apply_pairs(
                [(item, classification) for item in items], write_param,
                write_conn, self.category_names)
            self.finish(u"Assign '{}'".format(name), summary, results, items)
        self.run_in_revit(work, u"Assigning '{}'...".format(name))

    @safe
    def on_assign_selected(self, sender, args):
        self.assign(list(self.list.SelectedItems), u"selected fixture(s)")

    @safe
    def on_assign_all(self, sender, args):
        self.assign(list(self.filtered), u"filtered fixture(s)")

    @safe
    def on_copy_from(self, sender, args):
        source = self.cbSource.SelectedItem
        if source in (None, ALL, NO_SOURCE):
            self.status(u"First pick the parameter to copy from in 'Has "
                        u"parameter'.")
            return
        write_param = self.chkParam.IsChecked == True
        write_conn = self.chkConn.IsChecked == True
        if not write_param and not write_conn:
            self.status(u"Tick the JAC_EL parameter and / or the connector.")
            return
        rows = [i for i in self.filtered if i.other_value(source)]
        if not rows:
            self.status(u"No filtered fixture has a value in '{}'.".format(
                source))
            return
        # One decision per distinct value.
        names = [n for n, _i in self.classes]
        lookup = dict((n.lower(), n) for n in names)
        mapping = {}
        create = []
        values = sorted(set(i.other_value(source) for i in rows),
                        key=natural_key)
        for value in values:
            known = lookup.get(value.strip().lower())
            if known and is_approved_class(known):
                mapping[value] = known
                continue
            count = sum(1 for i in rows if i.other_value(source) == value)
            use_as_is = u"= create / use '{}' as it is".format(value)
            skip = u"(skip these fixtures)"
            options = [n for n in names if is_approved_class(n)] + \
                [use_as_is, skip] + \
                [n for n in names if not is_approved_class(n)]
            choice = forms.SelectFromList.show(
                options, title=u"'{}' = '{}' on {} fixture(s) - which "
                u"classification?".format(source, value, count),
                button_name=u"Use", multiselect=False, width=620,
                height=480)
            if choice is None:
                return
            if choice == skip:
                continue
            if choice == use_as_is:
                mapping[value] = value.strip()
                create.append(value.strip())
            else:
                mapping[value] = choice
        rows = [i for i in rows if i.other_value(source) in mapping]
        if not rows:
            self.status(u"Nothing to copy.")
            return
        what = u" + ".join(([u"JAC_EL parameter"] if write_param else []) +
                           ([u"connector"] if write_conn else []))
        summary_lines = u"\n".join(
            u"  {}  ->  {}".format(v, mapping[v]) for v in values
            if v in mapping)
        if not forms.alert(u"Copy '{}' to {} for {} fixture(s)?\n\n{}".format(
                source, what, len(rows), summary_lines),
                title=TITLE, yes=True, no=True):
            return

        def work(active_uidoc):
            results = []
            classes = get_or_create_classifications(
                list(set(mapping.values())), results)
            pairs = [(i, classes[mapping[i.other_value(source)].lower()])
                     for i in rows]
            summary, more = apply_pairs(pairs, write_param, write_conn,
                                        self.category_names)
            self.fill_classes()
            self.finish(u"Copy '{}'".format(source), summary,
                        results + more, rows)
        self.run_in_revit(work, u"Copying '{}'...".format(source))

    @safe
    def on_sync_connector(self, sender, args):
        rows = [i for i in self.filtered
                if i.has_connector and i.value and is_approved_class(i.value)
                and [n.lower() for n in i.connector_names] != [i.value.lower()]]
        if not rows:
            self.status(u"No filtered fixture has a standard JAC_EL value that "
                        u"differs from its connector.")
            return
        if not forms.alert(u"Set the connector classification of {} "
                           u"fixture(s) to their own JAC_EL value?".format(
                               len(rows)), title=TITLE, yes=True, no=True):
            return

        def work(active_uidoc):
            results = []
            classes = get_or_create_classifications(
                [i.value for i in rows], results)
            pairs = [(i, classes[i.value.lower()]) for i in rows]
            summary, more = apply_pairs(pairs, False, True,
                                        self.category_names)
            self.finish(u"Connector <- parameter", summary, results + more,
                        rows)
        self.run_in_revit(work, u"Setting connectors from the parameter...")

    @safe
    def on_sync_parameter(self, sender, args):
        rows = [i for i in self.filtered
                if len(i.connector_names) == 1
                and is_approved_class(i.connector_names[0])
                and i.value.lower() != i.connector_names[0].lower()]
        if not rows:
            self.status(u"No filtered fixture has a standard connector "
                        u"classification that differs from its parameter.")
            return
        if not forms.alert(u"Fill '{}' of {} fixture(s) from their connector "
                           u"classification?".format(JAC_PARAM_NAME,
                                                     len(rows)),
                           title=TITLE, yes=True, no=True):
            return

        def work(active_uidoc):
            pairs = [(i, find_classification(i.connector_names[0]))
                     for i in rows]
            pairs = [p for p in pairs if p[1] is not None]
            summary, results = apply_pairs(pairs, True, False,
                                           self.category_names)
            self.finish(u"Parameter <- connector", summary, results, rows)
        self.run_in_revit(work, u"Filling the parameter from connectors...")

    # ---- Revit ---------------------------------------------------------------
    def zoom_ids(self, ids):
        ids = list(ids)
        if not ids:
            return

        def work(active_uidoc):
            collection = List[DB.ElementId](ids)
            active_uidoc.Selection.SetElementIds(collection)
            active_uidoc.ShowElements(collection)
            self.status(u"{} fixture(s) selected and shown in Revit.".format(
                len(ids)))
        self.run_in_revit(work, u"Showing in Revit...")

    @safe
    def on_list_select(self, sender, args):
        rows = list(self.list.SelectedItems)
        if len(rows) == 1 and self.chkFollow.IsChecked == True:
            self.zoom_ids([rows[0].element.Id])
        elif rows:
            self.status(u"{} row(s) selected.".format(len(rows)))

    @safe
    def on_zoom(self, sender, args):
        self.zoom_ids([i.element.Id for i in self.list.SelectedItems])

    @safe
    def on_select(self, sender, args):
        ids = [i.element.Id for i in self.filtered]
        if not ids:
            return

        def work(active_uidoc):
            active_uidoc.Selection.SetElementIds(List[DB.ElementId](ids))
            self.status(u"{} fixture(s) selected in Revit.".format(len(ids)))
        self.run_in_revit(work, u"Selecting...")

    @safe
    def on_excel(self, sender, args):
        if not self.filtered:
            self.status(u"Nothing to export.")
            return
        path = forms.save_file(file_ext="xlsx", default_name=u"LC fix {}"
                               .format(datetime.datetime.now().strftime(
                                   "%Y-%m-%d %H%M")))
        if not path:
            return
        columns = [u"Status", u"Level", u"Room", u"Category", u"Family",
                   u"Type", u"Panel", u"Circuit", u"Parameter",
                   u"JAC_EL value", u"Connector class", u"Mark", u"Id",
                   u"Other classification parameters"]
        rows = [[i.status, i.level, i.room, i.category, i.family,
                 i.type_name, i.panel, i.circuit, i.param_kind, i.value,
                 i.connector, i.mark, i.id, i.others_text]
                for i in self.filtered]
        types = {}
        for item in self.filtered:
            key = (item.category, item.family, item.type_name,
                   item.param_kind)
            entry = types.setdefault(key, [0, 0, set()])
            entry[0] += 1
            entry[1] += 1 if item.problem else 0
            entry[2].add(item.value or u"<empty>")
        type_rows = [[c, f, t, k, n, p, u", ".join(sorted(v))]
                     for (c, f, t, k), (n, p, v) in sorted(types.items())]
        write_xlsx(path, [
            (u"Fixtures", columns, rows,
             [26, 10, 24, 18, 32, 20, 16, 8, 10, 22, 22, 10, 10, 60], 0),
            (u"By family type", [u"Category", u"Family", u"Type",
                                 u"Parameter", u"Fixtures", u"Problems",
                                 u"JAC_EL values"], type_rows,
             [18, 32, 20, 10, 10, 10, 40], None)])
        self.status(u"Excel written: {}".format(path))
        try:
            System.Diagnostics.Process.Start(path)
        except Exception:
            pass


# =============================================================================
# Main
# =============================================================================
class CategoryItem(forms.TemplateListItem):
    @property
    def name(self):
        return self.item[0]


def main():
    picked = forms.SelectFromList.show(
        [CategoryItem(entry, checked=entry[2]) for entry in CATEGORIES],
        title=u"LC FIX - categories to check", button_name=u"Check",
        multiselect=True, width=460, height=380)
    if not picked:
        script.exit()
    prefix = forms.ask_for_string(
        default=u", ".join(APPROVED_PREFIXES),
        prompt=u"Standard load classification prefix(es), comma separated:",
        title=TITLE)
    if prefix is not None:
        del APPROVED_PREFIXES[:]
        APPROVED_PREFIXES.extend(p.strip() for p in re.split(u"[,;]", prefix)
                                 if p.strip())
    names = expand_categories([entry[1] for entry in picked])
    items = collect_items(names)
    if not items:
        forms.alert(u"No fixtures found in the chosen categories.",
                    title=TITLE)
        return
    window = FixWindow(names)
    window.load(items)
    window.Show()


main()

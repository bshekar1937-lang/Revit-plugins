# -*- coding: utf-8 -*-
"""LC FIX - JAC_EL Load Classification fixer (pyRevit, Revit 2022-2026).

JAC_EL LEVEL - one value per family TYPE (default) or per INSTANCE: chosen
in step 1 (simple screen) or card 1 (Advanced window), remembered. TYPE:
every fixture of a family type has the same classification (e.g. all
lighting fixtures of a type), so JAC_EL is a TYPE parameter - in the
project and inside the families - and it drives the connector as TYPE.
'Add parameter' / 'Fix parameter' turns INSTANCE into TYPE: each family
type gets the value most of its fixtures had (types with mixed values are
listed in the output window). INSTANCE: each fixture its own value (as
before).

Very simple, in three steps:

  START  Pick the fixture categories. If the parameter
         'JAC_EL_Load Classification' is missing on some fixtures or is a
         TYPE parameter, the tool offers to fix it first: it is added as an
         INSTANCE parameter (group Electrical) and type parameters are made
         instance - every fixture keeps the value it had.
  1      Left list: every value now in the parameter, with counts
         (<empty> and non-JAC_EL values in red, JAC_EL values in green).
         Click one.
  2      The fixtures with that value are listed (Category / Level /
         Family / Type / search filters). Click a row to tick it,
         SHIFT+click to tick a range, right-click a row to tick or show all
         fixtures of the same family type / family.
  CIRCUIT  "Circuit" mode lists the fixtures that are on no circuit
         (<no circuit>). Tick them, pick the panel and a new / existing
         circuit, preview and apply. Fixtures already on a circuit are
         never moved.
  3      Pick the JAC_EL classification and "Apply to ALL listed" (or to
         the selected rows). "Also set the Revit connector" writes the same
         classification to the power connector THROUGH JAC_EL: the family
         parameter that drives the connector (e.g. 'Load Classification')
         becomes JAC_EL [INSTANCE], so JAC_EL and the connector always show
         the same value. "Fill from other parameter..." copies values from
         another classification parameter.

FIXTURE PANEL (right side of the Advanced window): click a row and the
fixture is shown in 3D (turn / tilt / view presets, visual style, detail
level, building on / off, open the same 3D view in Revit). It can be
rotated or flipped in the model, and ALL its instance and type properties
are listed: pick one, type the new value, Set (this fixture) or Set on
ticked.

TYPE OR INSTANCE? (Advanced window): opens each family read-only and shows
which family parameter drives the power connector - the classification and
apparent load the PANEL uses - and whether it is a TYPE or an INSTANCE
parameter (or fixed in the family).

FAMILIES WITH / WITHOUT JAC_EL (Advanced window): opens each family read
only and splits them: families WITHOUT the JAC_EL parameter inside (the
fixtures have no JAC_EL at all, or only from the project parameter),
families with JAC_EL as TYPE, families with JAC_EL [INSTANCE]. Every family
is listed under its group - click it to list its fixtures. Excel adds a
'Families' sheet (one row per family).

JAC_EL DRIVES THE CONNECTOR (Advanced window, top card, button "Make
JAC_EL drive the connector..."): in every family of the ticked / listed
fixtures the power connector's Load Classification is linked to the JAC_EL
family parameter at the chosen level (TYPE or INSTANCE):
  RENAME   the connector uses another parameter (e.g. 'Load Classification'
           [TYPE]) and the family has no JAC_EL: that parameter becomes
           JAC_EL (INSTANCE) - the old name disappears;
  LINK     the family already has JAC_EL: the connector is linked to it
           (the old parameter stays, unlinked);
  ADD      the connector has a fixed value: JAC_EL is added and linked;
  MAKE TYPE / MAKE INSTANCE   JAC_EL drives the connector but as the
           other kind.
Values: each fixture keeps its JAC_EL value and the connector takes it; an
empty JAC_EL gets the connector's current value. The plan is shown first
(families can be unticked); families that cannot be linked (nested
connector, in-place, formula...) are only filled where JAC_EL is empty.
Old Load Classification parameters that nothing uses any more after the
change (not shared, no formula, nothing linked) are removed from the family.
The same is done by "also the Revit connector" (Apply) and by the fixture
panel button "Make JAC_EL drive this family's connector...".

The window floats: Revit keeps working while it is open.

INSTALL:  <extension>.extension/<tab>.tab/<panel>.panel/LC FIX.pushbutton/
              script.py     (this file)
              bundle.yaml   (engine: persistent: true)
Restart Revit after copying.
"""
__title__ = "LC FIX"
LC_FIX_VERSION = u"v28 (2026-12-11)"
__author__ = "JRTools"
__persistentengine__ = True

import codecs
import datetime
import math
import re

from Autodesk.Revit import DB, UI
from Autodesk.Revit.DB.Electrical import (
    ElectricalLoadClassification, ElectricalSystem, ElectricalSystemType
)
from pyrevit import forms, revit, script

from System.Collections.Generic import List
import clr
import System
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
clr.AddReference("WindowsFormsIntegration")
from System.Windows import (  # noqa: E402
    RoutedEventHandler, SystemParameters, Thickness
)
from System.Windows.Controls import (  # noqa: E402
    ContextMenu, GridViewColumnHeader, MenuItem, Separator, TextBlock,
    TextBox, TextChangedEventHandler
)
from System.Windows.Controls.Primitives import ButtonBase  # noqa: E402
from System.Windows.Documents import LineBreak, Run  # noqa: E402
from System.Windows.Input import Keyboard, ModifierKeys, Mouse  # noqa: E402
from System.Windows.Media import BrushConverter  # noqa: E402

try:
    basestring
except NameError:          # (only for checkers outside Revit)
    basestring = str

doc = revit.doc
uidoc = revit.uidoc
output = script.get_output()

TITLE = u"Load Classification Fix"
JAC_PARAM_NAME = u"JAC_EL_Load Classification"   # name of the parameter
# (an existing "JAC_EL_Load Class..." parameter of any spelling is used as is)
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
S_INST = u"PARAMETER IS INSTANCE"
S_EMPTY = u"NO CLASSIFICATION"
S_NONSTD = u"NOT JAC_EL"
S_MISMATCH = u"CONNECTOR <> PARAMETER"
S_OK = u"OK"
STATUS_ORDER = (S_MISSING, S_TYPE, S_INST, S_EMPTY, S_NONSTD, S_MISMATCH,
                S_OK)
STATUS_COLOR = {S_MISSING: "#B91C1C", S_TYPE: "#C2410C", S_INST: "#C2410C",
                S_EMPTY: "#B91C1C", S_NONSTD: "#7C3AED", S_MISMATCH: "#0369A1",
                S_OK: "#15803D"}
ANY_PROBLEM = u"Any problem"
MAX_CHARS = 60

# JAC_EL level: one value per family TYPE (default - e.g. every lighting
# fixture of a type has the same classification) or per fixture (INSTANCE).
LEVEL_TYPE = u"Type"
LEVEL_INSTANCE = u"Instance"
_LEVEL = [LEVEL_TYPE]


def jac_level():
    """u'Type' or u'Instance': the kind JAC_EL should have."""
    return _LEVEL[0]


def type_level():
    return _LEVEL[0] == LEVEL_TYPE


def wrong_kind():
    return LEVEL_INSTANCE if type_level() else LEVEL_TYPE


def level_word(kind=None):
    """'TYPE' / 'INSTANCE'."""
    return (kind or _LEVEL[0]).upper()


def load_level():
    try:
        value = script.get_config().get_option("jac_level", LEVEL_TYPE)
    except Exception:
        value = LEVEL_TYPE
    _LEVEL[0] = LEVEL_INSTANCE if value == LEVEL_INSTANCE else LEVEL_TYPE


def save_level(level):
    _LEVEL[0] = LEVEL_INSTANCE if level == LEVEL_INSTANCE else LEVEL_TYPE
    try:
        config = script.get_config()
        config.jac_level = _LEVEL[0]
        script.save_config()
    except Exception:
        pass


load_level()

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


def format_va(value):
    if value is None:
        return "?"
    if value >= 1000.0:
        return "{:,.2f} kVA".format(value / 1000.0)
    return "{:,.0f} VA".format(value)


def va_to_internal(value):
    try:
        return DB.UnitUtils.ConvertToInternalUnits(
            value, DB.UnitTypeId.VoltAmperes)
    except Exception:
        return DB.UnitUtils.ConvertToInternalUnits(
            value, DB.DisplayUnitType.DUT_VOLT_AMPERES)


# =============================================================================
# Reading fixtures
# =============================================================================
class _WarningSwallower(DB.IFailuresPreprocessor):
    """Deletes warnings so Revit does not cancel the change because of
    them (errors are kept and reported)."""

    def PreprocessFailures(self, accessor):
        for message in list(accessor.GetFailureMessages()):
            try:
                if message.GetSeverity() == DB.FailureSeverity.Warning:
                    accessor.DeleteWarning(message)
            except Exception:
                pass
        return DB.FailureProcessingResult.Continue


class Txn(object):
    """with Txn(name): ...  - like revit.Transaction, but warnings do not
    roll the change back and a roll-back raises a clear error."""

    def __init__(self, name):
        self.transaction = DB.Transaction(doc, name)

    def __enter__(self):
        self.transaction.Start()
        options = self.transaction.GetFailureHandlingOptions()
        options.SetFailuresPreprocessor(_WarningSwallower())
        options.SetClearAfterRollback(True)
        self.transaction.SetFailureHandlingOptions(options)
        return self.transaction

    def __exit__(self, kind, value, trace):
        if kind is not None:
            if self.transaction.HasStarted() and \
                    not self.transaction.HasEnded():
                self.transaction.RollBack()
            return False
        status = self.transaction.Commit()
        if status != DB.TransactionStatus.Committed:
            raise Exception(u"Revit did not accept the change ({}) - often "
                            u"elements borrowed by another user or an error "
                            u"in the model; nothing was changed".format(status))
        return False


def editable_reason(element):
    """None when the element can be changed, else why not."""
    try:
        if doc.IsWorkshared:
            status = DB.WorksharingUtils.GetCheckoutStatus(doc, element.Id)
            if status == DB.CheckoutStatus.OwnedByOtherUser:
                owner = DB.WorksharingUtils.GetWorksharingTooltipInfo(
                    doc, element.Id).Owner
                return u"borrowed by {} - ask them to sync / relinquish" \
                    .format(owner)
            update = DB.WorksharingUtils.GetModelUpdatesStatus(
                doc, element.Id)
            if update == DB.ModelUpdatesStatus.UpdatedInCentral:
                return u"changed in central - Reload Latest first"
    except Exception:
        pass
    return None


def set_checked(parameter, value):
    """Parameter.Set that raises when Revit refuses the value."""
    if not parameter.Set(value):
        raise Exception(u"Revit refused the value for '{}'".format(
            parameter.Definition.Name))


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


def connector_load(element):
    """(apparent load in VA or None, per-phase connector?)"""
    total = None
    unbalanced = False
    unbalanced_type = getattr(ElectricalSystemType, "PowerUnBalanced", None)
    for connector in power_connectors(element):
        try:
            if connector.ElectricalSystemType == unbalanced_type:
                unbalanced = True
            info = connector.GetMEPConnectorInfo()
        except Exception:
            info = None
        load = connector_value(info, "RBS_ELEC_APPARENT_LOAD")
        phases = [connector_value(info, name) for name in (
            "RBS_ELEC_APPARENT_LOAD_PHASE1", "RBS_ELEC_APPARENT_LOAD_PHASE2",
            "RBS_ELEC_APPARENT_LOAD_PHASE3")]
        phase_total = sum(p for p in phases if p is not None)
        values = [v for v in (load, phase_total if any(
            p is not None for p in phases) else None) if v is not None]
        if values:
            total = (total or 0.0) + max(values)
    if total is not None:
        total = internal_to_va(total)
    return total, unbalanced


FIX_ALL = u"Need fixing - all  (any of the problems below)"
FIX_MISSING = u"1. JAC_EL parameter missing  (Fix parameter / Apply adds it)"
FIX_TYPE = u"2. JAC_EL parameter is TYPE  (Fix parameter / Apply makes it instance)"
FIX_INST = (u"2. JAC_EL parameter is INSTANCE  (Fix parameter / Apply makes "
            u"it TYPE - one value per family type)")
FIX_NOJAC = u"3. JAC_EL value empty or not a JAC_EL classification"
FIX_LINK = (u"4. Connector NOT driven by JAC_EL  (Make JAC_EL drive the "
            u"connector)")
FIX_OK = u"OK - JAC_EL classification set"
GROUP_HINTS = {
    u"fix": u"Click a group to list its fixtures. A fixture can be in two "
            u"groups (e.g. TYPE parameter AND empty value), so the numbers "
            u"do not add up to the total.  Group 4 = families already "
            u"checked whose connector does not get its Load Classification "
            u"from JAC_EL (TYPE or INSTANCE as chosen in card 1): click "
            u"'Make JAC_EL drive the connector' (top card).",
    u"all": u"Each NAME is a load classification text found on the "
            u"fixtures (green = JAC_EL name, red = other name). Under it: "
            u"where it is stored and how many fixtures.  [TYPE] = type "
            u"parameter, one value for every fixture of the family type.  "
            u"[INSTANCE] = each fixture has its own value.  Revit connector = "
            u"the value the PANEL really uses. A fixture with several names "
            u"is counted under each.",
    u"jac": u"Names in the JAC_EL parameter only. Green = a JAC_EL "
            u"classification, red = empty or another name. Click one to "
            u"list its fixtures.",
    u"link": u"Which family parameter drives the power connector (what the "
             u"PANEL uses).  [TYPE] = one value for the whole family type, "
             u"[INSTANCE] = each fixture its own value.  Classification: "
             u"green = JAC_EL as chosen in card 1 (TYPE or INSTANCE), purple "
             u"= another parameter that is NOT JAC_EL, orange = the other "
             u"kind.  Apparent load: green [INSTANCE], orange [TYPE].  Red "
             u"'fixed in the family' = no parameter, change it in the "
             u"family.  Each fixture is listed twice: classification and "
             u"apparent load.  'Make JAC_EL drive the connector' (top card) "
             u"links every family's connector to JAC_EL.",
    u"fam": u"Is JAC_EL a parameter OF THE FAMILY (opened read only)? Each "
           u"group is followed by its families - click a family to list its "
           u"fixtures, or a group for all of them.  'Only from the project "
           u"parameter' = the fixtures show JAC_EL, but the family itself "
           u"does not have it (it cannot drive the connector).  Excel adds a "
           u"'Families' sheet: one row per family.",
    u"load": u"Red = no apparent load. Click a load to list the fixtures "
             u"that have it.",
    u"circuit": u"Red = not on a circuit. Click a panel to list its fixtures.",
}
FIX_ORDER = (FIX_ALL, FIX_MISSING, FIX_TYPE, FIX_INST, FIX_NOJAC, FIX_LINK,
             FIX_OK)
# "FAMILIES with / without JAC_EL" view: is JAC_EL a parameter OF THE FAMILY?
FAMG_NONE = u"\u2718 Families WITHOUT JAC_EL - the fixtures have NO JAC_EL at all"
FAMG_PROJECT = (u"\u2718 Families WITHOUT JAC_EL - the fixtures only get it "
                u"from the project parameter")
FAMG_TYPE = u"\u25cf Families WITH JAC_EL  [TYPE]"
FAMG_HAS = u"\u25cf Families WITH JAC_EL  [INSTANCE]"
FAMG_OPEN = u"? Families that could not be opened (in-place / not editable)"
FAMG_UNCHECKED = u"(families not checked yet)"
FAMG_ORDER = (FAMG_NONE, FAMG_PROJECT, FAMG_TYPE, FAMG_HAS, FAMG_OPEN,
              FAMG_UNCHECKED)
FAMG_COLORS = {FAMG_NONE: "#B91C1C", FAMG_PROJECT: "#C2410C",
               FAMG_TYPE: "#B45309", FAMG_HAS: "#15803D",
               FAMG_OPEN: "#64748B", FAMG_UNCHECKED: "#94A3B8"}
FAMG_IN_FAMILY = {FAMG_NONE: u"NO", FAMG_PROJECT: u"NO",
                  FAMG_TYPE: u"YES - TYPE", FAMG_HAS: u"YES - INSTANCE",
                  FAMG_OPEN: u"could not open the family",
                  FAMG_UNCHECKED: u"not checked"}


def famg_color(group):
    """Green: JAC_EL in the family at the chosen level (TYPE / INSTANCE)."""
    if group in (FAMG_TYPE, FAMG_HAS):
        good = FAMG_TYPE if type_level() else FAMG_HAS
        return "#15803D" if group == good else "#B45309"
    return FAMG_COLORS.get(group, "#64748B")


def family_key(item):
    """One family under its group in the left list."""
    return u"      \u2022 {}".format(item.family)
NO_CIRCUIT = u"<no circuit>"
NO_PANEL = u"<circuit without panel>"
NEW_ALL = u"<NEW circuit - all ticked together>"
NEW_EACH = u"<NEW circuit - one per fixture>"


def element_power_systems(element):
    """Power circuits the element is connected to (as a load)."""
    systems = None
    try:
        systems = element.MEPModel.GetElectricalSystems()
    except Exception:
        try:
            systems = element.MEPModel.ElectricalSystems
        except Exception:
            systems = None
    found = []
    for system in systems or []:
        try:
            if system.SystemType not in POWER_SYSTEM_TYPES:
                continue
            # Equipment: skip the circuits it feeds (it is their panel).
            base = system.BaseEquipment
            if base is not None and base.Id == element.Id:
                continue
            found.append(system)
        except Exception:
            continue
    return found


def panel_name(panel):
    if panel is None:
        return u""
    name = param_string(panel, "RBS_ELEC_PANEL_NAME", u"")
    return name or panel.Name or u"(panel {})".format(
        element_id_value(panel.Id))


def circuit_info(element):
    """(panel name, circuit number, system) or (NO_CIRCUIT, '', None)."""
    for system in element_power_systems(element):
        try:
            name = system.PanelName or panel_name(system.BaseEquipment)
        except Exception:
            name = u""
        try:
            number = system.CircuitNumber or u""
        except Exception:
            number = u""
        return (name or NO_PANEL), number, system
    return NO_CIRCUIT, u"", None


def project_panels():
    """[(label, element id)] for electrical equipment that can feed
    circuits (panelboards, switchboards, distribution boards...)."""
    panels = []
    for element in DB.FilteredElementCollector(doc).OfCategory(
            DB.BuiltInCategory.OST_ElectricalEquipment) \
            .WhereElementIsNotElementType():
        if not isinstance(element, DB.FamilyInstance):
            continue
        try:
            model = element.MEPModel
        except Exception:
            model = None
        if model is None:
            continue
        name = panel_name(element)
        try:
            dist = model.DistributionSystem
            dist_name = doc.GetElement(dist).Name if dist is not None and \
                dist != DB.ElementId.InvalidElementId else u""
        except Exception:
            dist_name = u""
        label = name + (u"   [{}]".format(dist_name) if dist_name else u"")
        panels.append((label, element.Id))
    panels.sort(key=lambda pair: natural_key(pair[0]))
    return panels


def panel_circuits(panel_id):
    """[(label, system id)] of the power circuits fed by a panel."""
    panel = doc.GetElement(panel_id)
    found = []
    if panel is None:
        return found
    systems = None
    try:
        systems = panel.MEPModel.GetAssignedElectricalSystems()
    except Exception:
        try:
            systems = panel.MEPModel.AssignedElectricalSystems
        except Exception:
            systems = None
    for system in systems or []:
        try:
            if system.SystemType not in POWER_SYSTEM_TYPES:
                continue
            load = param_string(system, "RBS_ELEC_CIRCUIT_NAME", u"") or \
                system.LoadName or u""
            label = u"{}  -  {}".format(system.CircuitNumber, load) if load \
                else system.CircuitNumber
            found.append((label, system.Id))
        except Exception:
            continue
    found.sort(key=lambda pair: natural_key(pair[0]))
    return found


# Other parameters shown as "classification parameters" (besides the JAC_EL
# one): the name says "load classification" in any spelling (Load
# Classification, LoadClass, Elec_Load_Class...), or the value is the name of
# a load classification of the project. Asset codes such as Uniclass /
# OmniClass "Classification Code" are left out - they are not loads.
OTHER_PARAM_PATTERN = re.compile(r"load[\s_-]*clas", re.IGNORECASE)
CONNECTOR_SOURCE = u"Revit connector  [the panel uses this]"


def source_label(name, kind):
    """'Load Classification  [TYPE]' - where a value is stored. kind:
    instance / type (any case)."""
    return u"{}  [{}]".format(name, (kind or u"").upper())
NO_SOURCE = u"(no classification parameter)"
NO_LOAD = u"<no load>"
NONE_CLASS = u"<no classification>"
KINDS = ((None, u"All fixtures"), (u"Instance", u"Instance parameter"),
         (u"Type", u"Type parameter"), (u"Missing", u"No parameter"))
_TYPE_PARAMS = {}               # type id -> [(name, value)]
CLASS_NAMES = set()             # lower-case names of project classifications


def refresh_class_names():
    CLASS_NAMES.clear()
    for item in DB.FilteredElementCollector(doc).OfClass(
            ElectricalLoadClassification):
        CLASS_NAMES.add(item.Name.strip().lower())


def other_class_parameters(holder):
    found = []
    if holder is None:
        return found
    for parameter in holder.Parameters:
        try:
            name = parameter.Definition.Name or u""
        except Exception:
            continue
        if JAC_PARAM_PATTERN.match(name):
            continue
        if OTHER_PARAM_PATTERN.search(name):
            found.append((name, parameter_text(parameter)))
            continue
        # Any other text / classification parameter whose value is a
        # JAC_EL load classification of the project (whatever it is called).
        # Other text such as RUA_Function = LIGHTING is not a load.
        try:
            storage = parameter.StorageType
        except Exception:
            continue
        if storage not in (DB.StorageType.String, DB.StorageType.ElementId):
            continue
        value = parameter_text(parameter)
        if value and is_approved_class(value) and \
                value.lower() in CLASS_NAMES:
            found.append((name, value))
    found.sort(key=lambda pair: natural_key(pair[0]))
    return found


def item_other_parameters(element):
    """[(name, 'instance' | 'type', value)] for instance + type
    parameters."""
    result = [(n, u"instance", v) for n, v in other_class_parameters(element)]
    try:
        symbol = element.Symbol
        key = element_id_value(symbol.Id)
        if key not in _TYPE_PARAMS:
            _TYPE_PARAMS[key] = other_class_parameters(symbol)
        result += [(n, u"type", v) for n, v in _TYPE_PARAMS[key]]
    except Exception:
        pass
    return result


class Item(object):
    """One fixture row (attributes are bound by the list columns)."""

    def __init__(self, element, room_finder):
        self._eid = element.Id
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
        self.mark = param_string(element, "ALL_MODEL_MARK", u"")
        self.comments = param_string(element, "ALL_MODEL_INSTANCE_COMMENTS",
                                     u"")
        self.change = u""           # result of the last Apply
        self.found_in = u""
        self.read()

    @property
    def element(self):
        """Always the live element: Revit replaces element objects when a
        family is reloaded or a change is undone, and an old reference then
        fails with 'The referenced object is not valid'."""
        element = doc.GetElement(self._eid)
        if element is None:
            raise Exception(u"element {} no longer exists (deleted?)".format(
                self.id))
        return element

    @property
    def element_id(self):
        return self._eid

    def read(self):
        element = self.element
        parameter, self.param_kind = jac_parameter(element)
        try:
            self.jac_name = parameter.Definition.Name if parameter \
                else JAC_PARAM_NAME
        except Exception:
            self.jac_name = JAC_PARAM_NAME
        self.value = parameter_text(parameter)
        self.has_connector, names = connector_classes(element)
        self.connector_names = names
        self.connector = (u", ".join(names) if names else
                          (u"<None>" if self.has_connector
                           else u"(no power connector)"))
        self.flag()
        self.type_label = u"{} : {}".format(self.family, self.type_name)
        self.others = item_other_parameters(element)
        self.other_names = set(n for n, _k, _v in self.others)
        self.load_va, self.unbalanced = connector_load(element)
        self.panel, self.circuit, _system = circuit_info(element)
        if self.panel == NO_CIRCUIT:
            self.circuit_text = (NO_CIRCUIT if self.has_connector
                                 else u"(no power connector)")
            self.circuit_color = ("#B91C1C" if self.has_connector
                                  else "#94A3B8")
        else:
            self.circuit_text = u"{} / {}".format(self.panel, self.circuit)
            self.circuit_color = "#15803D"
        self.circuit_missing = self.circuit_text == NO_CIRCUIT
        if not self.has_connector:
            self.load_text = u"(no power connector)"
            self.load_color = "#94A3B8"
            self.load_missing = False
        elif not self.load_va or self.load_va <= 0.0:
            self.load_text = NO_LOAD
            self.load_color = "#B91C1C"
            self.load_missing = True
        else:
            self.load_text = format_va(self.load_va)
            self.load_color = "#15803D"
            self.load_missing = False
        values = set()
        if self.value:
            values.add(self.value)
        values.update(self.connector_names)
        values.update(v for _n, _k, v in self.others if v)
        self.class_values = values or set([NONE_CLASS])
        self.others_text = u";  ".join(
            u"{} = {}".format(source_label(n, k), v or u"<empty>")
            for n, k, v in self.others) or u"-"
        self.read_links()

    def flag(self):
        """Status and colours that depend on the chosen level (TYPE or
        INSTANCE). No Revit call, so a level change only re-flags."""
        names = self.connector_names
        missing = self.param_kind == u"Missing"
        wrong = not missing and self.param_kind != jac_level()
        issues = []
        if missing:
            issues.append(S_MISSING)
        elif wrong:
            issues.append(S_TYPE if self.param_kind == u"Type" else S_INST)
        empty_param = not missing and not self.value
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
        self.param_label = u"MISSING" if missing else self.param_kind
        self.param_color = ("#B91C1C" if missing else
                            "#C2410C" if wrong else "#334155")
        if missing:
            self.value_label = u"<no parameter>"
        elif wrong:
            self.value_label = u"{}  ({})".format(self.value or u"<empty>",
                                                  level_word(self.param_kind))
        else:
            self.value_label = self.value or u"<empty>"
        self.value_color = ("#15803D" if self.value and not missing and
                            not wrong and is_approved_class(self.value)
                            else "#B91C1C")

    def read_links(self):
        """'Classification from' / 'Apparent load from' columns: the family
        parameter that drives the power connector (from the family check)."""
        if not self.has_connector:
            texts = [(u"(no power connector)", "#94A3B8")] * 2
        else:
            info = _FAMILY_LINKS.get(self.family_id)
            texts = [link_text(info, kind) for kind in (u"class", u"load")]
        (self.class_from, self.class_from_color), \
            (self.load_from, self.load_from_color) = texts

    def sources(self):
        """[(parameter label, value)] for every classification value of the
        fixture: JAC_EL parameter, Revit connector, other parameters."""
        found = []
        if self.value:
            found.append((source_label(self.jac_name, self.param_kind),
                          self.value))
        for name in self.connector_names:
            found.append((CONNECTOR_SOURCE, name))
        for name, kind, value in self.others:
            if value:
                found.append((source_label(name, kind), value))
        return found

    def where(self, value=None):
        """Text for the 'Also found in' column (information only): the
        parameters holding this value, or - with no value - every OTHER
        'parameter = value' of the fixture (Revit connector, other load
        classification parameters)."""
        pairs = self.sources()
        if value is not None:
            names = [n for n, v in pairs if v == value]
            if names:
                jac = source_label(self.jac_name, u"instance")
                rest = [n for n in names if n != jac]
                if jac in names:
                    return u"\u2714 " + jac + (
                        u"   also: " + u", ".join(rest) if rest else u"")
                return u"\u2718 NOT in {}  -  only in: {}".format(
                    jac, u", ".join(rest))
        jac = self.jac_name + u"  ["
        return u";  ".join(u"{} = {}".format(n, v) for n, v in pairs
                           if not n.startswith(jac)) or u"-"

    def other_value(self, name):
        for other, _kind, value in self.others:
            if other == name:
                return value
        return u""

    @property
    def problem(self):
        return self.issues != [S_OK]


def collect_items(category_names):
    refresh_class_names()
    _TYPE_PARAMS.clear()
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
        with Txn(u"LC FIX - new load classifications"):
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
    """(GUID, name) of the JAC_EL shared parameter in the model - the one of
    the project parameter first."""
    definition, _binding = project_binding()
    if definition is not None:
        try:
            element = doc.GetElement(definition.Id)
            if isinstance(element, DB.SharedParameterElement):
                return element.GuidValue, element.Name
        except Exception:
            pass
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
        # Same data type as the parameter already in the model (Text or
        # Load Classification) - a GUID with another type is refused.
        spec = None
        if guid is not None:
            try:
                spec = DB.SharedParameterElement.Lookup(
                    doc, guid).GetDefinition().GetDataType()
            except Exception:
                spec = None
        tag = u""
        try:
            if spec is not None and spec_info(spec=spec)[0] != \
                    spec_info(spec=DB.SpecTypeId.String.Text)[0]:
                tag = u"_" + re.sub(u"[^A-Za-z0-9]+", u"_",
                                    spec.TypeId)[-40:]
        except Exception:
            tag = u""
        path = os.path.join(tempfile.gettempdir(),
                            u"LCFix_SharedParameters_{}{}.txt".format(
                                guid or u"new", tag))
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
                    name, spec or DB.SpecTypeId.String.Text)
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


def ensure_parameter(category_names, results, convert=False):
    """The JAC_EL project parameter on these categories. A new one is
    created at the chosen level (TYPE or INSTANCE); an existing one keeps
    its kind unless convert=True (values are lost then - the callers keep
    and write them back)."""
    wanted = category_set(category_names)
    app = doc.Application
    want_type = type_level()
    definition, binding = project_binding()
    if definition is not None:
        is_type = isinstance(binding, DB.TypeBinding)
        make_type = want_type if convert else is_type
        categories = app.Create.NewCategorySet()
        for category in binding.Categories:
            categories.Insert(category)
        added = [c for c in wanted if not categories.Contains(c)]
        for category in added:
            categories.Insert(category)
        if make_type == is_type and not added:
            results.append(u"OK      '{}' is already a {} parameter on every "
                           u"chosen category".format(
                               definition.Name,
                               u"TYPE" if is_type else u"INSTANCE"))
            return definition.Name
        new_binding = (app.Create.NewTypeBinding(categories) if make_type
                       else app.Create.NewInstanceBinding(categories))
        if not insert_binding(definition, new_binding, reinsert=True):
            raise Exception(u"could not change the binding of '{}'".format(
                definition.Name))
        if make_type != is_type:
            results.append(u"OK      project parameter '{}' changed {} -> "
                           u"{}".format(definition.Name,
                                        u"TYPE" if is_type else u"INSTANCE",
                                        u"TYPE" if make_type
                                        else u"INSTANCE"))
        if added:
            results.append(u"OK      '{}' added to {}".format(
                definition.Name, u", ".join(c.Name for c in added)))
        return definition.Name
    definition = shared_definition(app)
    new_binding = (app.Create.NewTypeBinding(wanted) if want_type
                   else app.Create.NewInstanceBinding(wanted))
    if not insert_binding(definition, new_binding):
        raise Exception(u"could not add the project parameter '{}'".format(
            definition.Name))
    results.append(u"OK      project parameter '{}' created ({}, "
                   u"Electrical group) on {}".format(
                       definition.Name, u"type" if want_type else u"instance",
                       u", ".join(c.Name for c in wanted)))
    return definition.Name


def convert_family_parameter(family, results, instance=True):
    """Family parameter JAC_EL... -> instance (or TYPE when instance=False),
    family loaded back."""
    family_name = family.Name          # family objects go stale on reload
    if family.IsInPlace:
        results.append(u"FAILED  {}: in-place family".format(family_name))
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
                           .format(family_name))
            return False
        if target.IsInstance == instance:
            return False
        transaction = DB.Transaction(
            family_doc, u"Make instance" if instance else u"Make type")
        transaction.Start()
        try:
            if instance:
                manager.MakeInstance(target)
            else:
                manager.MakeType(target)
            transaction.Commit()
        except Exception as error:
            if transaction.HasStarted() and not transaction.HasEnded():
                transaction.RollBack()
            results.append(u"FAILED  {}: {}".format(family_name, error))
            return False
        param_name = target.Definition.Name
        family_doc.LoadFamily(doc, KeepValuesLoadOptions())
        results.append(u"OK      {}: '{}' is now {} parameter".format(
            family_name, param_name,
            u"an instance" if instance else u"a TYPE"))
        return True
    finally:
        family_doc.Close(False)


def convert_type_parameters(items, category_names, results):
    """TYPE -> INSTANCE; every fixture keeps the value it showed before."""
    type_items = [i for i in items if i.param_kind == u"Type"]
    if not type_items:
        results.append(u"OK      no fixture has the parameter as TYPE")
        return
    snapshot = [(i.element_id, i.value) for i in type_items if i.value]
    definition, binding = project_binding()
    if definition is not None and isinstance(binding, DB.TypeBinding):
        with Txn(u"LC FIX - parameter type -> instance"):
            ensure_parameter(category_names, results, convert=True)
    families = {}
    for item in type_items:
        parameter, kind = jac_parameter(item.element)
        if kind != u"Type":
            continue
        # Still TYPE although the project parameter is INSTANCE: the family
        # itself has it as a type parameter (often the same shared
        # parameter) -> open the family and make it instance.
        family = item.element.Symbol.Family
        families[element_id_value(family.Id)] = (family.Id, family.Name)
    with progress_bar(TITLE + u" - converting families...") as bar:
        for index, (family_id, family_name) in enumerate(families.values()):
            try:
                family = doc.GetElement(family_id)
                if family is None:
                    raise Exception(u"family no longer in the model")
                convert_family_parameter(family, results)
            except Exception as error:
                results.append(u"FAILED  {}: {}".format(family_name, error))
            bar.update_progress(index + 1, len(families))
    restore_values(snapshot, results)


def restore_values(snapshot, results):
    """Writes the remembered values back on the (now instance) parameter."""
    if not snapshot:
        return
    restored = 0
    still_type = 0
    with Txn(u"LC FIX - restore values"):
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
CONNECTOR_KINDS = {
    "class": ("RBS_ELEC_LOAD_CLASSIFICATION", u"Load Classification"),
    "load": ("RBS_ELEC_APPARENT_LOAD", u"Apparent Load"),
}


_FAMILY_LINKS = {}     # family id -> {"class": link, "load": link, "error"}
LINK_PARAMS = (
    (u"class", ("RBS_ELEC_LOAD_CLASSIFICATION",)),
    (u"load", ("RBS_ELEC_APPARENT_LOAD", "RBS_ELEC_APPARENT_LOAD_PHASE1",
               "RBS_ELEC_APPARENT_LOAD_PHASE2", "RBS_ELEC_APPARENT_LOAD_PHASE3")),
)
NOT_CHECKED = u"(not checked yet)"
LINK_FIXED = u"fixed in the family (no parameter)"
LINK_COLORS = {u"INSTANCE": "#15803D", u"TYPE": "#C2410C",
               u"FIXED": "#B91C1C"}
LINK_NOT_JAC = "#7C3AED"       # classification from an instance non-JAC
LINK_CLASS = u"Classification from:  "
LINK_LOAD = u"Apparent load from:  "


def connector_link(manager, connector, built_in_names):
    """(family parameter name, 'INSTANCE' | 'TYPE' | 'FIXED', formula)."""
    for name in built_in_names:
        built_in = bip(name)
        if built_in is None:
            continue
        parameter = connector.get_Parameter(built_in)
        if parameter is None:
            continue
        linked = manager.GetAssociatedFamilyParameter(parameter)
        if linked is not None:
            return (linked.Definition.Name,
                    u"INSTANCE" if linked.IsInstance else u"TYPE",
                    linked.Formula or u"")
    return (None, u"FIXED", u"")


def spec_info(definition=None, spec=None):
    """(key, label) of a parameter's data type: key compares two parameters,
    label is what Revit shows ('Text', 'Load Classification')."""
    if spec is None:
        try:
            spec = definition.GetDataType()
        except Exception:
            try:
                text = u"{}".format(definition.ParameterType)
                return text, text
            except Exception:
                return u"", u"unknown"
    key = (spec.TypeId or u"").split(u"-")[0]
    try:
        label = DB.LabelUtils.GetLabelForSpec(spec)
    except Exception:
        label = u""
    return key, label or key.split(u":")[-1].split(u".")[-1] or u"unknown"


def family_parameter_info(manager):
    """{name: {instance, shared, key, label, formula, builtin}} of every
    family parameter (for 'Make JAC_EL drive the connector')."""
    found = {}
    try:
        parameters = list(manager.Parameters)
    except Exception:
        return found
    invalid = getattr(DB.BuiltInParameter, "INVALID", None)
    for parameter in parameters:
        try:
            definition = parameter.Definition
            try:
                built_in = definition.BuiltInParameter != invalid
            except Exception:
                built_in = False
            key, label = spec_info(definition)
            found[definition.Name or u""] = {
                u"instance": bool(parameter.IsInstance),
                u"shared": bool(parameter.IsShared),
                u"key": key, u"label": label,
                u"formula": parameter.Formula or u"",
                u"builtin": built_in}
        except Exception:
            continue
    return found


def family_links(family):
    """Opens the family (read only) once: which family parameter drives its
    power connector's Load Classification and Apparent Load."""
    key = element_id_value(family.Id)
    found = _FAMILY_LINKS.get(key)
    if found is not None:
        return found
    found = {u"class": None, u"load": None, u"params": {}, u"error": u""}
    family_doc = None
    try:
        if family.IsInPlace:
            raise Exception(u"in-place family")
        if not family.IsEditable:
            raise Exception(u"the family cannot be opened")
        family_doc = doc.EditFamily(family)
        manager = family_doc.FamilyManager
        found[u"params"] = family_parameter_info(manager)
        connector = family_power_connector(family_doc)
        if connector is None:
            raise Exception(u"connector is in a nested family")
        for kind, names in LINK_PARAMS:
            found[kind] = connector_link(manager, connector, names)
    except Exception as error:
        found[u"error"] = u"{}".format(error)
    finally:
        if family_doc is not None:
            try:
                family_doc.Close(False)
            except Exception:
                pass
    _FAMILY_LINKS[key] = found
    return found


def link_text(info, kind):
    """(text, color) for the 'Classification from' / 'Apparent load from'
    columns."""
    if info is None:
        return NOT_CHECKED, "#94A3B8"
    link = info.get(kind)
    if link is None:
        return u"({})".format(info.get(u"error") or u"unknown"), "#94A3B8"
    name, how, formula = link
    if how == u"FIXED":
        return LINK_FIXED, LINK_COLORS[how]
    color = LINK_COLORS[how]
    if kind == u"class":
        color = class_link_color(name, how)
    return (source_label(name, how) + (u"  = formula" if formula else u""),
            color)


def class_link_color(name, how):
    """Classification column: green = JAC_EL at the chosen level, purple =
    another parameter at the chosen level, orange = the other kind."""
    if how == u"FIXED":
        return LINK_COLORS[how]
    if how == level_word():
        return LINK_COLORS[u"INSTANCE"] \
            if JAC_PARAM_PATTERN.match(name or u"") else LINK_NOT_JAC
    return LINK_COLORS[u"TYPE"]


def link_group_color(value):
    if value.startswith(LINK_CLASS):
        rest = value[len(LINK_CLASS):]
        for how in (u"INSTANCE", u"TYPE"):
            if u"[{}]".format(how) in rest:
                return class_link_color(rest, how)
    for how in (u"INSTANCE", u"TYPE"):
        if u"[{}]".format(how) in value:
            return LINK_COLORS[how]
    if LINK_FIXED in value:
        return LINK_COLORS[u"FIXED"]
    return "#64748B"


def link_class_connector(family):
    return link_connector(family, "class")


def link_connector(family, kind, instance=True):
    """Links the family's power connector Load Classification ("class") or
    Apparent Load ("load") to a family parameter (a new INSTANCE one when not
    linked yet or linked to a TYPE one). instance=False: a TYPE parameter is
    fine (a new one is TYPE). Returns ((name, is_instance), reloaded)."""
    built_in_name, base_name = CONNECTOR_KINDS[kind]
    _FAMILY_LINKS.pop(element_id_value(family.Id), None)   # it changes now
    if family.IsInPlace:
        raise Exception(u"in-place family - set it in the model")
    family_doc = doc.EditFamily(family)
    try:
        connector = family_power_connector(family_doc)
        if connector is None:
            raise Exception(u"no power connector in the family")
        if kind == "load" and \
                str(connector.SystemClassification) == "PowerUnBalanced":
            raise Exception(u"per-phase (unbalanced) connector - set the "
                            u"phase loads in the family")
        manager = family_doc.FamilyManager
        element_parameter = connector.get_Parameter(
            getattr(DB.BuiltInParameter, built_in_name))
        if element_parameter is None:
            raise Exception(u"connector has no {}".format(base_name))
        linked = manager.GetAssociatedFamilyParameter(element_parameter)
        if linked is not None:
            if linked.Formula:
                raise Exception(u"'{}' is driven by a formula".format(
                    linked.Definition.Name))
            if linked.IsInstance or not instance:
                return (linked.Definition.Name, linked.IsInstance), False
            # Linked to a TYPE parameter -> moved to an instance one below.
        transaction = DB.Transaction(family_doc, u"Link " + base_name)
        transaction.Start()
        try:
            if manager.CurrentType is None:
                manager.NewType(family.Name)
            target = None
            for name in (base_name, base_name + (u" (Instance)" if instance
                                                 else u" (Type)"),
                         base_name + u" (LC FIX)"):
                existing = manager.get_Parameter(name)
                if existing is None:
                    target = add_family_parameter(manager, name, kind,
                                                  instance)
                    break
                if existing.IsInstance == instance and \
                        not existing.Formula and \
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
                        value = (family_type.AsElementId(linked)
                                 if kind == "class"
                                 else family_type.AsDouble(linked))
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
                                      kind)
            manager.AssociateElementParameterToFamilyParameter(
                element_parameter, target)
            transaction.Commit()
        except Exception:
            if transaction.HasStarted() and not transaction.HasEnded():
                transaction.RollBack()
            raise
        param_name = target.Definition.Name
        family_doc.LoadFamily(doc, KeepValuesLoadOptions())
        return (param_name, instance), True
    finally:
        family_doc.Close(False)


def family_connector_snapshot(family, kind="class"):
    """[(element id, value)] of every placed instance: classification id
    ("class") or apparent load in internal units ("load")."""
    found = []
    for symbol_id in family.GetFamilySymbolIds():
        for element in DB.FilteredElementCollector(doc).WherePasses(
                DB.FamilyInstanceFilter(doc, symbol_id)):
            if kind == "load":
                load, unbalanced = connector_load(element)
                if load and not unbalanced:
                    found.append((element.Id, va_to_internal(load)))
                continue
            _has, names = connector_classes(element)
            if len(names) == 1:
                item = find_classification(names[0])
                if item is not None:
                    found.append((element.Id, item.Id))
    return found


def family_instances(family):
    for symbol_id in family.GetFamilySymbolIds():
        for element in DB.FilteredElementCollector(doc).WherePasses(
                DB.FamilyInstanceFilter(doc, symbol_id)):
            yield element


def instance_jac_value(element):
    """Classification id of one fixture: its JAC_EL value when set (JAC_EL
    wins), else the connector's (one value only), else None."""
    invalid = DB.ElementId.InvalidElementId
    value = None
    try:
        parameter, _kind = jac_parameter(element)
        if parameter is not None and \
                parameter.StorageType == DB.StorageType.ElementId:
            value = parameter.AsElementId()
            if value is None or value == invalid or \
                    doc.GetElement(value) is None:
                value = None
        elif parameter is not None:
            text = parameter_text(parameter)
            item = find_classification(text) if text else None
            value = item.Id if item is not None else None
    except Exception:
        value = None
    if value is None:
        _has, names = connector_classes(element)
        if len(names) == 1:
            item = find_classification(names[0])
            if item is not None:
                value = item.Id
    return value


def jac_connector_snapshot(family):
    """[(element id, classification id)] of every placed instance: its
    JAC_EL value when set (JAC_EL wins), else the connector's value."""
    found = []
    for element in family_instances(family):
        value = instance_jac_value(element)
        if value is not None:
            found.append((element.Id, value))
    return found


def jac_type_snapshot(family):
    """[(family type id, classification id)]: per family type the value most
    of its placed fixtures have (JAC_EL wins over the connector)."""
    per_type = {}
    for element in family_instances(family):
        value = instance_jac_value(element)
        if value is None:
            continue
        type_id = element.GetTypeId()
        entry = per_type.setdefault(element_id_value(type_id), [type_id, {}])
        counts = entry[1]
        key = element_id_value(value)
        counts.setdefault(key, [value, 0])[1] += 1
    found = []
    for _key, (type_id, counts) in sorted(per_type.items()):
        best = sorted(counts.items(), key=lambda pair: (-pair[1][1],
                                                        pair[0]))[0][1][0]
        found.append((type_id, best))
    return found


def jac_connector_problem(target):
    """Why JAC_EL cannot drive connectors at all ('' = it can)."""
    if target[u"problem"]:
        return target[u"problem"]
    if not is_load_class_key(target[u"key"]):
        return (u"'{}' is a {} parameter - Revit links the connector only to "
                u"a Load Classification parameter".format(target[u"name"],
                                                          target[u"label"]))
    try:
        _definition, binding = project_binding()
        if binding is not None and \
                isinstance(binding, DB.TypeBinding) != type_level():
            return (u"'{}' is {} project parameter but JAC_EL is set per {} "
                    u"- click 'Fix parameter' / 'Add parameter' first".format(
                        target[u"name"],
                        u"a TYPE" if isinstance(binding, DB.TypeBinding)
                        else u"an INSTANCE", level_word()))
    except Exception:
        pass
    return u""


def lazy_jac_definition(target):
    """A function that returns the JAC_EL shared definition (read once, only
    when a family really needs it)."""
    cache = {}

    def get():
        if u"definition" not in cache:
            try:
                definition = shared_definition(doc.Application)
                key, label = spec_info(definition)
                if key != target[u"key"]:
                    raise Exception(u"the shared parameter file has '{}' as "
                                    u"{}, the model as {}".format(
                                        definition.Name, label,
                                        target[u"label"]))
                cache[u"definition"] = definition
            except Exception as error:
                cache[u"definition"] = None
                cache[u"error"] = u"{}".format(error)
        if cache[u"definition"] is None:
            raise Exception(u"JAC_EL shared parameter: {}".format(
                cache[u"error"]))
        return cache[u"definition"]
    return get


def write_parameter(pairs, category_names, results):
    """pairs: [(item, classification)] -> JAC_EL parameter."""
    done = 0
    failed = 0
    type_written = set()
    conflicts = set()
    with Txn(u"LC FIX - JAC_EL parameter"):
        if any(i.param_kind == u"Missing" for i, _c in pairs):
            try:
                ensure_parameter(category_names, results)
                doc.Regenerate()
            except Exception as error:
                results.append(u"FAILED  parameter: {}".format(error))
        class_names = {}
        for _item, classification in pairs:
            class_names[element_id_value(classification.Id)] = (
                classification.Id, classification.Name)
        type_values = {}
        for item, classification in pairs:
            class_id, class_name = class_names[
                element_id_value(classification.Id)]
            element = doc.GetElement(item.element_id)
            reason = editable_reason(element) if element else u"deleted"
            if reason:
                failed += 1
                if failed <= 20:
                    results.append(u"FAILED  Id {}: {}".format(item.id,
                                                               reason))
                continue
            parameter, kind = jac_parameter(element)
            if parameter is None or parameter.IsReadOnly:
                failed += 1
                continue
            if kind == u"Type":
                # one value for the whole family type
                first = type_values.setdefault(item.type_label, class_name)
                if first != class_name:
                    conflicts.add(item.type_label)
                    continue
                if item.type_label in type_written:
                    done += 1
                    continue
            try:
                if parameter.StorageType == DB.StorageType.ElementId:
                    set_checked(parameter, class_id)
                else:
                    set_checked(parameter, class_name)
                done += 1
                if kind == u"Type":
                    type_written.add(item.type_label)
            except Exception as error:
                failed += 1
                if failed <= 20:
                    results.append(u"FAILED  Id {}: {}".format(item.id, error))
    if type_written:
        results.append(u"{}written as TYPE parameter (every fixture of the "
                       u"type): {}".format(
                           u"OK      " if type_level() else u"NOTE    ",
                           u", ".join(sorted(type_written)[:20])))
    if conflicts:
        results.append(u"FAILED  JAC_EL is one value per family TYPE, but the "
                       u"fixtures of these types want different values - the "
                       u"first value was kept: {}".format(u", ".join(
                           sorted(conflicts)[:20])))
    if failed:
        results.append(u"FAILED  parameter on {} fixture(s) (missing or "
                       u"read-only)".format(failed))
    return done


def write_connector(pairs, results, kind="class"):
    """pairs: [(item, value)] -> the power connector's Load Classification
    (value = classification element) or Apparent Load (value = VA), through
    the linked family parameter. Load Classification: the family is changed
    first so that JAC_EL [INSTANCE] drives the connector (link_jac); its own
    parameter (link_connector) only when JAC_EL cannot."""
    label = u"Load Classification" if kind == "class" else u"Apparent Load"
    if kind == "class":
        # ids only: element objects can go stale when families reload
        pairs = [(item, value if isinstance(value, DB.ElementId)
                  else value.Id) for item, value in pairs]

    def raw(value):
        return value if kind == "class" else va_to_internal(value)

    def key_of(value):
        return (element_id_value(value) if kind == "class"
                else round(float(value), 3))
    by_family = {}
    skipped = 0
    unbalanced = 0
    for item, value in pairs:
        if not item.has_connector:
            skipped += 1
            continue
        if kind == "load" and item.unbalanced:
            unbalanced += 1
            continue
        try:
            family = item.element.Symbol.Family
        except Exception:
            skipped += 1
            continue
        entry = by_family.setdefault(element_id_value(family.Id),
                                     [(family.Id, family.Name), []])
        entry[1].append((item, value))
    if skipped:
        results.append(u"SKIPPED {} fixture(s) without a power connector"
                       .format(skipped))
    if unbalanced:
        results.append(u"SKIPPED {} fixture(s) with per-phase (unbalanced) "
                       u"loads - set them in the family".format(unbalanced))
    links = {}
    keep = {}
    target = jac_target() if kind == "class" and by_family else None
    jac_problem = jac_connector_problem(target) if target else u""
    if target and jac_problem:
        results.append(u"NOTE    {} cannot drive the connector: {}. The "
                       u"connector is set through the family's own "
                       u"parameter instead.".format(target[u"name"],
                                                    jac_problem))
    jac_definition = lazy_jac_definition(target) if target else None
    with progress_bar(TITLE + u" - linking families...") as bar:
        for index, (key, (fam, members)) in enumerate(by_family.items()):
            family_id, family_name = fam
            try:
                family = doc.GetElement(family_id)
                if family is None:
                    raise Exception(u"family no longer in the model")
                link = None
                if target and not jac_problem:
                    on_type = type_level()
                    # per family type (TYPE level) or per fixture
                    before = (jac_type_snapshot(family) if on_type
                              else jac_connector_snapshot(family))
                    info = {}
                    try:
                        text = link_jac(family, jac_definition, info,
                                        not on_type)
                        link = (info[u"name"], not on_type)
                        if info.get(u"reloaded"):
                            keep[key] = before
                            results.append(u"OK      {}: {} - '{}' [{}] now "
                                           u"drives the connector".format(
                                               family_name, text, link[0],
                                               level_word()))
                    except Exception as error:
                        results.append(u"NOTE    {}: {} cannot drive the "
                                       u"connector ({}) - set through the "
                                       u"family's own parameter "
                                       u"instead".format(
                                           family_name, target[u"name"],
                                           error))
                if link is None:
                    before = family_connector_snapshot(family, kind)
                    link, reloaded = link_connector(
                        family, kind, kind == "load" or not type_level())
                    if reloaded:
                        keep[key] = before
                        results.append(u"OK      {}: connector {} now on "
                                       u"INSTANCE parameter '{}'".format(
                                           family_name, label, link[0]))
                links[key] = link
            except Exception as error:
                results.append(u"FAILED  {}: {}".format(family_name, error))
            bar.update_progress(index + 1, len(by_family))
    done = 0
    with Txn(u"LC FIX - connector " + label):
        # Fixtures of relinked families keep their previous value (ids of
        # fixtures, or of family types at the TYPE level).
        for key, before in keep.items():
            name = links[key][0]
            for element_id, value in before:
                element = doc.GetElement(element_id)
                parameter = element.LookupParameter(name) if element else None
                if parameter is not None and not parameter.IsReadOnly:
                    try:
                        parameter.Set(value)
                    except Exception:
                        pass
        for key, (_fam, members) in by_family.items():
            link = links.get(key)
            if link is None:
                continue
            name, is_instance = link
            if not is_instance:
                by_type = {}
                for item, value in members:
                    by_type.setdefault(item.type_id, []).append((item, value))
                for typed in by_type.values():
                    if len(set(key_of(v) for _i, v in typed)) != 1:
                        results.append(
                            u"FAILED  {}: connector is linked to TYPE "
                            u"parameter '{}' and the fixtures want different "
                            u"values".format(typed[0][0].type_label, name))
                        continue
                    parameter = typed[0][0].element.Symbol.LookupParameter(
                        name)
                    try:
                        set_checked(parameter, raw(typed[0][1]))
                        done += len(typed)
                        results.append(
                            u"WROTE   {}: set on the TYPE (every fixture of "
                            u"the type)".format(typed[0][0].type_label)
                            if type_level() else
                            u"NOTE    {}: set on the TYPE (all its "
                            u"instances)".format(typed[0][0].type_label))
                    except Exception as error:
                        results.append(u"FAILED  {}: {}".format(
                            typed[0][0].type_label, error))
                continue
            written = 0
            for item, value in members:
                element = doc.GetElement(item.element_id)
                reason = editable_reason(element) if element else u"deleted"
                if reason:
                    results.append(u"FAILED  Id {}: {}".format(item.id,
                                                               reason))
                    continue
                parameter = element.LookupParameter(name)
                if parameter is None or parameter.IsReadOnly:
                    results.append(u"FAILED  Id {}: '{}' not editable".format(
                        item.id, name))
                    continue
                try:
                    set_checked(parameter, raw(value))
                    done += 1
                    written += 1
                except Exception as error:
                    results.append(u"FAILED  Id {}: {}".format(item.id, error))
            if written:
                results.append(u"WROTE   {}: {} fixture(s) -> instance "
                               u"parameter '{}' (linked to the power "
                               u"connector {})".format(_fam[1], written, name,
                                                       label))
    return done


def connect_circuits(items, panel_id, target, results):
    """target: NEW_ALL, NEW_EACH or the ElementId of an existing circuit.
    Only fixtures that are not on a circuit yet are connected (fixtures
    already on a circuit are left where they are)."""
    todo = []
    for item in items:
        item.read()
        if not item.has_connector:
            results.append(u"SKIP    {} {}: no power connector".format(
                item.id, item.family))
        elif not item.circuit_missing:
            results.append(u"SKIP    {} {}: already on {} - not moved".format(
                item.id, item.family, item.circuit_text))
        else:
            reason = editable_reason(item.element)
            if reason:
                results.append(u"FAILED  {} {}: {}".format(
                    item.id, item.family, reason))
            else:
                todo.append(item)
    if not todo:
        return 0
    panel = doc.GetElement(panel_id) if panel_id is not None else None
    power = ElectricalSystemType.PowerCircuit
    done = [0]

    def new_circuit(group, label):
        sub = DB.SubTransaction(doc)
        sub.Start()
        try:
            ids = List[DB.ElementId]([i.element_id for i in group])
            system = ElectricalSystem.Create(doc, ids, power)
            if system is None:
                raise Exception(u"Revit could not make the circuit")
            if panel is not None:
                system.SelectPanel(panel)
            sub.Commit()
            done[0] += len(group)
            return True
        except Exception as error:
            if sub.HasStarted() and not sub.HasEnded():
                sub.RollBack()
            results.append(u"FAILED  {}: {}".format(label, error))
            return False

    with Txn(u"LC FIX - circuits"):
        if target == NEW_ALL:
            if not new_circuit(todo, u"one circuit for {} fixture(s)"
                               .format(len(todo))):
                # Usually different voltage / poles: one circuit per
                # family type instead.
                groups = {}
                for item in todo:
                    groups.setdefault(item.type_id, []).append(item)
                results.append(u"NOTE    trying one circuit per family type "
                               u"({} type(s))".format(len(groups)))
                for group in groups.values():
                    new_circuit(group, u"{} : {}".format(
                        group[0].family, group[0].type_name))
        elif target == NEW_EACH:
            for item in todo:
                new_circuit([item], u"{} {}".format(item.id, item.family))
        else:
            system = doc.GetElement(target)
            if system is None:
                raise Exception(u"the chosen circuit no longer exists")
            for item in todo:
                sub = DB.SubTransaction(doc)
                sub.Start()
                try:
                    members = DB.ElementSet()
                    members.Insert(item.element)
                    if not system.AddToCircuit(members):
                        raise Exception(u"Revit refused (voltage / poles "
                                        u"do not match the circuit?)")
                    sub.Commit()
                    done[0] += 1
                except Exception as error:
                    if sub.HasStarted() and not sub.HasEnded():
                        sub.RollBack()
                    results.append(u"FAILED  {} {}: {}".format(
                        item.id, item.family, error))
    return done[0]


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
            import traceback
            for line in traceback.format_exc().splitlines()[-14:]:
                output.print_md(u"`{}`".format(line.strip() or u"."))
    wrapper.__name__ = handler.__name__
    return wrapper


XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="LC FIX - JAC_EL Load Classification" Width="1480" Height="900"
        MinWidth="1000" MinHeight="600" WindowStartupLocation="CenterScreen"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B" UseLayoutRounding="True">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="16,12"/>
      <Setter Property="Margin" Value="0,0,0,12"/>
    </Style>
    <Style x:Key="Badge" TargetType="Border">
      <Setter Property="Width" Value="24"/>
      <Setter Property="Height" Value="24"/>
      <Setter Property="CornerRadius" Value="12"/>
      <Setter Property="Background" Value="#DBEAFE"/>
      <Setter Property="Margin" Value="0,0,10,0"/>
    </Style>
    <Style x:Key="BadgeText" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#1D4ED8"/>
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="HorizontalAlignment" Value="Center"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style x:Key="CardTitle" TargetType="TextBlock">
      <Setter Property="FontSize" Value="14"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#0F172A"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style x:Key="Label" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#334155"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
      <Setter Property="Margin" Value="0,0,6,0"/>
    </Style>
    <Style x:Key="Hint" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Height" Value="32"/>
      <Setter Property="Padding" Value="8,0"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="TextBox">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    BorderBrush="{TemplateBinding BorderBrush}"
                    BorderThickness="1" CornerRadius="6">
              <ScrollViewer x:Name="PART_ContentHost"
                            Margin="{TemplateBinding Padding}"
                            VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="BorderBrush" Value="#93C5FD"/>
              </Trigger>
              <Trigger Property="IsKeyboardFocused" Value="True">
                <Setter TargetName="bd" Property="BorderBrush" Value="#2563EB"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="32"/>
      <Setter Property="Padding" Value="8,0"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style x:Key="PrimaryButton" TargetType="Button">
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="Background" Value="#2563EB"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Height" Value="36"/>
      <Setter Property="Padding" Value="20,0"/>
      <Setter Property="Margin" Value="0,0,8,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    CornerRadius="8" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#1D4ED8"/>
              </Trigger>
              <Trigger Property="IsPressed" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#1E40AF"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Opacity" Value="0.45"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="SecondaryButton" TargetType="Button">
      <Setter Property="Foreground" Value="#334155"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Height" Value="32"/>
      <Setter Property="Padding" Value="14,0"/>
      <Setter Property="Margin" Value="0,0,8,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    BorderBrush="#CBD5E1" BorderThickness="1"
                    CornerRadius="8" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#F1F5F9"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="MiniButton" TargetType="Button">
      <Setter Property="Foreground" Value="#334155"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="Height" Value="26"/>
      <Setter Property="Padding" Value="8,0"/>
      <Setter Property="Margin" Value="0,0,4,4"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    BorderBrush="#CBD5E1" BorderThickness="1"
                    CornerRadius="6" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#EFF6FF"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Opacity" Value="0.45"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
  </Window.Resources>

  <Grid>
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <!-- ===== Header ===== -->
    <Border Grid.Row="0" Padding="24,16">
      <Border.Background>
        <LinearGradientBrush StartPoint="0,0" EndPoint="1,0">
          <GradientStop Color="#1E3A8A" Offset="0"/>
          <GradientStop Color="#2563EB" Offset="1"/>
        </LinearGradientBrush>
      </Border.Background>
      <DockPanel>
        <Border DockPanel.Dock="Left" Width="46" Height="46" CornerRadius="10"
                Background="#33FFFFFF" Margin="0,0,14,0">
          <Path Stroke="White" StrokeThickness="2.4" StrokeLineJoin="Round"
                StrokeStartLineCap="Round" StrokeEndLineCap="Round"
                HorizontalAlignment="Center" VerticalAlignment="Center"
                Data="M 15,2 L 7,16 L 14,16 L 11,28 L 23,11 L 16,11 L 19,2 Z"/>
        </Border>
        <StackPanel VerticalAlignment="Center">
          <TextBlock Text="LC FIX  -  JAC_EL Load Classification" FontSize="20"
                     FontWeight="SemiBold" Foreground="White"/>
          <TextBlock x:Name="txtHeader" FontSize="12" Foreground="#DBEAFE" Margin="0,2,0,0"
                     Text="1  Check the parameter     2  Pick a group, tick fixtures (click a row: 3D + properties on the right)     3  Choose what to set, preview, apply"/>
        </StackPanel>
      </DockPanel>
    </Border>

    <!-- ===== Body ===== -->
    <Grid Grid.Row="1" Margin="18,14,18,0">
      <Grid.RowDefinitions>
        <RowDefinition Height="Auto"/>
        <RowDefinition Height="*"/>
      </Grid.RowDefinitions>

      <!-- Card 1: parameter -->
      <Border Grid.Row="0" Style="{StaticResource Card}" x:Name="paramBox">
        <DockPanel>
          <Border DockPanel.Dock="Left" Style="{StaticResource Badge}">
            <TextBlock Text="1" Style="{StaticResource BadgeText}"/>
          </Border>
          <Button x:Name="btnFixParam" DockPanel.Dock="Right" Style="{StaticResource PrimaryButton}"
                  Margin="0" Content="Fix parameter"
                  ToolTip="Adds the parameter where it is missing and makes it the chosen kind (TYPE: each family type gets the value most of its fixtures had; INSTANCE: every fixture keeps its value)"/>
          <Button x:Name="btnLinkJac" DockPanel.Dock="Right" Style="{StaticResource SecondaryButton}"
                  Margin="0,0,8,0"
                  ToolTip="Every family of the ticked fixtures (all listed ones when none is ticked): the power connector's Load Classification is linked to JAC_EL (TYPE or INSTANCE as chosen in card 1). The JAC_EL value wins and the connector takes it; an empty JAC_EL gets the connector's value. You see the plan first.">
            <TextBlock Text="Make JAC_EL drive the connector..."/>
          </Button>
          <StackPanel VerticalAlignment="Center">
            <TextBlock Text="Parameter check" Style="{StaticResource CardTitle}"/>
            <WrapPanel Margin="0,4,0,0">
              <TextBlock Text="JAC_EL value per:" Style="{StaticResource Label}" Margin="0,0,10,0"/>
              <RadioButton x:Name="rbLvlType" GroupName="jacLevel" VerticalAlignment="Center" Margin="0,0,16,0"
                           FontWeight="SemiBold"
                           ToolTip="One value for the whole family type (e.g. all lighting fixtures of a type) - JAC_EL is a TYPE parameter and drives the connector as TYPE">
                <TextBlock Text="Family TYPE (one value per type)"/>
              </RadioButton>
              <RadioButton x:Name="rbLvlInst" GroupName="jacLevel" VerticalAlignment="Center"
                           ToolTip="Each fixture its own value - JAC_EL is an INSTANCE parameter">
                <TextBlock Text="INSTANCE (each fixture its own value)"/>
              </RadioButton>
            </WrapPanel>
            <TextBlock x:Name="txtParam" TextWrapping="Wrap" Margin="0,2,0,0"/>
          </StackPanel>
        </DockPanel>
      </Border>

      <!-- Card 2: select -->
      <Border Grid.Row="1" Style="{StaticResource Card}">
        <DockPanel>
          <DockPanel DockPanel.Dock="Top" Margin="0,0,0,10">
            <Border DockPanel.Dock="Left" Style="{StaticResource Badge}">
              <TextBlock Text="2" Style="{StaticResource BadgeText}"/>
            </Border>
            <TextBlock DockPanel.Dock="Left" Text="Select fixtures" Style="{StaticResource CardTitle}" Margin="0,0,20,0"/>
            <WrapPanel VerticalAlignment="Center">
              <TextBlock Text="Category" Style="{StaticResource Label}"/>
              <ComboBox x:Name="cbCategory" Width="180" Margin="0,0,14,0"/>
              <TextBlock Text="Level" Style="{StaticResource Label}"/>
              <ComboBox x:Name="cbLevel" Width="130" Margin="0,0,14,0"/>
              <TextBlock Text="Family" Style="{StaticResource Label}"/>
              <ComboBox x:Name="cbFamily" Width="210" Margin="0,0,14,0"
                        ToolTip="Show only one family (type the first letters to jump)"/>
              <TextBlock Text="Type" Style="{StaticResource Label}"/>
              <ComboBox x:Name="cbType" Width="230" Margin="0,0,14,0"
                        ToolTip="Show only one family type ('Family : Type')"/>
              <TextBlock Text="Search" Style="{StaticResource Label}"/>
              <TextBox x:Name="txtSearch" Width="200" Margin="0,0,14,0"
                       ToolTip="Family, type, room, mark, id, value..."/>
            </WrapPanel>
          </DockPanel>
          <DockPanel DockPanel.Dock="Bottom" Margin="0,10,0,0" LastChildFill="False">
            <Button x:Name="btnSelectAll" Style="{StaticResource SecondaryButton}" Content="Tick all listed"/>
            <Button x:Name="btnSelectNone" Style="{StaticResource SecondaryButton}" Content="Untick all"/>
            <Button x:Name="btnZoom" Style="{StaticResource SecondaryButton}" Content="Show ticked in Revit"/>
            <Button x:Name="btnExcel" Style="{StaticResource SecondaryButton}" Content="Excel..."/>
            <Button x:Name="btnFilter" Style="{StaticResource SecondaryButton}" Content="Filter column..."
                    ToolTip="Filter / sort by any column (same as clicking a column heading)"/>
            <Button x:Name="btnLook" Style="{StaticResource SecondaryButton}" Content="Go to Revit (pan / zoom / select)..."
                    ToolTip="Hides LC FIX so you can work in the Revit view. Fixtures you select there are ticked. Press Finish (or Esc) to come back."/>
            <Button x:Name="btnPane" Style="{StaticResource SecondaryButton}" Content="Hide fixture panel"
                    ToolTip="Show / hide the 3D preview, rotate / flip and properties on the right"/>
            <TextBlock x:Name="txtSelected" DockPanel.Dock="Right" VerticalAlignment="Center"
                       FontSize="13" FontWeight="SemiBold" Foreground="#1D4ED8"/>
          </DockPanel>
          <Grid x:Name="gridSelect">
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="300"/>
              <ColumnDefinition Width="*"/>
              <ColumnDefinition Width="420"/>
            </Grid.ColumnDefinitions>
            <Border Grid.Column="0" Background="#F8FAFC" BorderBrush="#E2E8F0" BorderThickness="1"
                    CornerRadius="8" Padding="8" Margin="0,0,10,0">
              <DockPanel>
                <TextBlock DockPanel.Dock="Top" Text="Show fixtures by"
                           FontWeight="SemiBold" Foreground="#334155" Margin="2,0,0,4"/>
                <StackPanel DockPanel.Dock="Top" Margin="2,0,0,6">
                  <RadioButton x:Name="rbFix" GroupName="mode" IsChecked="True" Margin="0,0,0,4"
                               FontWeight="SemiBold" Foreground="#B91C1C">
                    <TextBlock TextWrapping="Wrap" Text="What needs fixing  (JAC_EL parameter + value)"/>
                  </RadioButton>
                  <RadioButton x:Name="rbAll" GroupName="mode" Margin="0,0,0,4">
                    <TextBlock TextWrapping="Wrap" Text="Classification NAMES used - everywhere (and where each name is stored: TYPE / INSTANCE parameter or connector)"/>
                  </RadioButton>
                  <RadioButton x:Name="rbJac" GroupName="mode" Margin="0,0,0,4">
                    <TextBlock TextWrapping="Wrap" Text="Classification NAMES used - JAC_EL parameter only"/>
                  </RadioButton>
                  <RadioButton x:Name="rbLink" GroupName="mode" FontWeight="SemiBold" Margin="0,0,0,4"
                               Foreground="#C2410C">
                    <TextBlock TextWrapping="Wrap" Text="TYPE or INSTANCE?  Which family parameter sets the classification and apparent load the PANEL uses"/>
                  </RadioButton>
                  <RadioButton x:Name="rbFam" GroupName="mode" FontWeight="SemiBold" Margin="0,0,0,4"
                               Foreground="#7C3AED">
                    <TextBlock TextWrapping="Wrap" Text="FAMILIES with / without JAC_EL  (is JAC_EL a parameter inside the family?)"/>
                  </RadioButton>
                  <RadioButton x:Name="rbLoad" GroupName="mode" FontWeight="SemiBold" Margin="0,0,0,4">
                    <TextBlock TextWrapping="Wrap" Text="Apparent load - find fixtures with no load"/>
                  </RadioButton>
                  <RadioButton x:Name="rbCircuit" GroupName="mode" FontWeight="SemiBold">
                    <TextBlock TextWrapping="Wrap" Text="Circuit - find fixtures not on a circuit"/>
                  </RadioButton>
                </StackPanel>
                <TextBlock DockPanel.Dock="Bottom" x:Name="txtGroupHint" Style="{StaticResource Hint}" Margin="2,6,0,0"/>
                <ListBox x:Name="groupList" BorderThickness="0" Background="Transparent" FontSize="13"/>
              </DockPanel>
            </Border>
            <Border Grid.Column="1" BorderBrush="#E2E8F0" BorderThickness="1" CornerRadius="8" Padding="4">
              <DockPanel>
                <TextBlock DockPanel.Dock="Top" x:Name="txtList" FontWeight="SemiBold"
                           Foreground="#334155" Margin="4,2,0,4"/>
                <ListView x:Name="list" SelectionMode="Multiple" BorderThickness="0" FontSize="12"
                          VirtualizingStackPanel.IsVirtualizing="True"
                          VirtualizingStackPanel.VirtualizationMode="Recycling">
                  <ListView.View>
                    <GridView>
                      <GridViewColumn Width="34">
                        <GridViewColumn.CellTemplate>
                          <DataTemplate>
                            <CheckBox IsHitTestVisible="False" Focusable="False"
                                      IsChecked="{Binding IsSelected, Mode=OneWay, RelativeSource={RelativeSource AncestorType=ListViewItem}}"/>
                          </DataTemplate>
                        </GridViewColumn.CellTemplate>
                      </GridViewColumn>
                      <GridViewColumn Header="JAC_EL classification now" Width="230">
                        <GridViewColumn.CellTemplate>
                          <DataTemplate>
                            <TextBlock Text="{Binding value_label}" Foreground="{Binding value_color}" FontWeight="SemiBold"/>
                          </DataTemplate>
                        </GridViewColumn.CellTemplate>
                      </GridViewColumn>
                      <GridViewColumn Header="Also found in (info only)" Width="330">
                        <GridViewColumn.CellTemplate>
                          <DataTemplate>
                            <TextBlock Text="{Binding found_in}" Foreground="#7C3AED" FontWeight="SemiBold"/>
                          </DataTemplate>
                        </GridViewColumn.CellTemplate>
                      </GridViewColumn>
                      <GridViewColumn Header="JAC_EL parameter" Width="110">
                        <GridViewColumn.CellTemplate>
                          <DataTemplate>
                            <TextBlock Text="{Binding param_label}" Foreground="{Binding param_color}" FontWeight="SemiBold"/>
                          </DataTemplate>
                        </GridViewColumn.CellTemplate>
                      </GridViewColumn>
                      <GridViewColumn Header="Panel uses (connector)" Width="150">
                        <GridViewColumn.CellTemplate>
                          <DataTemplate>
                            <TextBlock Text="{Binding connector}" FontWeight="SemiBold" Foreground="#0F172A"/>
                          </DataTemplate>
                        </GridViewColumn.CellTemplate>
                      </GridViewColumn>
                      <GridViewColumn Header="Classification from" Width="240">
                        <GridViewColumn.CellTemplate>
                          <DataTemplate>
                            <TextBlock Text="{Binding class_from}" Foreground="{Binding class_from_color}" FontWeight="SemiBold"/>
                          </DataTemplate>
                        </GridViewColumn.CellTemplate>
                      </GridViewColumn>
                      <GridViewColumn Header="Apparent load" Width="110">
                        <GridViewColumn.CellTemplate>
                          <DataTemplate>
                            <TextBlock Text="{Binding load_text}" Foreground="{Binding load_color}" FontWeight="SemiBold"/>
                          </DataTemplate>
                        </GridViewColumn.CellTemplate>
                      </GridViewColumn>
                      <GridViewColumn Header="Apparent load from" Width="220">
                        <GridViewColumn.CellTemplate>
                          <DataTemplate>
                            <TextBlock Text="{Binding load_from}" Foreground="{Binding load_from_color}" FontWeight="SemiBold"/>
                          </DataTemplate>
                        </GridViewColumn.CellTemplate>
                      </GridViewColumn>
                      <GridViewColumn Header="Panel / circuit" Width="130">
                        <GridViewColumn.CellTemplate>
                          <DataTemplate>
                            <TextBlock Text="{Binding circuit_text}" Foreground="{Binding circuit_color}" FontWeight="SemiBold"/>
                          </DataTemplate>
                        </GridViewColumn.CellTemplate>
                      </GridViewColumn>
                      <GridViewColumn Header="Level" Width="70" DisplayMemberBinding="{Binding level}"/>
                      <GridViewColumn Header="Room" Width="150" DisplayMemberBinding="{Binding room}"/>
                      <GridViewColumn Header="Comments" Width="160" DisplayMemberBinding="{Binding comments}"/>
                      <GridViewColumn Header="Category" Width="120" DisplayMemberBinding="{Binding category}"/>
                      <GridViewColumn Header="Family" Width="210" DisplayMemberBinding="{Binding family}"/>
                      <GridViewColumn Header="Type" Width="110" DisplayMemberBinding="{Binding type_name}"/>
                      <GridViewColumn Header="Other load-classification parameters" Width="230" DisplayMemberBinding="{Binding others_text}"/>
                      <GridViewColumn Header="Last change" Width="220">
                        <GridViewColumn.CellTemplate>
                          <DataTemplate>
                            <TextBlock Text="{Binding change}" FontWeight="SemiBold" Foreground="#1D4ED8"/>
                          </DataTemplate>
                        </GridViewColumn.CellTemplate>
                      </GridViewColumn>
                      <GridViewColumn Header="Id" Width="75" DisplayMemberBinding="{Binding id}"/>
                    </GridView>
                  </ListView.View>
                </ListView>
              </DockPanel>
            </Border>
            <!-- Fixture panel: 3D preview, rotate / flip, all properties -->
            <Border Grid.Column="2" x:Name="fixturePane" Background="#F8FAFC" BorderBrush="#E2E8F0"
                    BorderThickness="1" CornerRadius="8" Padding="8" Margin="10,0,0,0">
              <Grid>
                <Grid.RowDefinitions>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="*" MinHeight="170"/>
                  <RowDefinition Height="7"/>
                  <RowDefinition Height="1.2*" MinHeight="150"/>
                </Grid.RowDefinitions>
                <StackPanel Grid.Row="0" Margin="0,0,0,6">
                  <TextBlock x:Name="txtPvTitle" Text="Fixture panel" FontSize="13" FontWeight="SemiBold"
                             Foreground="#0F172A" TextWrapping="Wrap"/>
                  <TextBlock x:Name="txtPvInfo" Style="{StaticResource Hint}" Margin="0,2,0,0"
                             Text="Click a row in the list: the fixture is shown here in 3D, with all its properties below."/>
                  <TextBlock x:Name="txtPvLinks" TextWrapping="Wrap" FontSize="11" Margin="0,4,0,0"
                             Foreground="#334155"/>
                  <Button x:Name="btnPvJac" Style="{StaticResource MiniButton}" HorizontalAlignment="Left"
                          Margin="0,4,0,0" Visibility="Collapsed"
                          ToolTip="This fixture's family: the parameter that drives the power connector's Load Classification becomes JAC_EL (TYPE or INSTANCE as chosen in card 1; renamed, or JAC_EL linked / added). JAC_EL and the connector then always show the same value. You see the plan first.">
                    <TextBlock Text="Make JAC_EL drive this family's connector..."/>
                  </Button>
                </StackPanel>
                <DockPanel Grid.Row="1">
                  <StackPanel DockPanel.Dock="Bottom" Margin="0,6,0,0">
                    <WrapPanel>
                      <CheckBox x:Name="chkPvOn" IsChecked="True" Content="3D" FontWeight="SemiBold"
                                VerticalAlignment="Center" Margin="0,0,8,4" ToolTip="Show the fixture in 3D"/>
                      <Button x:Name="btnPvCcw" Style="{StaticResource MiniButton}" Content="&#x21BA; 45&#xB0;"
                              ToolTip="Turn the view: the fixture turns 45&#xB0; anticlockwise"/>
                      <Button x:Name="btnPvCw" Style="{StaticResource MiniButton}" Content="&#x21BB; 45&#xB0;"
                              ToolTip="Turn the view: the fixture turns 45&#xB0; clockwise"/>
                      <Button x:Name="btnPvUp" Style="{StaticResource MiniButton}" Content="&#x25B2; tilt"
                              ToolTip="Look from 15&#xB0; higher"/>
                      <Button x:Name="btnPvDown" Style="{StaticResource MiniButton}" Content="&#x25BC; tilt"
                              ToolTip="Look from 15&#xB0; lower (below 0 you look up at the ceiling)"/>
                      <Button x:Name="btnPvFit" Style="{StaticResource MiniButton}" Content="Zoom to fixture"/>
                    </WrapPanel>
                    <WrapPanel>
                      <ComboBox x:Name="cbPvView" Width="150" Margin="0,0,6,4" ToolTip="View direction"/>
                      <ComboBox x:Name="cbPvStyle" Width="125" Margin="0,0,6,4" ToolTip="Visual style"/>
                      <ComboBox x:Name="cbPvDetail" Width="80" Margin="0,0,0,4" ToolTip="Detail level"/>
                    </WrapPanel>
                    <WrapPanel>
                      <CheckBox x:Name="chkPvBuilding" Content="Show building (walls, ceilings...)"
                                VerticalAlignment="Center" Margin="0,0,10,4"
                                ToolTip="Off = only fixtures, devices and equipment are drawn"/>
                      <Button x:Name="btnPvRevit" Style="{StaticResource MiniButton}" Content="Open in Revit"
                              ToolTip="Opens the 3D view 'LC FIX - 3D preview' in Revit, zoomed to this fixture"/>
                    </WrapPanel>
                    <TextBlock Style="{StaticResource Hint}"
                               Text="Mouse in the 3D: wheel = zoom,  hold the wheel = pan,  SHIFT + hold the wheel = rotate."/>
                  </StackPanel>
                  <Border x:Name="pvHost" Background="#E2E8F0" BorderBrush="#CBD5E1" BorderThickness="1"
                          CornerRadius="4">
                    <TextBlock x:Name="txtPvEmpty" Text="No fixture yet" Foreground="#64748B" TextWrapping="Wrap"
                               TextAlignment="Center" HorizontalAlignment="Center" VerticalAlignment="Center"
                               Margin="12"/>
                  </Border>
                </DockPanel>
                <GridSplitter Grid.Row="2" Height="7" HorizontalAlignment="Stretch" VerticalAlignment="Center"
                              Background="#E2E8F0" ResizeDirection="Rows" ResizeBehavior="PreviousAndNext"
                              ToolTip="Drag to make the 3D or the properties bigger"/>
                <TabControl Grid.Row="3" Background="White">
                  <TabItem Header="All properties">
                    <DockPanel Margin="4">
                      <DockPanel DockPanel.Dock="Top" Margin="0,0,0,4">
                        <TextBlock x:Name="txtPropTitle" DockPanel.Dock="Left" Text="Find" Style="{StaticResource Label}"/>
                        <TextBox x:Name="txtPropSearch" ToolTip="Type to find a property (name, value or group)"/>
                      </DockPanel>
                      <Border DockPanel.Dock="Bottom" Background="#F8FAFC" BorderBrush="#E2E8F0" BorderThickness="1"
                              CornerRadius="6" Padding="6" Margin="0,6,0,0">
                        <StackPanel>
                          <TextBlock x:Name="txtPropName" FontWeight="SemiBold" TextWrapping="Wrap"
                                     Text="Click a property to change it"/>
                          <DockPanel Margin="0,4,0,0">
                            <Button x:Name="btnPropTicked" DockPanel.Dock="Right" Style="{StaticResource MiniButton}"
                                    Margin="4,0,0,0" Content="Set on ticked" IsEnabled="False"
                                    ToolTip="Write this value on every ticked fixture"/>
                            <Button x:Name="btnPropSet" DockPanel.Dock="Right" Style="{StaticResource MiniButton}"
                                    Margin="4,0,0,0" Content="Set" IsEnabled="False"
                                    ToolTip="Write this value on the fixture shown (or press Enter)"/>
                            <ComboBox x:Name="cbPropValue" IsEditable="True" IsEnabled="False" Height="26"/>
                          </DockPanel>
                          <TextBlock x:Name="txtPropHint" Style="{StaticResource Hint}" Margin="0,4,0,0"/>
                        </StackPanel>
                      </Border>
                      <ListView x:Name="pvProps" SelectionMode="Single" FontSize="11" BorderThickness="1"
                                BorderBrush="#E2E8F0" VirtualizingStackPanel.IsVirtualizing="True">
                        <ListView.View>
                          <GridView>
                            <GridViewColumn Header="Property" Width="150">
                              <GridViewColumn.CellTemplate>
                                <DataTemplate>
                                  <TextBlock Text="{Binding name}" Foreground="{Binding color}"/>
                                </DataTemplate>
                              </GridViewColumn.CellTemplate>
                            </GridViewColumn>
                            <GridViewColumn Header="Value" Width="130">
                              <GridViewColumn.CellTemplate>
                                <DataTemplate>
                                  <TextBlock Text="{Binding value}" FontWeight="SemiBold" Foreground="{Binding color}"/>
                                </DataTemplate>
                              </GridViewColumn.CellTemplate>
                            </GridViewColumn>
                            <GridViewColumn Header="Kind" Width="76" DisplayMemberBinding="{Binding kind_text}"/>
                            <GridViewColumn Header="Group" Width="110" DisplayMemberBinding="{Binding group}"/>
                          </GridView>
                        </ListView.View>
                      </ListView>
                    </DockPanel>
                  </TabItem>
                  <TabItem Header="Rotate / flip">
                    <StackPanel Margin="8">
                      <TextBlock Style="{StaticResource Hint}"
                                 Text="Turns the fixture in the MODEL around its insertion point (Ctrl+Z in Revit undoes it). Wall / face hosted fixtures turn on their face."/>
                      <WrapPanel Margin="0,8,0,0">
                        <Button x:Name="btnRotCcw" Style="{StaticResource MiniButton}" Content="&#x21BA; 90&#xB0;"
                                ToolTip="Rotate 90&#xB0; anticlockwise"/>
                        <Button x:Name="btnRotCw" Style="{StaticResource MiniButton}" Content="&#x21BB; 90&#xB0;"
                                ToolTip="Rotate 90&#xB0; clockwise"/>
                        <Button x:Name="btnRot180" Style="{StaticResource MiniButton}" Content="180&#xB0;"/>
                      </WrapPanel>
                      <WrapPanel>
                        <TextBlock Text="Angle" Style="{StaticResource Label}" Margin="0,0,6,4"/>
                        <TextBox x:Name="txtRotAngle" Width="50" Text="45" Margin="0,0,4,4"
                                 VerticalContentAlignment="Center"/>
                        <TextBlock Text="&#xB0;" VerticalAlignment="Center" Margin="0,0,8,4"/>
                        <Button x:Name="btnRotAngle" Style="{StaticResource MiniButton}" Content="Rotate"
                                ToolTip="Positive = anticlockwise, negative = clockwise"/>
                      </WrapPanel>
                      <WrapPanel Margin="0,4,0,0">
                        <Button x:Name="btnFlipHand" Style="{StaticResource MiniButton}" Content="Flip left / right"/>
                        <Button x:Name="btnFlipFacing" Style="{StaticResource MiniButton}" Content="Flip front / back"/>
                        <Button x:Name="btnFlipPlane" Style="{StaticResource MiniButton}" Content="Flip work plane"/>
                      </WrapPanel>
                      <CheckBox x:Name="chkRotTicked" Margin="0,8,0,0"
                                Content="Do it on ALL ticked fixtures (not only the one shown)"/>
                    </StackPanel>
                  </TabItem>
                </TabControl>
              </Grid>
            </Border>
          </Grid>
        </DockPanel>
      </Border>
    </Grid>

    <!-- ===== Footer: card 3 apply ===== -->
    <Border Grid.Row="2" Background="White" BorderBrush="#E2E8F0" BorderThickness="0,1,0,0" Padding="18,12">
      <DockPanel>
        <TextBlock DockPanel.Dock="Bottom" x:Name="txtStatus" Margin="0,8,0,0" Style="{StaticResource Hint}"/>
        <Border DockPanel.Dock="Left" Style="{StaticResource Badge}" VerticalAlignment="Center">
          <TextBlock Text="3" Style="{StaticResource BadgeText}"/>
        </Border>
        <TextBlock DockPanel.Dock="Left" Text="Apply" Style="{StaticResource CardTitle}" Margin="0,0,16,0"/>
        <Button x:Name="btnApply" DockPanel.Dock="Right" Style="{StaticResource PrimaryButton}" Margin="0"
                Content="Preview &amp; apply to ticked"/>
        <WrapPanel VerticalAlignment="Center">
          <CheckBox x:Name="chkClass" IsChecked="True" VerticalAlignment="Center" Margin="0,0,6,0"/>
          <TextBlock Text="Classification" Style="{StaticResource Label}"/>
          <ComboBox x:Name="cbClass" Width="230" Margin="0,0,8,0"/>
          <Button x:Name="btnNewClass" Style="{StaticResource SecondaryButton}" Content="New..."/>
          <CheckBox x:Name="chkConn" IsChecked="True" VerticalAlignment="Center" Margin="0,0,18,0"
                    Content="also the Revit connector"
                    ToolTip="Writes the same classification to the power connector's Load Classification THROUGH JAC_EL: the family parameter that drives the connector becomes JAC_EL (TYPE or INSTANCE as chosen in card 1; renamed, or JAC_EL linked / added) and the family is reloaded"/>
          <Border Width="1" Background="#E2E8F0" Margin="0,2,18,2"/>
          <CheckBox x:Name="chkLoad" IsChecked="False" VerticalAlignment="Center" Margin="0,0,6,0"/>
          <TextBlock Text="Apparent load" Style="{StaticResource Label}"/>
          <TextBox x:Name="txtLoad" Width="90" Margin="0,0,4,0"
                   ToolTip="VA per fixture, e.g. 36   (1.2k = 1200 VA)"/>
          <TextBlock Text="VA" VerticalAlignment="Center" Margin="0,0,18,0" Foreground="#334155"/>
          <Button x:Name="btnFromOther" Style="{StaticResource SecondaryButton}" Content="Copy from another parameter..."
                  ToolTip="Ticked fixtures: take the value from another load-classification parameter (Load Classification, LoadClass...) - each value is mapped once"/>
          <Border Width="1" Background="#E2E8F0" Margin="10,2,18,2"/>
          <CheckBox x:Name="chkCircuit" IsChecked="False" VerticalAlignment="Center" Margin="0,0,6,0"/>
          <TextBlock Text="Circuit:  panel" Style="{StaticResource Label}"/>
          <ComboBox x:Name="cbPanel" Width="200" Margin="0,0,8,0"/>
          <ComboBox x:Name="cbCircuit" Width="250" Margin="0,0,8,0"
                    ToolTip="New circuit for all ticked fixtures, one new circuit per fixture, or add them to an existing circuit of the panel"/>
        </WrapPanel>
      </DockPanel>
    </Border>
  </Grid>
</Window>
"""

EMPTY = u"<empty>"
LOOK = u"look"           # preview / window -> "go to Revit" request
FLOATING = True       # Revit usable while LC FIX is open (Shift+click = locked)
REVIT_HANDLER = None  # created in main() (Revit API context)
REVIT_EVENT = None
CHANGED = u"*changed*"
NOT_DONE = u"*not done*"         # group of the fixtures changed by the last Apply

PREVIEW_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="LC FIX - preview of the change" Width="1250" Height="680"
        MinWidth="800" MinHeight="400" WindowStartupLocation="CenterScreen"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="13" ShowInTaskbar="False">
  <Grid Margin="12">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>
    <Border Grid.Row="0" CornerRadius="10" Padding="16,12" Margin="0,0,0,8">
      <Border.Background>
        <LinearGradientBrush StartPoint="0,0" EndPoint="1,0">
          <GradientStop Color="#1E3A8A" Offset="0"/>
          <GradientStop Color="#2563EB" Offset="1"/>
        </LinearGradientBrush>
      </Border.Background>
      <StackPanel>
        <TextBlock x:Name="txtHead" Foreground="White" FontSize="15" FontWeight="SemiBold" TextWrapping="Wrap"/>
        <TextBlock x:Name="txtSub" Foreground="#DBEAFE" Margin="0,4,0,0" TextWrapping="Wrap"/>
      </StackPanel>
    </Border>
    <Border Grid.Row="1" Background="White" BorderBrush="#E2E8F0" BorderThickness="1" CornerRadius="8"
            Padding="10,6" Margin="0,0,0,8">
      <TextBlock x:Name="txtSummary" TextWrapping="Wrap" FontFamily="Consolas"/>
    </Border>
    <Border Grid.Row="2" Background="White" BorderBrush="#E2E8F0" BorderThickness="1" CornerRadius="8" Padding="4">
      <ListView x:Name="list" BorderThickness="0" FontSize="12"
                VirtualizingStackPanel.IsVirtualizing="True">
        <ListView.View>
          <GridView>
            <GridViewColumn Header="Level" Width="70" DisplayMemberBinding="{Binding level}"/>
            <GridViewColumn Header="Room" Width="150" DisplayMemberBinding="{Binding room}"/>
            <GridViewColumn Header="Family" Width="220" DisplayMemberBinding="{Binding family}"/>
            <GridViewColumn Header="Type" Width="110" DisplayMemberBinding="{Binding type_name}"/>
            <GridViewColumn Header="Comments" Width="160" DisplayMemberBinding="{Binding comments}"/>
            <GridViewColumn Header="Id" Width="75" DisplayMemberBinding="{Binding id}"/>
            <GridViewColumn Header="Parameter now" Width="150" DisplayMemberBinding="{Binding old_param}"/>
            <GridViewColumn Header="" Width="28" DisplayMemberBinding="{Binding arrow}"/>
            <GridViewColumn Header="Parameter after">
              <GridViewColumn.CellTemplate>
                <DataTemplate>
                  <TextBlock Text="{Binding new_param}" FontWeight="SemiBold" Foreground="#15803D"/>
                </DataTemplate>
              </GridViewColumn.CellTemplate>
            </GridViewColumn>
            <GridViewColumn Header="Load now" Width="90" DisplayMemberBinding="{Binding old_load}"/>
            <GridViewColumn Header="Load after">
              <GridViewColumn.CellTemplate>
                <DataTemplate>
                  <TextBlock Text="{Binding new_load}" FontWeight="SemiBold" Foreground="#15803D"/>
                </DataTemplate>
              </GridViewColumn.CellTemplate>
            </GridViewColumn>
            <GridViewColumn Header="Circuit now" Width="110" DisplayMemberBinding="{Binding old_circuit}"/>
            <GridViewColumn Header="Circuit after">
              <GridViewColumn.CellTemplate>
                <DataTemplate>
                  <TextBlock Text="{Binding new_circuit}" FontWeight="SemiBold" Foreground="#15803D"/>
                </DataTemplate>
              </GridViewColumn.CellTemplate>
            </GridViewColumn>
            <GridViewColumn Header="Connector now" Width="140" DisplayMemberBinding="{Binding old_conn}"/>
            <GridViewColumn Header="Connector after">
              <GridViewColumn.CellTemplate>
                <DataTemplate>
                  <TextBlock Text="{Binding new_conn}" FontWeight="SemiBold" Foreground="#15803D"/>
                </DataTemplate>
              </GridViewColumn.CellTemplate>
            </GridViewColumn>
          </GridView>
        </ListView.View>
      </ListView>
    </Border>
    <DockPanel Grid.Row="3" Margin="0,10,0,0" LastChildFill="False">
      <TextBlock x:Name="txtNote" DockPanel.Dock="Left" VerticalAlignment="Center" Foreground="#64748B"
                 TextWrapping="Wrap" MaxWidth="700"/>
      <Button x:Name="btnCancel" DockPanel.Dock="Right" Content="Cancel" Padding="16,6" Background="White"/>
      <Button x:Name="btnFilter" DockPanel.Dock="Right" Padding="16,6" Margin="0,0,8,0" Background="White"
              Content="Filter column..." ToolTip="Filter / sort by any column (same as clicking a column heading)"/>
      <Button x:Name="btnLook" DockPanel.Dock="Right" Padding="16,6" Margin="0,0,8,0" Background="White"
              Content="Go to Revit (pan / zoom / select)..."
              ToolTip="Hides LC FIX so you can work in the Revit view. Press Finish (or Esc) in Revit to come back - this preview opens again."/>
      <Button x:Name="btnApply" DockPanel.Dock="Right" Content="Apply" Padding="22,8" Margin="0,0,8,0"
              Background="#2563EB" Foreground="White" BorderBrush="#2563EB" FontWeight="SemiBold" Cursor="Hand"/>
    </DockPanel>
  </Grid>
</Window>
"""


class PreviewRow(object):
    def __init__(self, item, new_name, new_load, write_conn, circuit=None):
        self.level = item.level
        self.room = item.room
        self.family = item.family
        self.type_name = item.type_name
        self.comments = item.comments
        self.id = item.id
        self.element_id = item.element_id
        self.arrow = u"\u2192"
        self.old_param = item.value or EMPTY
        self.old_conn = item.connector
        self.old_load = item.load_text
        self.old_circuit = item.circuit_text
        if circuit is None:
            self.new_circuit = u"(not changed)"
        elif not item.has_connector:
            self.new_circuit = u"(no power connector)"
        elif not item.circuit_missing:
            self.new_circuit = u"(already on a circuit)"
        else:
            self.new_circuit = circuit
        if new_name is None:
            self.new_param = self.new_conn = u"(not changed)"
        else:
            same = (item.value or u"").lower() == new_name.lower()
            self.new_param = u"(no change)" if same else new_name
            if not write_conn:
                self.new_conn = u"(not changed)"
            elif not item.has_connector:
                self.new_conn = u"(no power connector)"
            elif [n.lower() for n in item.connector_names] == \
                    [new_name.lower()]:
                self.new_conn = u"(no change)"
            else:
                self.new_conn = new_name
        if new_load is None:
            self.new_load = u"(not changed)"
        elif not item.has_connector:
            self.new_load = u"(no power connector)"
        elif item.unbalanced:
            self.new_load = u"(per-phase - set in family)"
        elif item.load_va and abs(item.load_va - new_load) < 0.5:
            self.new_load = u"(no change)"
        else:
            self.new_load = format_va(new_load)


class PreviewWindow(forms.WPFWindow):
    """Shows exactly what will change; ok=True on Apply."""

    def __init__(self, head, entries, write_conn, param_name, circuit=None,
                 allow_look=True):
        forms.WPFWindow.__init__(self, PREVIEW_XAML, literal_string=True)
        self.ok = False
        rows = [PreviewRow(item, name, load, write_conn, circuit)
                for item, name, load in entries]
        self.txtHead.Text = head
        parts = []
        if any(name is not None for _i, name, _l in entries):
            parts.append(u"parameter '{}'".format(param_name))
            if write_conn:
                parts.append(u"Revit connector Load Classification")
        if any(load is not None for _i, _n, load in entries):
            parts.append(u"Revit connector Apparent Load")
        if circuit is not None:
            parts.append(u"circuit {}".format(circuit))
        self.txtSub.Text = u"Writes:  " + u"   +   ".join(parts)
        changes = {}
        for item, name, load in entries:
            old = []
            new = []
            if name is not None:
                old.append(item.value or EMPTY)
                new.append(name)
            if load is not None:
                old.append(item.load_text)
                new.append(format_va(load))
            if circuit is not None:
                old.append(item.circuit_text)
                new.append(circuit if item.circuit_missing else
                           item.circuit_text)
            key = (u" / ".join(old), u" / ".join(new))
            changes[key] = changes.get(key, 0) + 1
        lines = [u"{:>5} fixture(s):  {}  \u2192  {}".format(count, old, new)
                 for (old, new), count in sorted(changes.items())]
        quiet = (u"(no change)", u"(not changed)", u"(no power connector)",
                 u"(per-phase - set in family)")
        quiet += (u"(already on a circuit)",)
        unchanged = sum(1 for r in rows if r.new_param in quiet and
                        r.new_conn in quiet and r.new_load in quiet and
                        r.new_circuit in quiet)
        if unchanged:
            lines.append(u"{:>5} fixture(s) already have it (nothing to do)"
                         .format(unchanged))
        no_conn = sum(1 for r in rows
                      if u"(no power connector)" in (r.new_conn, r.new_load))
        if no_conn:
            lines.append(u"{:>5} fixture(s) have no power connector - only "
                         u"the parameter can be set".format(no_conn))
        phase = sum(1 for r in rows
                    if r.new_load == u"(per-phase - set in family)")
        if phase:
            lines.append(u"{:>5} fixture(s) have per-phase loads - set them "
                         u"in the family".format(phase))
        placed = sum(1 for r in rows
                     if r.new_circuit == u"(already on a circuit)")
        if placed:
            lines.append(u"{:>5} fixture(s) are already on a circuit - they "
                         u"are NOT moved".format(placed))
        self.txtSummary.Text = u"\n".join(lines)
        need = sum(1 for item, name, _l in entries
                   if name is not None and item.param_kind != jac_level())
        if need:
            lines.insert(0, u"{:>5} fixture(s) get the parameter first (added "
                            u"/ made {})".format(need, level_word()))
            self.txtSummary.Text = u"\n".join(lines)
        self.txtNote.Text = (u"Nothing is changed until you click Apply. "
                             u"{}Connector: families whose connector is not "
                             u"driven by JAC_EL yet are opened - the "
                             u"parameter that drives it becomes JAC_EL "
                             u"[{}] (renamed, or JAC_EL linked / added) - and "
                             u"loaded back. Every fixture keeps its other "
                             u"values.".format(
                                 u"JAC_EL is ONE value per family TYPE: it "
                                 u"changes every fixture of the type, also "
                                 u"those not listed. " if type_level()
                                 else u"", level_word()))
        self.rows = rows
        self.filters = HeaderFilter(self.list, lambda: self.rows,
                                    self.show_rows)
        self.show_rows()
        self.btnApply.Content = u"Apply to {} fixture(s)".format(len(rows))
        self.btnApply.Click += self.on_apply
        self.btnCancel.Click += lambda s, a: self.Close()
        self.btnLook.Click += self.on_look
        if not allow_look:
            self.btnLook.Visibility = System.Windows.Visibility.Collapsed
        self.btnFilter.Click += lambda s, a: self.filters.choose_column()
        self.list.MouseDoubleClick += self.on_row_zoom
        self.look = False

    def show_rows(self):
        shown = self.filters.apply(self.rows)
        self.list.ItemsSource = List[object](shown[:ROW_LIMIT])

    def on_apply(self, sender, args):
        self.ok = True
        self.Close()

    def on_look(self, sender, args):
        self.look = True
        self.Close()

    def on_row_zoom(self, sender, args):
        row = getattr(args.OriginalSource, "DataContext", None)
        if not isinstance(row, PreviewRow):
            return
        ids = List[DB.ElementId]([row.element_id])

        def work(active_uidoc):
            active_uidoc.Selection.SetElementIds(ids)
            active_uidoc.ShowElements(ids)
            active_uidoc.RefreshActiveView()
        if REVIT_EVENT is not None and getattr(self, "modeless", False):
            REVIT_HANDLER.queue.append((work, lambda error: None))
            REVIT_EVENT.Raise()
            return
        try:
            work(uidoc)
        except Exception:
            pass


def preview_ok(head, entries, write_conn, param_name, circuit=None,
               allow_look=True):
    """entries: [(item, classification name or None, load VA or None)];
    circuit: label of the circuit the fixtures go on, or None.
    Returns True (apply), False (cancel) or LOOK (go to Revit first)."""
    window = PreviewWindow(head, entries, write_conn, param_name, circuit,
                           allow_look)
    window.ShowDialog()
    if window.look:
        return LOOK
    return window.ok


def ask_preview(owner, then, head, entries, write_conn, param_name,
                circuit=None, allow_look=True):
    """Locked mode: modal preview, then(answer) right away.
    Background mode: the preview is a normal window (Revit stays usable);
    then(answer) runs when it is closed. answer: True / False / LOOK."""
    if not getattr(owner, "floating", False):
        then(preview_ok(head, entries, write_conn, param_name, circuit,
                        allow_look))
        return
    window = PreviewWindow(head, entries, write_conn, param_name, circuit,
                           False)
    try:
        from System.Windows.Forms.Integration import ElementHost
        ElementHost.EnableModelessKeyboardInterop(window)
    except Exception:
        pass

    def closed(sender, args):
        try:
            then(LOOK if window.look else window.ok)
        except Exception as error:
            report_error(u"preview", error)
    window.modeless = True
    window.Closed += closed
    try:
        window.Owner = owner
    except Exception:
        pass
    window.Show()


def change_list(entries, circuit=None):
    """Before Apply: [(item, old text, new text, name, load, circuit)]."""
    found = []
    for item, name, load in entries:
        old = []
        new = []
        if name is not None:
            old.append(item.value or EMPTY)
            new.append(name)
        if load is not None:
            old.append(item.load_text)
            new.append(format_va(load))
        want = None
        if circuit is not None and item.circuit_missing:
            want = circuit
            old.append(item.circuit_text)
            new.append(circuit)
        found.append((item, u" / ".join(old), u" / ".join(new), name, load,
                      want))
    return found


def mark_changes(changes):
    """After Apply: 'old -> new  (tick)' or 'NOT APPLIED' per fixture."""
    for item, old, new, name, load, circuit in changes:
        ok = True
        if circuit is not None and item.circuit_missing:
            ok = False
        if name is not None and (item.value or u"").lower() != name.lower():
            ok = False
        if load is not None and item.has_connector and not item.unbalanced \
                and not (item.load_va and abs(item.load_va - load) < 0.5):
            ok = False
        item.change = u"{}  \u2192  {}   {}".format(
            old, new, u"\u2714" if ok else u"NOT APPLIED")


def parse_va(text):
    """'36' -> 36.0, '1.2k' / '1.2 kVA' -> 1200.0, else None."""
    text = (text or u"").strip().lower().replace(u",", u".")
    text = text.replace(u"va", u"").strip()
    factor = 1.0
    if text.endswith(u"k"):
        factor = 1000.0
        text = text[:-1].strip()
    try:
        return float(text) * factor
    except ValueError:
        return None


def load_from_label(label):
    """Sort key for load groups: '1.20 kVA' -> 1200."""
    text = (label or u"").replace(u",", u"")
    try:
        if text.endswith(u"kVA"):
            return float(text[:-3]) * 1000.0
        if text.endswith(u"VA"):
            return float(text[:-2])
    except ValueError:
        pass
    return -1.0


HEADER_ATTRS = {
    u"Panel uses (connector)": "connector",
    u"Classification from": "class_from",
    u"Apparent load from": "load_from",
    u"JAC_EL classification now": "value_label",
    u"Also found in (info only)": "found_in",
    u"JAC_EL parameter": "param_label",
    u"Other load-classification parameters": "others_text",
    u"JAC_EL_Load Classification (instance)": "value_label",
    u"Found in (parameter)": "found_in", u"Parameter": "param_label",
    u"Apparent load": "load_text", u"Panel / circuit": "circuit_text",
    u"Level": "level", u"Room": "room", u"Comments": "comments",
    u"Category": "category", u"Family": "family", u"Type": "type_name",
    u"Revit connector": "connector",
    u"Other classification parameters": "others_text",
    u"Last change": "change", u"Id": "id",
    u"Parameter now": "old_param", u"Parameter after": "new_param",
    u"Load now": "old_load", u"Load after": "new_load",
    u"Circuit now": "old_circuit", u"Circuit after": "new_circuit",
    u"Connector now": "old_conn", u"Connector after": "new_conn",
    u"Fixtures": "count", u"Problem": "problem", u"Levels": "levels",
    u"JAC_EL_Load Classification now": "now",
    u"Apparent load now": "now", u"Circuit now (panel / number)": "now",
    u"Writes the load to": "hint",
    u"Other parameters (hint)": "hint",
}
FILTER_MARK = u"  \u25BE"          # small arrow: click to filter


def shown_header(name):
    """A column heading treats '_' as a keyboard-shortcut mark and hides it
    (JAC_EL was shown as JACEL) - '__' shows one underscore."""
    return name.replace(u"_", u"__")
FILTER_ON = u"  \u25BC \u25CF"     # filter / sort active


def cell_text(row, attr):
    value = getattr(row, attr, u"")
    if value is None:
        return u""
    return value if isinstance(value, basestring) else u"{}".format(value)


class HeaderFilter(object):
    """Excel-like filters on a ListView's GridView headers: click a heading
    -> sort, tick values, 'contains text...', clear."""

    def __init__(self, listview, source, changed):
        self.listview = listview
        self.source = source          # () -> rows before these filters
        self.changed = changed        # called after a filter change
        self.filters = {}             # attr -> set(values) | (u"has", text)
        self.sort = None              # (attr, reverse)
        self.columns = {}             # column hash -> (name, attr)
        for column in listview.View.Columns:
            name = column.Header if isinstance(column.Header, basestring) \
                else u""
            attr = HEADER_ATTRS.get(name)
            if attr:
                self.columns[column.GetHashCode()] = (name, attr)
                column.Header = shown_header(name) + FILTER_MARK
        listview.AddHandler(GridViewColumnHeader.ClickEvent,
                            RoutedEventHandler(self.on_header), True)

    # ---- filtering -----------------------------------------------------------
    def ok(self, row, skip=None):
        for attr, rule in self.filters.items():
            if attr == skip:
                continue
            text = cell_text(row, attr)
            if isinstance(rule, tuple):
                if rule[1] not in text.lower():
                    return False
            elif text not in rule:
                return False
        return True

    def apply(self, rows):
        result = [r for r in rows if self.ok(r)]
        if self.sort:
            attr, reverse = self.sort
            result.sort(key=lambda r: natural_key(cell_text(r, attr)),
                        reverse=reverse)
        return result

    def active(self):
        return bool(self.filters or self.sort)

    def describe(self):
        parts = []
        for attr, rule in self.filters.items():
            name = self.name_of(attr)
            if isinstance(rule, tuple):
                parts.append(u"{} contains '{}'".format(name, rule[1]))
            else:
                parts.append(u"{} = {} value(s)".format(name, len(rule)))
        return u",  ".join(parts)

    def name_of(self, attr):
        for name, known in self.columns.values():
            if known == attr:
                return name
        return attr

    def clear_all(self):
        self.filters.clear()
        self.sort = None
        self.update_headers()
        self.changed()

    def update_headers(self):
        for column in self.listview.View.Columns:
            entry = self.columns.get(column.GetHashCode())
            if entry:
                name, attr = entry
                on = attr in self.filters or (self.sort and
                                              self.sort[0] == attr)
                column.Header = shown_header(name) + (
                    FILTER_ON if on else FILTER_MARK)

    # ---- the header menu (pyRevit dialogs: reliable inside Revit) ---------
    def on_header(self, sender, args):
        try:
            header = args.OriginalSource
            while header is not None and \
                    not isinstance(header, GridViewColumnHeader):
                header = System.Windows.Media.VisualTreeHelper.GetParent(
                    header)
            if header is None or header.Column is None:
                return
            entry = self.columns.get(header.Column.GetHashCode())
            if entry:
                self.open_menu(*entry)
        except Exception as error:
            report_error(u"column filter", error)

    def choose_column(self):
        """For the 'Filter column...' button."""
        names = [n for n, _a in sorted(self.columns.values(),
                                       key=lambda pair: natural_key(pair[0]))]
        name = forms.CommandSwitchWindow.show(
            names, message=u"Filter / sort which column?")
        if name:
            for known, attr in self.columns.values():
                if known == name:
                    self.open_menu(known, attr)
                    return

    def open_menu(self, name, attr):
        rows = [r for r in self.source() if self.ok(r, skip=attr)]
        counts = {}
        for row in rows:
            text = cell_text(row, attr)
            counts[text] = counts.get(text, 0) + 1
        values = sorted(counts, key=natural_key)
        actions = [PICK_VALUES, HAS_TEXT, SORT_UP, SORT_DOWN, CLEAR_ONE]
        if self.active():
            actions.append(CLEAR_ALL)
        action = forms.CommandSwitchWindow.show(
            actions, message=u"Column '{}'  -  {} different value(s)".format(
                name, len(values)))
        if not action:
            return
        if action == PICK_VALUES:
            rule = self.filters.get(attr)
            chosen = rule if isinstance(rule, set) else set(values)
            options = [ValueItem((v, counts[v]), checked=v in chosen)
                       for v in values]
            picked = forms.SelectFromList.show(
                options, title=u"Show rows where '{}' is:".format(name),
                button_name=u"Show these", multiselect=True, width=520,
                height=600)
            if picked is None:
                return
            keep = set(getattr(p, "item", p)[0] for p in picked)
            if not keep:
                return
            if keep >= set(values):
                self.filters.pop(attr, None)
            else:
                self.filters[attr] = keep
        elif action == HAS_TEXT:
            text = forms.ask_for_string(
                prompt=u"Show rows where '{}' contains:".format(name),
                title=u"LC FIX - filter")
            if not text or not text.strip():
                return
            self.filters[attr] = (u"has", text.strip().lower())
        elif action in (SORT_UP, SORT_DOWN):
            self.sort = (attr, action == SORT_DOWN)
        elif action == CLEAR_ONE:
            self.filters.pop(attr, None)
            if self.sort and self.sort[0] == attr:
                self.sort = None
        elif action == CLEAR_ALL:
            self.filters.clear()
            self.sort = None
        self.update_headers()
        self.changed()


PICK_VALUES = u"Filter: tick the values to show..."
HAS_TEXT = u"Filter: contains text..."
SORT_UP = u"Sort A -> Z"
SORT_DOWN = u"Sort Z -> A"
CLEAR_ONE = u"Clear this column's filter"
CLEAR_ALL = u"Clear ALL column filters"


class ValueItem(forms.TemplateListItem):
    @property
    def name(self):
        value, count = self.item
        return u"{}   ({})".format(value or u"(blank)", count)


def report_error(where, error):
    import traceback
    output.print_md(u"**LC FIX error ({}):** `{}`".format(where, error))
    for line in traceback.format_exc().splitlines()[-12:]:
        output.print_md(u"`{}`".format(line.strip() or u"."))


# =============================================================================
# Fixture panel (Advanced window): 3D preview, rotate / flip, all properties
# =============================================================================
PANE_WIDTH = 420
PREVIEW_VIEW_NAME = u"LC FIX - 3D preview"
PV_VIEWS = (                       # label, yaw, pitch (degrees)
    (u"Iso from above", 315.0, 35.0),
    (u"Iso from below", 315.0, -35.0),
    (u"Top", 270.0, 90.0),
    (u"From below (ceiling)", 270.0, -90.0),
    (u"Front", 270.0, 0.0),
    (u"Back", 90.0, 0.0),
    (u"Left", 180.0, 0.0),
    (u"Right", 0.0, 0.0),
)
PV_STYLES = ((u"Wireframe", "Wireframe"), (u"Hidden line", "HLR"),
             (u"Shaded", "Shading"), (u"Shaded + edges", "ShadingWithEdges"),
             (u"Consistent colors", "FlatColors"),
             (u"Realistic", "Realistic"))
PV_DETAILS = ((u"Coarse", "Coarse"), (u"Medium", "Medium"),
              (u"Fine", "Fine"))
PV_DEFAULT_STYLE = 3               # Shaded + edges
PV_DEFAULT_DETAIL = 2              # Fine
KEY_WORDS = (u"load clas", u"loadclas", u"load_clas", u"apparent load",
             u"panel", u"circuit", u"voltage", u"poles", u"power factor")
KEY_COLOR = "#1D4ED8"
READ_ONLY_COLOR = "#94A3B8"
TEXT_COLOR = "#1E293B"


def preview_orientation(yaw, pitch, center):
    """3D view orientation looking at `center` from direction (yaw, pitch)."""
    t = math.radians(yaw)
    f = math.radians(max(-90.0, min(90.0, pitch)))
    back = DB.XYZ(math.cos(f) * math.cos(t), math.cos(f) * math.sin(t),
                  math.sin(f))
    up = DB.XYZ(-math.sin(f) * math.cos(t), -math.sin(f) * math.sin(t),
                math.cos(f))
    eye = center.Add(back.Multiply(60.0))
    return DB.ViewOrientation3D(eye, up, back.Negate())


def orientation_angles(view):
    """(yaw, pitch) in degrees of a 3D view - also after mouse orbiting."""
    orientation = view.GetOrientation()
    back = orientation.ForwardDirection.Negate()
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, back.Z))))
    if abs(back.Z) > 0.999:          # straight down / up: yaw from 'up'
        up = orientation.UpDirection
        sign = 1.0 if back.Z > 0 else -1.0
        yaw = math.degrees(math.atan2(-up.Y * sign, -up.X * sign))
    else:
        yaw = math.degrees(math.atan2(back.Y, back.X))
    return yaw % 360.0, pitch


def element_box(element):
    """(min, max) model corners of an element, or None."""
    try:
        box = element.get_BoundingBox(None)
    except Exception:
        box = None
    if box is not None:
        return box.Min, box.Max
    point = getattr(getattr(element, "Location", None), "Point", None)
    if point is None:
        return None
    half = DB.XYZ(1.0, 1.0, 1.0)
    return point.Subtract(half), point.Add(half)


def box_center(element):
    corners = element_box(element)
    if corners is None:
        return DB.XYZ.Zero
    return corners[0].Add(corners[1]).Multiply(0.5)


def find_preview_view(known_id=None):
    if known_id is not None:
        view = doc.GetElement(known_id)
        if isinstance(view, DB.View3D):
            return view
    for view in DB.FilteredElementCollector(doc).OfClass(DB.View3D):
        try:
            if not view.IsTemplate and view.Name == PREVIEW_VIEW_NAME:
                return view
        except Exception:
            continue
    return None


def create_preview_view():
    """New isometric 3D view for the fixture panel (call inside a Txn)."""
    family_type = None
    for candidate in DB.FilteredElementCollector(doc).OfClass(
            DB.ViewFamilyType):
        if candidate.ViewFamily == DB.ViewFamily.ThreeDimensional:
            family_type = candidate
            break
    if family_type is None:
        raise Exception(u"the project has no 3D view type")
    view = DB.View3D.CreateIsometric(doc, family_type.Id)
    try:
        view.Name = PREVIEW_VIEW_NAME
    except Exception:
        pass
    try:
        view.ViewTemplateId = DB.ElementId.InvalidElementId
    except Exception:
        pass
    try:
        view.Discipline = DB.ViewDiscipline.Coordination
    except Exception:
        pass
    try:
        view.IsSectionBoxActive = False
    except Exception:
        pass
    return view


def set_preview_categories(view, keep, show_building):
    """Fixture categories always on; walls, ceilings... only with 'Show
    building'; annotations (levels, grids, section box...) off."""
    for category in doc.Settings.Categories:
        try:
            kind = category.CategoryType
            if kind not in (DB.CategoryType.Model, DB.CategoryType.Annotation):
                continue
            if not category.get_AllowsVisibilityControl(view):
                continue
            if element_id_value(category.Id) in keep:
                hide = False
            else:
                hide = kind == DB.CategoryType.Annotation or not show_building
            if view.GetCategoryHidden(category.Id) != hide:
                view.SetCategoryHidden(category.Id, hide)
        except Exception:
            continue


def parameter_group_label(definition):
    try:
        return DB.LabelUtils.GetLabelForGroup(definition.GetGroupTypeId())
    except Exception:
        pass
    try:
        return DB.LabelUtils.GetLabelFor(definition.ParameterGroup)
    except Exception:
        return u""


def parameter_display(parameter):
    """A parameter's value as Revit shows it (units, names, Yes / No)."""
    try:
        if not parameter.HasValue:
            return u""
        storage = parameter.StorageType
        if storage == DB.StorageType.String:
            return parameter.AsString() or u""
        text = parameter.AsValueString()
        if text:
            return text
        if storage == DB.StorageType.ElementId:
            element = doc.GetElement(parameter.AsElementId())
            return element.Name if element is not None else u""
        if storage == DB.StorageType.Double:
            return u"{}".format(parameter.AsDouble())
        if storage == DB.StorageType.Integer:
            return u"{}".format(parameter.AsInteger())
    except Exception:
        pass
    return u""


def is_yes_no(definition):
    try:
        return definition.GetDataType().Equals(DB.SpecTypeId.Boolean.YesNo)
    except Exception:
        pass
    try:
        return definition.ParameterType == DB.ParameterType.YesNo
    except Exception:
        return False


def is_load_class_spec(definition):
    try:
        return definition.GetDataType().Equals(
            DB.SpecTypeId.Reference.LoadClassification)
    except Exception:
        return False


def symbol_name(symbol):
    try:
        return symbol.get_Parameter(
            DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString() or u""
    except Exception:
        return u""


def element_choices(parameter):
    """[(label, ElementId)] a reference parameter can be set to, or None
    (load classifications, types of the same family, levels, phases)."""
    current = None
    try:
        if parameter.HasValue:
            current = doc.GetElement(parameter.AsElementId())
    except Exception:
        current = None
    if isinstance(current, ElectricalLoadClassification) or \
            is_load_class_spec(parameter.Definition):
        return list(project_classifications())
    found = []
    if isinstance(current, DB.FamilySymbol):
        for type_id in current.Family.GetFamilySymbolIds():
            symbol = doc.GetElement(type_id)
            if symbol is not None:
                found.append((symbol_name(symbol), type_id))
    else:
        for kind in (DB.Level, DB.Phase):
            if isinstance(current, kind):
                found = [(e.Name, e.Id) for e in
                         DB.FilteredElementCollector(doc).OfClass(kind)]
                break
    if not found:
        return None
    found.sort(key=lambda pair: natural_key(pair[0]))
    return found


class PropRow(object):
    """One property in the fixture panel (attributes bound by the list)."""

    def __init__(self, parameter, kind):
        definition = parameter.Definition
        self.name = definition.Name or u""
        self.kind = kind                         # u"Instance" | u"Type"
        self.group = parameter_group_label(definition) or u""
        self.value = parameter_display(parameter)
        self.storage = parameter.StorageType
        self.read_only = parameter.IsReadOnly
        self.kind_text = kind + (u", read-only" if self.read_only else u"")
        self.bip = None
        try:
            built_in = definition.BuiltInParameter
            if built_in != DB.BuiltInParameter.INVALID:
                self.bip = built_in
        except Exception:
            pass
        self.choices = None
        if self.storage == DB.StorageType.Integer and is_yes_no(definition):
            self.choices = [(u"Yes", 1), (u"No", 0)]
        elif self.storage == DB.StorageType.ElementId and not self.read_only:
            try:
                self.choices = element_choices(parameter)
            except Exception:
                self.choices = None
        lowered = self.name.lower()
        if JAC_PARAM_PATTERN.match(self.name):
            self.order = 0
        elif any(word in lowered for word in KEY_WORDS):
            self.order = 1
        else:
            self.order = 2
        self.color = KEY_COLOR if self.order < 2 else (
            READ_ONLY_COLOR if self.read_only else TEXT_COLOR)

    @property
    def editable(self):
        return not self.read_only and (
            self.storage != DB.StorageType.ElementId or bool(self.choices))


def find_parameter(holder, row):
    if holder is None:
        return None
    if row.bip is not None:
        parameter = holder.get_Parameter(row.bip)
        if parameter is not None:
            return parameter
    return holder.LookupParameter(row.name)


def set_parameter_text(parameter, text, row):
    """Writes a value typed in the fixture panel (choices; numbers with
    units as Revit shows them, e.g. 2500 mm, 36 VA)."""
    if parameter.IsReadOnly:
        raise Exception(u"read-only (Revit or a family formula sets it)")
    text = (text or u"").strip()
    storage = parameter.StorageType
    if storage == DB.StorageType.String:
        set_checked(parameter, text)
        return
    if row.choices:
        wanted = text.lower()
        for label, value in row.choices:
            if (label or u"").strip().lower() == wanted:
                set_checked(parameter, value)
                return
        raise Exception(u"'{}' is not one of the choices of '{}'".format(
            text, row.name))
    if storage == DB.StorageType.ElementId:
        raise Exception(u"pick this one in Revit's Properties palette")
    if not text:
        raise Exception(u"type a value")
    try:
        if parameter.SetValueString(text):
            return
    except Exception:
        pass
    if storage == DB.StorageType.Integer:
        try:
            number = int(text)
        except ValueError:
            raise Exception(u"'{}' is not a whole number".format(text))
        set_checked(parameter, number)
        return
    raise Exception(u"Revit could not read '{}' - type it the way Revit "
                    u"shows it, e.g. '{}'".format(
                        text, parameter_display(parameter) or u"2500 mm"))


def set_property(items, row, text):
    """Writes the property on each fixture (instance) or once per type."""
    done = set()
    ok = 0
    skipped = 0
    failed = []
    with Txn(u"LC FIX: set '{}'".format(row.name)):
        for item in items:
            try:
                element = item.element
                holder = element if row.kind == u"Instance" else element.Symbol
                key = element_id_value(holder.Id)
                if key in done:
                    continue
                done.add(key)
                parameter = find_parameter(holder, row)
                if parameter is None:
                    skipped += 1
                    continue
                set_parameter_text(parameter, text, row)
                ok += 1
            except Exception as error:
                failed.append(u"FAILED  Id {}: {}".format(item.id, error))
    what = u"fixture(s)" if row.kind == u"Instance" else u"family type(s)"
    results = [u"OK      '{}' = '{}' on {} {}".format(row.name, text, ok,
                                                       what)]
    if skipped:
        results.append(u"SKIPPED {} {} without '{}'".format(skipped, what,
                                                           row.name))
    results += failed[:50]
    if len(failed) > 50:
        results.append(u"FAILED  ... and {} more".format(len(failed) - 50))
    return results


def turn_element(element, degrees):
    """Rotates a fixture around its insertion point, on its own work plane
    (level based: around the vertical; face hosted: around the face)."""
    location = element.Location
    if not isinstance(location, DB.LocationPoint):
        raise Exception(u"it has no single insertion point")
    point = location.Point
    try:
        direction = element.GetTransform().BasisZ
    except Exception:
        direction = DB.XYZ.BasisZ
    axis = DB.Line.CreateBound(point, point.Add(direction))
    DB.ElementTransformUtils.RotateElement(doc, element.Id, axis,
                                           math.radians(degrees))


def rotate_or_flip(items, degrees, flip):
    """flip: None (rotate by degrees), u"hand", u"facing" or u"plane"."""
    ok = 0
    failed = []
    with Txn(u"LC FIX: rotate / flip"):
        for item in items:
            try:
                element = item.element
                if getattr(element, "Pinned", False):
                    raise Exception(u"pinned - unpin it first")
                if flip is None:
                    turn_element(element, degrees)
                elif flip == u"hand":
                    if not element.CanFlipHand:
                        raise Exception(u"this family cannot flip left / right")
                    element.flipHand()
                elif flip == u"facing":
                    if not element.CanFlipFacing:
                        raise Exception(u"this family cannot flip front / back")
                    element.flipFacing()
                else:
                    if not getattr(element, "CanFlipWorkPlane", False):
                        raise Exception(u"its work plane cannot be flipped")
                    element.IsWorkPlaneFlipped = not element.IsWorkPlaneFlipped
                ok += 1
            except Exception as error:
                failed.append(u"FAILED  Id {}: {}".format(item.id, error))
    return ok, failed


class GroupRow(object):
    def __init__(self, value, count):
        self.value = value
        self.count = count


class FixWindow(forms.WPFWindow):
    def __init__(self, category_names, floating=False):
        forms.WPFWindow.__init__(self, XAML, literal_string=True)
        self.category_names = category_names
        self.floating = floating
        self.handler = REVIT_HANDLER or RevitActionHandler()
        self.revit_event = REVIT_EVENT if floating else None
        self.watch = None
        self.Title += u"   -   " + LC_FIX_VERSION
        if floating:
            self.Title += u"   (floating)"
        self.items = []
        self.filtered = []
        self.listed = []
        self.ticked = set()           # ids of ticked fixtures (all filters)
        self.syncing = False
        self.group = None
        self.filling = False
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
        for combo in (self.cbCategory, self.cbLevel, self.cbFamily,
                      self.cbType):
            combo.SelectionChanged += self.on_filter
            combo.DropDownClosed += self.on_filter
        self.txtSearch.TextChanged += self.on_filter
        self.groupList.SelectionChanged += self.on_group
        self.list.SelectionChanged += self.on_list_select
        self.list.PreviewMouseLeftButtonDown += self.on_list_mouse_down
        self.anchor = None            # SHIFT+click range starts here
        self.menu_row = None          # row right-clicked
        self.init_row_menu()
        self.list.MouseDoubleClick += self.on_zoom
        self.btnFixParam.Click += self.on_fix_param
        self.btnLinkJac.Click += self.on_link_jac
        (self.rbLvlType if type_level() else self.rbLvlInst).IsChecked = True
        self.rbLvlType.Checked += self.on_level
        self.rbLvlInst.Checked += self.on_level
        self.btnNewClass.Click += self.on_new_class
        self.btnApply.Click += self.on_apply
        self.rbAll.Checked += self.on_mode
        self.rbFix.Checked += self.on_mode
        self.rbJac.Checked += self.on_mode
        self.rbLoad.Checked += self.on_mode
        self.rbCircuit.Checked += self.on_mode
        self.rbLink.Checked += self.on_mode
        self.rbFam.Checked += self.on_mode
        self.cbPanel.SelectionChanged += self.on_panel
        self.cbCircuit.SelectionChanged += self.on_circuit_pick
        self.txtLoad.TextChanged += self.on_load_text
        self.btnSelectAll.Click += self.on_select_all
        self.btnSelectNone.Click += self.on_select_none
        self.btnZoom.Click += self.on_zoom
        self.btnFromOther.Click += self.on_from_other
        self.btnExcel.Click += self.on_excel
        self.btnLook.Click += lambda s, a: self.go_to_revit()
        self.btnFilter.Click += lambda s, a: self.filters.choose_column()
        self.request = None
        self.resume_preview = False
        self.filters = HeaderFilter(self.list, lambda: self.group_listed,
                                    self.fill_list_filtered)
        self.group_listed = []
        self.fam_parent = {}          # family key -> its FAMG_* group
        self.init_fixture_pane()

    # ---- basics ---------------------------------------------------------------
    def status(self, text):
        self.txtStatus.Text = text

    def run_in_revit(self, work, busy):
        if not self.floating:
            # Normal window: Revit API is available right here.
            self.status(busy)
            Mouse.OverrideCursor = System.Windows.Input.Cursors.Wait
            try:
                work(uidoc)
            except Exception as error:
                import traceback
                self.error_details = traceback.format_exc()
                self.on_revit_error(error)
            finally:
                Mouse.OverrideCursor = None
            return
        self.handler.queue.append((work, self.on_revit_error))
        result = self.revit_event.Raise()
        self.status(busy + u"  (waiting for Revit: {})".format(result))
        # Warn when Revit does not pick the job up.
        if self.watch is None:
            self.watch = System.Windows.Threading.DispatcherTimer()
            self.watch.Interval = System.TimeSpan.FromSeconds(4)
            self.watch.Tick += self.on_watch
        self.watch.Stop()
        self.watch.Start()

    def on_watch(self, sender, args):
        self.watch.Stop()
        if self.handler.queue:
            text = (u"Revit has not run the request yet: click once in "
                    u"the Revit view (press Esc there if a command is "
                    u"active). If it never runs, close LC FIX and "
                    u"SHIFT+click the LC FIX button - locked mode always "
                    u"works.")
            self.status(text)
            output.print_md(u"**LC FIX:** {}".format(text))

    def on_revit_error(self, error):
        Mouse.OverrideCursor = None
        self.pv_queued = False
        output.print_md(u"**LC FIX - failed:** `{}`".format(error))
        details = getattr(self, "error_details", u"") or u""
        self.error_details = u""
        if details:
            output.print_md(u"Details (please send a photo of this):")
            for line in details.splitlines()[-14:]:
                output.print_md(u"`{}`".format(line.strip() or u"."))
        # Re-read the model so the list shows what really happened.
        for item in self.items:
            try:
                item.read()
            except Exception:
                pass
        try:
            self.refresh()
        except Exception:
            pass
        self.status(u"Revit action failed: {}  - the list was re-read from "
                    u"the model; see the output window.".format(error))

    def load(self, items, message=u""):
        if not self.items and self.rbFix.IsChecked == True:
            self.group = FIX_ALL
        self.items = items
        self.fill_classes()
        self.fill_panels()
        self.filling = True
        try:
            self.set_items(self.cbCategory, [ALL] + sorted(
                set(i.category for i in items), key=natural_key))
            self.set_items(self.cbLevel, [ALL] + sorted(
                set(i.level for i in items), key=level_sort_key))
        finally:
            self.filling = False
        self.fill_family_filters()
        self.refresh()
        self.status(message or u"{} fixture(s) read.".format(len(items)))

    def fill_family_filters(self, reset_type=False):
        """Family combo: families of the chosen category / level. Type combo:
        'Family : Type' of the chosen family (all when no family);
        reset_type: a new family was picked -> Type back to (all)."""
        category = self.cbCategory.SelectedItem
        level = self.cbLevel.SelectedItem
        pool = [i for i in self.items
                if (category in (None, ALL) or i.category == category) and
                (level in (None, ALL) or i.level == level)]
        self.filling = True
        try:
            self.set_items(self.cbFamily, [ALL] + sorted(
                set(i.family for i in pool), key=natural_key))
            family = self.cbFamily.SelectedItem
            if family not in (None, ALL):
                pool = [i for i in pool if i.family == family]
            self.set_items(self.cbType, [ALL] + sorted(
                set(i.type_label for i in pool), key=natural_key))
            if reset_type:
                self.cbType.SelectedIndex = 0
        finally:
            self.filling = False

    @staticmethod
    def set_items(combo, values):
        current = combo.SelectedItem
        combo.Items.Clear()
        for value in values:
            combo.Items.Add(value)
        values = list(values)
        combo.SelectedIndex = values.index(current) if current in values \
            else 0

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

    def fill_panels(self):
        self.panels = project_panels()
        self.filling = True
        try:
            self.set_items(self.cbPanel, [u"(pick a panel)"] +
                           [label for label, _id in self.panels])
        finally:
            self.filling = False
        self.fill_circuits()

    def selected_panel_id(self):
        index = self.cbPanel.SelectedIndex - 1
        if 0 <= index < len(self.panels):
            return self.panels[index][1]
        return None

    def fill_circuits(self):
        panel_id = self.selected_panel_id()
        self.circuits = panel_circuits(panel_id) if panel_id else []
        self.cbCircuit.Items.Clear()
        for label in [NEW_ALL, NEW_EACH] + [l for l, _i in self.circuits]:
            self.cbCircuit.Items.Add(label)
        self.cbCircuit.SelectedIndex = 0

    @safe
    def on_panel(self, sender, args):
        if self.filling:
            return
        self.fill_circuits()
        if self.selected_panel_id() is not None:
            self.chkCircuit.IsChecked = True

    @safe
    def on_circuit_pick(self, sender, args):
        if self.selected_panel_id() is not None:
            self.chkCircuit.IsChecked = True

    # ---- parameter state -------------------------------------------------------
    def fill_param_state(self):
        level = level_word()
        missing = set(i.type_label for i in self.filtered
                      if i.param_kind == u"Missing")
        typed = set(i.type_label for i in self.filtered
                    if i.param_kind == wrong_kind())
        drives = [jac_drives(i) for i in self.filtered if i.has_connector]
        old = drives.count(False)
        self.btnLinkJac.Visibility = (
            System.Windows.Visibility.Visible if drives
            else System.Windows.Visibility.Collapsed)
        if old:
            note = (u"\nConnector: {} fixture(s) do NOT get their Load "
                    u"Classification from JAC_EL [{}] - click 'Make JAC_EL "
                    u"drive the connector'.".format(old, level))
        elif drives.count(None):
            note = (u"\nConnector: not checked yet for {} fixture(s) - 'Make "
                    u"JAC_EL drive the connector' checks the families and "
                    u"links the connector to JAC_EL [{}].".format(
                        drives.count(None), level))
        else:
            note = u""
        if not missing and not typed:
            self.txtParam.Text = (u"OK - '{}' is {} parameter on every "
                                  u"listed fixture{}.".format(
                                      self.param_name(),
                                      u"a TYPE" if type_level()
                                      else u"an INSTANCE",
                                      u" (one value per family type)"
                                      if type_level() else u"") + note)
            self.paramBox.Background = brush("#FFFBEB" if old else "#ECFDF5")
            self.paramBox.BorderBrush = brush("#D97706" if old else "#16A34A")
            self.btnFixParam.Visibility = System.Windows.Visibility.Collapsed
        else:
            parts = []
            if missing:
                parts.append(u"{} family type(s) do NOT have it".format(
                    len(missing)))
            if typed:
                parts.append(u"{} family type(s) have it as {}".format(
                    len(typed),
                    u"an INSTANCE parameter (each fixture its own value)"
                    if type_level() else
                    u"a TYPE parameter (one value for the whole type)"))
            if type_level():
                how = (u"it is added as a TYPE parameter and INSTANCE becomes "
                       u"TYPE - each family type gets the value most of its "
                       u"fixtures have")
            else:
                how = (u"it is added as an INSTANCE parameter and TYPE "
                       u"becomes INSTANCE - every fixture keeps its value")
            self.txtParam.Text = (
                u"'{}' is not ready on the listed fixtures:   {}.   Click "
                u"'Fix parameter': {}.".format(
                    self.param_name(), u"   |   ".join(parts), how) + note)
            self.paramBox.Background = brush("#FEF2F2")
            self.paramBox.BorderBrush = brush("#DC2626")
            self.btnFixParam.Visibility = System.Windows.Visibility.Visible

    @staticmethod
    def param_name():
        definition, _binding = project_binding()
        return definition.Name if definition is not None else JAC_PARAM_NAME

    @safe
    def on_fix_param(self, sender, args):
        def work(active_uidoc):
            need = [i for i in self.filtered if i.param_kind != jac_level()]
            results = fix_parameter(need, item_categories(need))
            self.finish(u"Parameter", u"Parameter fixed.", results)
        self.run_in_revit(work, u"Fixing the parameter...")

    @safe
    def on_level(self, sender, args):
        """JAC_EL per family TYPE or per INSTANCE (remembered)."""
        level = LEVEL_TYPE if self.rbLvlType.IsChecked == True \
            else LEVEL_INSTANCE
        if level == jac_level():
            return
        save_level(level)
        for item in self.items:
            item.flag()
            item.read_links()
        self.refresh()
        self.status(u"JAC_EL is now set per {} - fixtures that have it as {} "
                    u"are listed under 'Need fixing' (group 2).".format(
                        u"family TYPE" if type_level() else u"INSTANCE",
                        level_word(wrong_kind())))

    # ---- filtering ------------------------------------------------------------
    @safe
    def on_filter(self, sender, args):
        if self.filling:
            return
        if sender is not self.cbType and sender is not self.txtSearch:
            self.fill_family_filters(reset_type=sender is self.cbFamily)
        self.refresh()

    def refresh(self):
        category = self.cbCategory.SelectedItem
        level = self.cbLevel.SelectedItem
        family = self.cbFamily.SelectedItem
        family_type = self.cbType.SelectedItem
        search = (self.txtSearch.Text or u"").strip().lower()

        def ok(item):
            if category not in (None, ALL) and item.category != category:
                return False
            if level not in (None, ALL) and item.level != level:
                return False
            if family not in (None, ALL) and item.family != family:
                return False
            if family_type not in (None, ALL) and \
                    item.type_label != family_type:
                return False
            if search and search not in u" ".join(
                    [item.family, item.type_name, item.room, item.mark,
                     str(item.id), item.value, item.comments,
                     item.circuit_text]).lower():
                return False
            return True
        self.filtered = [i for i in self.items if ok(i)]
        counts = {}
        for item in self.filtered:
            for key in self.group_keys(item):
                counts[key] = counts.get(key, 0) + 1
        self.group_params = {}
        if self.rbAll.IsChecked == True or self.rbJac.IsChecked == True:
            for item in self.filtered:
                for name, value in item.sources():
                    if self.rbJac.IsChecked == True and \
                            not JAC_PARAM_PATTERN.match(name):
                        continue
                    params = self.group_params.setdefault(value, {})
                    params[name] = params.get(name, 0) + 1
        fam_mode = self.rbFam.IsChecked == True
        fam_count = {}
        if fam_mode:
            for key, group in self.fam_parent.items():
                if key in counts:
                    fam_count[group] = fam_count.get(group, 0) + 1
        if self.rbLink.IsChecked == True:
            ordered = sorted(counts, key=lambda v: (
                not v.startswith(LINK_CLASS), NOT_CHECKED in v,
                link_group_color(v) == "#64748B", natural_key(v)))
        elif fam_mode:
            parent = self.fam_parent
            ordered = sorted(counts, key=lambda v: (
                FAMG_ORDER.index(parent.get(v, v)), v in parent,
                natural_key(v)))
        elif self.rbLoad.IsChecked == True:
            ordered = sorted(counts, key=lambda v: (
                v != NO_LOAD, v.startswith(u"("), load_from_label(v)))
        elif self.rbCircuit.IsChecked == True:
            ordered = sorted(counts, key=lambda v: (
                v != NO_CIRCUIT, v.startswith(u"("), natural_key(v)))
        elif self.rbFix.IsChecked == True:
            ordered = [v for v in FIX_ORDER if v in counts]
        else:
            ordered = sorted(counts, key=lambda v: (
                v != EMPTY, is_approved_class(v), natural_key(v)))
        self.filling = True
        try:
            self.groupList.Items.Clear()
            self.group_values = [None]
            self.groupList.Items.Add(self.group_item(
                u"All fixtures", len(self.filtered), "#1E293B"))
            changed = sum(1 for i in self.filtered if i.change)
            if changed:
                self.group_values.append(CHANGED)
                self.groupList.Items.Add(self.group_item(
                    u"Changed just now", changed, "#1D4ED8"))
            missed = sum(1 for i in self.filtered
                         if i.change.endswith(u"NOT APPLIED"))
            if missed:
                self.group_values.append(NOT_DONE)
                self.groupList.Items.Add(self.group_item(
                    u"Not updated", missed, "#B91C1C"))
            self.group_values += ordered
            for value in ordered:
                if self.rbLoad.IsChecked == True:
                    bad = value == NO_LOAD
                elif self.rbCircuit.IsChecked == True:
                    bad = value == NO_CIRCUIT
                elif self.rbFix.IsChecked == True:
                    bad = value != FIX_OK
                else:
                    bad = value == EMPTY or not is_approved_class(value)
                params = self.group_params.get(value)
                note = [u"\u2022 {}:   {}".format(n, c) for n, c in sorted(
                    params.items(), key=lambda pair: -pair[1])] \
                    if params else None
                color = link_group_color(value) \
                    if self.rbLink.IsChecked == True \
                    else ("#B91C1C" if bad else "#15803D")
                if fam_mode:
                    color = famg_color(
                        self.fam_parent.get(value, value))
                    if value in fam_count:
                        note = u"{} - click one below to list its " \
                               u"fixtures".format(
                                   families_text(fam_count[value]))
                self.groupList.Items.Add(self.group_item(
                    value, counts[value], color, note))
            index = self.group_values.index(self.group) \
                if self.group in self.group_values else 0
            self.group = self.group_values[index]
            self.groupList.SelectedIndex = index
        finally:
            self.filling = False
        self.txtGroupHint.Text = GROUP_HINTS[self.mode_key()]
        self.fill_list()
        self.fill_param_state()

    def mode_key(self):
        if self.rbLink.IsChecked == True:
            return u"link"
        if self.rbFam.IsChecked == True:
            return u"fam"
        if self.rbLoad.IsChecked == True:
            return u"load"
        if self.rbCircuit.IsChecked == True:
            return u"circuit"
        if self.rbFix.IsChecked == True:
            return u"fix"
        if self.rbJac.IsChecked == True:
            return u"jac"
        return u"all"

    def group_keys(self, item):
        """Groups a fixture is listed under (left panel)."""
        if self.rbLink.IsChecked == True:
            return [LINK_CLASS + item.class_from, LINK_LOAD + item.load_from]
        if self.rbFam.IsChecked == True:
            group = family_jac_group(item)
            key = family_key(item)
            self.fam_parent[key] = group
            return [group, key]
        if self.rbLoad.IsChecked == True:
            return [item.load_text]
        if self.rbFix.IsChecked == True:
            keys = []
            if item.param_kind == u"Missing":
                keys.append(FIX_MISSING)
            elif item.param_kind != jac_level():
                keys.append(FIX_TYPE if item.param_kind == u"Type"
                            else FIX_INST)
            if not item.value or not is_approved_class(item.value):
                keys.append(FIX_NOJAC)
            if jac_drives(item) is False:
                keys.append(FIX_LINK)
            if keys:
                return [FIX_ALL] + keys
            return [FIX_OK]
        if self.rbCircuit.IsChecked == True:
            if item.panel == NO_CIRCUIT:
                return [item.circuit_text]
            return [item.panel]
        if self.rbJac.IsChecked == True:
            return [item.value or EMPTY]
        keys = set()
        if item.value:
            keys.add(item.value)
        keys.update(item.connector_names)
        keys.update(v for _n, _k, v in item.others if v)
        return list(keys) or [EMPTY]

    @safe
    def on_mode(self, sender, args):
        load_mode = self.rbLoad.IsChecked == True
        circuit_mode = self.rbCircuit.IsChecked == True
        self.chkLoad.IsChecked = load_mode
        self.chkCircuit.IsChecked = circuit_mode
        self.chkClass.IsChecked = not load_mode and not circuit_mode
        if not getattr(self, "items", None):
            return
        if self.rbLink.IsChecked == True:
            self.group = None
            self.refresh()
            self.check_links(self.items)
            return
        if self.rbFam.IsChecked == True:
            self.fam_parent = {}
            self.group = FAMG_NONE
            self.refresh()
            self.check_links(self.items, everything=True)
            return
        if load_mode and any(i.load_missing for i in self.filtered):
            self.group = NO_LOAD
        elif circuit_mode and any(i.circuit_missing for i in self.filtered):
            self.group = NO_CIRCUIT
        elif self.rbFix.IsChecked == True:
            self.group = FIX_ALL
        else:
            self.group = None
        self.refresh()

    @safe
    def on_load_text(self, sender, args):
        if (self.txtLoad.Text or u"").strip():
            self.chkLoad.IsChecked = True

    @staticmethod
    def group_item(label, count, color, note=None):
        block = TextBlock()
        block.TextWrapping = System.Windows.TextWrapping.Wrap
        block.MaxWidth = 270
        block.Margin = Thickness(2, 3, 2, 3)
        head = Run(u"{}   ({})".format(label, count))
        head.Foreground = brush(color)
        head.FontWeight = System.Windows.FontWeights.SemiBold
        block.Inlines.Add(head)
        for line in (note if isinstance(note, list) else
                     [note] if note else []):
            block.Inlines.Add(LineBreak())
            small = Run(line)
            small.Foreground = brush("#7C3AED")
            small.FontSize = 11
            block.Inlines.Add(small)
        return block

    @safe
    def on_group(self, sender, args):
        if self.filling:
            return
        index = self.groupList.SelectedIndex
        if 0 <= index < len(self.group_values):
            self.group = self.group_values[index]
            self.fill_list()

    def fill_list(self):
        if self.group is None:
            self.listed = list(self.filtered)
        elif self.group == CHANGED:
            self.listed = [i for i in self.filtered if i.change]
        elif self.group == NOT_DONE:
            self.listed = [i for i in self.filtered
                           if i.change.endswith(u"NOT APPLIED")]
        else:
            self.listed = [i for i in self.filtered
                           if self.group in self.group_keys(i)]
        value_mode = self.rbAll.IsChecked == True or \
            self.rbJac.IsChecked == True
        value_group = value_mode and \
            self.group not in (None, CHANGED, NOT_DONE, EMPTY)
        for item in self.listed:
            item.found_in = item.where(self.group if value_group else None)
        self.group_listed = self.listed
        self.fill_list_filtered()

    def fill_list_filtered(self):
        """Applies the column-heading filters to the group's fixtures."""
        self.listed = self.filters.apply(self.group_listed)
        self.syncing = True
        try:
            shown = self.listed[:ROW_LIMIT]
            self.list.ItemsSource = List[object](shown)
            for item in shown:
                if item.id in self.ticked:
                    self.list.SelectedItems.Add(item)
        finally:
            self.syncing = False
        self.update_ticked()
        self.txtList.Text = u"{1} fixture(s){0}  -  click = tick / untick,  SHIFT+click = tick a range,  right-click = same family type / family,  double-click = zoom in Revit{2}".format(
            u"" if self.group is None else (
                u" changed just now" if self.group == CHANGED
                else u" NOT updated" if self.group == NOT_DONE
                else u" in '{}'".format(self.group)),
            len(self.listed),
            u"  (first {} shown - Apply uses all)".format(ROW_LIMIT)
            if len(self.listed) > ROW_LIMIT else u"")
        if self.filters.filters:
            self.txtList.Text += u"     COLUMN FILTER: {}  ({} of {})".format(
                self.filters.describe(), len(self.listed),
                len(self.group_listed))

    # ---- set value -------------------------------------------------------------
    @safe
    def on_new_class(self, sender, args):
        name = forms.ask_for_string(
            default=u"{}_".format(APPROVED_PREFIXES[0]),
            prompt=u"Name of the new load classification:", title=TITLE)
        if not name or not name.strip():
            return
        name = name.strip()

        def work(active_uidoc):
            results = []
            get_or_create_classifications([name], results)
            self.fill_classes(select=find_classification(name).Name)
            self.status(results[0] if results else
                        u"'{}' already exists - selected.".format(name))
        self.run_in_revit(work, u"Creating '{}'...".format(name))

    def apply(self, items):
        if not items:
            self.status(u"No fixtures to set.")
            return
        set_class = self.chkClass.IsChecked == True
        set_load = self.chkLoad.IsChecked == True
        set_circuit = self.chkCircuit.IsChecked == True
        if not set_class and not set_load and not set_circuit:
            self.status(u"Tick Classification, Apparent load and / or "
                        u"Circuit.")
            return
        panel_id = target = circuit_label = None
        if set_circuit:
            panel_id = self.selected_panel_id()
            if panel_id is None:
                self.status(u"Pick the panel the fixtures go on.")
                return
            panel_label = self.panels[self.cbPanel.SelectedIndex - 1][0] \
                .split(u"   [")[0]
            index = self.cbCircuit.SelectedIndex
            if index <= 0:
                target = NEW_ALL
                circuit_label = u"{} / new".format(panel_label)
            elif index == 1:
                target = NEW_EACH
                circuit_label = u"{} / new (own)".format(panel_label)
            else:
                label, target = self.circuits[index - 2]
                circuit_label = u"{} / {}".format(
                    panel_label, label.split(u"  -  ")[0])
        name = class_id = None
        if set_class:
            index = self.cbClass.SelectedIndex
            if index < 0 or index >= len(self.classes):
                self.status(u"Pick the classification to set (New... creates "
                            u"one).")
                return
            name, class_id = self.classes[index]
            if not is_approved_class(name) and not forms.alert(
                    u"'{}' is not {} - use it anyway?".format(
                        name, approved_label()),
                    title=TITLE, yes=True, no=True):
                return
        load = None
        if set_load:
            load = parse_va(self.txtLoad.Text)
            if load is None or load <= 0:
                self.status(u"Type the apparent load in VA (e.g. 36, or 1.2k "
                            u"for 1200 VA).")
                return
        write_conn = self.chkConn.IsChecked == True
        what = u" + ".join(([u"'{}'".format(name)] if set_class else []) +
                           ([format_va(load)] if set_load else []) +
                           ([u"circuit {}".format(circuit_label)]
                            if set_circuit else []))
        entries = [(i, name if set_class else None, load) for i in items]
        def answered(answer):
            if answer == LOOK:
                self.go_to_revit(resume_preview=True)
                return
            if not answer:
                self.status(u"Cancelled - nothing changed.")
                return
            changes = change_list(entries, circuit_label)

            def work(active_uidoc):
                results = []
                summary = []
                need = [i for i in items if i.param_kind != jac_level()]
                if set_class and need:
                    # Final fix in one go: add the parameter where missing and
                    # make TYPE parameters INSTANCE, then write the value.
                    results += fix_parameter(need, item_categories(need))
                    for item in need:
                        item.read()
                    summary.append(u"Parameter fixed on {} fixture(s).".format(
                        len(need)))
                if set_class:
                    classification = doc.GetElement(class_id)
                    text, more = apply_pairs(
                        [(i, classification) for i in items], True, write_conn,
                        item_categories(items))
                    results += more
                    summary.append(text)
                if set_load:
                    done = write_connector([(i, load) for i in items], results,
                                           "load")
                    summary.append(u"Apparent load {} set on {} fixture(s)."
                                   .format(format_va(load), done))
                if set_circuit:
                    done = connect_circuits(items, panel_id, target, results)
                    summary.append(u"{} fixture(s) connected to {}.".format(
                        done, circuit_label))
                    self.fill_circuits()
                self.finish(u"Set {}".format(what), u"  ".join(summary), results,
                            items, changes)
            self.run_in_revit(work, u"Setting {}...".format(what))

        ask_preview(self, answered,
                    u"Set {} on {} fixture(s)".format(what, len(items)),
                    entries, write_conn, self.param_name(), circuit_label)

    def go_to_revit(self, resume_preview=False):
        """Hides the window: main() then lets the user work in Revit (pan,
        zoom, orbit, select) and shows the window again."""
        if self.floating:
            self.status(u"The window is floating - Revit is already usable.")
            return
        self.request = LOOK
        self.resume_preview = resume_preview
        self.Hide()          # ends ShowDialog; main() takes over

    def back_from_revit(self, picked):
        """picked: element ids selected in Revit (None = Esc, keep ticks)."""
        if picked is not None:
            known = set(i.id for i in self.items)
            self.ticked = set(v for v in picked if v in known)
        self.fill_list()
        self.status(u"Back from Revit - {} fixture(s) ticked.".format(
            len(self.ticked)))
        if self.resume_preview and self.ticked:
            self.resume_preview = False
            self.Dispatcher.BeginInvoke(System.Action(
                lambda: self.apply(self.ticked_items())))
        self.resume_preview = False

    def ticked_items(self):
        return [i for i in self.items if i.id in self.ticked]

    def update_ticked(self):
        count = len(self.ticked)
        hidden = count - sum(1 for i in self.listed if i.id in self.ticked)
        self.txtSelected.Text = u"{} fixture(s) ticked{}".format(
            count, u"  ({} not in this list)".format(hidden) if hidden
            else u"")
        self.btnApply.Content = u"Preview & apply to {} ticked".format(count)
        self.btnApply.IsEnabled = count > 0

    @safe
    def on_apply(self, sender, args):
        if not self.ticked:
            self.status(u"Tick the fixtures to fix first (click rows, or "
                        u"'Tick all listed').")
            return
        self.apply(self.ticked_items())

    @safe
    def on_select_all(self, sender, args):
        for item in self.listed:
            self.ticked.add(item.id)
        self.fill_list()

    @safe
    def on_select_none(self, sender, args):
        self.ticked.clear()
        self.fill_list()

    @safe
    def on_from_other(self, sender, args):
        rows = [i for i in self.ticked_items() if i.others]
        if not self.ticked:
            self.status(u"Tick the fixtures to fill first.")
            return
        sources = sorted(set(n for i in rows for n, _k, v in i.others if v),
                         key=natural_key)
        if not sources:
            self.status(u"The ticked fixtures have no other classification "
                        u"parameter with a value.")
            return
        source = forms.SelectFromList.show(
            sources, title=u"Take the value from which parameter?",
            button_name=u"Next", multiselect=False, width=460, height=380)
        if not source:
            return
        rows = [i for i in rows if i.other_value(source)]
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
            as_is = u"= use '{}' as it is".format(value)
            skip = u"(skip)"
            choice = forms.SelectFromList.show(
                [n for n in names if is_approved_class(n)] + [as_is, skip],
                title=u"'{}' = '{}' ({} fixtures) -> which {} "
                u"classification?".format(
                    source, value, sum(1 for i in rows
                                       if i.other_value(source) == value),
                    approved_label()),
                button_name=u"Use", multiselect=False, width=600,
                height=460)
            if choice is None:
                return
            if choice == skip:
                continue
            mapping[value] = value.strip() if choice == as_is else choice
            if choice == as_is:
                create.append(value.strip())
        rows = [i for i in rows if i.other_value(source) in mapping]
        if not rows:
            return
        write_conn = self.chkConn.IsChecked == True
        def answered(answer):
            if answer == LOOK:
                self.go_to_revit()
                return
            if not answer:
                self.status(u"Cancelled - nothing changed.")
                return
            before = change_list([(i, mapping[i.other_value(source)], None)
                                  for i in rows])

            def work(active_uidoc):
                results = []
                classes = get_or_create_classifications(
                    list(set(mapping.values())), results)
                pairs = [(i, classes[mapping[i.other_value(source)].lower()])
                         for i in rows]
                summary, more = apply_pairs(pairs, True, write_conn,
                                            item_categories(rows))
                self.fill_classes()
                self.finish(u"Fill from '{}'".format(source), summary,
                            results + more, rows, before)
            self.run_in_revit(work, u"Filling from '{}'...".format(source))

        ask_preview(self, answered,
                    u"Fill from '{}' on {} fixture(s)".format(source,
                                                              len(rows)),
                    [(i, mapping[i.other_value(source)], None) for i in rows],
                    write_conn, self.param_name())

    def finish(self, title, summary, results, items=None, changes=None):
        _TYPE_PARAMS.clear()
        output.print_md(u"## LC FIX - {}".format(title))
        output.print_md(summary)
        for line in results:
            output.print_md(u"- `{}`".format(line))
        unread = 0
        for item in (items if items is not None else self.items):
            try:
                item.read()
            except Exception:
                unread += 1
        if unread:
            results.append(u"NOTE    {} fixture(s) could not be re-read - "
                           u"click Re-read if values look old".format(unread))
            output.print_md(u"- `{}`".format(results[-1]))
        self.refresh_revit(items)
        if changes is not None:
            self.ticked.clear()
            for item in self.items:
                item.change = u""
            mark_changes(changes)
            self.group = CHANGED
        self.refresh()
        failed = sum(1 for line in results if line.startswith(u"FAILED"))
        if changes is not None:
            done = sum(1 for c in changes if c[0].change.endswith(u"\u2714"))
            missed = len(changes) - done
            text = u"Checked in the model: {} of {} fixture(s) updated.".format(
                done, len(changes))
            if missed:
                text += (u"  {} NOT updated - see 'Not updated' (left) and "
                         u"the output window for the reason.".format(missed))
            self.status(text)
        else:
            self.status(summary + (u"  {} failed - see the output window."
                                   .format(failed) if failed else u""))

    # ---- JAC_EL drives the connector (every family) -----------------------
    @safe
    def on_link_jac(self, sender, args):
        scope = self.ticked_items() or list(self.filtered)
        where = u"ticked" if self.ticked else u"listed"
        families = {}
        for item in scope:
            if item.has_connector:
                families.setdefault(item.family_id, []).append(item)
        if not families:
            self.status(u"No {} fixture has a power connector.".format(where))
            return
        if self.jac_is_type_binding():
            return
        unchecked = [f for f in families
                     if u"params" not in (_FAMILY_LINKS.get(f) or {})]
        if len(unchecked) > 10 and not forms.alert(
                u"{} {} fixture(s) with a power connector, in {}.\n\nLC FIX "
                u"first opens {} READ ONLY (about {} seconds) to see what "
                u"drives each connector. Nothing is changed yet: you see the "
                u"plan first and can untick families.\n\nContinue?".format(
                    sum(len(m) for m in families.values()), where,
                    families_text(len(families)),
                    families_text(len(unchecked)),
                    max(1, int(len(unchecked) * 0.5))),
                title=TITLE, yes=True, no=True):
            return

        def work(active_uidoc):
            self.link_jac_families(families)
        self.run_in_revit(work, u"Reading {}...".format(
            families_text(len(families))))

    def jac_is_type_binding(self):
        """True (and a message) when the project parameter is not the chosen
        kind (TYPE / INSTANCE)."""
        _definition, binding = project_binding()
        if binding is None:
            return False
        is_type = isinstance(binding, DB.TypeBinding)
        if is_type != type_level():
            forms.alert(u"'{}' is {} project parameter but JAC_EL is set per "
                        u"{} (card 1). Click 'Fix parameter' first (values "
                        u"are kept), then run this again.".format(
                            self.param_name(),
                            u"a TYPE" if is_type else u"an INSTANCE",
                            level_word()), title=TITLE)
            return True
        return False

    @safe
    def on_pv_jac(self, sender, args):
        """Fixture panel: JAC_EL drives the connector of the shown fixture's
        family (plan + confirmation first)."""
        item = self.current
        if item is None or not item.has_connector:
            self.status(u"Click a fixture with a power connector first.")
            return
        if self.jac_is_type_binding():
            return
        members = [i for i in self.items
                   if i.family_id == item.family_id and i.has_connector]
        families = {item.family_id: members or [item]}

        def work(active_uidoc):
            self.link_jac_families(families)
        self.run_in_revit(work, u"Reading family '{}'...".format(
            item.family))

    def link_jac_families(self, families):
        """(Revit API context) reads the families, shows the plan, then edits
        the families the user keeps ticked."""
        everyone = {}
        for item in self.items:
            if item.family_id in families:
                everyone.setdefault(item.family_id, []).append(item)
        with progress_bar(TITLE + u" - reading {}...".format(
                families_text(len(families)))) as bar:
            for index, (family_id, members) in enumerate(families.items()):
                for item in everyone.get(family_id, members):
                    try:
                        item.read()
                    except Exception:
                        pass
                info = _FAMILY_LINKS.get(family_id)
                if info is None or u"params" not in info:
                    _FAMILY_LINKS.pop(family_id, None)
                    try:
                        family_links(members[0].element.Symbol.Family)
                    except Exception as error:
                        _FAMILY_LINKS[family_id] = {
                            u"class": None, u"load": None, u"params": {},
                            u"error": u"{}".format(error)}
                bar.update_progress(index + 1, len(families))
        target = jac_target()
        plans = []
        for family_id, members in families.items():
            plan = FamilyPlan(family_id, members,
                              everyone.get(family_id, members))
            decide_plan(plan, _FAMILY_LINKS.get(family_id), target)
            plans.append(fill_plan_values(plan))
        for item in self.items:
            item.read_links()
        order = (L_RENAME, L_LINK, L_ADD, L_INSTANCE, L_TYPE, L_COPY, L_SKIP,
                 L_OK)
        plans.sort(key=lambda p: (order.index(p.action),
                                  natural_key(p.family_name)))
        todo = [p for p in plans if p.action not in (L_OK, L_SKIP)]
        ok = sum(1 for p in plans if p.action == L_OK)
        output.print_md(u"## LC FIX - {} drives the connector  (plan)".format(
            target[u"name"]))
        output.print_md(
            u"Connector already driven by {} [INSTANCE] (OK): {}.  Cannot be "
            u"linked and nothing to fill (SKIP): {}.".format(
                target[u"name"], families_text(ok),
                families_text(sum(1 for p in plans if p.action == L_SKIP))))
        output.print_md(plan_table(plans))
        if not todo:
            self.refresh()
            self.status(u"Nothing to change: {} already OK (JAC_EL "
                        u"[{}]){} - see the output window.".format(
                            families_text(ok), level_word(),
                            u", the others cannot be linked" if ok < len(plans)
                            else u""))
            return
        if len(todo) == 1:
            chosen = todo      # one family: straight to the confirmation
        else:
            chosen = forms.SelectFromList.show(
                [PlanItem(p, checked=True) for p in todo],
                title=u"{} drives the connector:  {} to change, {} already "
                      u"OK  -  untick families to leave them out (details in "
                      u"the output window)".format(
                          target[u"name"], families_text(len(todo)), ok),
                button_name=u"Next", multiselect=True, width=1200,
                height=640)
        if not chosen:
            self.refresh()
            self.status(u"Cancelled - nothing changed.")
            return
        question = plan_question(chosen, target)
        if len(chosen) == 1:
            question = u"{}\n{}\n\n{}".format(
                chosen[0].family_name, chosen[0].what, question)
        if not forms.alert(question, title=TITLE, yes=True, no=True):
            self.refresh()
            self.status(u"Cancelled - nothing changed.")
            return
        results = []
        changed = run_links(chosen, target, results)
        if len(chosen) <= 5:
            # Re-read the edited families so the columns / fixture panel
            # show what drives the connector now.
            for plan in chosen:
                try:
                    family_links(plan.members[0].element.Symbol.Family)
                except Exception:
                    pass
        self.finish(
            u"{} drives the connector".format(target[u"name"]),
            u"{} edited - {} fixture(s) written into JAC_EL.".format(
                families_text(changed), sum(len(p.values) for p in chosen)),
            results, [i for p in chosen for i in p.everyone],
            plan_changes(chosen))

    def refresh_revit(self, items):
        """Selects the changed fixtures so the Properties palette shows the
        new values, and redraws the view."""
        try:
            ids = [i.element_id for i in (items or [])][:5000]
            if ids:
                uidoc.Selection.SetElementIds(List[DB.ElementId](ids))
            uidoc.RefreshActiveView()
        except Exception:
            pass

    # ---- Revit ---------------------------------------------------------------
    def zoom_ids(self, ids):
        ids = list(ids)
        if not ids:
            return

        def work(active_uidoc):
            collection = List[DB.ElementId](ids)
            active_uidoc.Selection.SetElementIds(collection)
            active_uidoc.ShowElements(collection)
            self.status(u"{} fixture(s) shown in Revit.".format(len(ids)))
        self.run_in_revit(work, u"Showing in Revit...")

    @safe
    def on_list_select(self, sender, args):
        if self.syncing:
            return
        for item in args.AddedItems:
            self.ticked.add(item.id)
        for item in args.RemovedItems:
            self.ticked.discard(item.id)
        self.update_ticked()
        clicked = list(args.AddedItems) or list(args.RemovedItems)
        if clicked and isinstance(clicked[-1], Item):
            self.show_fixture(clicked[-1])

    # ---- SHIFT+click range, same family type / family -------------------
    def tick_rows(self, rows, on=True):
        """Ticks (on) or unticks rows and keeps the list's ticks in step
        without redrawing it (the scroll position stays)."""
        visible = set(i.id for i in self.listed[:ROW_LIMIT])
        selected = self.list.SelectedItems
        self.syncing = True
        try:
            for row in rows:
                if on:
                    self.ticked.add(row.id)
                else:
                    self.ticked.discard(row.id)
                if row.id not in visible:
                    continue
                if on and not selected.Contains(row):
                    selected.Add(row)
                elif not on and selected.Contains(row):
                    selected.Remove(row)
        finally:
            self.syncing = False
        self.update_ticked()

    @safe
    def on_list_mouse_down(self, sender, args):
        row = getattr(args.OriginalSource, "DataContext", None)
        if not isinstance(row, Item):
            return
        shift = (Keyboard.Modifiers & ModifierKeys.Shift) == \
            ModifierKeys.Shift
        ids = [i.id for i in self.listed]
        if not shift or self.anchor is None or self.anchor.id not in ids or \
                row.id not in ids:
            self.anchor = row      # a normal click: the list ticks the row
            return
        args.Handled = True        # SHIFT: the whole range takes the anchor's
        first, last = sorted((ids.index(self.anchor.id), ids.index(row.id)))
        on = self.anchor.id in self.ticked
        rows = self.listed[first:last + 1]
        self.tick_rows(rows, on)
        self.show_fixture(row)
        self.status(u"SHIFT+click: {} fixture(s) {} (rows {} - {}).".format(
            len(rows), u"ticked" if on else u"unticked", first + 1, last + 1))

    def init_row_menu(self):
        """Right-click menu of the list rows."""
        self.row_menu = {}
        menu = ContextMenu()
        for key, handler in (
                (u"tick_type", lambda s, a: self.menu_tick(u"type", True)),
                (u"tick_family", lambda s, a: self.menu_tick(u"family", True)),
                (u"untick_type", lambda s, a: self.menu_tick(u"type", False)),
                (None, None),
                (u"show_type", lambda s, a: self.menu_show(u"type")),
                (u"show_family", lambda s, a: self.menu_show(u"family")),
                (u"show_all", lambda s, a: self.menu_show(None)),
                (None, None),
                (u"revit_type", lambda s, a: self.menu_revit())):
            if key is None:
                menu.Items.Add(Separator())
                continue
            entry = MenuItem()
            entry.Header = TextBlock()      # (no '_' access keys in names)
            entry.Click += handler
            menu.Items.Add(entry)
            self.row_menu[key] = entry
        self.list.ContextMenu = menu
        self.list.ContextMenuOpening += self.on_row_menu

    def same_rows(self, row, what):
        if what == u"type":
            return [i for i in self.listed if i.type_label == row.type_label]
        return [i for i in self.listed if i.family_id == row.family_id]

    @safe
    def on_row_menu(self, sender, args):
        row = getattr(args.OriginalSource, "DataContext", None)
        if not isinstance(row, Item):
            row = self.current
        if not isinstance(row, Item):
            args.Handled = True
            return
        self.menu_row = row
        types = len(self.same_rows(row, u"type"))
        families = len(self.same_rows(row, u"family"))
        everywhere = sum(1 for i in self.items
                         if i.type_label == row.type_label)
        texts = {
            u"tick_type": u"Tick all of this TYPE in the list:   {}   ({})"
                          .format(row.type_label, types),
            u"tick_family": u"Tick all of this FAMILY in the list:   {}   "
                            u"({})".format(row.family, families),
            u"untick_type": u"Untick all of this TYPE   ({})".format(types),
            u"show_type": u"Show only this type   (Type filter)",
            u"show_family": u"Show only this family   (Family filter)",
            u"show_all": u"Show all families and types",
            u"revit_type": u"Select all of this type in Revit   ({} in the "
                           u"loaded categories)".format(everywhere),
        }
        for key, entry in self.row_menu.items():
            entry.Header.Text = texts[key]
        filtered = self.cbFamily.SelectedItem not in (None, ALL) or \
            self.cbType.SelectedItem not in (None, ALL)
        self.row_menu[u"show_all"].IsEnabled = filtered

    def menu_tick(self, what, on):
        row = self.menu_row
        if row is None:
            return
        rows = self.same_rows(row, what)
        self.tick_rows(rows, on)
        self.status(u"{} fixture(s) of {} '{}' {}.".format(
            len(rows), what, row.type_label if what == u"type"
            else row.family, u"ticked" if on else u"unticked"))

    def menu_show(self, what):
        """Sets the Family / Type filters to the right-clicked row."""
        row = self.menu_row
        self.filling = True
        try:
            self.cbFamily.SelectedItem = row.family if what and row \
                else ALL
        finally:
            self.filling = False
        self.fill_family_filters(reset_type=True)
        self.filling = True
        try:
            self.cbType.SelectedItem = row.type_label \
                if what == u"type" and row else ALL
        finally:
            self.filling = False
        self.refresh()

    def menu_revit(self):
        row = self.menu_row
        if row is None:
            return
        same = [i for i in self.items if i.type_label == row.type_label]
        listed = set(i.id for i in self.listed)
        self.tick_rows([i for i in same if i.id in listed], True)
        self.zoom_ids([i.element_id for i in same])

    @safe
    def on_zoom(self, sender, args):
        if sender is self.list:
            item = getattr(args.OriginalSource, "DataContext", None)
            if isinstance(item, Item):
                self.zoom_ids([item.element_id])
            return
        ids = [i.element_id for i in self.ticked_items()]
        if not ids:
            self.status(u"Tick fixtures first.")
            return
        self.zoom_ids(ids)

    @safe
    def on_excel(self, sender, args):
        if not self.listed:
            return
        path = forms.save_file(file_ext="xlsx", default_name=u"LC fix {}"
                               .format(datetime.datetime.now().strftime(
                                   "%Y-%m-%d %H%M")))
        if not path:
            return
        columns = [u"JAC_EL_Load Classification (instance)",
                   u"Also found in (parameter = value)",
                   u"Apparent load", u"Panel / circuit",
                   u"Level", u"Room", u"Comments",
                   u"Category", u"Family",
                   u"Type", u"Parameter", u"Revit connector",
                   u"Other classification parameters", u"Mark", u"Id",
                   u"Classification from", u"Apparent load from"]
        rows = [[i.value_label, i.where(), i.load_text, i.circuit_text,
                 i.level,
                 i.room, i.comments,
                 i.category, i.family,
                 i.type_name, i.param_kind, i.connector, i.others_text,
                 i.mark, i.id, i.class_from, i.load_from]
                for i in self.listed]
        sheets = [(u"Fixtures", columns, rows,
                   [24, 60, 14, 20, 10, 24, 30, 18, 32, 20, 10, 22,
                    50, 10, 10, 40, 40], 0)]
        if any(i.family_id in _FAMILY_LINKS for i in self.filtered):
            # one row per family: families WITHOUT JAC_EL first
            sheets.append((u"Families", FAMILY_COLUMNS,
                           family_rows(self.filtered), FAMILY_WIDTHS, 2))
        write_xlsx(path, sheets)
        self.status(u"Excel written: {}".format(path))
        try:
            System.Diagnostics.Process.Start(path)
        except Exception:
            pass


    # ---- TYPE or INSTANCE? (family check) ------------------------------
    def check_links(self, items, ask=True, everything=False):
        """Opens the families of these fixtures (read only, once each) to
        see which parameter drives the power connector and which family
        parameters there are. everything: also families without a power
        connector (FAMILIES with / without JAC_EL view)."""
        families = {}
        for item in items:
            info = _FAMILY_LINKS.get(item.family_id)
            if everything:
                need = info is None or u"params" not in info
            else:
                need = item.has_connector and info is None
            if need:
                families.setdefault(item.family_id, item)
        if not families:
            return
        seconds = max(1, int(len(families) * 0.5))
        if ask and len(families) > 10 and not forms.alert(
                u"To show this view, LC FIX opens {} families (read only - "
                u"nothing is changed). About {} seconds. Continue?".format(
                    len(families), seconds),
                title=TITLE, yes=True, no=True):
            self.status(u"Family check skipped - the groups show "
                        u"'{}'.".format(NOT_CHECKED))
            return

        def work(active_uidoc):
            todo = list(families.values())
            with progress_bar(TITLE + u" - reading {} families...".format(
                    len(todo))) as bar:
                for index, item in enumerate(todo):
                    try:
                        family_links(item.element.Symbol.Family)
                    except Exception as error:
                        _FAMILY_LINKS[item.family_id] = {
                            u"class": None, u"load": None, u"params": {},
                            u"error": u"{}".format(error)}
                    bar.update_progress(index + 1, len(todo))
            for item in self.items:
                item.read_links()
            if self.rbFam.IsChecked == True and self.group is None:
                self.group = FAMG_NONE
            self.refresh()
            if self.current is not None:
                self.show_links(self.current)
            self.status(u"{} checked - see the groups on the left and the "
                        u"'Classification from' column.".format(
                            families_text(len(todo))))
        self.run_in_revit(work, u"Reading {} (read only)...".format(
            families_text(len(families))))

    def show_links(self, item):
        if not item.has_connector:
            self.btnPvJac.Visibility = System.Windows.Visibility.Collapsed
            self.txtPvLinks.Text = u"No power connector - the panel gets " \
                                   u"nothing from this fixture."
            return
        drives = jac_drives(item)
        self.btnPvJac.Visibility = (
            System.Windows.Visibility.Collapsed if drives
            else System.Windows.Visibility.Visible)
        note = u""
        if drives is False:
            note = (u"\nThe connector is NOT driven by JAC_EL [{}] - click "
                    u"the button below: that parameter becomes "
                    u"JAC_EL.".format(level_word()))
        self.txtPvLinks.Text = (
            u"PANEL uses:  {}\n   classification from  {}\n"
            u"   apparent load {}  from  {}\n"
            u"[TYPE] = one value for the whole family type,  [INSTANCE] = "
            u"each fixture its own value.{}".format(
                item.connector, item.class_from, item.load_text,
                item.load_from, note))

    # ---- fixture panel: 3D preview, rotate / flip, all properties --------
    def init_fixture_pane(self):
        self.current = None            # Item shown on the right
        self.pv_control = None         # Revit PreviewControl (live 3D)
        self.pv_view_id = None
        self.pv_queued = False
        self.pv_open_revit = False
        self.prop_rows = []
        self.prop_row = None
        self.pane_filling = True
        try:
            for combo, entries, index in (
                    (self.cbPvView, PV_VIEWS, 0),
                    (self.cbPvStyle, PV_STYLES, PV_DEFAULT_STYLE),
                    (self.cbPvDetail, PV_DETAILS, PV_DEFAULT_DETAIL)):
                combo.Items.Clear()
                for entry in entries:
                    combo.Items.Add(entry[0])
                combo.SelectedIndex = index
        finally:
            self.pane_filling = False
        for name, handler in (
                ("btnPane", self.on_pane_toggle),
                ("btnPvCcw", self.on_pv_ccw), ("btnPvCw", self.on_pv_cw),
                ("btnPvUp", self.on_pv_up), ("btnPvDown", self.on_pv_down),
                ("btnPvFit", self.on_pv_fit), ("btnPvRevit", self.on_pv_revit),
                ("btnPvJac", self.on_pv_jac),
                ("btnRotCcw", self.on_rot_ccw), ("btnRotCw", self.on_rot_cw),
                ("btnRot180", self.on_rot_180),
                ("btnRotAngle", self.on_rot_angle),
                ("btnFlipHand", self.on_flip_hand),
                ("btnFlipFacing", self.on_flip_facing),
                ("btnFlipPlane", self.on_flip_plane),
                ("btnPropSet", self.on_prop_set),
                ("btnPropTicked", self.on_prop_ticked)):
            getattr(self, name).Click += handler
        self.chkPvOn.Click += self.on_pv_on
        self.chkPvBuilding.Click += self.on_pv_settings
        self.cbPvStyle.SelectionChanged += self.on_pv_settings
        self.cbPvDetail.SelectionChanged += self.on_pv_settings
        self.cbPvView.SelectionChanged += self.on_pv_view
        self.pvProps.SelectionChanged += self.on_prop_select
        self.txtPropSearch.TextChanged += self.on_prop_search
        self.cbPropValue.PreviewKeyDown += self.on_prop_key
        self.Closed += self.on_fix_closed

    def pane_visible(self):
        return self.fixturePane.Visibility == \
            System.Windows.Visibility.Visible

    @safe
    def on_pane_toggle(self, sender, args):
        show = not self.pane_visible()
        self.fixturePane.Visibility = System.Windows.Visibility.Visible \
            if show else System.Windows.Visibility.Collapsed
        self.gridSelect.ColumnDefinitions[2].Width = \
            System.Windows.GridLength(PANE_WIDTH if show else 0)
        self.btnPane.Content = u"Hide fixture panel" if show \
            else u"Show fixture panel"
        if show and self.current is not None:
            self.show_fixture(self.current)

    def show_fixture(self, item):
        """Shows a fixture on the right (3D + properties)."""
        self.current = item
        self.txtPvTitle.Text = u"{}  :  {}".format(item.family,
                                                    item.type_name)
        self.txtPvInfo.Text = (
            u"Id {}   |   {}   |   Level {}{}   |   Circuit {}   |   "
            u"JAC_EL: {}".format(
                item.id, item.category, item.level or u"-",
                u"   |   Room " + item.room if item.room else u"",
                item.circuit_text, item.value_label))
        self.show_links(item)
        if not self.pane_visible() or self.pv_queued:
            return            # a queued job reads self.current when it runs
        self.pv_queued = True

        def work(active_uidoc):
            self.pv_queued = False
            self.load_fixture()
        self.run_in_revit(work, u"Loading the fixture panel...")

    def load_fixture(self, quiet=False):
        """Revit API context: reads the properties, updates the 3D."""
        item = self.current
        if item is None:
            return
        try:
            element = item.element
        except Exception as error:
            self.txtPvInfo.Text = u"{}".format(error)
            return
        self.fill_props(element)
        if item.has_connector and item.family_id not in _FAMILY_LINKS:
            try:
                family_links(element.Symbol.Family)
            except Exception:
                pass
            for other in self.items:
                if other.family_id == item.family_id:
                    other.read_links()
        self.show_links(item)
        if self.chkPvOn.IsChecked == True:
            try:
                self.preview_fixture()
            except Exception as error:
                self.preview_failed(error)
        try:
            uidoc.Selection.SetElementIds(
                List[DB.ElementId]([item.element_id]))
        except Exception:
            pass
        if not quiet:
            self.status(u"Fixture panel: {} : {}  (id {}) - also selected "
                        u"in Revit.".format(item.family, item.type_name,
                                            item.id))

    # -- 3D preview
    def preview_keep(self):
        keep = set()
        for name in self.category_names:
            bic = built_in_category(name)
            if bic is not None:
                keep.add(int(bic))
        return keep

    def preview_center(self):
        try:
            if self.current is not None:
                return box_center(self.current.element)
        except Exception:
            pass
        return DB.XYZ.Zero

    def apply_preview_settings(self, view, orientation=False):
        """Visual style, detail level, categories (inside a Txn)."""
        style = PV_STYLES[max(0, self.cbPvStyle.SelectedIndex)][1]
        detail = PV_DETAILS[max(0, self.cbPvDetail.SelectedIndex)][1]
        try:
            view.DisplayStyle = getattr(DB.DisplayStyle, style)
        except Exception:
            pass
        try:
            view.DetailLevel = getattr(DB.ViewDetailLevel, detail)
        except Exception:
            pass
        set_preview_categories(view, self.preview_keep(),
                               self.chkPvBuilding.IsChecked == True)
        if orientation:
            _label, yaw, pitch = PV_VIEWS[max(0, self.cbPvView.SelectedIndex)]
            view.SetOrientation(preview_orientation(yaw, pitch,
                                                    self.preview_center()))

    def preview_view(self):
        """The 3D view the panel shows (created the first time)."""
        view = find_preview_view(self.pv_view_id)
        if view is None:
            with Txn(u"LC FIX: create the 3D preview view"):
                view = create_preview_view()
                self.apply_preview_settings(view, orientation=True)
        self.pv_view_id = view.Id
        return view

    def preview_fixture(self):
        view = self.preview_view()
        if self.pv_control is None:
            self.make_preview(view)      # zooms once it is on screen
        else:
            self.zoom_preview()

    def make_preview(self, view):
        self.drop_preview()
        control = UI.PreviewControl(doc, view.Id)
        control.Loaded += self.on_preview_loaded
        self.pv_control = control
        self.pvHost.Child = control

    def drop_preview(self, message=None):
        control = self.pv_control
        self.pv_control = None
        self.pvHost.Child = self.txtPvEmpty
        if message is not None:
            self.txtPvEmpty.Text = message
        if control is not None:
            try:
                control.Dispose()
            except Exception:
                pass

    def on_preview_loaded(self, sender, args):
        if sender is not self.pv_control:
            return

        def work(active_uidoc):
            self.zoom_preview()
        try:
            self.run_in_revit(work, u"Zooming the 3D preview...")
        except Exception as error:
            report_error(u"3D preview", error)

    def zoom_preview(self):
        control = self.pv_control
        if control is None or self.current is None:
            return
        ui_view = getattr(control, "UIView", None)
        if ui_view is None:
            return
        corners = element_box(self.current.element)
        if corners is None:
            return
        low, high = corners
        size = max(high.Subtract(low).GetLength(), 0.5) * 0.6
        pad = DB.XYZ(size, size, size)
        ui_view.ZoomAndCenterRectangle(low.Subtract(pad), high.Add(pad))

    def preview_failed(self, error):
        self.drop_preview(
            u"The 3D preview could not start here:\n{}\n\nUse 'Open in "
            u"Revit' to see the fixture in the 3D view '{}'.".format(
                error, PREVIEW_VIEW_NAME))
        output.print_md(u"**LC FIX - 3D preview:** `{}`".format(error))

    def update_preview(self, change, busy):
        """Changes the preview view (Txn) and redraws the 3D."""
        if self.chkPvOn.IsChecked != True:
            self.status(u"Tick '3D' first.")
            return
        if self.current is None:
            self.status(u"Click a fixture in the list first.")
            return

        def work(active_uidoc):
            try:
                view = self.preview_view()
                with Txn(u"LC FIX: 3D preview view"):
                    change(view)
                self.make_preview(view)
                self.status(u"3D preview updated.")
            except Exception as error:
                self.preview_failed(error)
        self.run_in_revit(work, busy)

    def turn_preview(self, yaw_step, pitch_step):
        def change(view):
            yaw, pitch = orientation_angles(view)
            view.SetOrientation(preview_orientation(
                yaw + yaw_step, max(-90.0, min(90.0, pitch + pitch_step)),
                self.preview_center()))
        self.update_preview(change, u"Turning the 3D preview...")

    @safe
    def on_pv_ccw(self, sender, args):
        self.turn_preview(-45.0, 0.0)

    @safe
    def on_pv_cw(self, sender, args):
        self.turn_preview(45.0, 0.0)

    @safe
    def on_pv_up(self, sender, args):
        self.turn_preview(0.0, 15.0)

    @safe
    def on_pv_down(self, sender, args):
        self.turn_preview(0.0, -15.0)

    @safe
    def on_pv_view(self, sender, args):
        if self.pane_filling:
            return
        label, yaw, pitch = PV_VIEWS[max(0, self.cbPvView.SelectedIndex)]
        self.update_preview(
            lambda view: view.SetOrientation(preview_orientation(
                yaw, pitch, self.preview_center())),
            u"3D preview: {}...".format(label))

    @safe
    def on_pv_settings(self, sender, args):
        if self.pane_filling:
            return
        self.update_preview(lambda view: self.apply_preview_settings(view),
                            u"Updating the 3D preview...")

    @safe
    def on_pv_fit(self, sender, args):
        if self.pv_control is None:
            if self.current is not None:
                self.show_fixture(self.current)
            return

        def work(active_uidoc):
            self.zoom_preview()
        self.run_in_revit(work, u"Zooming to the fixture...")

    @safe
    def on_pv_on(self, sender, args):
        if self.chkPvOn.IsChecked == True:
            if self.current is not None:
                self.show_fixture(self.current)
        else:
            self.drop_preview(u"3D preview is off - tick '3D' to show it.")

    @safe
    def on_pv_revit(self, sender, args):
        if self.current is None:
            self.status(u"Click a fixture in the list first.")
            return
        if not self.floating:
            # Locked window: Revit can only switch views while it is hidden.
            self.pv_open_revit = True
            self.go_to_revit()
            return

        def work(active_uidoc):
            self.open_preview_in_revit(active_uidoc)
        self.run_in_revit(work, u"Opening the 3D view in Revit...")

    def open_preview_in_revit(self, active_uidoc):
        view = self.preview_view()
        active_uidoc.ActiveView = view
        if self.current is not None:
            ids = List[DB.ElementId]([self.current.element_id])
            active_uidoc.Selection.SetElementIds(ids)
            active_uidoc.ShowElements(ids)
        self.status(u"3D view '{}' opened in Revit.".format(PREVIEW_VIEW_NAME))

    def on_fix_closed(self, sender, args):
        try:
            self.drop_preview()
        except Exception:
            pass

    # -- rotate / flip in the model
    def turn_targets(self):
        if self.chkRotTicked.IsChecked == True:
            return self.ticked_items()
        return [self.current] if self.current is not None else []

    def rotate(self, degrees=0.0, flip=None):
        items = self.turn_targets()
        if not items:
            self.status(u"Click a fixture first (or tick fixtures and tick "
                        u"'Do it on ALL ticked fixtures').")
            return
        what = u"rotate {:g} deg".format(degrees) if flip is None else {
            u"hand": u"flip left / right", u"facing": u"flip front / back",
            u"plane": u"flip the work plane"}[flip]
        if len(items) > 1 and not forms.alert(
                u"{} - {} fixture(s)?".format(what, len(items)),
                title=TITLE, yes=True, no=True):
            return

        def work(active_uidoc):
            ok, failed = rotate_or_flip(items, degrees, flip)
            results = [u"OK      {}: {} fixture(s)".format(what, ok)] + \
                failed[:50]
            if len(failed) > 50:
                results.append(u"FAILED  ... and {} more".format(
                    len(failed) - 50))
            self.finish(u"Rotate / flip", u"{}: {} fixture(s) done, {} "
                        u"failed.".format(what, ok, len(failed)), results,
                        items)
            self.load_fixture(quiet=True)
        self.run_in_revit(work, u"{}...".format(what))

    @safe
    def on_rot_ccw(self, sender, args):
        self.rotate(90.0)

    @safe
    def on_rot_cw(self, sender, args):
        self.rotate(-90.0)

    @safe
    def on_rot_180(self, sender, args):
        self.rotate(180.0)

    @safe
    def on_rot_angle(self, sender, args):
        try:
            degrees = float((self.txtRotAngle.Text or u"").replace(
                u",", u".").replace(u"°", u"").strip())
        except ValueError:
            self.status(u"Type the angle in degrees, e.g. 45 or -30.")
            return
        if degrees % 360.0 == 0.0:
            self.status(u"An angle of 0 / 360 degrees changes nothing.")
            return
        self.rotate(degrees)

    @safe
    def on_flip_hand(self, sender, args):
        self.rotate(flip=u"hand")

    @safe
    def on_flip_facing(self, sender, args):
        self.rotate(flip=u"facing")

    @safe
    def on_flip_plane(self, sender, args):
        self.rotate(flip=u"plane")

    # -- all properties
    def fill_props(self, element):
        rows = []
        for holder, kind in ((element, u"Instance"),
                             (getattr(element, "Symbol", None), u"Type")):
            if holder is None:
                continue
            for parameter in holder.Parameters:
                try:
                    rows.append(PropRow(parameter, kind))
                except Exception:
                    continue
        rows.sort(key=lambda r: (r.order, r.kind != u"Instance",
                                 natural_key(r.group), natural_key(r.name)))
        self.prop_rows = rows
        keep = self.prop_row
        self.prop_row = None
        self.show_props()
        if keep is not None:       # keep the same property picked
            for row in rows:
                if row.name == keep.name and row.kind == keep.kind:
                    self.pvProps.SelectedItem = row
                    break
        if self.prop_row is None:
            self.clear_prop_edit()

    def clear_prop_edit(self):
        self.txtPropName.Text = u"Click a property to change it"
        self.cbPropValue.Items.Clear()
        self.cbPropValue.Text = u""
        self.txtPropHint.Text = u""
        for control in (self.cbPropValue, self.btnPropSet,
                        self.btnPropTicked):
            control.IsEnabled = False

    def show_props(self):
        text = (self.txtPropSearch.Text or u"").strip().lower()
        rows = [r for r in self.prop_rows if not text or
                text in r.name.lower() or text in r.value.lower() or
                text in r.group.lower()]
        self.pvProps.ItemsSource = List[object](rows)
        self.txtPropTitle.Text = u"Find  ({} of {})".format(
            len(rows), len(self.prop_rows))

    @safe
    def on_prop_search(self, sender, args):
        self.show_props()

    @safe
    def on_prop_select(self, sender, args):
        row = self.pvProps.SelectedItem
        if not isinstance(row, PropRow):
            return
        self.prop_row = row
        self.txtPropName.Text = u"{}   ({} parameter{})".format(
            row.name, row.kind.lower(),
            u", " + row.group if row.group else u"")
        self.cbPropValue.Items.Clear()
        for label, _value in (row.choices or []):
            self.cbPropValue.Items.Add(label)
        self.cbPropValue.Text = row.value
        editable = row.editable
        self.cbPropValue.IsEnabled = editable
        self.btnPropSet.IsEnabled = editable
        self.btnPropTicked.IsEnabled = editable
        if row.read_only:
            hint = u"Read-only: Revit calculates it, or a family formula " \
                   u"drives it."
        elif not editable:
            hint = u"Pick this one in Revit's Properties palette (the " \
                   u"fixture is selected in Revit)."
        elif row.kind == u"Type":
            hint = u"TYPE parameter: changes EVERY fixture of this family " \
                   u"type."
        elif row.choices:
            hint = u"Pick a value from the list, then Set (or Enter)."
        elif row.storage == DB.StorageType.Double:
            hint = u"Type it with units the way Revit shows it, e.g. " \
                   u"'{}', then Set (or Enter).".format(row.value or u"2500 mm")
        else:
            hint = u"Type the new value, then Set (or Enter). 'Set on " \
                   u"ticked' writes it on every ticked fixture."
        self.txtPropHint.Text = hint

    @safe
    def on_prop_key(self, sender, args):
        if args.Key == System.Windows.Input.Key.Return:
            args.Handled = True
            self.write_property(False)

    @safe
    def on_prop_set(self, sender, args):
        self.write_property(False)

    @safe
    def on_prop_ticked(self, sender, args):
        self.write_property(True)

    def write_property(self, ticked):
        row = self.prop_row
        if row is None or self.current is None or not row.editable:
            self.status(u"Click a fixture, then a property that can be "
                        u"changed.")
            return
        text = self.cbPropValue.Text or u""
        items = self.ticked_items() if ticked else [self.current]
        if not items:
            self.status(u"Tick fixtures first (click rows in the list).")
            return
        affected = items
        if row.kind == u"Type":
            types = set(i.type_id for i in items)
            affected = [i for i in self.items if i.type_id in types]
            if not forms.alert(
                    u"'{}' is a TYPE parameter. Setting it to '{}' changes "
                    u"{} family type(s) - {} fixture(s) in this list, and "
                    u"every other fixture of those types. Continue?".format(
                        row.name, text, len(types), len(affected)),
                    title=TITLE, yes=True, no=True):
                return
        elif len(items) > 1 and not forms.alert(
                u"Set '{}' = '{}' on {} ticked fixture(s)?".format(
                    row.name, text, len(items)),
                title=TITLE, yes=True, no=True):
            return

        def work(active_uidoc):
            results = set_property(items, row, text)
            self.finish(u"Set '{}'".format(row.name),
                        u"'{}' = '{}'".format(row.name, text), results,
                        affected)
            self.load_fixture(quiet=True)
        self.run_in_revit(work, u"Setting '{}'...".format(row.name))


def item_categories(items):
    """Built-in category names of these fixtures (parameter binding)."""
    return sorted(set(n for n in (bic_name(i.element) for i in items) if n))


def type_majority(items):
    """{type id: (value, {value: count})}: per family type the value most of
    its fixtures show now (JAC_EL, else the connector's)."""
    counts = {}
    for item in items:
        value = item.value
        if not value and len(item.connector_names) == 1:
            value = item.connector_names[0]
        if not value:
            continue
        counts.setdefault(item.type_id, {})
        counts[item.type_id][value] = counts[item.type_id].get(value, 0) + 1
    found = {}
    for type_id, per in counts.items():
        found[type_id] = (sorted(per.items(), key=lambda pair: (
            -pair[1], natural_key(pair[0])))[0][0], per)
    return found


def mixed_text(per):
    return u", ".join(u"{} ({})".format(value, count) for value, count in
                      sorted(per.items(), key=lambda pair: (
                          -pair[1], natural_key(pair[0]))))


def model_jac_by_type():
    """Read BEFORE the project parameter becomes TYPE: per family type the
    JAC_EL instance values of ALL its placed fixtures (every category, also
    fixtures not listed), so no value is lost. {type id: (value, counts,
    type ElementId, label)}"""
    counts = {}
    symbols = {}
    labels = {}
    collector = DB.FilteredElementCollector(doc).OfClass(DB.FamilyInstance)
    for element in collector:
        try:
            value = parameter_text(find_jac(element))
            if not value:
                continue
            symbol = element.Symbol
            key = element_id_value(symbol.Id)
            per = counts.setdefault(key, {})
            per[value] = per.get(value, 0) + 1
            if key not in symbols:
                symbols[key] = symbol.Id
                labels[key] = u"{} : {}".format(
                    symbol.Family.Name, symbol.get_Parameter(
                        DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString()
                    or u"")
        except Exception:
            continue
    found = {}
    for key, per in counts.items():
        best = sorted(per.items(), key=lambda pair: (
            -pair[1], natural_key(pair[0])))[0][0]
        found[key] = (best, per, symbols[key], labels[key])
    return found


def write_type_values(majority, symbols, labels, results, optional=()):
    """Each family type's value -> its JAC_EL TYPE parameter. Types in
    optional (fixtures not listed) are skipped quietly when they have no
    JAC_EL TYPE parameter."""
    done = 0
    with Txn(u"LC FIX - JAC_EL type values"):
        for type_id, (value, per) in sorted(
                majority.items(),
                key=lambda pair: natural_key(labels.get(pair[0], u""))):
            label = labels.get(type_id, u"?")
            try:
                symbol = doc.GetElement(symbols[type_id])
                parameter = find_jac(symbol) if symbol is not None else None
                if parameter is None and type_id in optional:
                    continue
                if parameter is None:
                    raise Exception(u"no JAC_EL TYPE parameter")
                if parameter.IsReadOnly:
                    raise Exception(u"JAC_EL is read-only (formula?)")
                if parameter.StorageType == DB.StorageType.ElementId:
                    item = find_classification(value)
                    if item is None:
                        raise Exception(u"no load classification named "
                                        u"'{}'".format(value))
                    set_checked(parameter, item.Id)
                else:
                    set_checked(parameter, value)
                done += 1
                if len(per) > 1:
                    results.append(u"NOTE    {}: its fixtures had different "
                                   u"values ({}) - the type gets '{}'".format(
                                       label, mixed_text(per), value))
            except Exception as error:
                results.append(u"FAILED  {}: {}".format(label, error))
    results.append(u"OK      {} family type(s): JAC_EL is now one TYPE value "
                   u"per type".format(done))
    return done


def fix_parameter_type(items, category_names):
    """JAC_EL as a TYPE parameter on every fixture: the project parameter
    becomes TYPE, families that have JAC_EL as instance are changed to TYPE,
    and each family type gets the value most of its fixtures had."""
    results = []
    majority = type_majority(items)
    labels = {}
    symbols = {}
    for item in items:
        labels[item.type_id] = item.type_label
        try:
            symbols[item.type_id] = item.element.GetTypeId()
        except Exception:
            pass
    optional = set()
    _definition, binding = project_binding()
    if binding is not None and not isinstance(binding, DB.TypeBinding):
        # The project parameter changes for EVERY fixture: keep the values
        # of the fixtures that are not listed too.
        for key, (value, per, symbol_id, label) in \
                model_jac_by_type().items():
            if key not in majority:
                majority[key] = (value, per)
                symbols[key] = symbol_id
                labels[key] = label
                optional.add(key)
    with Txn(u"LC FIX - parameter"):
        ensure_parameter(category_names, results, convert=True)
    families = {}
    for item in items:
        try:
            item.read()
            if item.param_kind == LEVEL_INSTANCE:
                # the family itself has JAC_EL as an instance parameter
                family = item.element.Symbol.Family
                families[element_id_value(family.Id)] = (family.Id,
                                                         family.Name)
        except Exception:
            pass
    with progress_bar(TITLE + u" - converting families...") as bar:
        for index, (family_id, family_name) in enumerate(families.values()):
            try:
                family = doc.GetElement(family_id)
                if family is None:
                    raise Exception(u"family no longer in the model")
                convert_family_parameter(family, results, instance=False)
            except Exception as error:
                results.append(u"FAILED  {}: {}".format(family_name, error))
            bar.update_progress(index + 1, len(families))
    write_type_values(majority, symbols, labels, results, optional)
    for item in items:
        try:
            item.read()
        except Exception:
            pass
    return results


def fix_parameter(items, category_names):
    """Parameter at the chosen level (TYPE or INSTANCE) on every fixture;
    values are kept."""
    if type_level():
        return fix_parameter_type(items, category_names)
    results = []
    typed = [i for i in items if i.param_kind == u"Type"]
    snapshot = [(i.element_id, i.value) for i in typed if i.value]
    with Txn(u"LC FIX - parameter"):
        ensure_parameter(category_names, results, convert=True)
    for item in typed:
        item.read()
    still = [i for i in typed if i.param_kind == u"Type"]
    if still:
        # converts the families and restores the values itself
        convert_type_parameters(still, category_names, results)
        for item in typed:
            item.read()
    else:
        restore_values(snapshot, results)
    return results


# =============================================================================
# JAC_EL -> CONNECTOR: in every family the power connector's Load
# Classification is driven by the JAC_EL family parameter as INSTANCE
# =============================================================================
L_OK = u"OK"
L_INSTANCE = u"MAKE INSTANCE"
L_TYPE = u"MAKE TYPE"
L_LINK = u"LINK"
L_RENAME = u"RENAME"
L_ADD = u"ADD"
L_COPY = u"COPY"
L_SKIP = u"SKIP"
LINK_ACTIONS = (L_RENAME, L_LINK, L_ADD, L_INSTANCE, L_TYPE)   # families edited
OLD_SUFFIX = u" (LC FIX old)"


def family_jac_group(item):
    """FAMG_* group of the fixture's family (from the read-only family
    check)."""
    info = _FAMILY_LINKS.get(item.family_id)
    if info is None or u"params" not in info:
        return FAMG_UNCHECKED
    params = info[u"params"]
    if not params and info.get(u"error"):
        return FAMG_OPEN
    jac = sorted(n for n in params if JAC_PARAM_PATTERN.match(n))
    if jac:
        return FAMG_HAS if params[jac[0]][u"instance"] else FAMG_TYPE
    return FAMG_NONE if item.param_kind == u"Missing" else FAMG_PROJECT


def family_rows(items):
    """Excel 'Families' sheet: one row per family, families WITHOUT JAC_EL
    first."""
    by_family = {}
    for item in items:
        by_family.setdefault(item.family_id, []).append(item)
    found = []
    for members in by_family.values():
        first = members[0]
        group = family_jac_group(first)
        info = _FAMILY_LINKS.get(first.family_id) or {}
        jac = sorted(n for n in (info.get(u"params") or {})
                     if JAC_PARAM_PATTERN.match(n))
        if group in (FAMG_HAS, FAMG_TYPE):
            source = u"the family"
        elif group == FAMG_PROJECT:
            source = u"the project parameter only"
        elif group == FAMG_NONE:
            source = u"nowhere - no JAC_EL"
        else:
            source = u"-"
        note = info.get(u"error") or u""
        if not any(i.has_connector for i in members) and \
                note == u"connector is in a nested family":
            note = u"no power connector"
        found.append((FAMG_ORDER.index(group), natural_key(first.family), [
            first.family, first.category, FAMG_IN_FAMILY[group],
            jac[0] if jac else u"", source, first.class_from,
            len(set(i.type_name for i in members)), len(members), note]))
    found.sort(key=lambda row: (row[0], row[1]))
    return [row for _order, _name, row in found]


FAMILY_COLUMNS = [u"Family", u"Category", u"JAC_EL in the family",
                  u"JAC_EL parameter name (family)",
                  u"Fixtures get JAC_EL from",
                  u"Connector Load Classification from", u"Types",
                  u"Fixtures", u"Note"]
FAMILY_WIDTHS = [40, 22, 22, 32, 28, 44, 8, 10, 40]


def is_load_class_key(key):
    """key from spec_info(): a Load Classification parameter?"""
    return u"loadclassification" in (key or u"").lower()


def jac_drives(item):
    """True: the connector's Load Classification comes from JAC_EL at the
    chosen level (TYPE / INSTANCE); False: from another parameter, the other
    kind or a fixed value; None: not known (family not checked, no power
    connector)."""
    if not item.has_connector:
        return None
    info = _FAMILY_LINKS.get(item.family_id)
    link = info.get(u"class") if info else None
    if not link:
        return None
    name, how, _formula = link
    return bool(name and JAC_PARAM_PATTERN.match(name)) and \
        how == level_word()


def jac_target():
    """The JAC_EL parameter of the model: {'guid', 'name', 'key', 'label',
    'problem'} - problem = why it cannot be put into families."""
    found = {u"guid": None, u"name": JAC_PARAM_NAME, u"key": u"",
             u"label": u"Text", u"problem": u""}
    definition, _binding = project_binding()
    if definition is not None:
        found[u"name"] = definition.Name
        found[u"key"], found[u"label"] = spec_info(definition)
        try:
            element = doc.GetElement(definition.Id)
        except Exception:
            element = None
        if isinstance(element, DB.SharedParameterElement):
            found[u"guid"] = element.GuidValue
        else:
            found[u"problem"] = (
                u"'{}' is a project parameter that is not SHARED - only a "
                u"shared parameter can be put into families".format(
                    definition.Name))
        return found
    guid, name = existing_shared_guid()
    if guid is not None:
        found[u"guid"], found[u"name"] = guid, name
        try:
            element = DB.SharedParameterElement.Lookup(doc, guid)
            found[u"key"], found[u"label"] = spec_info(
                element.GetDefinition())
            return found
        except Exception:
            pass
    # Not in the model yet: it is created as a Load Classification
    # parameter, the only kind that can drive the connector.
    try:
        found[u"key"], found[u"label"] = spec_info(
            spec=DB.SpecTypeId.Reference.LoadClassification)
    except Exception:
        pass
    return found


class FamilyPlan(object):
    """What happens to one family (decide_plan)."""

    def __init__(self, family_id, members, everyone):
        self.family_id = family_id
        self.family_name = members[0].family
        self.members = members        # listed / ticked fixtures
        self.everyone = everyone      # every fixture of the family in LC FIX
        self.action = L_SKIP
        self.old = None               # parameter that drives the connector
        self.old_kind = u""           # INSTANCE / TYPE / FIXED
        self.jac = None               # JAC_EL family parameter (when there)
        self.reason = u""             # why it cannot be linked
        self.values = []              # [(item, value)] written afterwards
        self.panel_changes = 0        # connector takes the JAC_EL value
        self.filled = 0               # empty JAC_EL filled

    @property
    def uses(self):
        if self.old:
            return u"'{}' [{}]".format(self.old, self.old_kind)
        if self.old_kind == u"FIXED":
            return u"a fixed value (no parameter)"
        return u"(unknown)"

    @property
    def what(self):
        level = level_word()
        return {
            L_RENAME: u"connector uses {} -> renamed to JAC_EL "
                      u"[{}]".format(self.uses, level),
            L_LINK: u"connector uses {} -> linked to the family's "
                    u"'{}' [{}]".format(self.uses, self.jac, level),
            L_ADD: u"connector uses {} -> JAC_EL [{}] added and "
                   u"linked".format(self.uses, level),
            L_INSTANCE: u"connector uses JAC_EL [TYPE] -> made INSTANCE",
            L_TYPE: u"connector uses JAC_EL [INSTANCE] -> made TYPE",
            L_OK: u"connector already uses JAC_EL [{}]".format(level),
            L_COPY: u"cannot link ({}) - empty JAC_EL filled from the "
                    u"connector".format(self.reason),
            L_SKIP: u"cannot link: {}".format(self.reason),
        }[self.action]

    @property
    def count(self):
        return len(self.everyone if self.action in LINK_ACTIONS
                   else self.members)

    @property
    def label(self):
        notes = [u"{} fixture(s)".format(self.count)]
        if self.panel_changes:
            notes.append(u"{} connector(s) take the JAC_EL value".format(
                self.panel_changes))
        if self.filled:
            notes.append(u"{} empty JAC_EL filled".format(self.filled))
        return u"{:<15}{}   -   {}   ({})".format(
            self.action, self.family_name, self.what, u", ".join(notes))


def decide_plan(plan, info, target):
    """RENAME the parameter that drives the connector into JAC_EL, LINK the
    connector to the family's JAC_EL, ADD JAC_EL, MAKE INSTANCE, or - when
    none is possible - COPY / SKIP."""
    info = info or {}
    params = info.get(u"params") or {}
    link = info.get(u"class")
    jac = sorted(n for n in params if JAC_PARAM_PATTERN.match(n))
    plan.jac = jac[0] if jac else None
    plan.old, plan.old_kind = (link[0], link[1]) if link else (None, u"")
    plan.action, plan.reason = L_SKIP, u""
    if target[u"problem"]:
        plan.reason = target[u"problem"]
    elif not is_load_class_key(target[u"key"]):
        plan.reason = (u"'{}' is a {} parameter - Revit links the connector "
                       u"only to a Load Classification parameter".format(
                           target[u"name"], target[u"label"]))
    elif not link:
        plan.reason = info.get(u"error") or u"the family was not checked"
    elif link[0] and JAC_PARAM_PATTERN.match(link[0]):
        if link[2]:
            plan.reason = u"'{}' is driven by a formula".format(link[0])
        elif link[1] == level_word():
            plan.action = L_OK
        else:
            plan.action = L_TYPE if type_level() else L_INSTANCE
    elif plan.jac:
        found = params[plan.jac]
        if not is_load_class_key(found[u"key"]):
            plan.reason = u"'{}' in this family is a {} parameter".format(
                plan.jac, found[u"label"])
        elif found[u"formula"]:
            plan.reason = u"'{}' is driven by a formula".format(plan.jac)
        else:
            plan.action = L_LINK
    elif link[0]:
        if link[2]:
            plan.reason = u"'{}' is driven by a formula".format(link[0])
        else:
            plan.action = L_RENAME
    else:
        plan.action = L_ADD
    return plan


def old_value(item, param=None):
    """The fixture's value in the old parameter (else in any other
    load-classification parameter)."""
    if param:
        value = item.other_value(param)
        if value:
            return value
    for _name, _kind, value in sorted(item.others, key=lambda other: (
            not OTHER_PARAM_PATTERN.search(other[0]),
            natural_key(other[0]))):
        if value:
            return value
    return u""


def plan_value(item, plan):
    """The fixture's JAC_EL value when set (the connector takes it), else
    the connector's current value, else the old parameter's."""
    if item.value:
        return item.value
    if item.connector_names:
        return item.connector_names[0]
    return old_value(item, plan.old)


def fill_plan_values(plan):
    """Linked families: every fixture of the family. Not linkable: only
    fixtures whose JAC_EL is empty (COPY), else nothing (SKIP)."""
    if plan.action in LINK_ACTIONS:
        rows = plan.everyone
    elif plan.action in (L_SKIP, L_COPY):
        rows = [i for i in plan.members
                if not i.value and i.param_kind != wrong_kind()]
    else:
        rows = []
    plan.values = []
    plan.panel_changes = 0
    plan.filled = 0
    for item in rows:
        value = plan_value(item, plan)
        if not value:
            continue
        plan.values.append((item, value))
        if not item.value:
            plan.filled += 1
        elif item.connector_names and \
                item.connector_names[0].lower() != value.lower():
            plan.panel_changes += 1
    if plan.action in (L_SKIP, L_COPY):
        plan.action = L_COPY if plan.values else L_SKIP
    return plan


class PlanItem(forms.TemplateListItem):
    @property
    def name(self):
        return self.item.label


def families_text(count):
    return u"{} {}".format(count, u"family" if count == 1 else u"families")


def plan_table(plans):
    """Markdown for the output window."""
    def cell(text):
        return (u"{}".format(text or u"-")).replace(u"|", u"/")
    lines = [u"| Action | Family | Connector uses now | Fixtures | Connector "
             u"takes the JAC_EL value | Empty JAC_EL filled | Note |",
             u"|---|---|---|---|---|---|---|"]
    for plan in plans:
        lines.append(u"| {} | {} | {} | {} | {} | {} | {} |".format(
            plan.action, cell(plan.family_name), cell(plan.uses),
            plan.count, plan.panel_changes or u"", plan.filled or u"",
            cell(plan.reason if plan.action in (L_COPY, L_SKIP)
                 else plan.what)))
    return u"\n".join(lines)


def plan_question(plans, target):
    name = target[u"name"]
    level = level_word()
    texts = {
        L_RENAME: u"the parameter that drives the connector becomes '{}' "
                  u"({}). Its OLD NAME DISAPPEARS - schedules, tags and "
                  u"filters that use it show blank until you switch them to "
                  u"'{}'.".format(name, level, name),
        L_LINK: u"the connector is linked to the family's own '{}' ({}). "
                u"The old parameter no longer drives the connector (it is "
                u"removed when nothing else uses it).".format(name, level),
        L_ADD: u"'{}' ({}) is added to the family and drives the "
               u"connector.".format(name, level),
        L_INSTANCE: u"'{}' already drives the connector but as TYPE - it "
                    u"becomes INSTANCE.".format(name),
        L_TYPE: u"'{}' already drives the connector but as INSTANCE - it "
                u"becomes TYPE (one value per family type).".format(name),
        L_COPY: u"the connector cannot be linked (see the output window) - "
                u"only empty '{}' values are filled from the "
                u"connector.".format(name),
    }
    lines = []
    for action in (L_RENAME, L_LINK, L_ADD, L_INSTANCE, L_TYPE, L_COPY):
        count = sum(1 for p in plans if p.action == action)
        if count:
            lines.append(u"{} {}: {}".format(action, families_text(count),
                                             texts[action]))
    if type_level():
        lines.append(u"Values: ONE value per family TYPE - the {} value most "
                     u"of its fixtures have (an empty {} counts the "
                     u"connector's value); the connector takes it. Types with "
                     u"mixed values are listed in the output "
                     u"window.".format(name, name))
    else:
        lines.append(u"Values: each fixture keeps its {} value and the "
                     u"connector takes it. An empty {} gets the connector's "
                     u"current value.".format(name, name))
    changes = sum(p.panel_changes for p in plans)
    if changes:
        lines.append(u"{} fixture(s): the connector changes to the JAC_EL "
                     u"value, so the PANEL totals change for them.".format(
                         changes))
    filled = sum(p.filled for p in plans)
    if filled:
        lines.append(u"{} empty JAC_EL value(s) are filled.".format(filled))
    lines.append(u"Families are edited and loaded back into the model. SAVE "
                 u"THE MODEL FIRST. In a workshared model nobody else may "
                 u"have the families or fixtures borrowed.\n\nContinue?")
    return u"\n\n".join(lines)


def electrical_group():
    try:
        return DB.GroupTypeId.Electrical
    except AttributeError:
        return DB.BuiltInParameterGroup.PG_ELECTRICAL


def free_name(manager, base):
    name = base
    number = 2
    while manager.get_Parameter(name) is not None:
        name = u"{} {}".format(base, number)
        number += 1
    return name


def family_jac(manager):
    for parameter in manager.Parameters:
        try:
            if JAC_PARAM_PATTERN.match(parameter.Definition.Name or u""):
                return parameter
        except Exception:
            continue
    return None


def seed_empty(manager, target, source, fixed):
    """Each family type: an EMPTY JAC_EL gets the old parameter's value (or
    the connector's fixed value). A JAC_EL value already there is kept."""
    invalid = DB.ElementId.InvalidElementId
    current = manager.CurrentType
    for family_type in list(manager.Types):
        try:
            have = family_type.AsElementId(target)
            if have is not None and have != invalid:
                continue
            value = family_type.AsElementId(source) if source is not None \
                else fixed
            if value is None or value == invalid:
                continue
            manager.CurrentType = family_type
            manager.Set(target, value)
        except Exception:
            pass
    if current is not None:
        try:
            manager.CurrentType = current
        except Exception:
            pass


def rename_to_jac(family_doc, manager, old, definition, instance=True):
    """The old parameter becomes JAC_EL (INSTANCE, or TYPE) - labels,
    formulas and the connector link stay. None when Revit refuses (nothing
    changed)."""
    sub = DB.SubTransaction(family_doc)
    sub.Start()
    try:
        current = old
        if old.IsShared:
            # Revit replaces a FAMILY parameter with a shared one, so a
            # shared parameter becomes a family parameter first.
            current = manager.ReplaceParameter(
                old, free_name(manager, old.Definition.Name + OLD_SUFFIX),
                electrical_group(), old.IsInstance)
        jac = manager.ReplaceParameter(current, definition,
                                       electrical_group(), instance)
        sub.Commit()
        return jac
    except Exception:
        if sub.HasStarted() and not sub.HasEnded():
            sub.RollBack()
        return None


OLD_CLASS_NAMES = (u"Load Classification", u"Load Classification (Instance)",
                   u"Load Classification (LC FIX)")


def unused_parameter(manager, parameter):
    """A family parameter (not shared) that nothing uses: no formula,
    nothing linked to it, in no other parameter's formula."""
    try:
        if parameter is None or parameter.IsShared or parameter.Formula:
            return False
        associated = parameter.AssociatedParameters
        if associated is None or not associated.IsEmpty:
            return False
        name = parameter.Definition.Name
        for other in manager.Parameters:
            formula = other.Formula
            if formula and name in formula:
                return False
        return True
    except Exception:
        return False


def remove_unused(manager, parameters, element_parameter):
    """Removes old Load Classification parameters that nothing uses after
    JAC_EL took over the connector. Returns their names."""
    removed = []
    for parameter in parameters:
        try:
            name = parameter.Definition.Name
        except Exception:
            continue
        if name in removed or JAC_PARAM_PATTERN.match(name or u""):
            continue
        if not parameter_matches(parameter, element_parameter) or \
                not unused_parameter(manager, parameter):
            continue
        try:
            manager.RemoveParameter(parameter)
            removed.append(name)
        except Exception:
            pass
    return removed


def link_jac(family, definition, info=None, instance=None):
    """Opens the family and makes JAC_EL drive the power connector's Load
    Classification - as INSTANCE, or TYPE (instance=False; None = the chosen
    level) - then loads the family back. Returns what was done; raises when
    it cannot. definition: the JAC_EL shared definition, or a function that
    returns it (only called when the family has no JAC_EL). info (dict):
    gets 'name' (JAC_EL in the family) and 'reloaded'."""
    if instance is None:
        instance = not type_level()
    if family.IsInPlace:
        raise Exception(u"in-place family")
    if not family.IsEditable:
        raise Exception(u"the family cannot be opened")
    _FAMILY_LINKS.pop(element_id_value(family.Id), None)   # it changes now
    family_doc = doc.EditFamily(family)
    try:
        manager = family_doc.FamilyManager
        connector = family_power_connector(family_doc)
        if connector is None:
            raise Exception(u"no power connector in the family (nested "
                            u"family?)")
        element_parameter = connector.get_Parameter(
            DB.BuiltInParameter.RBS_ELEC_LOAD_CLASSIFICATION)
        if element_parameter is None:
            raise Exception(u"the connector has no Load Classification")
        linked = manager.GetAssociatedFamilyParameter(element_parameter)
        old_name = linked.Definition.Name if linked is not None else None
        jac = family_jac(manager)
        if jac is None and callable(definition):
            definition = definition()
        renamed = False
        done = []
        transaction = DB.Transaction(family_doc,
                                     u"LC FIX - JAC_EL drives the connector")
        transaction.Start()
        try:
            if manager.CurrentType is None:
                manager.NewType(family.Name)
            if jac is None:
                if definition is None:
                    raise Exception(u"no JAC_EL shared parameter")
                if linked is not None and not linked.Formula and \
                        parameter_matches(linked, element_parameter):
                    jac = rename_to_jac(family_doc, manager, linked,
                                        definition, instance)
                    if jac is not None:
                        renamed = True
                        done.append(u"'{}' renamed to '{}'".format(
                            old_name, jac.Definition.Name))
                if jac is None:
                    jac = manager.AddParameter(definition, electrical_group(),
                                               instance)
                    done.append(u"'{}' added".format(jac.Definition.Name))
            name = jac.Definition.Name
            if info is not None:
                info[u"name"] = name
            if jac.Formula:
                raise Exception(u"'{}' is driven by a formula".format(name))
            if not parameter_matches(jac, element_parameter):
                raise Exception(u"'{}' in the family is not a Load "
                                u"Classification parameter".format(name))
            if jac.IsInstance != instance:
                if instance:
                    manager.MakeInstance(jac)
                else:
                    manager.MakeType(jac)
                done.append(u"'{}' made {}".format(
                    name, u"INSTANCE" if instance else u"TYPE"))
            now = manager.GetAssociatedFamilyParameter(element_parameter)
            if now is None or now.Definition.Name != name:
                # (the old parameter object is gone after a rename)
                source = None if renamed else linked
                fixed = None
                if source is None:
                    try:
                        fixed = element_parameter.AsElementId()
                    except Exception:
                        fixed = None
                seed_empty(manager, jac, source, fixed)
                manager.AssociateElementParameterToFamilyParameter(
                    element_parameter, jac)
                if not renamed:
                    done.append(u"connector linked to '{}' (was {})".format(
                        name, u"'{}'".format(old_name) if old_name
                        else u"a fixed value"))
            # Old Load Classification parameters nothing uses any more.
            old_ones = [] if renamed or linked is None else [linked]
            for old_class in OLD_CLASS_NAMES:
                found = manager.get_Parameter(old_class)
                if found is not None:
                    old_ones.append(found)
            removed = remove_unused(manager, old_ones, element_parameter)
            if removed:
                done.append(u"unused {} removed".format(u", ".join(
                    u"'{}'".format(n) for n in removed)))
            status = transaction.Commit()
        except Exception:
            if transaction.HasStarted() and not transaction.HasEnded():
                transaction.RollBack()
            raise
        if status != DB.TransactionStatus.Committed:
            raise Exception(u"Revit rolled the change back ({})".format(
                status))
        if not done:
            return u"nothing to change"
        family_doc.LoadFamily(doc, KeepValuesLoadOptions())
        if info is not None:
            info[u"reloaded"] = True
        return u", ".join(done)
    finally:
        family_doc.Close(False)


def type_pairs(pairs, results):
    """TYPE level: one (item, value) per family type - the value most of its
    fixtures want. Types with mixed values are noted."""
    groups = {}
    order = []
    for item, value in pairs:
        if item.type_id not in groups:
            order.append(item.type_id)
        groups.setdefault(item.type_id, []).append((item, value))
    found = []
    for type_id in order:
        members = groups[type_id]
        per = {}
        names = {}
        for _item, value in members:
            key = value.strip().lower()
            names.setdefault(key, value)
            per[key] = per.get(key, 0) + 1
        best = sorted(per.items(), key=lambda pair: (-pair[1], pair[0]))[0][0]
        if len(per) > 1:
            results.append(u"NOTE    {}: its fixtures had different values "
                           u"({}) - the type gets '{}'".format(
                               members[0][0].type_label,
                               mixed_text(dict((names[k], n)
                                               for k, n in per.items())),
                               names[best]))
        found.append((members[0][0], names[best]))
    return found


def write_jac_values(pairs, results):
    """[(item, classification name)] -> the JAC_EL INSTANCE parameter (and
    so the connector, where JAC_EL drives it)."""
    lookup = {}
    for classification in DB.FilteredElementCollector(doc).OfClass(
            ElectricalLoadClassification):
        lookup.setdefault(classification.Name.strip().lower(),
                          classification.Id)
    if type_level():
        pairs = type_pairs(pairs, results)
    done = 0
    failed = 0
    with Txn(u"LC FIX - JAC_EL values"):
        for item, value in pairs:
            try:
                element = doc.GetElement(item.element_id)
                reason = editable_reason(element) if element else u"deleted"
                if reason:
                    raise Exception(reason)
                parameter, kind = jac_parameter(element)
                if parameter is None:
                    raise Exception(u"no JAC_EL parameter")
                if kind != jac_level():
                    raise Exception(u"JAC_EL is {} parameter".format(
                        u"a TYPE" if kind == u"Type" else u"an INSTANCE"))
                if parameter.IsReadOnly:
                    raise Exception(u"JAC_EL is read-only")
                if parameter.StorageType == DB.StorageType.ElementId:
                    class_id = lookup.get(value.strip().lower())
                    if class_id is None:
                        raise Exception(u"no load classification named "
                                        u"'{}'".format(value))
                    set_checked(parameter, class_id)
                else:
                    set_checked(parameter, value)
                done += 1
            except Exception as error:
                failed += 1
                if failed <= 20:
                    results.append(u"FAILED  Id {}: {}".format(item.id, error))
    if failed > 20:
        results.append(u"FAILED  ... and {} more fixture(s)".format(
            failed - 20))
    results.append(u"OK      {} {}: JAC_EL value written".format(
        done, u"family type(s)" if type_level() else u"fixture(s)"))
    return done


def run_links(plans, target, results):
    """Edits the families (a failure falls back to COPY / SKIP), then writes
    every fixture's value into JAC_EL. Returns the families changed."""
    editing = [p for p in plans if p.action in LINK_ACTIONS]
    definition = None
    if any(p.action in (L_RENAME, L_ADD) for p in editing):
        try:
            definition = shared_definition(doc.Application)
            key, label = spec_info(definition)
            if key != target[u"key"]:
                raise Exception(u"the shared parameter file has '{}' as {}, "
                                u"the model as {}".format(
                                    definition.Name, label, target[u"label"]))
        except Exception as error:
            definition = None
            results.append(u"FAILED  JAC_EL shared parameter: {}".format(
                error))
    changed = 0
    with progress_bar(TITLE + u" - editing {}...".format(
            families_text(len(editing)))) as bar:
        for index, plan in enumerate(editing):
            try:
                text = link_jac(plan.members[0].element.Symbol.Family,
                                definition)
                changed += 1
                results.append(u"OK      {}: {}".format(plan.family_name,
                                                        text))
            except Exception as error:
                plan.action = L_SKIP
                plan.reason = u"{}".format(error)
                fill_plan_values(plan)
                results.append(u"FAILED  {}: {}{}".format(
                    plan.family_name, error,
                    u" - empty JAC_EL filled from the connector instead"
                    if plan.action == L_COPY else u""))
            bar.update_progress(index + 1, len(editing))
    pairs = [pair for plan in plans for pair in plan.values]
    missing = []
    for item, _value in pairs:
        try:
            if jac_parameter(item.element)[0] is None:
                missing.append(item)
        except Exception:
            pass
    if missing:
        with Txn(u"LC FIX - parameter"):
            ensure_parameter(item_categories(missing), results)
    write_jac_values(pairs, results)
    return changed


def plan_changes(plans):
    """'Changed just now' rows: (item, old, new, name, load, circuit)."""
    found = []
    for plan in plans:
        for item, value in plan.values:
            if not item.value:
                old = EMPTY
            elif item.connector_names and \
                    item.connector_names[0].lower() != value.lower():
                old = u"connector " + item.connector_names[0]
            else:
                continue
            found.append((item, old, value, value, None, None))
    return found

# =============================================================================
# Main
# =============================================================================
class CategoryItem(forms.TemplateListItem):
    @property
    def name(self):
        return self.item[0]


# =============================================================================
# SIMPLE screen (opens first): 1 parameter, 2 lighting, 3 electrical
# =============================================================================
LIGHTING_BIC = "OST_LightingFixtures"
LIGHTING_DEFAULT = u"JAC_EL_Lighting"
TYPE_CATEGORIES = ((u"Electrical Fixtures", "OST_ElectricalFixtures"),
                   (u"Electrical Equipment", "OST_ElectricalEquipment"),
                   (u"Lighting Fixtures", "OST_LightingFixtures"))
STEP1_CATEGORIES = (("chkCatLight", "OST_LightingFixtures"),
                    ("chkCatElec", "OST_ElectricalFixtures"),
                    ("chkCatEquip", "OST_ElectricalEquipment"))

SIMPLE_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="LC FIX - JAC_EL Load Classification" Width="1180" Height="860"
        MinWidth="900" MinHeight="600" WindowStartupLocation="CenterScreen"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="13"
        Foreground="#1E293B" UseLayoutRounding="True">
  {RESOURCES}
  <Grid>
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>
    <Border Grid.Row="0" Padding="24,16">
      <Border.Background>
        <LinearGradientBrush StartPoint="0,0" EndPoint="1,0">
          <GradientStop Color="#1E3A8A" Offset="0"/>
          <GradientStop Color="#2563EB" Offset="1"/>
        </LinearGradientBrush>
      </Border.Background>
      <StackPanel>
        <TextBlock Text="LC FIX  -  JAC_EL Load Classification" FontSize="20"
                   FontWeight="SemiBold" Foreground="White"/>
        <WrapPanel Margin="0,8,0,0">
          <Button x:Name="btnStep1" Style="{StaticResource SecondaryButton}" Content="1  Parameter"/>
          <Button x:Name="btnStep2" Style="{StaticResource SecondaryButton}" Content="2 + 3  Classification"/>
          <Button x:Name="btnStep4" Style="{StaticResource SecondaryButton}" Content="4  Missing loads"/>
          <Button x:Name="btnStep5" Style="{StaticResource SecondaryButton}" Content="5  Missing circuits"/>
        </WrapPanel>
      </StackPanel>
    </Border>

    <!-- ===== PAGE 1: fixtures without the parameter ===== -->
    <Grid Grid.Row="1" Margin="18,14,18,0" x:Name="page1">
      <Border Style="{StaticResource Card}" x:Name="card1">
        <DockPanel>
          <DockPanel DockPanel.Dock="Top" Margin="0,0,0,8">
            <Border DockPanel.Dock="Left" Style="{StaticResource Badge}">
              <TextBlock Text="1" Style="{StaticResource BadgeText}"/>
            </Border>
            <StackPanel VerticalAlignment="Center">
              <TextBlock x:Name="txtStep1Title" Text="Step 1 - fixtures WITHOUT the parameter  JAC_EL_Load Classification" Style="{StaticResource CardTitle}"/>
              <WrapPanel Margin="0,6,0,0">
                <TextBlock Text="JAC_EL value per:" Style="{StaticResource Label}" Margin="0,0,10,0"/>
                <RadioButton x:Name="rbLvlType" GroupName="jacLevel" VerticalAlignment="Center" Margin="0,0,18,0"
                             FontWeight="SemiBold"
                             ToolTip="One value for the whole family type (e.g. all lighting fixtures of a type) - JAC_EL is a TYPE parameter and drives the connector as TYPE">
                  <TextBlock Text="Family TYPE (one value per type)"/>
                </RadioButton>
                <RadioButton x:Name="rbLvlInst" GroupName="jacLevel" VerticalAlignment="Center"
                             ToolTip="Each fixture its own value - JAC_EL is an INSTANCE parameter">
                  <TextBlock Text="INSTANCE (each fixture its own value)"/>
                </RadioButton>
              </WrapPanel>
              <WrapPanel Margin="0,6,0,0">
                <TextBlock Text="Show:" Style="{StaticResource Label}" Margin="0,0,10,0"/>
                <CheckBox x:Name="chkCatLight" IsChecked="True" Margin="0,0,18,0" VerticalAlignment="Center"
                          FontWeight="SemiBold" Content="Lighting Fixtures"/>
                <CheckBox x:Name="chkCatElec" IsChecked="True" Margin="0,0,18,0" VerticalAlignment="Center"
                          FontWeight="SemiBold" Content="Electrical Fixtures"/>
                <CheckBox x:Name="chkCatEquip" IsChecked="True" Margin="0,0,18,0" VerticalAlignment="Center"
                          FontWeight="SemiBold" Content="Electrical Equipment"/>
              </WrapPanel>
              <TextBlock x:Name="txtParam" TextWrapping="Wrap" Margin="0,4,0,0"/>
            </StackPanel>
          </DockPanel>
<DockPanel DockPanel.Dock="Top" Margin="0,0,0,8">
            <TextBlock DockPanel.Dock="Left" Text="Search" Style="{StaticResource Label}"/>
            <TextBox x:Name="txtSearch1" DockPanel.Dock="Left" Width="260" Margin="0,0,8,0"
                     ToolTip="Type to filter the list"/>
            <TextBlock DockPanel.Dock="Left" Text="in" Style="{StaticResource Label}"/>
            <ComboBox x:Name="cbSearch1" DockPanel.Dock="Left" Width="190" Margin="0,0,10,0"/>
            <TextBlock x:Name="txtFound1" VerticalAlignment="Center" Foreground="#64748B"/>
          </DockPanel>
          <DockPanel DockPanel.Dock="Bottom" Margin="0,10,0,0" LastChildFill="False">
            <Button x:Name="btnTickAll" Style="{StaticResource SecondaryButton}" Content="Tick all"/>
            <Button x:Name="btnTickNone" Style="{StaticResource SecondaryButton}" Content="Untick all"/>
            <Button x:Name="btnFilter1" Style="{StaticResource SecondaryButton}" Content="Filter column..."
                    ToolTip="Filter / sort by a column (or click a column heading)"/>
            <TextBlock x:Name="txtParamTicked" VerticalAlignment="Center" Margin="8,0,0,0"
                       Foreground="#1D4ED8" FontWeight="SemiBold"/>
            <Button x:Name="btnNext" DockPanel.Dock="Right" Style="{StaticResource SecondaryButton}" Margin="0"
                    Content="Next: step 2 + 3  &#x2192;"/>
            <Button x:Name="btnParam" DockPanel.Dock="Right" Style="{StaticResource PrimaryButton}"
                    Content="Add parameter to ticked"/>
          </DockPanel>
          <TextBlock DockPanel.Dock="Bottom" Style="{StaticResource Hint}" Margin="2,6,0,0"
                     Text="Tick the family types that NEED the parameter (click rows). Unticked types are left without it and are skipped in step 2 + 3. Double-click a row to see those fixtures in Revit."/>
          <ListView x:Name="missing" SelectionMode="Multiple" BorderBrush="#E2E8F0" FontSize="12">
            <ListView.View>
              <GridView>
                <GridViewColumn Width="34">
                  <GridViewColumn.CellTemplate>
                    <DataTemplate>
                      <CheckBox IsHitTestVisible="False" Focusable="False"
                                IsChecked="{Binding IsSelected, Mode=OneWay, RelativeSource={RelativeSource AncestorType=ListViewItem}}"/>
                    </DataTemplate>
                  </GridViewColumn.CellTemplate>
                </GridViewColumn>
                <GridViewColumn Header="Category" Width="140" DisplayMemberBinding="{Binding category}"/>
                <GridViewColumn Header="Family" Width="320" DisplayMemberBinding="{Binding family}"/>
                <GridViewColumn Header="Type" Width="170" DisplayMemberBinding="{Binding type_name}"/>
                <GridViewColumn Header="Fixtures" Width="70" DisplayMemberBinding="{Binding count}"/>
                <GridViewColumn Header="Problem" Width="230">
                  <GridViewColumn.CellTemplate>
                    <DataTemplate>
                      <TextBlock Text="{Binding problem}" Foreground="{Binding color}" FontWeight="SemiBold"/>
                    </DataTemplate>
                  </GridViewColumn.CellTemplate>
                </GridViewColumn>
                <GridViewColumn Header="Levels" Width="160" DisplayMemberBinding="{Binding levels}"/>
                <GridViewColumn Header="Comments" Width="260" DisplayMemberBinding="{Binding comments}"/>
              </GridView>
            </ListView.View>
          </ListView>
        </DockPanel>
      </Border>
    </Grid>

    <!-- ===== PAGE 2: lighting + electrical ===== -->
    <Grid Grid.Row="1" Margin="18,14,18,0" x:Name="page2" Visibility="Collapsed">
      <Grid.RowDefinitions>
        <RowDefinition Height="Auto"/>
        <RowDefinition Height="*"/>
      </Grid.RowDefinitions>

      <!-- 2 lighting -->
      <Border Grid.Row="0" Style="{StaticResource Card}" x:Name="card2">
        <DockPanel>
          <Border DockPanel.Dock="Left" Style="{StaticResource Badge}">
            <TextBlock Text="2" Style="{StaticResource BadgeText}"/>
          </Border>
          <Button x:Name="btnLight" DockPanel.Dock="Right" Style="{StaticResource PrimaryButton}" Margin="0"
                  Content="Set lighting fixtures"/>
          <StackPanel VerticalAlignment="Center">
            <WrapPanel>
              <TextBlock Text="Lighting Fixtures  =" Style="{StaticResource CardTitle}" Margin="0,0,8,0"/>
              <ComboBox x:Name="cbLight" Width="220" IsEditable="True"/>
            </WrapPanel>
            <TextBlock x:Name="txtLight" TextWrapping="Wrap" Margin="0,4,0,0"/>
          </StackPanel>
        </DockPanel>
      </Border>

      <!-- 3 electrical -->
      <Border Grid.Row="1" Style="{StaticResource Card}">
        <DockPanel>
          <DockPanel DockPanel.Dock="Top" Margin="0,0,0,8">
            <Border DockPanel.Dock="Left" Style="{StaticResource Badge}">
              <TextBlock Text="3" Style="{StaticResource BadgeText}"/>
            </Border>
            <ComboBox x:Name="cbCat" DockPanel.Dock="Left" Width="170" Margin="0,0,10,0"/>
            <TextBlock DockPanel.Dock="Left" Text="- choose the classification per family type" Style="{StaticResource CardTitle}"/>
            <CheckBox x:Name="chkTodo" DockPanel.Dock="Right" IsChecked="True" VerticalAlignment="Center"
                      HorizontalAlignment="Right" Content="Only types still to fix"/>
          </DockPanel>
<DockPanel DockPanel.Dock="Top" Margin="0,0,0,8">
            <TextBlock DockPanel.Dock="Left" Text="Search" Style="{StaticResource Label}"/>
            <TextBox x:Name="txtSearch3" DockPanel.Dock="Left" Width="260" Margin="0,0,8,0"
                     ToolTip="Type to filter the list"/>
            <TextBlock DockPanel.Dock="Left" Text="in" Style="{StaticResource Label}"/>
            <ComboBox x:Name="cbSearch3" DockPanel.Dock="Left" Width="190" Margin="0,0,10,0"/>
            <TextBlock x:Name="txtFound3" VerticalAlignment="Center" Foreground="#64748B"/>
          </DockPanel>
          <DockPanel DockPanel.Dock="Bottom" Margin="0,10,0,0">
            <Button x:Name="btnTypes" DockPanel.Dock="Right" Style="{StaticResource PrimaryButton}" Margin="0"
                    Content="Set ticked types"/>
            <Button x:Name="btnFilter3" DockPanel.Dock="Left" Style="{StaticResource SecondaryButton}" Content="Filter column..."
                    ToolTip="Filter / sort by a column (or click a column heading)"/>
            <TextBlock Text="Ticked types  =" Style="{StaticResource Label}"/>
            <ComboBox x:Name="cbClass" Width="240" IsEditable="True" Margin="0,0,10,0"
                      ToolTip="Pick a JAC_EL classification, or type a new name (it is created)"/>
            <TextBlock x:Name="txtTicked" VerticalAlignment="Center" Foreground="#1D4ED8" FontWeight="SemiBold"/>
          </DockPanel>
          <TextBlock DockPanel.Dock="Bottom" Style="{StaticResource Hint}" Margin="2,6,0,0"
                     Text="Click rows to tick them (several at once is fine). Double-click a row to see those fixtures in Revit."/>
          <ListView x:Name="types" SelectionMode="Multiple" BorderBrush="#E2E8F0" FontSize="12">
            <ListView.View>
              <GridView>
                <GridViewColumn Width="34">
                  <GridViewColumn.CellTemplate>
                    <DataTemplate>
                      <CheckBox IsHitTestVisible="False" Focusable="False"
                                IsChecked="{Binding IsSelected, Mode=OneWay, RelativeSource={RelativeSource AncestorType=ListViewItem}}"/>
                    </DataTemplate>
                  </GridViewColumn.CellTemplate>
                </GridViewColumn>
                <GridViewColumn Header="Family" Width="300" DisplayMemberBinding="{Binding family}"/>
                <GridViewColumn Header="Type" Width="170" DisplayMemberBinding="{Binding type_name}"/>
                <GridViewColumn Header="Fixtures" Width="70" DisplayMemberBinding="{Binding count}"/>
                <GridViewColumn Header="JAC_EL_Load Classification now" Width="330">
                  <GridViewColumn.CellTemplate>
                    <DataTemplate>
                      <TextBlock Text="{Binding now}" Foreground="{Binding color}" FontWeight="SemiBold"/>
                    </DataTemplate>
                  </GridViewColumn.CellTemplate>
                </GridViewColumn>
                <GridViewColumn Header="Other parameters (hint)" Width="200" DisplayMemberBinding="{Binding hint}"/>
                <GridViewColumn Header="Comments" Width="260" DisplayMemberBinding="{Binding comments}"/>
              </GridView>
            </ListView.View>
          </ListView>
        </DockPanel>
      </Border>
    </Grid>


    <!-- ===== page3 ===== -->
    <Grid Grid.Row="1" Margin="18,14,18,0" x:Name="page3" Visibility="Collapsed">
      <Border Style="{StaticResource Card}">
        <DockPanel>
          <DockPanel DockPanel.Dock="Top" Margin="0,0,0,8">
            <Border DockPanel.Dock="Left" Style="{StaticResource Badge}">
              <TextBlock Text="4" Style="{StaticResource BadgeText}"/>
            </Border>
            <ComboBox x:Name="cbCatL" DockPanel.Dock="Left" Width="190" Margin="0,0,10,0"/>
            <TextBlock DockPanel.Dock="Left" Text="- fixtures with NO apparent load (per family type)" Style="{StaticResource CardTitle}"/>
            <CheckBox x:Name="chkTodoL" DockPanel.Dock="Right" IsChecked="True" VerticalAlignment="Center"
                      HorizontalAlignment="Right" Content="Only fixtures still to fix"/>
          </DockPanel>
          <TextBlock DockPanel.Dock="Top" x:Name="txtInfoL" Margin="34,0,0,8" TextWrapping="Wrap"/>
          <DockPanel DockPanel.Dock="Top" Margin="0,0,0,8">
            <TextBlock DockPanel.Dock="Left" Text="Search" Style="{StaticResource Label}"/>
            <TextBox x:Name="txtSearchL" DockPanel.Dock="Left" Width="260" Margin="0,0,8,0"/>
            <TextBlock DockPanel.Dock="Left" Text="in" Style="{StaticResource Label}"/>
            <ComboBox x:Name="cbSearchL" DockPanel.Dock="Left" Width="190" Margin="0,0,10,0"/>
            <Button x:Name="btnCollapseL" DockPanel.Dock="Right" Style="{StaticResource SecondaryButton}" Content="Collapse all"/>
            <Button x:Name="btnExpandL" DockPanel.Dock="Right" Style="{StaticResource SecondaryButton}" Content="Expand all"/>
            <TextBlock x:Name="txtFoundL" VerticalAlignment="Center" Foreground="#64748B"/>
          </DockPanel>
          <DockPanel DockPanel.Dock="Bottom" Margin="0,10,0,0">
            <Button x:Name="btnSetL" DockPanel.Dock="Right" Style="{StaticResource PrimaryButton}" Margin="0"
                    Content="Set ticked types"/>
            <Button x:Name="btnTickAllL" DockPanel.Dock="Left" Style="{StaticResource SecondaryButton}" Content="Tick all"/>
            <Button x:Name="btnTickNoneL" DockPanel.Dock="Left" Style="{StaticResource SecondaryButton}" Content="Untick all"/>
            <Button x:Name="btnFilterL" DockPanel.Dock="Left" Style="{StaticResource SecondaryButton}" Content="Filter column..."/>
            <TextBlock DockPanel.Dock="Left" Text="Rows left empty =" Style="{StaticResource Label}" Margin="10,0,6,0"/>
            <TextBox x:Name="txtLoadL" DockPanel.Dock="Left" Width="90" Margin="0,0,4,0"
                     ToolTip="VA per fixture, e.g. 36   (1.2k = 1200 VA)"/>
            <TextBlock DockPanel.Dock="Left" Text="VA" VerticalAlignment="Center" Margin="0,0,12,0"/>
            <TextBlock x:Name="txtTickedL" VerticalAlignment="Center" Foreground="#1D4ED8" FontWeight="SemiBold"/>
          </DockPanel>
          <TextBlock DockPanel.Dock="Bottom" Style="{StaticResource Hint}" Margin="2,6,0,0"
                     Text="Type each type's load in 'New load (VA)' (typing ticks the row). Click &#x25B8; to open a type and give single fixtures their own load. Double-click a row to see those fixtures in Revit."/>
          <ListView x:Name="listL" SelectionMode="Multiple" BorderBrush="#E2E8F0" FontSize="12">
            <ListView.View>
              <GridView>
                <GridViewColumn Width="34">
                  <GridViewColumn.CellTemplate>
                    <DataTemplate>
                      <CheckBox IsHitTestVisible="False" Focusable="False"
                                IsChecked="{Binding IsSelected, Mode=OneWay, RelativeSource={RelativeSource AncestorType=ListViewItem}}"/>
                    </DataTemplate>
                  </GridViewColumn.CellTemplate>
                </GridViewColumn>
                <GridViewColumn Width="34">
                  <GridViewColumn.CellTemplate>
                    <DataTemplate>
                      <Button Tag="expand" Content="{Binding expand_text}" Visibility="{Binding expand_vis}"
                              Width="22" Height="20" Padding="0" FontSize="11" Focusable="False"
                              Background="#F1F5F9" BorderBrush="#CBD5E1" ToolTip="Show / hide the single fixtures of this type"/>
                    </DataTemplate>
                  </GridViewColumn.CellTemplate>
                </GridViewColumn>
                <GridViewColumn Header="Category" Width="130" DisplayMemberBinding="{Binding category}"/>
                <GridViewColumn Header="Family" Width="290" DisplayMemberBinding="{Binding family}"/>
                <GridViewColumn Header="Type" Width="150" DisplayMemberBinding="{Binding type_name}"/>
                <GridViewColumn Header="Fixtures" Width="70" DisplayMemberBinding="{Binding count}"/>
                <GridViewColumn Header="New load (VA)" Width="110">
                  <GridViewColumn.CellTemplate>
                    <DataTemplate>
                      <TextBox Tag="newload" Text="{Binding new_load, Mode=OneWay}" Width="90" Padding="2,0"
                               ToolTip="VA per fixture, e.g. 36   (1.2k = 1200 VA)"/>
                    </DataTemplate>
                  </GridViewColumn.CellTemplate>
                </GridViewColumn>
                <GridViewColumn Header="Apparent load now" Width="150">
                  <GridViewColumn.CellTemplate>
                    <DataTemplate>
                      <TextBlock Text="{Binding now}" Foreground="{Binding color}" FontWeight="SemiBold"/>
                    </DataTemplate>
                  </GridViewColumn.CellTemplate>
                </GridViewColumn>
                <GridViewColumn Header="Writes the load to" Width="330" DisplayMemberBinding="{Binding hint}"/>
                <GridViewColumn Header="Levels" Width="150" DisplayMemberBinding="{Binding levels}"/>
                <GridViewColumn Header="Comments" Width="240" DisplayMemberBinding="{Binding comments}"/>
              </GridView>
            </ListView.View>
          </ListView>
        </DockPanel>
      </Border>
    </Grid>

    <!-- ===== page4 ===== -->
    <Grid Grid.Row="1" Margin="18,14,18,0" x:Name="page4" Visibility="Collapsed">
      <Border Style="{StaticResource Card}">
        <DockPanel>
          <DockPanel DockPanel.Dock="Top" Margin="0,0,0,8">
            <Border DockPanel.Dock="Left" Style="{StaticResource Badge}">
              <TextBlock Text="5" Style="{StaticResource BadgeText}"/>
            </Border>
            <ComboBox x:Name="cbCatC" DockPanel.Dock="Left" Width="190" Margin="0,0,10,0"/>
            <TextBlock DockPanel.Dock="Left" Text="- fixtures NOT on a circuit (per family type)" Style="{StaticResource CardTitle}"/>
            <CheckBox x:Name="chkTodoC" DockPanel.Dock="Right" IsChecked="True" VerticalAlignment="Center"
                      HorizontalAlignment="Right" Content="Only fixtures still to fix"/>
          </DockPanel>
          <TextBlock DockPanel.Dock="Top" x:Name="txtInfoC" Margin="34,0,0,8" TextWrapping="Wrap"/>
          <DockPanel DockPanel.Dock="Top" Margin="0,0,0,8">
            <TextBlock DockPanel.Dock="Left" Text="Search" Style="{StaticResource Label}"/>
            <TextBox x:Name="txtSearchC" DockPanel.Dock="Left" Width="260" Margin="0,0,8,0"/>
            <TextBlock DockPanel.Dock="Left" Text="in" Style="{StaticResource Label}"/>
            <ComboBox x:Name="cbSearchC" DockPanel.Dock="Left" Width="190" Margin="0,0,10,0"/>
            <Button x:Name="btnCollapseC" DockPanel.Dock="Right" Style="{StaticResource SecondaryButton}" Content="Collapse all"/>
            <Button x:Name="btnExpandC" DockPanel.Dock="Right" Style="{StaticResource SecondaryButton}" Content="Expand all"/>
            <TextBlock x:Name="txtFoundC" VerticalAlignment="Center" Foreground="#64748B"/>
          </DockPanel>
          <DockPanel DockPanel.Dock="Bottom" Margin="0,10,0,0">
            <Button x:Name="btnSetC" DockPanel.Dock="Right" Style="{StaticResource PrimaryButton}" Margin="0"
                    Content="Set ticked types"/>
            <Button x:Name="btnTickAllC" DockPanel.Dock="Left" Style="{StaticResource SecondaryButton}" Content="Tick all"/>
            <Button x:Name="btnTickNoneC" DockPanel.Dock="Left" Style="{StaticResource SecondaryButton}" Content="Untick all"/>
            <Button x:Name="btnFilterC" DockPanel.Dock="Left" Style="{StaticResource SecondaryButton}" Content="Filter column..."/>
            <TextBlock DockPanel.Dock="Left" Text="Panel" Style="{StaticResource Label}" Margin="10,0,6,0"/>
            <ComboBox x:Name="cbPanelC" DockPanel.Dock="Left" Width="200" Margin="0,0,8,0"/>
            <ComboBox x:Name="cbCircuitC" DockPanel.Dock="Left" Width="240" Margin="0,0,12,0"
                      ToolTip="New circuit for all ticked fixtures, one new circuit per fixture, or an existing circuit of the panel"/>
            <TextBlock x:Name="txtTickedC" VerticalAlignment="Center" Foreground="#1D4ED8" FontWeight="SemiBold"/>
          </DockPanel>
          <TextBlock DockPanel.Dock="Bottom" Style="{StaticResource Hint}" Margin="2,6,0,0"
                     Text="Tick a type to connect all its fixtures, or click &#x25B8; to open it and tick single fixtures only. Double-click a row to see those fixtures in Revit."/>
          <ListView x:Name="listC" SelectionMode="Multiple" BorderBrush="#E2E8F0" FontSize="12">
            <ListView.View>
              <GridView>
                <GridViewColumn Width="34">
                  <GridViewColumn.CellTemplate>
                    <DataTemplate>
                      <CheckBox IsHitTestVisible="False" Focusable="False"
                                IsChecked="{Binding IsSelected, Mode=OneWay, RelativeSource={RelativeSource AncestorType=ListViewItem}}"/>
                    </DataTemplate>
                  </GridViewColumn.CellTemplate>
                </GridViewColumn>
                <GridViewColumn Width="34">
                  <GridViewColumn.CellTemplate>
                    <DataTemplate>
                      <Button Tag="expand" Content="{Binding expand_text}" Visibility="{Binding expand_vis}"
                              Width="22" Height="20" Padding="0" FontSize="11" Focusable="False"
                              Background="#F1F5F9" BorderBrush="#CBD5E1" ToolTip="Show / hide the single fixtures of this type"/>
                    </DataTemplate>
                  </GridViewColumn.CellTemplate>
                </GridViewColumn>
                <GridViewColumn Header="Category" Width="130" DisplayMemberBinding="{Binding category}"/>
                <GridViewColumn Header="Family" Width="290" DisplayMemberBinding="{Binding family}"/>
                <GridViewColumn Header="Type" Width="150" DisplayMemberBinding="{Binding type_name}"/>
                <GridViewColumn Header="Fixtures" Width="70" DisplayMemberBinding="{Binding count}"/>
                <GridViewColumn Header="Circuit now (panel / number)" Width="260">
                  <GridViewColumn.CellTemplate>
                    <DataTemplate>
                      <TextBlock Text="{Binding now}" Foreground="{Binding color}" FontWeight="SemiBold"/>
                    </DataTemplate>
                  </GridViewColumn.CellTemplate>
                </GridViewColumn>
                <GridViewColumn Header="Apparent load" Width="120" DisplayMemberBinding="{Binding hint}"/>
                <GridViewColumn Header="Levels" Width="150" DisplayMemberBinding="{Binding levels}"/>
                <GridViewColumn Header="Comments" Width="240" DisplayMemberBinding="{Binding comments}"/>
              </GridView>
            </ListView.View>
          </ListView>
        </DockPanel>
      </Border>
    </Grid>
    <Border Grid.Row="2" Background="White" BorderBrush="#E2E8F0" BorderThickness="0,1,0,0" Padding="18,10">
      <DockPanel>
        <Button x:Name="btnAdvanced" DockPanel.Dock="Right" Style="{StaticResource SecondaryButton}" Margin="0"
                Content="Advanced (all filters, loads, circuits)..."/>
        <Button x:Name="btnBack" DockPanel.Dock="Left" Style="{StaticResource SecondaryButton}" Margin="0,0,18,0"
                Content="&#x2190;  Step 1: parameter" Visibility="Collapsed"/>
        <Button x:Name="btnGoRevit" DockPanel.Dock="Right" Style="{StaticResource PrimaryButton}" Margin="0,0,10,0"
                Content="Go to Revit (pan / zoom / select)..."
                ToolTip="Hides LC FIX so you can work in Revit. Click fixtures to tick their types, then FINISH (or Esc) to come back."/>
        <CheckBox x:Name="chkConn" DockPanel.Dock="Left" IsChecked="True" VerticalAlignment="Center" Margin="0,0,18,0"
                  Content="Also write the Revit connector (JAC_EL drives it)"
                  ToolTip="The family parameter that drives the power connector's Load Classification becomes JAC_EL (TYPE or INSTANCE as chosen in step 1; renamed, or JAC_EL linked / added), so JAC_EL and the connector always show the same value"/>
        <TextBlock x:Name="txtStatus" VerticalAlignment="Center" Style="{StaticResource Hint}" FontSize="12"/>
      </DockPanel>
    </Border>
  </Grid>
</Window>
"""


SEARCH_MODES = (u"List columns", u"Any parameter value", u"Parameter name")


def _holder_params(holder, values, names):
    if holder is None:
        return
    for parameter in holder.Parameters:
        try:
            names.append((parameter.Definition.Name or u"").lower())
            text = parameter_text(parameter)
            if not text:
                text = parameter.AsValueString() or u""
            if text:
                values.append(text.lower())
        except Exception:
            continue


def item_search_data(item):
    """(all parameter values, all parameter names) in lower case, cached."""
    data = getattr(item, "_search", None)
    if data is None:
        values = []
        names = []
        try:
            element = item.element
            _holder_params(element, values, names)
            try:
                _holder_params(element.Symbol, values, names)
            except Exception:
                pass
        except Exception:
            pass
        data = (u"\n".join(values), u"\n".join(names))
        item._search = data
    return data


def row_matches(row, text, mode, columns):
    """Search for one list row (a family type with its fixtures)."""
    if not text:
        return True
    if mode == 1:
        return any(text in item_search_data(i)[0] for i in row.items)
    if mode == 2:
        return any(text in item_search_data(i)[1] for i in row.items)
    words = [cell_text(row, attr) for attr in columns]
    return text in u" ".join(words).lower()


def comments_summary(members):
    """'Corridor (12),  Emergency (3)' - the fixtures' Comments values."""
    counts = {}
    for item in members:
        text = (item.comments or u"").strip()
        if text:
            counts[text] = counts.get(text, 0) + 1
    if not counts:
        return u"-"
    parts = [u"{} ({})".format(k, v) for k, v in sorted(
        counts.items(), key=lambda pair: (-pair[1], natural_key(pair[0])))]
    blank = len(members) - sum(counts.values())
    if blank:
        parts.append(u"(blank) ({})".format(blank))
    return u",  ".join(parts)


def item_bic(item):
    if not hasattr(item, "_bic"):
        try:
            item._bic = bic_name(item.element)
        except Exception:
            item._bic = None
    return item._bic


def item_ok(item, target=None):
    """Parameter of the chosen kind filled with a JAC_EL value (or with
    target)."""
    if item.param_kind != jac_level() or not item.value:
        return False
    if target:
        return item.value.strip().lower() == target.strip().lower()
    return is_approved_class(item.value)


class TypeRow(object):
    def __init__(self, members):
        first = members[0]
        self.items = members
        self.type_id = first.type_id
        self.family = first.family
        self.type_name = first.type_name
        self.count = len(members)
        counts = {}
        for item in members:
            if item.param_kind == u"Missing":
                key = u"<no parameter>"
            elif not item.value:
                key = u"<empty>" + (u" ({})".format(level_word(
                    item.param_kind)) if item.param_kind != jac_level()
                    else u"")
            else:
                key = item.value + (u" ({})".format(level_word(
                    item.param_kind)) if item.param_kind != jac_level()
                    else u"")
            counts[key] = counts.get(key, 0) + 1
        self.now = u",  ".join(u"{} ({})".format(k, v) for k, v in sorted(
            counts.items(), key=lambda pair: -pair[1]))
        self.comments = comments_summary(members)
        self.ok = all(item_ok(i) for i in members)
        self.color = "#15803D" if self.ok else "#B91C1C"
        hints = set()
        for item in members[:50]:
            for name, value in item.sources():
                if value and not JAC_PARAM_PATTERN.match(name):
                    hints.add(value)
        self.hint = u", ".join(sorted(hints)[:4]) or u"-"


class MissingRow(object):
    """One family type whose fixtures lack the parameter of the chosen kind
    (TYPE / INSTANCE)."""

    def __init__(self, members):
        first = members[0]
        self.items = members
        self.type_id = first.type_id
        self.category = first.category
        self.bic = item_bic(first)
        self.family = first.family
        self.type_name = first.type_name
        self.count = len(members)
        other = wrong_kind()
        typed = sum(1 for i in members if i.param_kind == other)
        if typed == len(members):
            values = sorted(set(i.value for i in members if i.value))
            self.problem = u"{} parameter".format(level_word(other)) + (
                u"  (= {})".format(u", ".join(values[:2])) if values else u"")
            self.color = "#C2410C"
        elif typed:
            self.problem = u"no parameter / {}".format(level_word(other))
            self.color = "#B91C1C"
        else:
            self.problem = u"NO parameter"
            self.color = "#B91C1C"
        self.comments = comments_summary(members)
        levels = sorted(set(i.level for i in members), key=level_sort_key)
        self.levels = u", ".join(levels[:5]) + (u" ..." if len(levels) > 5
                                                else u"")


ALL_CATS = u"All categories"
STEP_CATEGORIES = ((u"Lighting Fixtures", "OST_LightingFixtures"),
                   (u"Electrical Fixtures", "OST_ElectricalFixtures"),
                   (u"Electrical Equipment", "OST_ElectricalEquipment"))


def value_summary(members, attr):
    counts = {}
    for item in members:
        key = getattr(item, attr, u"") or u"-"
        counts[key] = counts.get(key, 0) + 1
    return u",  ".join(u"{} ({})".format(k, v) for k, v in sorted(
        counts.items(), key=lambda pair: (-pair[1], natural_key(pair[0]))))


def load_target(item):
    """Where LC FIX writes the apparent load of this fixture (a best guess
    from the project; the output window names the exact parameter)."""
    base = CONNECTOR_KINDS["load"][1]
    element = item.element
    if element is None:
        return u"-"
    for name in (base, base + u" (Instance)", base + u" (LC FIX)"):
        try:
            parameter = element.LookupParameter(name)
        except Exception:
            parameter = None
        if parameter is not None and not parameter.IsReadOnly:
            return u"Instance parameter '{}'".format(name)
    try:
        if element.Symbol.LookupParameter(base) is not None:
            return (u"TYPE parameter '{}' -> made instance "
                    u"'{} (Instance)'".format(base, base))
    except Exception:
        pass
    return (u"Connector Apparent Load -> its linked instance parameter "
            u"(new '{}' if none)".format(base))


class StepRow(object):
    """One family type in the load / circuit steps."""

    def __init__(self, members, kind):
        first = members[0]
        self.kind = kind
        self.items = members
        self.type_id = first.type_id
        self.category = first.category
        self.bic = item_bic(first)
        self.family = first.family
        self.type_name = first.type_name
        self.count = len(members)
        self.comments = comments_summary(members)
        levels = sorted(set(i.level for i in members), key=level_sort_key)
        self.levels = u", ".join(levels[:5]) + (u" ..." if len(levels) > 5
                                                else u"")
        if kind == "load":
            self.now = value_summary(members, "load_text")
            self.ok = not any(i.load_missing for i in members)
            self.hint = load_target(first)
        else:
            self.now = value_summary(members, "circuit_text")
            self.ok = not any(i.circuit_missing for i in members)
            self.hint = value_summary(members, "load_text")
        self.color = "#15803D" if self.ok else "#B91C1C"
        self.key = self.type_id
        self.is_child = False
        self.new_load = u""
        self.expand_text = u"\u25B8"          # > closed, v open
        self.expand_vis = "Visible"
        self._children = None

    def children(self):
        if self._children is None:
            self._children = [StepChild(i, self) for i in sorted(
                self.items, key=lambda i: (level_sort_key(i.level),
                                           natural_key(i.room or u""),
                                           i.id))]
        return self._children


class StepChild(object):
    """One fixture under an expanded family type (own load box)."""

    def __init__(self, item, parent):
        self.items = [item]
        self.item = item
        self.parent = parent
        self.key = ("i", item.id)
        self.type_id = parent.type_id
        self.is_child = True
        self.category = u""
        self.family = u"      \u2514  Id {}{}".format(
            item.id, u"   " + item.room if item.room else u"")
        self.type_name = parent.type_name
        self.count = 1
        self.levels = item.level
        self.comments = item.comments
        if parent.kind == "load":
            self.now = item.load_text
            self.color = item.load_color
            self.hint = u""
        else:
            self.now = item.circuit_text
            self.color = item.circuit_color
            self.hint = item.load_text
        self.new_load = u""
        self.expand_text = u""
        self.expand_vis = "Collapsed"


class SimpleWindow(forms.WPFWindow):
    # same Revit-call machinery as the advanced window
    run_in_revit = FixWindow.__dict__["run_in_revit"]
    on_watch = FixWindow.__dict__["on_watch"]
    on_revit_error = FixWindow.__dict__["on_revit_error"]

    def __init__(self, items, floating=False, category_names=None):
        resources = XAML[XAML.index(u"<Window.Resources>"):
                         XAML.index(u"</Window.Resources>") +
                         len(u"</Window.Resources>")]
        forms.WPFWindow.__init__(
            self, SIMPLE_XAML.replace(u"{RESOURCES}", resources),
            literal_string=True)
        self.Title += u"   -   " + LC_FIX_VERSION
        try:
            area = SystemParameters.WorkArea
            self.Width = min(self.Width, area.Width - 20)
            self.Height = min(self.Height, area.Height - 20)
        except Exception:
            pass
        self.items = items
        self.request = None
        self.syncing = False
        self.skipped = set()      # type ids the user said need no parameter
        self.floating = floating
        self.category_names = category_names or []
        self.handler = REVIT_HANDLER or RevitActionHandler()
        self.revit_event = REVIT_EVENT if floating else None
        self.watch = None
        self.param_ticked = set()
        self.type_ticked = set()
        self.missing_rows = []
        self.rows = []
        if not floating:
            self.Title += u"   (locked mode{} - use 'Go to Revit')".format(
                u": " + BG_REASON[0] if BG_REASON[0] else u"")
        if floating:
            self.Title += u"   (Revit stays usable)"
            try:
                from System.Windows.Forms.Integration import ElementHost
                ElementHost.EnableModelessKeyboardInterop(self)
            except Exception:
                pass
        for label, _bic in TYPE_CATEGORIES:
            self.cbCat.Items.Add(label)
        self.cbCat.SelectedIndex = 0
        self.fill_classes()
        self.btnParam.Click += self.on_param
        self.btnNext.Click += self.on_next
        (self.rbLvlType if type_level() else self.rbLvlInst).IsChecked = True
        self.rbLvlType.Checked += self.on_level
        self.rbLvlInst.Checked += self.on_level
        self.btnBack.Click += self.on_back
        for name, _bic in STEP1_CATEGORIES:
            box = getattr(self, name)
            box.Checked += lambda s, a: self.show_missing()
            box.Unchecked += lambda s, a: self.show_missing()
        for combo in (self.cbSearch1, self.cbSearch3):
            for mode in SEARCH_MODES:
                combo.Items.Add(mode)
            combo.SelectedIndex = 0
        self.txtSearch1.TextChanged += lambda s, a: self.show_missing()
        self.cbSearch1.SelectionChanged += lambda s, a: self.show_missing()
        self.txtSearch3.TextChanged += lambda s, a: self.show_types()
        self.cbSearch3.SelectionChanged += lambda s, a: self.show_types()
        self.btnTickAll.Click += lambda s, a: self.tick_missing(True)
        self.btnTickNone.Click += lambda s, a: self.tick_missing(False)
        self.missing.SelectionChanged += self.on_missing_select
        self.missing_filter = HeaderFilter(self.missing,
                                           lambda: self.missing_rows,
                                           self.show_missing)
        self.types_filter = HeaderFilter(self.types, lambda: self.rows,
                                         self.show_types)
        self.btnFilter1.Click += \
            lambda s, a: self.missing_filter.choose_column()
        self.btnFilter3.Click += lambda s, a: self.types_filter.choose_column()
        self.missing.MouseDoubleClick += self.on_type_zoom
        self.btnLight.Click += self.on_light
        self.btnTypes.Click += self.on_types
        self.btnAdvanced.Click += self.on_advanced
        self.setup_steps()
        self.btnGoRevit.Click += self.on_go_revit
        if floating:
            self.btnGoRevit.Visibility = System.Windows.Visibility.Collapsed
        self.cbCat.SelectionChanged += self.on_cat
        self.chkTodo.Checked += lambda s, a: self.fill_types()
        self.chkTodo.Unchecked += lambda s, a: self.fill_types()
        self.cbLight.SelectionChanged += lambda s, a: self.Dispatcher \
            .BeginInvoke(System.Action(self.fill_light))
        self.cbLight.LostFocus += lambda s, a: self.fill_light()
        self.types.SelectionChanged += self.on_types_select
        self.types.MouseDoubleClick += self.on_type_zoom
        self.refresh()
        self.status(u"{} fixture(s) read.".format(len(items)) + (
            u"  Revit stays usable while LC FIX is open." if floating
            else u"  (locked mode)"))
        if not self.missing_rows:
            self.on_next(None, None)
        if floating:
            # Check once that Revit runs our requests.
            self.run_in_revit(lambda u: self.status(
                u"Connected - Revit stays usable while LC FIX is open. "
                u"{} fixture(s) read.".format(len(self.items))),
                u"Connecting to Revit...")

    # ---- helpers ---------------------------------------------------------------
    def status(self, text):
        self.txtStatus.Text = text

    def fill_classes(self):
        names = [n for n, _i in project_classifications()]
        approved = [n for n in names if is_approved_class(n)]
        light = self.cbLight.Text
        self.cbLight.Items.Clear()
        for name in approved or names:
            self.cbLight.Items.Add(name)
        if not light:
            light = next((n for n in approved if u"light" in n.lower()),
                         LIGHTING_DEFAULT)
        self.cbLight.Text = light
        current = self.cbClass.Text
        self.cbClass.Items.Clear()
        for name in approved or names:
            self.cbClass.Items.Add(name)
        self.cbClass.Text = current or u""

    def light_target(self):
        return (self.cbLight.Text or u"").strip()

    def lighting(self):
        return [i for i in self.items if item_bic(i) == LIGHTING_BIC and
                not self.skipped_item(i)]

    def refresh(self):
        self.fill_param()
        self.fill_light()
        self.fill_types()

    def fill_param(self):
        groups = {}
        for item in self.items:
            if item.param_kind != jac_level():
                groups.setdefault(item.type_id, []).append(item)
        rows = [MissingRow(m) for m in groups.values()]
        rows.sort(key=lambda r: (natural_key(r.category), natural_key(r.family),
                                 natural_key(r.type_name)))
        self.missing_rows = rows
        self.param_ticked = set(r.type_id for r in rows
                                if r.type_id not in self.skipped)
        self.show_missing()
        count = sum(r.count for r in rows)
        self.txtStep1Title.Text = (
            u"Step 1 - fixtures WITHOUT JAC_EL_Load Classification as {} "
            u"parameter".format(u"a TYPE" if type_level()
                                else u"an INSTANCE"))
        if not rows:
            self.txtParam.Text = (u"\u2714  All {} fixtures have it as {} "
                                  u"parameter - go to step 2 + 3.".format(
                                      len(self.items),
                                      u"a TYPE" if type_level()
                                      else u"an INSTANCE"))
            self.card1.BorderBrush = brush("#16A34A")
        else:
            self.txtParam.Text = (u"\u2718  {} fixture(s) in {} family "
                                  u"type(s) do not have it (or have it as "
                                  u"{}). {}".format(
                                      count, len(rows),
                                      level_word(wrong_kind()),
                                      u"Each family type gets the value most "
                                      u"of its fixtures have." if type_level()
                                      else u"Values already there are kept."))
            self.card1.BorderBrush = brush("#DC2626")
        self.update_param()

    def shown_categories(self):
        return set(bic for name, bic in STEP1_CATEGORIES
                   if getattr(self, name).IsChecked == True)

    def search(self, rows, box, combo, found, columns):
        text = (box.Text or u"").strip().lower()
        mode = max(0, combo.SelectedIndex)
        if not text:
            found.Text = u""
            return rows
        if mode:
            Mouse.OverrideCursor = System.Windows.Input.Cursors.Wait
        try:
            result = [r for r in rows if row_matches(r, text, mode, columns)]
        finally:
            Mouse.OverrideCursor = None
        found.Text = u"{} of {} type(s) match".format(len(result), len(rows))
        return result

    def visible_missing(self):
        """Rows of the ticked categories, after search + column filters."""
        cats = self.shown_categories()
        rows = [r for r in self.missing_rows if r.bic in cats]
        rows = self.search(rows, self.txtSearch1, self.cbSearch1,
                           self.txtFound1, ("category", "family", "type_name",
                                            "problem", "levels", "comments"))
        return self.missing_filter.apply(rows)

    def show_missing(self):
        shown = self.visible_missing()
        self.syncing = True
        try:
            self.missing.ItemsSource = List[object](shown)
            for row in shown:
                if row.type_id in self.param_ticked:
                    self.missing.SelectedItems.Add(row)
        finally:
            self.syncing = False
        self.update_param()

    def on_missing_select(self, sender, args):
        if self.syncing:
            return
        for row in args.AddedItems:
            self.param_ticked.add(row.type_id)
        for row in args.RemovedItems:
            self.param_ticked.discard(row.type_id)
        self.update_param()

    def tick_missing(self, on):
        for row in self.visible_missing():
            if on:
                self.param_ticked.add(row.type_id)
            else:
                self.param_ticked.discard(row.type_id)
        self.show_missing()

    def ticked_missing(self):
        """Ticked rows of the categories shown (hidden categories are not
        touched)."""
        cats = self.shown_categories()
        return [r for r in self.missing_rows
                if r.type_id in self.param_ticked and r.bic in cats]

    def update_param(self):
        rows = self.ticked_missing()
        count = sum(r.count for r in rows)
        self.txtParamTicked.Text = u"{} type(s) ticked = {} fixture(s)" \
            .format(len(rows), count)
        self.btnParam.Content = u"Add parameter to {} fixture(s)".format(
            count)
        self.btnParam.IsEnabled = count > 0

    def skipped_item(self, item):
        """Fixture of a type the user decided needs no parameter."""
        return item.param_kind != jac_level() and \
            item.type_id in self.skipped

    @safe
    def on_level(self, sender, args):
        """JAC_EL per family TYPE or per INSTANCE (remembered)."""
        level = LEVEL_TYPE if self.rbLvlType.IsChecked == True \
            else LEVEL_INSTANCE
        if level == jac_level():
            return
        save_level(level)
        for item in self.items:
            item.flag()
        self.refresh()
        self.status(u"JAC_EL is now set per {} - step 1 lists the family "
                    u"types that have it as {} or not at all.".format(
                        u"family TYPE" if type_level() else u"INSTANCE",
                        level_word(wrong_kind())))

    def remember_choice(self):
        ticked = self.param_ticked
        self.skipped = set(r.type_id for r in self.missing_rows
                           if r.type_id not in ticked)

    @safe
    def on_next(self, sender, args):
        if self.missing_rows:
            self.remember_choice()
        if getattr(self, "pages", None):
            self.show_page(1)
        else:
            self.page1.Visibility = System.Windows.Visibility.Collapsed
            self.page2.Visibility = System.Windows.Visibility.Visible
            self.fill_light()
            self.fill_types()
        if self.skipped:
            self.status(u"{} family type(s) left without the parameter are "
                        u"skipped in step 2 + 3.".format(len(self.skipped)))

    # ---- steps 4 + 5 (loads, circuits) ------------------------------------------
    def setup_steps(self):
        self.pages = [self.page1, self.page2, self.page3, self.page4]
        self.step_buttons = [self.btnStep1, self.btnStep2, self.btnStep4,
                             self.btnStep5]
        for index, button in enumerate(self.step_buttons):
            button.Click += (lambda n: lambda s, a: self.show_page(n))(index)
        self.step_rows = {"L": [], "C": []}
        self.step_ticked = {"L": set(), "C": set()}
        self.step_open = {"L": set(), "C": set()}     # expanded type keys
        self.step_loads = {"L": {}, "C": {}}          # row key -> typed load
        self.step_filters = {}
        for key, kind in (("L", "load"), ("C", "circuit")):
            combo = getattr(self, "cbCat" + key)
            combo.Items.Add(ALL_CATS)
            for label, _bic in STEP_CATEGORIES:
                combo.Items.Add(label)
            combo.SelectedIndex = 0
            search = getattr(self, "cbSearch" + key)
            for mode in SEARCH_MODES:
                search.Items.Add(mode)
            search.SelectedIndex = 0
            listview = getattr(self, "list" + key)
            self.step_filters[key] = HeaderFilter(
                listview, (lambda k: lambda: self.step_rows[k])(key),
                (lambda k: lambda: self.show_step(k))(key))
            refill = (lambda k: lambda s, a: self.fill_step(k))(key)
            reshow = (lambda k: lambda s, a: self.show_step(k))(key)
            combo.SelectionChanged += refill
            getattr(self, "chkTodo" + key).Checked += refill
            getattr(self, "chkTodo" + key).Unchecked += refill
            getattr(self, "txtSearch" + key).TextChanged += reshow
            search.SelectionChanged += reshow
            listview.SelectionChanged += (lambda k: lambda s, a:
                                          self.on_step_select(k, a))(key)
            listview.MouseDoubleClick += self.on_type_zoom
            getattr(self, "btnTickAll" + key).Click += \
                (lambda k: lambda s, a: self.tick_step(k, True))(key)
            getattr(self, "btnTickNone" + key).Click += \
                (lambda k: lambda s, a: self.tick_step(k, False))(key)
            getattr(self, "btnFilter" + key).Click += \
                (lambda k: lambda s, a: self.step_filters[k].choose_column())(
                    key)
        for key in ("L", "C"):
            getattr(self, "list" + key).AddHandler(
                ButtonBase.ClickEvent, RoutedEventHandler(
                    (lambda k: lambda s, a: self.on_step_expand(k, a))(key)),
                True)
            getattr(self, "btnExpand" + key).Click += \
                (lambda k: lambda s, a: self.expand_all(k, True))(key)
            getattr(self, "btnCollapse" + key).Click += \
                (lambda k: lambda s, a: self.expand_all(k, False))(key)
        self.listL.AddHandler(TextBox.TextChangedEvent,
                              TextChangedEventHandler(self.on_new_load), True)
        self.txtLoadL.TextChanged += lambda s, a: self.update_step("L")
        self.btnSetL.Click += self.on_set_load
        self.btnSetC.Click += self.on_set_circuit
        self.cbPanelC.SelectionChanged += lambda s, a: self.fill_step_circuits()
        self.fill_step_panels()
        self.current_page = 0
        self.mark_step(0)

    def mark_step(self, index):
        for number, button in enumerate(self.step_buttons):
            button.Background = brush("#DBEAFE" if number == index
                                      else "#FFFFFF")

    @safe
    def show_page(self, index):
        if index == self.current_page:
            return
        if self.current_page == 0 and self.missing_rows:
            self.remember_choice()
        for number, page in enumerate(self.pages):
            page.Visibility = System.Windows.Visibility.Visible \
                if number == index else System.Windows.Visibility.Collapsed
        self.btnBack.Visibility = System.Windows.Visibility.Collapsed
        self.current_page = index
        self.mark_step(index)
        if index == 0:
            self.fill_param()
        elif index == 1:
            self.fill_light()
            self.fill_types()
        elif index == 2:
            self.fill_step("L")
        else:
            self.fill_step("C")

    def fill_step(self, key):
        index = getattr(self, "cbCat" + key).SelectedIndex
        bic = STEP_CATEGORIES[index - 1][1] if index > 0 else None
        kind = "load" if key == "L" else "circuit"
        todo = getattr(self, "chkTodo" + key).IsChecked == True
        groups = {}
        for item in self.items:
            if bic and item_bic(item) != bic:
                continue
            if not item.has_connector:
                continue        # no power connector: no load / circuit
            if todo and not (item.load_missing if key == "L"
                             else item.circuit_missing):
                continue        # show only the fixtures still to fix
            groups.setdefault(item.type_id, []).append(item)
        rows = [StepRow(m, kind) for m in groups.values()]
        total = sum(1 for r in rows for i in r.items
                    if (i.load_missing if key == "L" else i.circuit_missing))
        rows.sort(key=lambda r: (r.ok, natural_key(r.category),
                                 natural_key(r.family),
                                 natural_key(r.type_name)))
        self.step_rows[key] = rows
        for row in rows:
            row.new_load = self.step_loads[key].get(row.key, u"")
            if row.key in self.step_open[key]:
                row.expand_text = u"\u25BE"
        known = set(r.key for r in rows) | set(
            ("i", i.id) for r in rows for i in r.items)
        self.step_ticked[key] &= known
        info = getattr(self, "txtInfo" + key)
        what = u"NO apparent load" if key == "L" else u"NOT on a circuit"
        if total:
            info.Text = u"\u2718  {} fixture(s) have {}.".format(total, what)
            info.Foreground = brush("#B91C1C")
        else:
            info.Text = u"\u2714  No fixture has {} here.".format(what)
            info.Foreground = brush("#15803D")
        self.show_step(key)

    def visible_step(self, key):
        rows = self.search(self.step_rows[key],
                           getattr(self, "txtSearch" + key),
                           getattr(self, "cbSearch" + key),
                           getattr(self, "txtFound" + key),
                           ("category", "family", "type_name", "now", "hint",
                            "levels", "comments"))
        return self.step_filters[key].apply(rows)

    def show_step(self, key):
        listview = getattr(self, "list" + key)
        shown = []
        for row in self.visible_step(key):
            shown.append(row)
            if row.key in self.step_open[key]:
                for child in row.children():
                    child.new_load = self.step_loads[key].get(child.key, u"")
                    shown.append(child)
        self.syncing = True
        try:
            listview.ItemsSource = List[object](shown)
            for row in shown:
                if row.key in self.step_ticked[key]:
                    listview.SelectedItems.Add(row)
        finally:
            self.syncing = False
        self.update_step(key)

    def on_step_select(self, key, args):
        if self.syncing:
            return
        for row in args.AddedItems:
            self.step_ticked[key].add(row.key)
        for row in args.RemovedItems:
            self.step_ticked[key].discard(row.key)
        self.update_step(key)

    def tick_step(self, key, on):
        for row in self.visible_step(key):
            if on:
                self.step_ticked[key].add(row.key)
            else:
                self.step_ticked[key].discard(row.key)
                for item in row.items:
                    self.step_ticked[key].discard(("i", item.id))
        self.show_step(key)

    @safe
    def on_step_expand(self, key, args):
        button = args.OriginalSource
        if getattr(button, "Tag", None) != "expand":
            return              # e.g. a column heading
        row = getattr(button, "DataContext", None)
        if not isinstance(row, StepRow):
            return
        opened = self.step_open[key]
        if row.key in opened:
            opened.discard(row.key)
            row.expand_text = u"\u25B8"
        else:
            opened.add(row.key)
            row.expand_text = u"\u25BE"
        self.show_step(key)

    def expand_all(self, key, on):
        for row in self.visible_step(key):
            if on:
                self.step_open[key].add(row.key)
                row.expand_text = u"\u25BE"
            else:
                self.step_open[key].discard(row.key)
                row.expand_text = u"\u25B8"
        self.show_step(key)

    def on_new_load(self, sender, args):
        box = args.OriginalSource
        if getattr(box, "Tag", None) != "newload" or self.syncing:
            return
        row = getattr(box, "DataContext", None)
        if not isinstance(row, (StepRow, StepChild)):
            return
        text = box.Text or u""
        loads = self.step_loads["L"]
        if text == loads.get(row.key, u""):
            return              # only redrawn, not typed
        if text.strip():
            loads[row.key] = text
        else:
            loads.pop(row.key, None)
        row.new_load = text
        value = parse_va(text)
        box.Foreground = brush("#B91C1C" if text.strip() and
                               (value is None or value <= 0) else "#0F172A")
        if value and value > 0 and row.key not in self.step_ticked["L"]:
            self.step_ticked["L"].add(row.key)     # typing ticks the row
            self.syncing = True
            try:
                self.listL.SelectedItems.Add(row)
            finally:
                self.syncing = False
        self.update_step("L")

    def load_plan(self):
        """[(item, VA or None)] for the ticked rows of step 4: a fixture's own
        box, else its type's box, else the box at the bottom."""
        ticked = self.step_ticked["L"]
        loads = self.step_loads["L"]
        default = parse_va(self.txtLoadL.Text)
        if default is not None and default <= 0:
            default = None
        plan = []
        for row in self.step_rows["L"]:
            type_load = parse_va(loads.get(row.key, u""))
            for item in row.items:
                own_key = ("i", item.id)
                if own_key in ticked:
                    value = parse_va(loads.get(own_key, u"")) or type_load \
                        or default
                elif row.key in ticked and item.load_missing:
                    value = type_load or default
                else:
                    continue
                plan.append((item, value if value and value > 0 else None))
        return plan

    def step_items(self, key):
        """Fixtures still to fix in the ticked types."""
        rows = [r for r in self.step_rows[key]
                if r.key in self.step_ticked[key]]
        if key == "L":
            return rows, [i for r in rows for i in r.items if i.load_missing]
        ticked = self.step_ticked[key]
        items = []
        for row in self.step_rows[key]:
            for item in row.items:
                if ("i", item.id) in ticked or \
                        (row.key in ticked and item.circuit_missing):
                    items.append(item)
        rows = [r for r in self.step_rows[key]
                if r.key in ticked or any(("i", i.id) in ticked
                                          for i in r.items)]
        return rows, items

    def update_step(self, key):
        if key == "L":
            plan = self.load_plan()
            empty = sum(1 for _i, v in plan if v is None)
            text = u"{} fixture(s) to set".format(len(plan))
            if empty:
                text += u"  -  {} still need a load (type it in the row " \
                    u"or below)".format(empty)
            self.txtTickedL.Text = text
            self.txtTickedL.Foreground = brush("#B91C1C" if empty
                                               else "#1D4ED8")
            self.btnSetL.Content = u"Set {} fixture(s)".format(len(plan))
            self.btnSetL.IsEnabled = len(plan) > 0
            return
        rows, items = self.step_items(key)
        getattr(self, "txtTicked" + key).Text = \
            u"{} type(s) ticked = {} fixture(s) to connect".format(
                len(rows), len(items))
        button = getattr(self, "btnSet" + key)
        button.Content = u"Set {} fixture(s)".format(len(items))
        button.IsEnabled = len(items) > 0

    def fill_step_panels(self):
        self.step_panels = project_panels()
        self.cbPanelC.Items.Clear()
        self.cbPanelC.Items.Add(u"(pick a panel)")
        for label, _id in self.step_panels:
            self.cbPanelC.Items.Add(label)
        self.cbPanelC.SelectedIndex = 0
        self.fill_step_circuits()

    def step_panel_id(self):
        index = self.cbPanelC.SelectedIndex - 1
        if 0 <= index < len(self.step_panels):
            return self.step_panels[index]
        return None

    def fill_step_circuits(self):
        panel = self.step_panel_id()
        self.step_circuits = panel_circuits(panel[1]) if panel else []
        self.cbCircuitC.Items.Clear()
        for label in [NEW_ALL, NEW_EACH] + [l for l, _i in
                                            self.step_circuits]:
            self.cbCircuitC.Items.Add(label)
        self.cbCircuitC.SelectedIndex = 0

    @safe
    def on_set_load(self, sender, args):
        plan = self.load_plan()
        if not plan:
            forms.alert(u"Tick the rows to set first (typing a load in a "
                        u"row ticks it).", title=TITLE)
            return
        empty = [i for i, v in plan if v is None]
        if empty:
            names = sorted(set(i.type_label for i in empty))
            forms.alert(u"{} fixture(s) have no load to write yet:\n\n{}\n\n"
                        u"Type the VA in the 'New load (VA)' box of the row "
                        u"(or of the fixture after \u25B8), or in the box at "
                        u"the bottom for all rows left empty.".format(
                            len(empty), u"\n".join(names[:10]) +
                            (u"\n..." if len(names) > 10 else u"")),
                        title=TITLE)
            self.txtLoadL.Focus()
            return
        items = [i for i, _v in plan]
        want = dict((i.id, v) for i, v in plan)
        entries = [(i, None, v) for i, v in plan]
        values = sorted(set(v for _i, v in plan))
        label = (format_va(values[0]) if len(values) == 1
                 else u"{} different loads".format(len(values)))

        def answered(answer):
            if answer is not True:
                self.status(u"Cancelled - nothing changed.")
                return

            def work(active_uidoc):
                results = []
                done = write_connector(plan, results, "load")
                results.insert(0, u"OK      apparent load ({}) written on {} "
                                  u"fixture(s)".format(label, done))
                for item in items:
                    self.step_loads["L"].pop(("i", item.id), None)
                self.after(u"Apparent load ({})".format(label), items,
                           results, check=lambda i: bool(i.load_va) and
                           abs(i.load_va - want[i.id]) < 0.5,
                           label=u"the typed load")
            self.run_in_revit(work, u"Setting the load on {} fixture(s)..."
                              .format(len(items)))
        ask_preview(self, answered, u"Apparent load ({}) on {} fixture(s)"
                    .format(label, len(items)),
                    entries, False, JAC_PARAM_NAME, allow_look=False)

    @safe
    def on_set_circuit(self, sender, args):
        rows, items = self.step_items("C")
        if not items:
            forms.alert(u"Tick the family types (or single fixtures after "
                        u"\u25B8) to connect first.", title=TITLE)
            return
        panel = self.step_panel_id()
        if panel is None:
            forms.alert(u"Pick the panel first (box next to 'Panel').",
                        title=TITLE)
            self.cbPanelC.Focus()
            self.cbPanelC.IsDropDownOpen = True
            return
        panel_label, panel_id = panel
        panel_label = panel_label.split(u"   [")[0]
        index = self.cbCircuitC.SelectedIndex
        if index <= 0:
            target, label = NEW_ALL, u"{} / new".format(panel_label)
        elif index == 1:
            target, label = NEW_EACH, u"{} / new (own)".format(panel_label)
        else:
            name, target = self.step_circuits[index - 2]
            label = u"{} / {}".format(panel_label, name.split(u"  -  ")[0])
        entries = [(i, None, None) for i in items]

        def answered(answer):
            if answer is not True:
                self.status(u"Cancelled - nothing changed.")
                return

            def work(active_uidoc):
                results = []
                done = connect_circuits(items, panel_id, target, results)
                results.insert(0, u"OK      {} fixture(s) connected to {}"
                               .format(done, label))
                self.fill_step_circuits()
                self.after(u"Circuit {}".format(label), items, results,
                           check=lambda i: not i.circuit_missing,
                           label=u"on a circuit")
            self.run_in_revit(work, u"Connecting {} fixture(s)...".format(
                len(items)))
        ask_preview(self, answered, u"{} type(s): connect {} fixture(s) to "
                    u"{}".format(len(rows), len(items), label),
                    entries, False, JAC_PARAM_NAME, circuit=label,
                    allow_look=False)

    @safe
    def on_back(self, sender, args):
        self.show_page(0)

    def fill_light(self):
        target = self.light_target()
        light = self.lighting()
        todo = [i for i in light if not item_ok(i, target)]
        if not light:
            self.txtLight.Text = u"No lighting fixtures in the model."
            self.btnLight.IsEnabled = False
            return
        if not todo:
            self.txtLight.Text = u"✔  All {} lighting fixtures are "\
                u"'{}'.".format(len(light), target)
            self.card2.Background = brush("#ECFDF5")
            self.card2.BorderBrush = brush("#16A34A")
            self.btnLight.IsEnabled = False
            self.btnLight.Content = u"Done"
        else:
            self.txtLight.Text = (u"✘  {} of {} lighting fixtures are "
                                  u"not '{}' yet.".format(
                                      len(todo), len(light), target))
            self.card2.Background = brush("#FFFFFF")
            self.card2.BorderBrush = brush("#E2E8F0")
            self.btnLight.IsEnabled = True
            self.btnLight.Content = u"Set {} lighting fixture(s)".format(
                len(todo))

    def fill_types(self):
        index = max(0, self.cbCat.SelectedIndex)
        bic = TYPE_CATEGORIES[index][1]
        groups = {}
        for item in self.items:
            if item_bic(item) == bic and not self.skipped_item(item):
                groups.setdefault(item.type_id, []).append(item)
        rows = [TypeRow(m) for m in groups.values()]
        if self.chkTodo.IsChecked == True:
            rows = [r for r in rows if not r.ok]
        rows.sort(key=lambda r: (r.ok, natural_key(r.family),
                                 natural_key(r.type_name)))
        self.rows = rows
        known = set(r.type_id for r in rows)
        self.type_ticked &= known
        self.show_types()

    def visible_types(self):
        rows = self.search(self.rows, self.txtSearch3, self.cbSearch3,
                           self.txtFound3, ("family", "type_name", "now",
                                            "hint", "comments"))
        return self.types_filter.apply(rows)

    def show_types(self):
        shown = self.visible_types()
        self.syncing = True
        try:
            self.types.ItemsSource = List[object](shown)
            for row in shown:
                if row.type_id in self.type_ticked:
                    self.types.SelectedItems.Add(row)
        finally:
            self.syncing = False
        self.update_ticked()

    def on_types_select(self, sender, args):
        if self.syncing:
            return
        for row in args.AddedItems:
            self.type_ticked.add(row.type_id)
        for row in args.RemovedItems:
            self.type_ticked.discard(row.type_id)
        self.update_ticked()

    def ticked_rows(self):
        return [r for r in self.rows if r.type_id in self.type_ticked]

    @safe
    def on_cat(self, sender, args):
        index = max(0, self.cbCat.SelectedIndex)
        if TYPE_CATEGORIES[index][1] == LIGHTING_BIC and \
                not (self.cbClass.Text or u"").strip():
            self.cbClass.Text = self.light_target()
        self.fill_types()

    def update_ticked(self):
        rows = self.ticked_rows()
        count = sum(r.count for r in rows)
        self.txtTicked.Text = u"{} type(s) ticked = {} fixture(s)".format(
            len(rows), count)
        self.btnTypes.Content = u"Set {} fixture(s)".format(count)
        self.btnTypes.IsEnabled = count > 0

    # ---- actions ----------------------------------------------------------------
    @safe
    def on_param(self, sender, args):
        rows = self.ticked_missing()
        need = [i for r in rows for i in r.items]
        if not need:
            self.status(u"Tick the family types that need the parameter.")
            return
        if type_level():
            question = (
                u"Add 'JAC_EL_Load Classification' as a TYPE parameter to {} "
                u"fixture(s) in {} family type(s)?\n\nFixtures that have it "
                u"as INSTANCE are changed to TYPE (families are opened and "
                u"loaded back). Each family type gets the value most of its "
                u"fixtures have now (types with mixed values are listed in "
                u"the output window).".format(len(need), len(rows)))
        else:
            question = (
                u"Add 'JAC_EL_Load Classification' as an INSTANCE parameter "
                u"to {} fixture(s) in {} family type(s)?\n\nFixtures that "
                u"have it as TYPE are made instance (families are opened and "
                u"loaded back). Values already there are kept.".format(
                    len(need), len(rows)))
        if not forms.alert(question, title=TITLE, yes=True, no=True):
            return
        self.remember_choice()

        def work(active_uidoc):
            results = fix_parameter(need, item_categories(need))
            self.after(u"Parameter", need, results)
        self.run_in_revit(work, u"Adding the parameter...")

    @safe
    def on_light(self, sender, args):
        target = self.light_target()
        if not target:
            self.status(u"Type or pick the lighting classification.")
            return
        todo = [i for i in self.lighting() if not item_ok(i, target)]
        self.set_class(todo, target, u"Lighting Fixtures")

    @safe
    def on_types(self, sender, args):
        target = (self.cbClass.Text or u"").strip()
        rows = self.ticked_rows()
        if not rows:
            forms.alert(u"Tick the family types to set first (click the "
                        u"rows in the list).", title=TITLE)
            return
        if not target:
            forms.alert(u"Pick the load classification first:\n\nuse the "
                        u"box next to 'Ticked types =' at the bottom (pick "
                        u"from the list or type a new name), then click "
                        u"Set again.", title=TITLE)
            self.cbClass.Focus()
            self.cbClass.IsDropDownOpen = True
            return
        items = [i for r in rows for i in r.items]
        self.set_class(items, target, u"{} type(s)".format(len(rows)))

    def set_class(self, items, target, what):
        if not items:
            return
        if not is_approved_class(target) and not forms.alert(
                u"'{}' does not start with {} - use it anyway?".format(
                    target, approved_label()), title=TITLE, yes=True, no=True):
            return
        write_conn = self.chkConn.IsChecked == True
        entries = [(i, target, None) for i in items]

        def answered(answer):
            if answer is not True:
                self.status(u"Cancelled - nothing changed.")
                return

            def work(active_uidoc):
                results = []
                need = [i for i in items if i.param_kind != jac_level()]
                if need:
                    results += fix_parameter(need, item_categories(need))
                    for item in need:
                        item.read()
                classes = get_or_create_classifications([target], results)
                classification = classes[target.lower()]
                _summary, more = apply_pairs(
                    [(i, classification) for i in items], True, write_conn,
                    item_categories(items))
                results += more
                self.after(u"Set '{}'".format(target), items, results,
                           target)
            self.run_in_revit(work, u"Setting '{}' on {} fixture(s)...".format(
                target, len(items)))
        ask_preview(self, answered, u"{}: set '{}' on {} fixture(s)".format(
            what, target, len(items)), entries, write_conn, JAC_PARAM_NAME,
            allow_look=False)

    def after(self, title, items, results, target=None, check=None,
              label=u""):
        output.print_md(u"## LC FIX - {}".format(title))
        for line in results:
            output.print_md(u"- `{}`".format(line))
        _TYPE_PARAMS.clear()
        for item in items:
            item._search = None          # values changed: search again
            try:
                item.read()
            except Exception:
                pass
        try:
            uidoc.Selection.SetElementIds(List[DB.ElementId](
                [i.element_id for i in items][:5000]))
            uidoc.RefreshActiveView()
        except Exception:
            pass
        self.fill_classes()
        self.refresh()
        if check is not None:
            done = sum(1 for i in items if check(i))
            text = u"{}: checked in the model - {} of {} fixture(s) now " \
                u"{}.".format(title, done, len(items), label)
            if done < len(items):
                text += u"  {} NOT updated - see the output window.".format(
                    len(items) - done)
            page = getattr(self, "current_page", 0)
            if page == 2:
                self.fill_step("L")
            elif page == 3:
                self.fill_step("C")
        elif target:
            done = sum(1 for i in items if item_ok(i, target))
            text = u"{}: checked in the model - {} of {} fixture(s) now " \
                u"'{}'.".format(title, done, len(items), target)
            if done < len(items):
                text += u"  {} NOT updated - see the output window.".format(
                    len(items) - done)
        else:
            done = sum(1 for i in items if i.param_kind == jac_level())
            text = u"Parameter: {} of {} fixture(s) now have it as " \
                u"{}.".format(done, len(items), level_word())
            others = sum(1 for i in self.items
                         if i.type_id in self.skipped and
                         i.param_kind == jac_level())
            if others:
                text += (u"  Note: a project parameter is added per "
                         u"CATEGORY, so {} fixture(s) of unticked types got "
                         u"it too (left empty).".format(others))
        self.status(text)
        failed = [line for line in results if line.startswith(u"FAILED")]
        message = text
        wrote = [line[8:] for line in results if line.startswith(u"WROTE")]
        if wrote:
            message += u"\n\nWritten to:\n" + u"\n".join(wrote[:8])
            if len(wrote) > 8:
                message += u"\n... see the output window"
        if failed:
            message += u"\n\nProblems:\n" + u"\n".join(failed[:8])
            if len(failed) > 8:
                message += u"\n... see the output window"
        forms.alert(message, title=TITLE)

    def on_type_zoom(self, sender, args):
        row = getattr(args.OriginalSource, "DataContext", None)
        if not isinstance(row, (TypeRow, MissingRow, StepRow, StepChild)):
            return
        ids = List[DB.ElementId]([i.element_id for i in row.items])

        def work(active_uidoc):
            active_uidoc.Selection.SetElementIds(ids)
            active_uidoc.ShowElements(ids)
            self.status(u"{} fixture(s) shown in Revit.".format(ids.Count))
        self.run_in_revit(work, u"Showing in Revit...")

    def on_go_revit(self, sender, args):
        self.request = LOOK
        self.Hide()               # ends ShowDialog; main() takes over

    def back_from_revit(self, picked):
        """Fixtures picked in Revit tick their family types."""
        if picked:
            picked = set(picked)
            types = set(i.type_id for i in self.items if i.id in picked)
            if self.page1.Visibility == System.Windows.Visibility.Visible:
                self.param_ticked |= set(r.type_id for r in self.missing_rows
                                         if r.type_id in types)
                self.show_missing()
            else:
                self.type_ticked |= set(r.type_id for r in self.rows
                                        if r.type_id in types)
                self.show_types()
            self.status(u"Back from Revit - {} fixture(s) picked, their "
                        u"type(s) ticked.".format(len(picked)))
        else:
            self.status(u"Back from Revit.")

    def on_advanced(self, sender, args):
        self.request = u"advanced"
        if self.floating:
            window = FixWindow(self.category_names, True)
            window.load(self.items, u"{} fixture(s) - advanced view.".format(
                len(self.items)))
            window.Show()
        self.Close()


class _FixtureFilter(UI.Selection.ISelectionFilter):
    def __init__(self, ids):
        self.ids = ids

    def AllowElement(self, element):
        try:
            return element_id_value(element.Id) in self.ids
        except Exception:
            return False

    def AllowReference(self, reference, position):
        return False


def work_in_revit(window):
    """Revit is free here (the window is hidden): pan / zoom / orbit as
    usual. The ticked fixtures are pre-selected; the selection when the user
    presses Finish becomes the new ticks. Esc keeps the ticks as they were."""
    opened = False
    if getattr(window, "pv_open_revit", False):
        window.pv_open_revit = False
        try:
            window.open_preview_in_revit(uidoc)
            opened = True
        except Exception as error:
            output.print_md(u"**LC FIX:** could not open the 3D preview "
                            u"view: `{}`".format(error))
    ticked = [i for i in window.items if i.id in window.ticked]
    ids = List[DB.ElementId]([i.element_id for i in ticked])
    try:
        if ids.Count and not opened:
            uidoc.Selection.SetElementIds(ids)
            uidoc.ShowElements(ids)
    except Exception:
        pass
    allowed = set(i.id for i in window.items)
    picked = None
    try:
        refs = List[DB.Reference]()
        for item in ticked:
            try:
                refs.Add(DB.Reference(item.element))
            except Exception:
                pass
        prompt = (u"LC FIX: work in the view (pan / zoom / orbit). Click "
                  u"fixtures to tick / untick them, then press FINISH "
                  u"(Esc = back without changes).")
        result = uidoc.Selection.PickObjects(
            UI.Selection.ObjectType.Element, _FixtureFilter(allowed),
            prompt, refs)
        picked = [element_id_value(r.ElementId) for r in result]
    except Exception:
        picked = None          # Esc / cancelled
    window.back_from_revit(picked)


BG_REASON = [u""]     # why LC FIX runs in locked mode (shown in the title)


def work_in_revit_simple(window):
    """Locked mode: LC FIX is hidden, Revit is free (pan / zoom / orbit).
    Fixtures clicked before FINISH tick their family types."""
    allowed = set(i.id for i in window.items)
    picked = None
    try:
        result = uidoc.Selection.PickObjects(
            UI.Selection.ObjectType.Element, _FixtureFilter(allowed),
            u"LC FIX: work in Revit (pan / zoom / orbit). Click fixtures to "
            u"tick their types, then press FINISH - or Esc to just go back.")
        picked = [element_id_value(r.ElementId) for r in result]
    except Exception:
        picked = None
    window.back_from_revit(picked)


def background_wanted():
    """Normal click = Revit stays usable; SHIFT+click = locked mode."""
    try:
        from pyrevit import EXEC_PARAMS
        if getattr(EXEC_PARAMS, "config_mode", False) is True:
            BG_REASON[0] = u"Shift+click"
            return False
    except Exception:
        pass
    if not FLOATING:
        BG_REASON[0] = u"FLOATING = False in the script"
    return FLOATING


def main():
    """Opens the simple screen: step 1 parameter, step 2 lighting, step 3
    electrical. 'Advanced...' opens the full screen."""
    global REVIT_HANDLER, REVIT_EVENT
    names = expand_categories([entry[1] for entry in CATEGORIES
                               if entry[2]])
    items = collect_items(names)
    if not items:
        forms.alert(u"No fixtures found in the model.", title=TITLE)
        return
    background = background_wanted()
    REVIT_HANDLER = RevitActionHandler()
    if background:
        try:
            REVIT_EVENT = UI.ExternalEvent.Create(REVIT_HANDLER)
            if REVIT_EVENT is None:
                raise Exception(u"Revit returned no event")
        except Exception as error:
            background = False
            BG_REASON[0] = u"Revit refused the background link ({})".format(
                error)
    output.print_md(u"**LC FIX {}** - Revit in the background: **{}**{}"
                    .format(LC_FIX_VERSION, u"ON" if background else u"OFF",
                            u"  ({})".format(BG_REASON[0])
                            if BG_REASON[0] else u""))
    simple = SimpleWindow(items, background, names)
    if background:
        try:
            simple.Show()
            return
        except Exception as error:
            BG_REASON[0] = u"window could not float ({})".format(error)
            output.print_md(u"- `{}` - opening in locked mode".format(
                BG_REASON[0]))
            simple = SimpleWindow(items, False, names)
    while True:
        simple.request = None
        simple.ShowDialog()
        if simple.request == LOOK:
            work_in_revit_simple(simple)
            continue
        break
    if simple.request != u"advanced":
        return
    window = FixWindow(names, False)
    window.load(items, u"{} fixture(s) read - tick the ones to fix, then "
                       u"Preview & apply.".format(len(items)))
    while True:
        window.request = None
        window.ShowDialog()
        if window.request != LOOK:
            break
        work_in_revit(window)


main()

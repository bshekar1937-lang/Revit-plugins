# -*- coding: utf-8 -*-
__title__ = "COBie\nExport"
__doc__ = (
    "Exports the model to a COBie 2.4 spreadsheet (.xlsx): Contact, "
    "Facility, Floor, Space, Zone, Type, Component, System, Attribute and "
    "Coordinate sheets, with the standard colour-coded headers. Checks the "
    "data first and lists every problem, with the elements to fix."
)

# =============================================================================
# COBIE EXPORT
# -----------------------------------------------------------------------------
# READ ONLY - the model is never changed. The tool reads:
#
#   Contact    <- the details typed in the window, plus every e-mail found
#                 in Type.Manufacturer / warranty guarantors
#   Facility   <- Project Information
#   Floor      <- Levels (building storeys, and any level that has a space)
#   Space      <- Rooms or MEP Spaces placed in the chosen phase
#   Zone       <- rooms grouped by one room parameter (e.g. Department)
#   Type       <- family types of the exported components
#   Component  <- family instances of the ticked categories
#   System     <- MEP systems (and optionally electrical circuits)
#   Attribute  <- the parameters listed in the window
#   Coordinate <- space and component insertion points
#   SB4-Project Info <- the Project Information parameters listed in the
#                 window (name in column A, value in column B, no header)
#
# The same Export button can also write IFC, Navisworks NWC and DWFx files
# next to the .xlsx. For speed they are exported from a temporary 3D view
# that shows only the ticked categories (plus rooms), with the slow IFC
# options switched off. Revit's own progress events are shown in the
# window while the export runs, with the elapsed time. The temporary view
# is removed afterwards (everything is rolled back - the model is not
# changed).
#
# Any COBie.<Sheet>.<Field> parameter (the Autodesk COBie Extension shared
# parameters, e.g. COBie.Type.Manufacturer) overrides the default Revit
# source of that field.  Empty required cells are written as "n/a".
#
# Files: script.py + ui.xaml in the same .pushbutton folder.
# Revit versions: 2023 - 2027 (pyRevit, IronPython or CPython engine).
# =============================================================================

import clr
clr.AddReference("System")
clr.AddReference("System.Data")
clr.AddReference("WindowsBase")
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")
try:
    clr.AddReference("System.IO.Compression")
except Exception:
    pass

import os
import re
import time
import datetime
import traceback

from System import Action, EventHandler
from System.Windows.Threading import DispatcherPriority

from System.Collections.Generic import List
from System.Collections.ObjectModel import ObservableCollection
from System.Data import DataTable
from System.IO import FileStream, FileMode, StreamWriter
from System.IO.Compression import ZipArchive, ZipArchiveMode
from System.Text import UTF8Encoding
from System.Windows import WindowState, Visibility

DB_VISIBLE = Visibility.Visible
DB_COLLAPSED = Visibility.Collapsed

from Autodesk.Revit.DB import (
    BuiltInCategory, BuiltInParameter, ElementId, ElementOnPhaseStatus,
    FamilyInstance, FilteredElementCollector, Level, LocationCurve,
    LocationPoint, SpecTypeId, StorageType, UnitTypeId, UnitUtils, XYZ,
)
from Autodesk.Revit.DB.Electrical import ElectricalSystem
from Autodesk.Revit.DB import MEPSystem
import Autodesk.Revit.DB as DB
from Autodesk.Revit.DB.Events import ProgressChangedEventArgs

from pyrevit import forms, script
from pyrevit.forms import Reactive, reactive

uidoc = __revit__.ActiveUIDocument
doc = uidoc.Document
app = __revit__.Application

try:
    text_type = unicode          # IronPython 2.7
except NameError:
    text_type = str              # CPython 3

NA = u"n/a"
EXT_SYSTEM = u"Autodesk Revit %s" % app.VersionNumber


# =============================================================================
# COBie 2.4 sheet layout
# -----------------------------------------------------------------------------
# column:code   R = required (yellow)   F = reference / pick list (orange)
#               X = external (purple)   S = if specified (green)
#               O = secondary (grey)
# =============================================================================
SHEET_SPEC = [
    ("Instruction", "Item:O Value:O"),
    ("Contact", "Email:R CreatedBy:F CreatedOn:R Category:F Company:R Phone:R "
                "ExtSystem:X ExtObject:X ExtIdentifier:X Department:S "
                "OrganizationCode:S GivenName:S FamilyName:S Street:S "
                "PostalBox:S Town:S StateRegion:S PostalCode:S Country:S"),
    ("Facility", "Name:R CreatedBy:F CreatedOn:R Category:F ProjectName:F "
                 "SiteName:F LinearUnits:F AreaUnits:F VolumeUnits:F "
                 "CurrencyUnit:F AreaMeasurement:R ExternalSystem:X "
                 "ExternalProjectObject:X ExternalProjectIdentifier:X "
                 "ExternalSiteObject:X ExternalSiteIdentifier:X "
                 "ExternalFacilityObject:X ExternalFacilityIdentifier:X "
                 "Description:S ProjectDescription:S SiteDescription:S "
                 "Phase:S"),
    ("Floor", "Name:R CreatedBy:F CreatedOn:R Category:F ExtSystem:X "
              "ExtObject:X ExtIdentifier:X Description:S Elevation:S "
              "Height:S"),
    ("Space", "Name:R CreatedBy:F CreatedOn:R Category:F FloorName:F "
              "Description:R ExtSystem:X ExtObject:X ExtIdentifier:X "
              "RoomTag:S UsableHeight:S GrossArea:S NetArea:S"),
    ("Zone", "Name:R CreatedBy:F CreatedOn:R Category:F SpaceNames:F "
             "ExtSystem:X ExtObject:X ExtIdentifier:X Description:S"),
    ("Type", "Name:R CreatedBy:F CreatedOn:R Category:F Description:R "
             "AssetType:F Manufacturer:F ModelNumber:R "
             "WarrantyGuarantorParts:F WarrantyDurationParts:R "
             "WarrantyGuarantorLabor:F WarrantyDurationLabor:R "
             "WarrantyDurationUnit:F ExtSystem:X ExtObject:X "
             "ExtIdentifier:X ReplacementCost:S ExpectedLife:R "
             "DurationUnit:F WarrantyDescription:S NominalLength:R "
             "NominalWidth:R NominalHeight:R ModelReference:S Shape:S "
             "Size:S Color:S Finish:S Grade:S Material:S Constituents:S "
             "Features:S AccessibilityPerformance:S CodePerformance:S "
             "SustainabilityPerformance:S"),
    ("Component", "Name:R CreatedBy:F CreatedOn:R TypeName:F Space:F "
                  "Description:R ExtSystem:X ExtObject:X ExtIdentifier:X "
                  "SerialNumber:S InstallationDate:S WarrantyStartDate:S "
                  "TagNumber:S BarCode:S AssetIdentifier:S"),
    ("System", "Name:R CreatedBy:F CreatedOn:R Category:F ComponentNames:F "
               "ExtSystem:X ExtObject:X ExtIdentifier:X Description:S"),
    ("Assembly", "Name:R CreatedBy:F CreatedOn:R SheetName:F ParentName:F "
                 "ChildNames:F AssemblyType:F ExtSystem:X ExtObject:X "
                 "ExtIdentifier:X Description:S"),
    ("Connection", "Name:R CreatedBy:F CreatedOn:R ConnectionType:F "
                   "SheetName:F RowName1:F RowName2:F RealizingElement:F "
                   "PortName1:R PortName2:R ExtSystem:X ExtObject:X "
                   "ExtIdentifier:X Description:S"),
    ("Spare", "Name:R CreatedBy:F CreatedOn:R Category:F TypeName:F "
              "Suppliers:F ExtSystem:X ExtObject:X ExtIdentifier:X "
              "Description:R SetNumber:R PartNumber:R"),
    ("Resource", "Name:R CreatedBy:F CreatedOn:R Category:F ExtSystem:X "
                 "ExtObject:X ExtIdentifier:X Description:R"),
    ("Job", "Name:R CreatedBy:F CreatedOn:R Category:F Status:F TypeName:F "
            "Description:R Duration:R DurationUnit:F Start:R "
            "TaskStartUnit:F Frequency:R FrequencyUnit:F ExtSystem:X "
            "ExtObject:X ExtIdentifier:X TaskNumber:R Priors:F "
            "ResourceNames:F"),
    ("Impact", "Name:R CreatedBy:F CreatedOn:R ImpactType:F ImpactStage:F "
               "SheetName:F RowName:F Value:R ImpactUnit:F LeadInTime:S "
               "Duration:S LeadOutTime:S ExtSystem:X ExtObject:X "
               "ExtIdentifier:X Description:S"),
    ("Document", "Name:R CreatedBy:F CreatedOn:R Category:F ApprovalBy:F "
                 "Stage:F SheetName:F RowName:F Directory:R File:R "
                 "ExtSystem:X ExtObject:X ExtIdentifier:X Description:S "
                 "Reference:S"),
    ("Attribute", "Name:R CreatedBy:F CreatedOn:R Category:F SheetName:F "
                  "RowName:F Value:R Unit:S ExtSystem:X ExtObject:X "
                  "ExtIdentifier:X Description:S AllowedValues:S"),
    ("Coordinate", "Name:R CreatedBy:F CreatedOn:R Category:F SheetName:F "
                   "RowName:F CoordinateXAxis:R CoordinateYAxis:R "
                   "CoordinateZAxis:R ExtSystem:X ExtObject:X "
                   "ExtIdentifier:X ClockwiseRotation:S "
                   "ElevationalRotation:S YawRotation:S"),
    ("Issue", "Name:R CreatedBy:F CreatedOn:R Type:F Risk:F Chance:F "
              "Impact:F SheetName1:F RowName1:F SheetName2:F RowName2:F "
              "Description:R Owner:F Mitigation:R ExtSystem:X ExtObject:X "
              "ExtIdentifier:X"),
]
SHEETS = [s for s, _ in SHEET_SPEC]
COLUMNS = {}
CODES = {}
for _sheet, _spec in SHEET_SPEC:
    COLUMNS[_sheet] = [c.split(":")[0] for c in _spec.split()]
    CODES[_sheet] = dict(c.split(":") for c in _spec.split())

# categories ticked by "Maintainable" (missing ones are skipped per version)
DEFAULT_CATEGORIES = [
    "OST_MechanicalEquipment", "OST_ElectricalEquipment",
    "OST_ElectricalFixtures", "OST_LightingFixtures", "OST_LightingDevices",
    "OST_PlumbingFixtures", "OST_PlumbingEquipment", "OST_DuctTerminal",
    "OST_DuctAccessory", "OST_PipeAccessory", "OST_Sprinklers",
    "OST_FireAlarmDevices", "OST_FireProtection", "OST_CommunicationDevices",
    "OST_DataDevices", "OST_TelephoneDevices", "OST_NurseCallDevices",
    "OST_SecurityDevices", "OST_MechanicalControlDevices",
    "OST_SpecialityEquipment", "OST_MedicalEquipment", "OST_Doors",
]

IFC_CLASS = {
    "OST_MechanicalEquipment": "IfcUnitaryEquipment",
    "OST_ElectricalEquipment": "IfcElectricDistributionBoard",
    "OST_ElectricalFixtures": "IfcOutlet",
    "OST_LightingFixtures": "IfcLightFixture",
    "OST_LightingDevices": "IfcSwitchingDevice",
    "OST_PlumbingFixtures": "IfcSanitaryTerminal",
    "OST_PlumbingEquipment": "IfcFlowTerminal",
    "OST_DuctTerminal": "IfcAirTerminal",
    "OST_DuctAccessory": "IfcDamper",
    "OST_PipeAccessory": "IfcValve",
    "OST_Sprinklers": "IfcFireSuppressionTerminal",
    "OST_FireAlarmDevices": "IfcAlarm",
    "OST_FireProtection": "IfcFireSuppressionTerminal",
    "OST_CommunicationDevices": "IfcCommunicationsAppliance",
    "OST_DataDevices": "IfcCommunicationsAppliance",
    "OST_TelephoneDevices": "IfcCommunicationsAppliance",
    "OST_NurseCallDevices": "IfcCommunicationsAppliance",
    "OST_SecurityDevices": "IfcAlarm",
    "OST_MechanicalControlDevices": "IfcUnitaryControlElement",
    "OST_MedicalEquipment": "IfcMedicalDevice",
    "OST_Doors": "IfcDoor",
    "OST_Windows": "IfcWindow",
    "OST_Furniture": "IfcFurniture",
    "OST_FurnitureSystems": "IfcFurniture",
    "OST_Casework": "IfcFurniture",
}
MOVEABLE = ("OST_Furniture", "OST_FurnitureSystems")

# project information sheet (client sheet, name | value, no header row)
PI_SHEET_DEFAULT = u"SB4-Project Info"
PI_PARAMS_DEFAULT = u"\n".join([
    u"RUA_Portfolio Code", u"RUA_Program Code", u"RUA_Stage Code",
    u"Project Status"])
RAW_SHEETS = set()
PI_BUILTIN = {
    "project name": "PROJECT_NAME", "project number": "PROJECT_NUMBER",
    "project status": "PROJECT_STATUS", "client name": "CLIENT_NAME",
    "project address": "PROJECT_ADDRESS",
    "building name": "PROJECT_BUILDING_NAME", "author": "PROJECT_AUTHOR",
    "organization name": "PROJECT_ORGANIZATION_NAME",
    "organization description": "PROJECT_ORGANIZATION_DESCRIPTION",
    "project issue date": "PROJECT_ISSUE_DATE",
}


def register_raw_sheet(name):
    COLUMNS[name] = ["Parameter", "Value"]
    CODES[name] = {"Parameter": "O", "Value": "O"}
    RAW_SHEETS.add(name)


def split_names(text):
    return [n.strip() for n in re.split(r"[\r\n|]+", to_text(text))
            if n.strip()]


NAMING_OPTIONS = ["Mark (else Type + number)", "Type + number",
                  "Type + element id"]
SPACE_OPTIONS = ["Rooms", "MEP Spaces"]


# =============================================================================
# helpers
# =============================================================================
def to_text(v):
    if v is None:
        return u""
    if isinstance(v, text_type):
        return v
    try:
        return text_type(v)
    except Exception:
        return text_type(str(v))


def eid_int(eid):
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def bic_id(name):
    b = getattr(BuiltInCategory, name, None)
    if b is None:
        return None
    try:
        return eid_int(ElementId(b))
    except Exception:
        return None


BIC_BY_ID = {}
for _n in set(DEFAULT_CATEGORIES) | set(IFC_CLASS):
    _i = bic_id(_n)
    if _i is not None:
        BIC_BY_ID[_i] = _n


def param_text(p):
    if p is None:
        return u""
    try:
        if not p.HasValue:
            return u""
        st = p.StorageType
        if st == StorageType.String:
            return to_text(p.AsString()).strip()
        if st == StorageType.ElementId:
            vs = p.AsValueString()
            if vs:
                return to_text(vs).strip()
            eid = p.AsElementId()
            if eid is None or eid == ElementId.InvalidElementId:
                return u""
            el = doc.GetElement(eid)
            return to_text(el.Name) if el is not None else u""
        vs = p.AsValueString()
        if vs:
            return to_text(vs).strip()
        if st == StorageType.Integer:
            return to_text(p.AsInteger())
        if st == StorageType.Double:
            return to_text(round(p.AsDouble(), 4))
    except Exception:
        pass
    return u""


def named(elements, name):
    """First non-empty value of a parameter called `name`."""
    for el in elements:
        if el is None:
            continue
        try:
            t = param_text(el.LookupParameter(name))
        except Exception:
            t = u""
        if t:
            return t
    return u""


def builtin(el, bip_name):
    b = getattr(BuiltInParameter, bip_name, None)
    if el is None or b is None:
        return u""
    try:
        return param_text(el.get_Parameter(b))
    except Exception:
        return u""


def builtin_double(el, bip_name):
    b = getattr(BuiltInParameter, bip_name, None)
    if el is None or b is None:
        return None
    try:
        p = el.get_Parameter(b)
        if p is not None and p.HasValue and p.StorageType == StorageType.Double:
            return p.AsDouble()
    except Exception:
        pass
    return None


def first(*values):
    for v in values:
        if v:
            return v
    return u""


def ifc_guid(el, type_guid=False):
    g = builtin(el, "IFC_TYPE_GUID" if type_guid else "IFC_GUID")
    return g or to_text(el.UniqueId)


def element_name(el):
    try:
        return to_text(el.Name)
    except Exception:
        return builtin(el, "SYMBOL_NAME_PARAM") or \
            builtin(el, "ALL_MODEL_TYPE_NAME")


def iso_date(text):
    t = to_text(text).strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", t):
        return t + u"T00:00:00"
    return t


def location_point(el):
    loc = el.Location
    try:
        if isinstance(loc, LocationPoint):
            return loc.Point
        if isinstance(loc, LocationCurve):
            return loc.Curve.Evaluate(0.5, True)
    except Exception:
        pass
    try:
        bb = el.get_BoundingBox(None)
        if bb is not None:
            return (bb.Min + bb.Max) * 0.5
    except Exception:
        pass
    return None


class Units(object):

    def __init__(self):
        try:
            uid = doc.GetUnits().GetFormatOptions(SpecTypeId.Length) \
                .GetUnitTypeId().TypeId.lower()
        except Exception:
            uid = ""
        self.imperial = "feet" in uid or "inch" in uid
        if self.imperial:
            self.linear, self.area, self.volume = \
                u"feet", u"square feet", u"cubic feet"
        else:
            self.linear, self.area, self.volume = \
                u"millimeters", u"square meters", u"cubic meters"

    def length(self, v):
        if v is None:
            return None
        if self.imperial:
            return round(v, 3)
        return round(UnitUtils.ConvertFromInternalUnits(
            v, UnitTypeId.Millimeters), 1)

    def sqr(self, v):
        if v is None:
            return None
        if self.imperial:
            return round(v, 3)
        return round(UnitUtils.ConvertFromInternalUnits(
            v, UnitTypeId.SquareMeters), 3)


# =============================================================================
# settings
# =============================================================================
class Settings(object):
    email = u""
    company = u""
    phone = u""
    given = u""
    family = u""
    role = u"Contractor"
    facility_cat = u""
    site = u""
    currency = u"USD"
    phase_name = u""
    space_src = 0
    naming = 0
    zone_param = u"Department"
    zone_cat = u"Occupancy Zone"
    attr_params = u""
    do_xlsx = True
    do_ifc = False
    do_nwc = False
    ifc_version = 0
    scope = 0
    fast_ifc = True
    nwc_shared = True
    do_dwfx = False
    dwfx_content = 0
    pi_sheet = PI_SHEET_DEFAULT
    pi_params = PI_PARAMS_DEFAULT
    elec_systems = False
    coords = True
    open_after = True
    categories = None            # set of category id ints


TEXT_SETTINGS = ("email", "company", "phone", "given", "family", "role",
                 "facility_cat", "site", "currency", "zone_param",
                 "zone_cat", "attr_params", "phase_name", "pi_sheet",
                 "pi_params")


BOOL_SETTINGS = ("elec_systems", "coords", "open_after", "do_xlsx", "do_ifc",
                 "do_nwc", "fast_ifc", "nwc_shared", "do_dwfx")


def cfg_get(cfg, name):
    """Saved value, or None when it was never saved.
    (pyRevit raises instead of returning a None default.)"""
    try:
        if cfg is not None and cfg.has_option(name):
            return cfg.get_option(name)
    except Exception:
        pass
    try:
        return getattr(cfg, name)
    except Exception:
        return None


def load_settings():
    try:
        cfg = script.get_config()
    except Exception:
        cfg = None
    s = Settings()
    for k in TEXT_SETTINGS:
        v = cfg_get(cfg, k)
        if v is not None:
            v = to_text(v)
            if k == "pi_params":
                v = u"\n".join(split_names(v))
            setattr(s, k, v)
    for k in ("space_src", "naming", "ifc_version", "scope",
              "dwfx_content"):
        v = cfg_get(cfg, k)
        if v is None:
            continue
        try:
            setattr(s, k, int(to_text(v)))
        except Exception:
            pass
    for k in BOOL_SETTINGS:
        v = cfg_get(cfg, k)
        if v is not None:
            setattr(s, k, to_text(v).lower() in ("true", "1"))
    names = cfg_get(cfg, "category_names")
    s.category_names = None if names is None else \
        set(n for n in to_text(names).split("|") if n)
    if not s.site:
        try:
            s.site = to_text(doc.ProjectInformation.BuildingName)
        except Exception:
            pass
    return s


def save_settings(s, category_names):
    cfg = script.get_config()
    for k in TEXT_SETTINGS:
        v = getattr(s, k)
        if k == "pi_params":                 # one line in the config file
            v = u"|".join(split_names(v)) or u"|"
        cfg.set_option(k, v)
    for k in ("space_src", "naming", "ifc_version", "scope",
              "dwfx_content"):
        cfg.set_option(k, str(getattr(s, k)))
    for k in BOOL_SETTINGS:
        cfg.set_option(k, str(bool(getattr(s, k))))
    cfg.set_option("category_names", u"|".join(sorted(category_names)))
    script.save_config()


# =============================================================================
# model -> COBie rows
# =============================================================================
class Issue(object):

    def __init__(self, severity, sheet, field, message, ids=None, rows=0):
        self.severity = severity
        self.sheet = sheet
        self.field = field
        self.message = message
        self.ids = list(ids or [])
        self.rows = rows or len(self.ids)


class CobieBuilder(object):

    def __init__(self, s):
        self.s = s
        self.units = Units()
        self.now = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        self.by = s.email.strip() or NA
        self.rows = dict((sh, []) for sh in SHEETS)
        self.issues = []
        phases = list(doc.Phases)
        self.phase = phases[-1] if phases else None
        for p in phases:
            if p.Name == s.phase_name:
                self.phase = p
        self.space_by_id = {}       # space element id -> space name
        self.level_ids = set()
        self.comp_by_id = {}        # instance id -> component name
        self.floor_by_level = {}
        self.sheets = list(SHEETS)

    # -- common columns ------------------------------------------------------
    def base(self, name, ext_object=NA, ext_id=NA):
        return {"Name": name, "CreatedBy": self.by, "CreatedOn": self.now,
                "ExtSystem": EXT_SYSTEM, "ExtObject": ext_object,
                "ExtIdentifier": ext_id}

    def issue(self, *args, **kw):
        self.issues.append(Issue(*args, **kw))

    # -- run -----------------------------------------------------------------
    def build(self):
        self.build_spaces()
        self.build_floors()
        self.resolve_space_floors()
        self.build_zones()
        self.build_components()
        self.build_systems()
        self.build_facility()
        self.build_contacts()
        self.build_attributes()
        self.build_coordinates()
        self.build_instruction()
        self.build_project_info()
        self.validate()
        return self

    # -- Space ---------------------------------------------------------------
    def build_spaces(self):
        use_mep = self.s.space_src == 1
        bic = BuiltInCategory.OST_MEPSpaces if use_mep \
            else BuiltInCategory.OST_Rooms
        skipped = []
        rows = []
        for r in FilteredElementCollector(doc).OfCategory(bic) \
                .WhereElementIsNotElementType():
            try:
                area = r.Area
            except Exception:
                area = 0
            if r.Location is None or not area or area <= 0:
                skipped.append(r.Id)
                continue
            if self.phase is not None:
                ph = r.get_Parameter(BuiltInParameter.ROOM_PHASE)
                if ph is not None and ph.AsElementId() != self.phase.Id:
                    continue
            number = builtin(r, "ROOM_NUMBER")
            rname = builtin(r, "ROOM_NAME")
            name = first(named([r], "COBie.Space.Name"), number,
                         rname, to_text(eid_int(r.Id)))
            row = self.base(name, "IfcSpace", ifc_guid(r))
            row.update({
                "Category": first(named([r], "COBie.Space.Category"),
                                  builtin(r, "ROOM_OCCUPANCY"),
                                  builtin(r, "ROOM_DEPARTMENT")),
                "Description": first(named([r], "COBie.Space.Description"),
                                     rname),
                "RoomTag": first(named([r], "COBie.Space.RoomTag"), rname),
                "UsableHeight": first(
                    named([r], "COBie.Space.UsableHeight"),
                    self.units.length(builtin_double(r, "ROOM_HEIGHT"))),
                "GrossArea": first(named([r], "COBie.Space.GrossArea"),
                                   self.units.sqr(area)),
                "NetArea": first(named([r], "COBie.Space.NetArea"),
                                 self.units.sqr(area)),
                "_id": r.Id, "_el": r, "_level": r.LevelId,
            })
            rows.append(row)
            self.space_by_id[eid_int(r.Id)] = name
            self.level_ids.add(eid_int(r.LevelId))
        rows.sort(key=lambda x: x["Name"])
        self.rows["Space"] = rows
        if skipped:
            self.issue("Info", "Space", "-",
                       "%d unplaced or not enclosed %s skipped."
                       % (len(skipped), "spaces" if use_mep else "rooms"),
                       skipped)

    # -- Floor ---------------------------------------------------------------
    def build_floors(self):
        levels = sorted(FilteredElementCollector(doc).OfClass(Level),
                        key=lambda l: l.ProjectElevation)
        kept = []
        for l in levels:
            story = l.get_Parameter(BuiltInParameter.LEVEL_IS_BUILDING_STORY)
            is_story = story is not None and story.AsInteger() == 1
            if is_story or eid_int(l.Id) in self.level_ids:
                kept.append(l)
        rows = []
        for i, l in enumerate(kept):
            lname = to_text(l.Name)
            low = lname.lower()
            cat = u"Roof" if "roof" in low else \
                (u"Site" if "site" in low else u"Floor")
            height = None
            if i + 1 < len(kept):
                height = self.units.length(
                    kept[i + 1].ProjectElevation - l.ProjectElevation)
            name = first(named([l], "COBie.Floor.Name"), lname)
            row = self.base(name, "IfcBuildingStorey", ifc_guid(l))
            row.update({
                "Category": first(named([l], "COBie.Floor.Category"), cat),
                "Description": first(named([l], "COBie.Floor.Description"),
                                     lname),
                "Elevation": self.units.length(l.ProjectElevation),
                "Height": first(named([l], "COBie.Floor.Height"), height),
                "_id": l.Id,
            })
            rows.append(row)
            self.floor_by_level[eid_int(l.Id)] = name
        self.rows["Floor"] = rows

    def resolve_space_floors(self):
        for row in self.rows["Space"]:
            row["FloorName"] = first(
                named([row["_el"]], "COBie.Space.FloorName"),
                self.floor_by_level.get(eid_int(row["_level"]), u""))

    # -- Zone ----------------------------------------------------------------
    def build_zones(self):
        pname = self.s.zone_param.strip()
        if not pname:
            return
        zones = {}
        ids = {}
        for row in self.rows["Space"]:
            value = named([row["_el"]], pname)
            for z in re.split(r"[,;]", value):
                z = z.strip()
                if z:
                    zones.setdefault(z, []).append(row["Name"])
                    ids.setdefault(z, []).append(row["_id"])
        for z in sorted(zones):
            row = self.base(z, "IfcZone", NA)
            row.update({"Category": self.s.zone_cat.strip(),
                        "SpaceNames": u",".join(zones[z]),
                        "Description": z, "_ids": ids[z]})
            self.rows["Zone"].append(row)
        if self.rows["Space"] and not zones:
            self.issue("Info", "Zone", "SpaceNames",
                       "No room has a value in parameter '%s', so the Zone "
                       "sheet is empty." % pname)

    # -- spaces of one instance ---------------------------------------------
    def spaces_of(self, inst):
        use_mep = self.s.space_src == 1
        found = []

        def add(el):
            if el is not None:
                n = self.space_by_id.get(eid_int(el.Id))
                if n and n not in found:
                    found.append(n)

        ph = self.phase
        if ph is not None:
            for getter in ("get_FromRoom", "get_ToRoom"):
                if use_mep:
                    break
                try:
                    add(getattr(inst, getter)(ph))
                except Exception:
                    pass
            if not found:
                try:
                    add(inst.get_Space(ph) if use_mep else inst.get_Room(ph))
                except Exception:
                    pass
        if not found:
            pt = location_point(inst)
            if pt is not None:
                for dz in (0.0, -0.5, -1.5, -3.0, 0.5):
                    p = XYZ(pt.X, pt.Y, pt.Z + dz)
                    try:
                        if use_mep:
                            el = doc.GetSpaceAtPoint(p, ph) if ph \
                                else doc.GetSpaceAtPoint(p)
                        else:
                            el = doc.GetRoomAtPoint(p, ph) if ph \
                                else doc.GetRoomAtPoint(p)
                    except Exception:
                        el = None
                    add(el)
                    if found:
                        break
        return found

    # -- Type + Component ----------------------------------------------------
    def build_components(self):
        cats = self.s.categories or set()
        records = []
        for inst in FilteredElementCollector(doc).OfClass(FamilyInstance) \
                .WhereElementIsNotElementType():
            cat = inst.Category
            if cat is None or eid_int(cat.Id) not in cats:
                continue
            if inst.SuperComponent is not None:
                continue
            if self.phase is not None:
                try:
                    st = inst.GetPhaseStatus(self.phase.Id)
                    if st not in (ElementOnPhaseStatus.New,
                                  ElementOnPhaseStatus.Existing,
                                  ElementOnPhaseStatus.Temporary):
                        continue
                except Exception:
                    pass
            sym = inst.Symbol
            if sym is None:
                continue
            records.append((inst, sym, cat))

        # ---- types
        types = {}
        for inst, sym, cat in records:
            key = eid_int(sym.Id)
            if key in types:
                continue
            types[key] = self.type_row(sym, cat)
        type_rows = sorted(types.values(), key=lambda r: r["Name"])
        self.rows["Type"] = type_rows

        # ---- components (sorted for stable numbering)
        def sort_key(rec):
            inst = rec[0]
            lvl = doc.GetElement(inst.LevelId) if inst.LevelId else None
            elev = lvl.ProjectElevation if isinstance(lvl, Level) else 0.0
            return (types[eid_int(rec[1].Id)]["Name"], elev,
                    eid_int(inst.Id))

        records.sort(key=sort_key)
        used = set()
        counters = {}
        dup_marks = []
        no_space = []
        rows = []
        for inst, sym, cat in records:
            t = types[eid_int(sym.Id)]
            tname = t["Name"]
            counters[tname] = counters.get(tname, 0) + 1
            iid = eid_int(inst.Id)
            mark = builtin(inst, "ALL_MODEL_MARK")
            name = named([inst], "COBie.Component.Name")
            if not name:
                if self.s.naming == 0 and mark:
                    name = mark
                elif self.s.naming == 2:
                    name = u"%s-%s" % (tname, iid)
                else:
                    name = u"%s-%03d" % (tname, counters[tname])
            if name in used:
                dup_marks.append(inst.Id)
                name = u"%s (%s)" % (name, iid)
            used.add(name)
            self.comp_by_id[iid] = name

            spaces = first(named([inst], "COBie.Component.Space"),
                           u",".join(self.spaces_of(inst)))
            if not spaces:
                no_space.append(inst.Id)

            def c(field, *fallback):
                return first(named([inst], "COBie.Component." + field),
                             *fallback)

            row = self.base(name, t["_ifc"], ifc_guid(inst))
            row.update({
                "TypeName": tname,
                "Space": spaces,
                "Description": c("Description",
                                 builtin(inst, "ALL_MODEL_INSTANCE_COMMENTS"),
                                 t["Description"]),
                "SerialNumber": c("SerialNumber"),
                "InstallationDate": iso_date(c("InstallationDate")),
                "WarrantyStartDate": iso_date(c("WarrantyStartDate")),
                "TagNumber": c("TagNumber", mark),
                "BarCode": c("BarCode"),
                "AssetIdentifier": c("AssetIdentifier"),
                "_id": inst.Id, "_el": inst, "_sym": sym,
            })
            rows.append(row)
        self.rows["Component"] = rows
        if dup_marks:
            self.issue("Warning", "Component", "Name",
                       "Duplicate component names (usually the same Mark). "
                       "The element id was added to keep them unique - give "
                       "each element its own Mark or COBie.Component.Name.",
                       dup_marks)
        if no_space:
            self.issue("Warning", "Component", "Space",
                       "Not inside any exported room/space - 'n/a' will be "
                       "written. Check room bounding and room upper limits, "
                       "or fill COBie.Component.Space.", no_space)
        if not rows:
            self.issue("Error", "Component", "-",
                       "No components found. Tick at least one category "
                       "that has placed families.")

    def type_row(self, sym, cat):
        fam = sym.Family
        bic = BIC_BY_ID.get(eid_int(cat.Id), "")
        ifc = first(named([sym], "IfcExportAs"), IFC_CLASS.get(bic),
                    u"IfcBuildingElementProxy")
        if ifc.endswith("Type"):
            ifc = ifc[:-4]
        sname = element_name(sym)
        omni = builtin(sym, "OMNICLASS_CODE")
        omni_d = builtin(sym, "OMNICLASS_DESCRIPTION")
        category = (u"%s: %s" % (omni, omni_d)) if omni and omni_d else omni

        def t(field, *fallback):
            return first(named([sym], "COBie.Type." + field), *fallback)

        row = self.base(t("Name", u"%s: %s" % (to_text(fam.Name), sname)),
                        ifc + u"Type", ifc_guid(sym, True))
        row.update({
            "Category": t("Category", category,
                          builtin(sym, "UNIFORMAT_CODE")),
            "Description": t("Description",
                             builtin(sym, "ALL_MODEL_DESCRIPTION"),
                             builtin(sym, "ALL_MODEL_TYPE_COMMENTS"),
                             to_text(fam.Name)),
            "AssetType": t("AssetType",
                           u"Moveable" if bic in MOVEABLE else u"Fixed"),
            "Manufacturer": t("Manufacturer",
                              builtin(sym, "ALL_MODEL_MANUFACTURER")),
            "ModelNumber": t("ModelNumber", builtin(sym, "ALL_MODEL_MODEL")),
            "WarrantyDurationUnit": t("WarrantyDurationUnit", u"Year"),
            "ReplacementCost": t("ReplacementCost",
                                 builtin(sym, "ALL_MODEL_COST")),
            "DurationUnit": t("DurationUnit", u"Year"),
            "_id": sym.Id, "_el": sym, "_ifc": ifc,
        })
        for col in COLUMNS["Type"]:
            if col not in row:
                row[col] = t(col)
        return row

    # -- System --------------------------------------------------------------
    def build_systems(self):
        rows = []
        used = set()
        for sysm in FilteredElementCollector(doc).OfClass(MEPSystem):
            is_elec = isinstance(sysm, ElectricalSystem)
            if is_elec and not self.s.elec_systems:
                continue
            names = []
            members = []
            try:
                members = list(sysm.Elements)
            except Exception:
                pass
            try:
                if sysm.BaseEquipment is not None:
                    members.append(sysm.BaseEquipment)
            except Exception:
                pass
            for el in members:
                n = self.comp_by_id.get(eid_int(el.Id))
                if n and n not in names:
                    names.append(n)
            if not names:
                continue
            if is_elec:
                default = u"%s-%s" % (to_text(sysm.PanelName),
                                      to_text(sysm.CircuitNumber))
                cat = u"Electrical Circuit"
            else:
                default = to_text(sysm.Name)
                stype = doc.GetElement(sysm.GetTypeId())
                cat = element_name(stype) if stype is not None else u""
            name = first(named([sysm], "COBie.System.Name"), default)
            if name in used:
                name = u"%s (%s)" % (name, eid_int(sysm.Id))
            used.add(name)
            row = self.base(name, u"IfcDistributionSystem" if not is_elec
                            else u"IfcElectricalCircuit", ifc_guid(sysm))
            row.update({
                "Category": first(named([sysm], "COBie.System.Category"),
                                  cat),
                "ComponentNames": u",".join(names),
                "Description": first(
                    named([sysm], "COBie.System.Description"), name),
                "_id": sysm.Id,
            })
            rows.append(row)
        rows.sort(key=lambda r: r["Name"])
        self.rows["System"] = rows

    # -- Facility ------------------------------------------------------------
    def build_facility(self):
        pi = doc.ProjectInformation
        pname = first(to_text(pi.Name), to_text(doc.Title))

        def f(field, *fallback):
            return first(named([pi], "COBie.Facility." + field), *fallback)

        row = {
            "Name": f("Name", to_text(pi.BuildingName), pname),
            "CreatedBy": self.by, "CreatedOn": self.now,
            "Category": f("Category", self.s.facility_cat.strip()),
            "ProjectName": f("ProjectName", pname),
            "SiteName": f("SiteName", self.s.site.strip()),
            "LinearUnits": self.units.linear,
            "AreaUnits": self.units.area,
            "VolumeUnits": self.units.volume,
            "CurrencyUnit": f("CurrencyUnit", self.s.currency.strip()),
            "AreaMeasurement": f("AreaMeasurement", u"Revit room area"),
            "ExternalSystem": EXT_SYSTEM,
            "ExternalProjectObject": u"IfcProject",
            "ExternalProjectIdentifier": to_text(pi.UniqueId),
            "ExternalSiteObject": u"IfcSite",
            "ExternalSiteIdentifier": NA,
            "ExternalFacilityObject": u"IfcBuilding",
            "ExternalFacilityIdentifier": first(builtin(pi, "IFC_BUILDING_GUID"),
                                                 to_text(pi.UniqueId)),
            "Description": f("Description", to_text(pi.BuildingName), pname),
            "ProjectDescription": f("ProjectDescription",
                                    to_text(pi.Number), pname),
            "SiteDescription": f("SiteDescription", to_text(pi.Address)),
            "Phase": to_text(self.phase.Name) if self.phase else u"",
            "_id": pi.Id,
        }
        self.rows["Facility"] = [row]

    # -- Contact -------------------------------------------------------------
    def build_contacts(self):
        s = self.s
        rows = []
        known = set()
        if s.email.strip():
            row = self.base(None, u"IfcPersonAndOrganization", NA)
            del row["Name"]
            row.update({"Email": s.email.strip(), "Category": s.role.strip(),
                        "Company": s.company.strip(),
                        "Phone": s.phone.strip(),
                        "GivenName": s.given.strip(),
                        "FamilyName": s.family.strip()})
            rows.append(row)
            known.add(s.email.strip().lower())
        else:
            self.issue("Error", "Contact", "Email",
                       "Enter your e-mail. COBie uses it as CreatedBy on "
                       "every row, and it must exist on the Contact sheet.")
        not_email = {}
        for t in self.rows["Type"]:
            for field, role in (("Manufacturer", u"Manufacturer"),
                                ("WarrantyGuarantorParts", u"Supplier"),
                                ("WarrantyGuarantorLabor", u"Supplier")):
                v = to_text(t.get(field)).strip()
                if not v or v.lower() == NA:
                    continue
                if "@" not in v:
                    not_email.setdefault(field, []).append(t["_id"])
                    continue
                if v.lower() in known:
                    continue
                known.add(v.lower())
                row = self.base(None, u"IfcOrganization", NA)
                del row["Name"]
                row.update({"Email": v, "Category": role,
                            "Company": v.split("@")[-1]})
                rows.append(row)
        for field, ids in sorted(not_email.items()):
            self.issue("Warning", "Type", field,
                       "Must be the e-mail of a Contact, not a company "
                       "name. Put the e-mail in COBie.Type.%s." % field, ids)
        self.rows["Contact"] = rows

    # -- Attribute -----------------------------------------------------------
    def build_attributes(self):
        names = [n.strip() for n in self.s.attr_params.split(",")
                 if n.strip()]
        if not names:
            return
        rows = []
        for sheet in ("Type", "Component"):
            for r in self.rows[sheet]:
                for pname in names:
                    v = named([r["_el"]], pname)
                    if not v:
                        continue
                    row = self.base(pname, u"IfcPropertySingleValue", NA)
                    row.update({"Category": u"As Built", "SheetName": sheet,
                                "RowName": r["Name"], "Value": v,
                                "Unit": NA, "Description": pname,
                                "AllowedValues": NA})
                    rows.append(row)
        self.rows["Attribute"] = rows

    # -- Coordinate ----------------------------------------------------------
    def build_coordinates(self):
        if not self.s.coords:
            return
        rows = []
        for sheet in ("Space", "Component"):
            for r in self.rows[sheet]:
                el = r["_el"]
                pt = location_point(el)
                if pt is None:
                    continue
                rot = 0.0
                try:
                    if isinstance(el.Location, LocationPoint):
                        rot = round(-el.Location.Rotation * 57.29577951, 2)
                except Exception:
                    pass
                row = self.base(r["Name"], u"IfcCartesianPoint", NA)
                row.update({"Category": u"point", "SheetName": sheet,
                            "RowName": r["Name"],
                            "CoordinateXAxis": self.units.length(pt.X),
                            "CoordinateYAxis": self.units.length(pt.Y),
                            "CoordinateZAxis": self.units.length(pt.Z),
                            "ClockwiseRotation": rot,
                            "ElevationalRotation": 0, "YawRotation": 0})
                rows.append(row)
        self.rows["Coordinate"] = rows

    # -- Instruction ---------------------------------------------------------
    def build_instruction(self):
        items = [
            (u"Standard", u"COBie 2.4 (NBIMS-US V3 / BS 1192-4)"),
            (u"Model", to_text(doc.Title)),
            (u"Phase", to_text(self.phase.Name) if self.phase else NA),
            (u"Created by", self.by),
            (u"Created on", self.now),
            (u"Exported with", u"pyRevit COBie Export, " + EXT_SYSTEM),
            (u"Units", u"%s / %s" % (self.units.linear, self.units.area)),
            (u"Yellow header", u"Required"),
            (u"Orange header", u"Reference to another sheet or pick list"),
            (u"Purple header", u"External - filled by the software"),
            (u"Green header", u"If specified by the client"),
        ]
        self.rows["Instruction"] = [{"Item": a, "Value": b}
                                    for a, b in items]

    # -- client project information sheet ----------------------------------
    def build_project_info(self):
        names = split_names(self.s.pi_params)
        sheet = to_text(self.s.pi_sheet).strip()
        if not names or not sheet:
            return
        sheet = re.sub(r"[\\/:*?\[\]]", u"-", sheet)[:31]
        if sheet in SHEETS:
            sheet = (sheet + u" (PI)")[:31]
        register_raw_sheet(sheet)
        pi = doc.ProjectInformation
        rows = []
        missing = []
        empty = []
        for n in names:
            p = pi.LookupParameter(n)
            if p is None and n.lower() in PI_BUILTIN:
                b = getattr(BuiltInParameter, PI_BUILTIN[n.lower()], None)
                p = pi.get_Parameter(b) if b is not None else None
            value = param_text(p)
            if p is None:
                missing.append(n)
            elif not value:
                empty.append(n)
            rows.append({"Parameter": n, "Value": value or NA,
                         "_id": pi.Id})
        self.rows[sheet] = rows
        self.sheets.append(sheet)
        if missing:
            self.issue("Warning", sheet, u", ".join(missing),
                       "Not a Project Information parameter - check the "
                       "spelling, or add the shared parameter to Project "
                       "Information. 'n/a' will be written.", [pi.Id],
                       rows=len(missing))
        if empty:
            self.issue("Warning", sheet, u", ".join(empty),
                       "Empty in Manage > Project Information - 'n/a' will "
                       "be written.", [pi.Id], rows=len(empty))

    # -- checks --------------------------------------------------------------
    def validate(self):
        # unique names
        for sheet in ("Space", "Type", "Component", "System", "Floor",
                      "Zone"):
            seen = {}
            for r in self.rows[sheet]:
                seen.setdefault(r["Name"], []).append(r.get("_id"))
            dups = dict((k, v) for k, v in seen.items() if len(v) > 1)
            if dups:
                ids = [i for v in dups.values() for i in v if i is not None]
                self.issue("Error", sheet, "Name",
                           "Names must be unique. Duplicated: %s"
                           % u", ".join(sorted(dups)[:8]) +
                           (u" ..." if len(dups) > 8 else u""),
                           ids, rows=sum(len(v) for v in dups.values()))
        # Space -> Floor
        floors = set(r["Name"] for r in self.rows["Floor"])
        bad = [r["_id"] for r in self.rows["Space"]
               if r.get("FloorName") not in floors]
        if bad:
            self.issue("Error", "Space", "FloorName",
                       "The space's level is not on the Floor sheet. Tick "
                       "'Building Story' on that level or fix "
                       "COBie.Space.FloorName.", bad)
        # Component -> Space names that came from COBie.Component.Space
        spaces = set(r["Name"] for r in self.rows["Space"])
        bad = []
        for r in self.rows["Component"]:
            for n in to_text(r["Space"]).split(","):
                if n.strip() and n.strip() not in spaces:
                    bad.append(r["_id"])
                    break
        if bad:
            self.issue("Error", "Component", "Space",
                       "Names a space that is not on the Space sheet.", bad)
        # required / pick-list cells left empty
        extra = {"Space": ["Category"],
                 "Type": ["Category", "Manufacturer"]}
        for sheet in ("Facility", "Floor", "Space", "Type", "Component",
                      "Zone"):
            for col in COLUMNS[sheet]:
                if CODES[sheet][col] != "R" and \
                        col not in extra.get(sheet, []):
                    continue
                empty = [r for r in self.rows[sheet]
                         if to_text(r.get(col)).strip() == u""]
                if not empty:
                    continue
                param = u"COBie.%s.%s" % (sheet, col)
                self.issue("Warning", sheet, col,
                           "Empty - 'n/a' will be written. Fill parameter "
                           "%s." % param,
                           [r.get("_id") for r in empty
                            if r.get("_id") is not None],
                           rows=len(empty))
        if not self.rows["Space"]:
            self.issue("Warning", "Space", "-",
                       "No placed rooms/spaces in the chosen phase.")
        order = {"Error": 0, "Warning": 1, "Info": 2}
        self.issues.sort(key=lambda i: (order.get(i.severity, 3),
                                        SHEETS.index(i.sheet)
                                        if i.sheet in SHEETS else 99))

    def count(self, severity):
        return len([i for i in self.issues if i.severity == severity])


def cell_value(sheet, col, row):
    """The value written to the sheet (blank R/F/X cells -> n/a)."""
    v = row.get(col)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    v = to_text(v).strip()
    if not v and CODES[sheet].get(col) in ("R", "F", "X"):
        return NA
    return v


# =============================================================================
# .xlsx writer (no Excel or extra library needed)
# =============================================================================
_BAD_XML = re.compile(u"[\x00-\x08\x0b\x0c\x0e-\x1f]")
HEADER_STYLE = {"R": 1, "F": 2, "X": 3, "S": 4, "O": 5}


def xml_esc(s):
    s = _BAD_XML.sub(u"", to_text(s))
    return s.replace(u"&", u"&amp;").replace(u"<", u"&lt;") \
        .replace(u">", u"&gt;").replace(u'"', u"&quot;")


def col_letter(i):
    s = u""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


STYLES_XML = (
    u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    u'<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    u'<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
    u'<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    u'<fills count="7"><fill><patternFill patternType="none"/></fill>'
    u'<fill><patternFill patternType="gray125"/></fill>'
    u'<fill><patternFill patternType="solid"><fgColor rgb="FFFFFF99"/></patternFill></fill>'
    u'<fill><patternFill patternType="solid"><fgColor rgb="FFFFCC99"/></patternFill></fill>'
    u'<fill><patternFill patternType="solid"><fgColor rgb="FFCC99FF"/></patternFill></fill>'
    u'<fill><patternFill patternType="solid"><fgColor rgb="FFCCFFCC"/></patternFill></fill>'
    u'<fill><patternFill patternType="solid"><fgColor rgb="FFD9D9D9"/></patternFill></fill>'
    u'</fills>'
    u'<borders count="2"><border/><border><left style="thin"/><right style="thin"/>'
    u'<top style="thin"/><bottom style="thin"/><diagonal/></border></borders>'
    u'<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    u'<cellXfs count="6"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    u'<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>'
    u'<xf numFmtId="0" fontId="1" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>'
    u'<xf numFmtId="0" fontId="1" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>'
    u'<xf numFmtId="0" fontId="1" fillId="5" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>'
    u'<xf numFmtId="0" fontId="1" fillId="6" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>'
    u'</cellXfs>'
    u'<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    u'</styleSheet>')


def sheet_xml(sheet, rows):
    cols = COLUMNS[sheet]
    raw = sheet in RAW_SHEETS
    widths = [len(c) + 4 for c in cols]
    out = []
    head = [u'<row r="1">']
    for ci, col in enumerate(cols):
        head.append(u'<c r="%s1" s="%d" t="inlineStr"><is><t>%s</t></is></c>'
                    % (col_letter(ci), HEADER_STYLE[CODES[sheet][col]],
                       xml_esc(col)))
    head.append(u"</row>")
    if not raw:
        out.append(u"".join(head))
    for ri, row in enumerate(rows):
        rn = ri + (1 if raw else 2)
        parts = [u'<row r="%d">' % rn]
        for ci, col in enumerate(cols):
            v = cell_value(sheet, col, row)
            ref = u"%s%d" % (col_letter(ci), rn)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                parts.append(u'<c r="%s"><v>%s</v></c>' % (ref, repr(v)
                             if isinstance(v, float) else v))
                w = len(to_text(v))
            else:
                if v == u"":
                    continue
                parts.append(u'<c r="%s" t="inlineStr"><is><t xml:space='
                             u'"preserve">%s</t></is></c>' % (ref, xml_esc(v)))
                w = len(v)
            if w + 2 > widths[ci]:
                widths[ci] = min(w + 2, 60)
        parts.append(u"</row>")
        out.append(u"".join(parts))
    col_xml = u"".join(u'<col min="%d" max="%d" width="%d" customWidth="1"/>'
                       % (i + 1, i + 1, w) for i, w in enumerate(widths))
    return (u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            u'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            u'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            u'<sheetViews><sheetView workbookViewId="0">%s'
            u'</sheetView></sheetViews><sheetFormatPr defaultRowHeight="15"/>'
            u'<cols>%s</cols><sheetData>%s</sheetData></worksheet>'
            % (u"" if raw else u'<pane ySplit="1" topLeftCell="A2" '
               u'activePane="bottomLeft" state="frozen"/>',
               col_xml, u"".join(out)))


def write_xlsx(path, rows_by_sheet, sheets=None):
    sheets = list(sheets or SHEETS)
    n = len(sheets)
    content_types = (
        u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        u'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        u'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        u'<Default Extension="xml" ContentType="application/xml"/>'
        u'<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        u'<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + u"".join(u'<Override PartName="/xl/worksheets/sheet%d.xml" ContentType='
                   u'"application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                   % (i + 1) for i in range(n))
        + u'</Types>')
    root_rels = (
        u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        u'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        u'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        u'</Relationships>')
    workbook = (
        u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        u'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        u'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        u'<sheets>' + u"".join(u'<sheet name="%s" sheetId="%d" r:id="rId%d"/>'
                               % (s, i + 1, i + 1)
                               for i, s in enumerate(sheets))
        + u'</sheets></workbook>')
    wb_rels = (
        u'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        u'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + u"".join(u'<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/'
                   u'officeDocument/2006/relationships/worksheet" Target="worksheets/sheet%d.xml"/>'
                   % (i + 1, i + 1) for i in range(n))
        + u'<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/'
          u'officeDocument/2006/relationships/styles" Target="styles.xml"/>' % (n + 1)
        + u'</Relationships>')

    parts = [("[Content_Types].xml", content_types), ("_rels/.rels", root_rels),
             ("xl/workbook.xml", workbook),
             ("xl/_rels/workbook.xml.rels", wb_rels),
             ("xl/styles.xml", STYLES_XML)]
    for i, s in enumerate(sheets):
        parts.append(("xl/worksheets/sheet%d.xml" % (i + 1),
                      sheet_xml(s, rows_by_sheet.get(s, []))))

    fs = FileStream(path, FileMode.Create)
    try:
        zipf = ZipArchive(fs, ZipArchiveMode.Create)
        try:
            for name, text in parts:
                sw = StreamWriter(zipf.CreateEntry(name).Open(),
                                  UTF8Encoding(False))
                try:
                    sw.Write(text)
                finally:
                    sw.Dispose()
        finally:
            zipf.Dispose()
    finally:
        fs.Dispose()



# =============================================================================
# IFC / NWC export
# =============================================================================
IFC_VERSIONS = [(label, getattr(DB.IFCVersion, attr))
                for label, attr in (
                    ("IFC 2x3 COBie 2.4 Design Deliverable", "IFC2x3FM"),
                    ("IFC 2x3 Coordination View 2.0", "IFC2x3CV2"),
                    ("IFC 4 Reference View", "IFC4RV"),
                    ("IFC 4 Design Transfer View", "IFC4DTV"))
                if hasattr(DB.IFCVersion, attr)]

SCOPE_FIXED = ["Temporary 3D view - ticked categories only (fastest)",
               "Temporary 3D view - ticked categories + building fabric",
               "Whole model (slowest)"]

# shown with "building fabric"; rooms/spaces are always kept
FABRIC_CATEGORIES = [
    "OST_Walls", "OST_Floors", "OST_Roofs", "OST_Ceilings", "OST_Doors",
    "OST_Windows", "OST_Stairs", "OST_StairsRailing", "OST_Ramps",
    "OST_Columns", "OST_StructuralColumns", "OST_StructuralFraming",
    "OST_StructuralFoundation", "OST_CurtainWallPanels",
    "OST_CurtainWallMullions", "OST_GenericModel",
]
SPACE_CATEGORIES = ["OST_Rooms", "OST_MEPSpaces", "OST_Areas"]


_LOCAL_PATH = re.compile(r'^(?:[A-Za-z]:\\|\\\\[^\\/:*?"<>|]+\\)'
                         r'[^:*?"<>|]*$')


def is_local_path(path):
    """Drive or network path - not a cloud path like 'Autodesk Docs://'."""
    return bool(path) and bool(_LOCAL_PATH.match(to_text(path)))


def default_folder():
    """Model folder for local/server models, else Documents."""
    try:
        p = to_text(doc.PathName)
        if is_local_path(p) and os.path.isdir(os.path.dirname(p)):
            return os.path.dirname(p)
    except Exception:
        pass
    try:
        from System import Environment
        d = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments)
        if d and os.path.isdir(d):
            return d
    except Exception:
        pass
    return os.path.expanduser("~")


def existing_3d_views():
    views = []
    for v in FilteredElementCollector(doc).OfClass(DB.View3D):
        try:
            if not v.IsTemplate:
                views.append(v)
        except Exception:
            pass
    return sorted(views, key=lambda v: to_text(v.Name).lower())


def fmt_time(seconds):
    seconds = int(seconds)
    return u"%d:%02d" % (seconds // 60, seconds % 60)


def fmt_size(path):
    try:
        n = os.path.getsize(path)
    except Exception:
        return u"?"
    return u"%.1f MB" % (n / 1048576.0) if n > 1048576 \
        else u"%d KB" % max(1, n // 1024)


def try_set(obj, attr, value):
    """Set an option that may not exist in every Revit version."""
    try:
        setattr(obj, attr, value)
        return True
    except Exception:
        return False


def make_temp_view(keep_ids, phase):
    """3D view showing only keep_ids model categories, coarse detail.
    Call inside an open transaction."""
    vft = None
    for t in FilteredElementCollector(doc).OfClass(DB.ViewFamilyType):
        if t.ViewFamily == DB.ViewFamily.ThreeDimensional:
            vft = t
            break
    view = DB.View3D.CreateIsometric(doc, vft.Id)
    try:
        view.Name = u"COBie export %s" % \
            datetime.datetime.now().strftime("%H%M%S")
    except Exception:
        pass
    try_set(view, "DetailLevel", DB.ViewDetailLevel.Coarse)
    try:
        view.ViewTemplateId = ElementId.InvalidElementId
    except Exception:
        pass
    try:
        view.IsSectionBoxActive = False
    except Exception:
        pass
    if phase is not None:
        try:
            view.get_Parameter(BuiltInParameter.VIEW_PHASE).Set(phase.Id)
        except Exception:
            pass
    for cat in doc.Settings.Categories:
        try:
            if cat.CategoryType != DB.CategoryType.Model:
                continue
            if not view.CanCategoryBeHidden(cat.Id):
                continue
            if keep_ids is not None:
                view.SetCategoryHidden(cat.Id,
                                       eid_int(cat.Id) not in keep_ids)
        except Exception:
            pass
    links = bic_id("OST_RvtLinks")
    if links is not None:
        for cat in doc.Settings.Categories:
            if eid_int(cat.Id) == links:
                try:
                    view.SetCategoryHidden(cat.Id, True)
                except Exception:
                    pass
    return view


def count_view_elements(view):
    try:
        return FilteredElementCollector(doc, view.Id) \
            .WhereElementIsNotElementType().GetElementCount()
    except Exception:
        return None


def ifc_options(s, view, phase):
    o = DB.IFCExportOptions()
    if IFC_VERSIONS:
        idx = s.ifc_version if 0 <= s.ifc_version < len(IFC_VERSIONS) else 0
        o.FileVersion = IFC_VERSIONS[idx][1]
    fast = s.fast_ifc
    if view is not None:
        o.FilterViewId = view.Id
        o.AddOption("VisibleElementsOfCurrentView", "true")
        o.AddOption("ExportRoomsInView", "true")
    try_set(o, "ExportBaseQuantities", not fast)
    try_set(o, "SpaceBoundaryLevel", 0 if fast else 1)
    try_set(o, "WallAndColumnSplitting", False)
    if phase is not None:
        o.AddOption("ActivePhase", str(eid_int(phase.Id)))
    flags = {
        "ExportInternalRevitPropertySets": not fast,   # biggest time saver
        "ExportIFCCommonPropertySets": True,
        "ExportBaseQuantities": not fast,
        "ExportSchedulesAsPsets": False,
        "ExportSpecificSchedules": False,
        "ExportUserDefinedPsets": False,
        "ExportLinkedFiles": False,
        "ExportPartsAsBuildingElements": False,
        "ExportSolidModelRep": False,
        "ExportBoundingBox": False,
        "Export2DElements": False,
        "ExportAnnotations": False,
        "ExportCeilingGrids": False,
        "UseActiveViewGeometry": False,
        "StoreIFCGUID": False,
        "UseCoarseTessellation": fast,
        "UseOnlyTriangulation": fast,
        "IncludeSteelElements": False,
    }
    for k, v in flags.items():
        o.AddOption(k, "true" if v else "false")
    o.AddOption("SpaceBoundaries", "0" if fast else "1")
    o.AddOption("TessellationLevelOfDetail", "0.25" if fast else "0.5")
    return o


def nwc_options(s, view):
    o = DB.NavisworksExportOptions()
    if view is not None:
        o.ExportScope = DB.NavisworksExportScope.View
        o.ViewId = view.Id
    else:
        o.ExportScope = DB.NavisworksExportScope.Model
    try_set(o, "ExportLinks", False)
    try_set(o, "ExportParts", False)
    try_set(o, "ExportElementIds", True)
    try_set(o, "ConvertElementProperties", True)
    try_set(o, "ExportRoomAsAttribute", True)
    try_set(o, "ExportRoomGeometry", False)
    try_set(o, "ExportUrls", False)
    try_set(o, "FindMissingMaterials", False)
    try_set(o, "DivideFileIntoLevels", True)
    try_set(o, "ConvertLights", False)
    try_set(o, "ConvertLinkedCADFormats", False)
    try_set(o, "Coordinates", DB.NavisworksCoordinates.Shared
            if s.nwc_shared else DB.NavisworksCoordinates.Internal)
    try:
        o.Parameters = DB.NavisworksParameters.All
    except Exception:
        pass
    return o


DWFX_CONTENT = ["3D view (same elements as IFC / NWC)", "All sheets",
                "3D view + all sheets"]


def all_sheets():
    sheets = []
    for v in FilteredElementCollector(doc).OfClass(DB.ViewSheet):
        try:
            if not v.IsTemplate and not v.IsPlaceholder and v.CanBePrinted:
                sheets.append(v)
        except Exception:
            pass
    return sorted(sheets, key=lambda v: to_text(v.SheetNumber))


def dwfx_options():
    o = DB.DWFXExportOptions()
    try_set(o, "MergedViews", True)          # one .dwfx, not one per view
    try_set(o, "ExportObjectData", True)     # element properties
    try_set(o, "ExportingAreas", False)
    try_set(o, "ExportTexture", False)       # faster, smaller file
    try_set(o, "CropBoxVisible", False)
    try_set(o, "PortraitLayout", False)
    try:
        o.ImageQuality = DB.DWFImageQuality.Low
    except Exception:
        pass
    return o


def nwc_available():
    try:
        return DB.OptionalFunctionalityUtils.IsNavisworksExporterAvailable()
    except Exception:
        return True

# =============================================================================
# window
# =============================================================================
class CatItem(Reactive):

    def __init__(self, cid, name, count, checked):
        self.cid = cid
        self.name = name
        self.count = count
        self.count_text = u"(%d)" % count
        self._checked = checked

    @reactive
    def checked(self):
        return self._checked

    @checked.setter
    def checked(self, value):
        self._checked = value


def scan_categories():
    counts = {}
    names = {}
    for inst in FilteredElementCollector(doc).OfClass(FamilyInstance) \
            .WhereElementIsNotElementType():
        cat = inst.Category
        if cat is None or inst.SuperComponent is not None:
            continue
        cid = eid_int(cat.Id)
        counts[cid] = counts.get(cid, 0) + 1
        names[cid] = to_text(cat.Name)
    return sorted(((cid, names[cid], counts[cid]) for cid in counts),
                  key=lambda x: x[1].lower())


DEFAULT_IDS = set(i for i in (bic_id(n) for n in DEFAULT_CATEGORIES)
                  if i is not None)


class CobieWindow(forms.WPFWindow):

    def __init__(self):
        forms.WPFWindow.__init__(
            self, os.path.join(os.path.dirname(__file__), "ui.xaml"))
        self.result = None
        self.issue_list = []
        s = load_settings()
        self.subtitle_tb.Text = u"%s  \u00b7  COBie 2.4 spreadsheet" \
            % doc.Title

        for k in ("email", "company", "phone", "given", "family", "role",
                  "facility_cat", "site", "currency", "zone_param",
                  "zone_cat", "attr_params", "pi_sheet", "pi_params"):
            getattr(self, k + "_tb").Text = getattr(s, k)
        phases = [to_text(p.Name) for p in doc.Phases]
        self.phase_cb.ItemsSource = phases
        self.phase_cb.SelectedIndex = phases.index(s.phase_name) \
            if s.phase_name in phases else len(phases) - 1
        self.space_src_cb.ItemsSource = SPACE_OPTIONS
        self.space_src_cb.SelectedIndex = s.space_src \
            if 0 <= s.space_src < len(SPACE_OPTIONS) else 0
        self.naming_cb.ItemsSource = NAMING_OPTIONS
        self.naming_cb.SelectedIndex = s.naming \
            if 0 <= s.naming < len(NAMING_OPTIONS) else 0
        self.elec_sys_cb.IsChecked = s.elec_systems
        self.xlsx_cb.IsChecked = s.do_xlsx
        self.ifc_cb.IsChecked = s.do_ifc
        self.nwc_cb.IsChecked = s.do_nwc
        self.fast_cb.IsChecked = s.fast_ifc
        self.nwc_shared_cb.IsChecked = s.nwc_shared
        self.dwfx_cb.IsChecked = s.do_dwfx
        self.dwfx_content_cb.ItemsSource = DWFX_CONTENT
        self.dwfx_content_cb.SelectedIndex = s.dwfx_content \
            if 0 <= s.dwfx_content < len(DWFX_CONTENT) else 0
        self.ifc_ver_cb.ItemsSource = [l for l, _ in IFC_VERSIONS]
        self.ifc_ver_cb.SelectedIndex = s.ifc_version \
            if 0 <= s.ifc_version < len(IFC_VERSIONS) else 0
        self.views3d = existing_3d_views()
        self.scope_cb.ItemsSource = SCOPE_FIXED + \
            [u"3D view: " + to_text(v.Name) for v in self.views3d]
        self.scope_cb.SelectedIndex = s.scope \
            if 0 <= s.scope < len(SCOPE_FIXED) + len(self.views3d) else 0
        self.cancel_requested = False
        self._last_pump = 0.0
        self._step = u""
        self._step_start = 0.0
        self.coords_cb.IsChecked = s.coords
        self.open_after_cb.IsChecked = s.open_after

        self.cats = []
        for cid, name, count in scan_categories():
            checked = (name in s.category_names) \
                if s.category_names is not None else cid in DEFAULT_IDS
            self.cats.append(CatItem(cid, name, count, checked))
        self.show_categories()

        self.sheet_cb.ItemsSource = SHEETS
        self.sheet_cb.SelectedIndex = SHEETS.index("Component")

        folder = default_folder()
        stamp = datetime.date.today().strftime("%Y-%m-%d")
        title = re.sub(r'[\\/:*?"<>|]', u"_", to_text(doc.Title))
        self.path_tb.Text = os.path.join(
            folder, u"%s_COBie_%s.xlsx" % (title, stamp))

        self.run_check()

    # -- settings from the controls -----------------------------------------
    def read_settings(self):
        s = Settings()
        for k in ("email", "company", "phone", "given", "family", "role",
                  "facility_cat", "site", "currency", "zone_param",
                  "zone_cat", "attr_params", "pi_sheet", "pi_params"):
            setattr(s, k, to_text(getattr(self, k + "_tb").Text))
        s.phase_name = to_text(self.phase_cb.SelectedItem or u"")
        s.space_src = max(self.space_src_cb.SelectedIndex, 0)
        s.naming = max(self.naming_cb.SelectedIndex, 0)
        s.elec_systems = bool(self.elec_sys_cb.IsChecked)
        s.do_xlsx = bool(self.xlsx_cb.IsChecked)
        s.do_ifc = bool(self.ifc_cb.IsChecked)
        s.do_nwc = bool(self.nwc_cb.IsChecked)
        s.fast_ifc = bool(self.fast_cb.IsChecked)
        s.nwc_shared = bool(self.nwc_shared_cb.IsChecked)
        s.do_dwfx = bool(self.dwfx_cb.IsChecked)
        s.dwfx_content = max(self.dwfx_content_cb.SelectedIndex, 0)
        s.ifc_version = max(self.ifc_ver_cb.SelectedIndex, 0)
        s.scope = max(self.scope_cb.SelectedIndex, 0)
        s.coords = bool(self.coords_cb.IsChecked)
        s.open_after = bool(self.open_after_cb.IsChecked)
        s.categories = set(c.cid for c in self.cats if c.checked)
        try:
            save_settings(s, [c.name for c in self.cats if c.checked])
        except Exception:
            pass
        return s

    # -- categories ----------------------------------------------------------
    def show_categories(self):
        text = to_text(self.cat_search_tb.Text).strip().lower()
        coll = ObservableCollection[object]()
        for c in self.cats:
            if not text or text in c.name.lower():
                coll.Add(c)
        self.cat_list.ItemsSource = coll
        self.update_cat_count()

    def update_cat_count(self):
        n = len([c for c in self.cats if c.checked])
        e = sum(c.count for c in self.cats if c.checked)
        self.cat_count_tb.Text = u"%d ticked \u00b7 %d elements" % (n, e)

    def set_cats(self, rule):
        for c in self.cats:
            c.checked = rule(c)
        self.show_categories()

    def cat_default_click(self, sender, args):
        self.set_cats(lambda c: c.cid in DEFAULT_IDS)

    def cat_all_click(self, sender, args):
        self.set_cats(lambda c: True)

    def cat_none_click(self, sender, args):
        self.set_cats(lambda c: False)

    def cat_search_changed(self, sender, args):
        self.show_categories()

    # -- check ---------------------------------------------------------------
    def run_check(self):
        self.status_tb.Text = u"Reading the model..."
        try:
            self.result = CobieBuilder(self.read_settings()).build()
        except Exception:
            self.result = None
            self.status_tb.Text = u"Check failed - see the pyRevit output."
            script.get_output().print_md("```\n%s\n```"
                                         % traceback.format_exc())
            return
        r = self.result
        self.update_cat_count()
        self.floors_tb.Text = str(len(r.rows["Floor"]))
        self.spaces_tb.Text = str(len(r.rows["Space"]))
        self.types_tb.Text = str(len(r.rows["Type"]))
        self.comps_tb.Text = str(len(r.rows["Component"]))
        self.systems_tb.Text = u"%d / %d" % (len(r.rows["System"]),
                                             len(r.rows["Zone"]))
        self.errors_tb.Text = str(r.count("Error"))
        self.warnings_tb.Text = str(r.count("Warning"))
        self.show_issues()
        current = to_text(self.sheet_cb.SelectedItem or u"Component")
        self._filling = True
        self.sheet_cb.ItemsSource = list(r.sheets)
        self.sheet_cb.SelectedItem = current if current in r.sheets \
            else u"Component"
        self._filling = False
        self.show_sheet()
        if r.count("Error"):
            self.status_tb.Text = (u"%d error(s) - see the Issues tab. The "
                                   u"file can still be exported, but it "
                                   u"will fail COBie validation."
                                   % r.count("Error"))
        else:
            self.status_tb.Text = u"Ready to export. %d warning(s)." \
                % r.count("Warning")

    def check_click(self, sender, args):
        self.run_check()

    def show_sheet(self):
        if self.result is None:
            return
        sheet = to_text(self.sheet_cb.SelectedItem or u"Component")
        if sheet not in COLUMNS:
            return
        dt = DataTable(sheet)
        cols = COLUMNS[sheet]
        for c in cols:
            dt.Columns.Add(c)
        rows = self.result.rows.get(sheet, [])
        for row in rows:
            dr = dt.NewRow()
            for c in cols:
                dr[c] = to_text(cell_value(sheet, c, row))
            dt.Rows.Add(dr)
        self.preview_grid.ItemsSource = dt.DefaultView
        self.sheet_info_tb.Text = u"%d row(s)" % len(rows)

    def sheet_changed(self, sender, args):
        if not getattr(self, "_filling", False):
            self.show_sheet()

    def show_issues(self):
        dt = DataTable("Issues")
        for c in ("Severity", "Sheet", "Field", "Rows", "Message", "Key"):
            dt.Columns.Add(c)
        self.issue_list = list(self.result.issues)
        for i, iss in enumerate(self.issue_list):
            dr = dt.NewRow()
            dr["Severity"] = iss.severity
            dr["Sheet"] = iss.sheet
            dr["Field"] = iss.field
            dr["Rows"] = str(iss.rows) if iss.rows else u""
            dr["Message"] = iss.message
            dr["Key"] = str(i)
            dt.Rows.Add(dr)
        self.issues_grid.ItemsSource = dt.DefaultView
        n = len(self.issue_list)
        self.issues_tab.Header = u"Issues (%d)" % n if n else u"Issues"

    def issue_select_click(self, sender, args):
        item = self.issues_grid.SelectedItem
        if item is None:
            self.status_tb.Text = u"Pick an issue row first."
            return
        try:
            iss = self.issue_list[int(to_text(item["Key"]))]
        except Exception:
            return
        ids = List[ElementId]()
        for i in iss.ids:
            if i is not None:
                ids.Add(i)
        if ids.Count == 0:
            self.status_tb.Text = u"This issue has no elements to select."
            return
        try:
            uidoc.Selection.SetElementIds(ids)
            uidoc.ShowElements(ids)
        except Exception:
            pass
        self.status_tb.Text = (u"%d element(s) selected in Revit. Close or "
                               u"minimize this window to see them."
                               % ids.Count)

    # -- export --------------------------------------------------------------
    def browse_click(self, sender, args):
        cur = to_text(self.path_tb.Text)
        init = os.path.dirname(cur)
        if not (is_local_path(cur) and os.path.isdir(init)):
            init = default_folder()
        path = forms.save_file(file_ext="xlsx",
                               init_dir=init,
                               default_name=os.path.basename(cur) or
                               "COBie.xlsx")
        if path:
            self.path_tb.Text = path

    def export_click(self, sender, args):
        try:
            self.do_export()
        except Exception as ex:
            self.hide_progress(u"Export stopped - see the message.")
            script.get_output().print_md("```\n%s\n```"
                                         % traceback.format_exc())
            forms.alert(u"Export failed:\n\n%s" % to_text(ex))

    def do_export(self):
        path = to_text(self.path_tb.Text).strip()
        if path and not is_local_path(path):
            forms.alert(u"Save to a folder on this PC or a network drive "
                        u"(for example C:\\COBie\\model.xlsx).\n\n"
                        u"This path cannot be used:\n%s\n\nCloud model "
                        u"paths (BIM 360 / Autodesk Docs) are not folders. "
                        u"Pick a folder now." % path)
            name = re.split(r"[\\/]", path)[-1]
            name = re.sub(r'[:*?"<>|]', u"_", name) or u"COBie.xlsx"
            self.path_tb.Text = os.path.join(default_folder(), name)
            path = u""
        if not path:
            self.browse_click(None, None)
            path = to_text(self.path_tb.Text).strip()
            if not path:
                return
        if not path.lower().endswith(".xlsx"):
            path += u".xlsx"
            self.path_tb.Text = path
        s = self.read_settings()
        if not (s.do_xlsx or s.do_ifc or s.do_nwc or s.do_dwfx):
            forms.alert(u"Tick at least one of COBie spreadsheet, IFC, NWC "
                        u"or DWFx.")
            return
        if s.do_nwc and not nwc_available():
            forms.alert(u"The Navisworks NWC exporter is not installed for "
                        u"this Revit version.\n\nInstall 'Navisworks NWC "
                        u"Export Utility' from Autodesk, or untick NWC.")
            return
        folder = os.path.dirname(path)
        if folder and not os.path.isdir(folder):
            try:
                os.makedirs(folder)
            except Exception as ex:
                forms.alert(u"Cannot create the folder:\n%s\n\n%s\n\n"
                            u"Use Browse... to pick another folder."
                            % (folder, to_text(ex)))
                return
        base = os.path.splitext(os.path.basename(path))[0]
        models = s.do_ifc or s.do_nwc or s.do_dwfx
        base = re.sub(r"_COBie(?=_|$)", u"", base) if models else base
        done = []
        t0 = time.time()

        if s.do_xlsx:
            self.set_status(u"Step: COBie spreadsheet - reading the model...",
                            indeterminate=True)
            self.run_check()
            r = self.result
            if r is None:
                self.hide_progress()
                return
            if r.count("Error"):
                if not forms.alert(u"%d error(s) found (see the Issues tab)."
                                   u"\n\nExport the spreadsheet anyway?"
                                   % r.count("Error"), yes=True, no=True):
                    self.hide_progress()
                    return
            try:
                write_xlsx(path, r.rows, r.sheets)
                done.append(u"%s (%s)" % (os.path.basename(path),
                                          fmt_size(path)))
            except Exception as ex:
                msg = to_text(ex)
                if "being used" in msg or "access" in msg.lower():
                    msg = u"The file is open in Excel or read-only. Close " \
                          u"it and try again.\n\n" + msg
                forms.alert(u"Spreadsheet export failed.\n\n" + msg)
                self.hide_progress()
                return

        if models:
            ok, files = self.export_models(s, folder, base)
            done.extend(files)
            if not ok:
                self.hide_progress(u"Stopped. Written: %s"
                                   % (u", ".join(done) or u"nothing"))
                return

        self.hide_progress(u"Done in %s. Saved in %s:  %s"
                           % (fmt_time(time.time() - t0), folder,
                              u",  ".join(done)))
        if self.open_after_cb.IsChecked:
            try:
                os.startfile(path if s.do_xlsx else folder)
            except Exception:
                pass

    # -- IFC / NWC -----------------------------------------------------------
    def export_models(self, s, folder, base):
        """Returns (ok, [written file descriptions])."""
        phases = list(doc.Phases)
        phase = phases[-1] if phases else None
        for p in phases:
            if to_text(p.Name) == s.phase_name:
                phase = p
        files = []
        self.cancel_requested = False
        self.exporting = True
        self.cancel_btn.Visibility = DB_VISIBLE
        self.main_grid.IsEnabled = False
        self.export_btn.IsEnabled = False
        handler = EventHandler[ProgressChangedEventArgs](self.on_progress)
        app.ProgressChanged += handler
        tg = DB.TransactionGroup(doc, "COBie IFC / NWC / DWFx export")
        tg.Start()
        try:
            # ---- view
            view = None
            if s.scope in (0, 1):
                self.step(u"Preparing a temporary 3D view")
                keep = set(s.categories or [])
                names = SPACE_CATEGORIES + \
                    (FABRIC_CATEGORIES if s.scope == 1 else [])
                keep.update(i for i in (bic_id(n) for n in names)
                            if i is not None)
                t = DB.Transaction(doc, "COBie temporary 3D view")
                t.Start()
                view = make_temp_view(keep, phase)
                t.Commit()
            elif s.scope >= len(SCOPE_FIXED):
                view = self.views3d[s.scope - len(SCOPE_FIXED)]
            needs_3d = s.do_dwfx and s.dwfx_content in (0, 2)
            dwfx_view = view
            if needs_3d and dwfx_view is None:   # whole model: show all
                self.step(u"Preparing a 3D view of the whole model")
                t = DB.Transaction(doc, "COBie temporary 3D view")
                t.Start()
                dwfx_view = make_temp_view(None, phase)
                t.Commit()
            count = count_view_elements(view) if view is not None else None
            info = (u"%d elements" % count) if count else u"whole model"

            # ---- IFC
            if s.do_ifc:
                self.step(u"Exporting IFC (%s, %s)"
                          % (IFC_VERSIONS[s.ifc_version][0]
                             if IFC_VERSIONS else u"IFC", info))
                t = DB.Transaction(doc, "COBie IFC export")
                t.Start()
                try:
                    ok = doc.Export(folder, base, ifc_options(s, view, phase))
                finally:
                    if t.HasStarted() and not t.HasEnded():
                        t.RollBack()
                out = os.path.join(folder, base + u".ifc")
                if self.cancel_requested:
                    return False, files
                if not ok or not os.path.exists(out):
                    forms.alert(u"IFC export did not finish. See the "
                                u"Revit warnings, or try 'ticked categories "
                                u"only' with Fast IFC.")
                    return False, files
                files.append(u"%s (%s, %s)" % (os.path.basename(out),
                                               fmt_size(out),
                                               fmt_time(self.elapsed())))

            # ---- NWC
            if s.do_nwc:
                self.step(u"Exporting NWC (%s)" % info)
                doc.Export(folder, base, nwc_options(s, view))
                out = os.path.join(folder, base + u".nwc")
                if self.cancel_requested:
                    return False, files
                if not os.path.exists(out):
                    forms.alert(u"NWC export did not finish.")
                    return False, files
                files.append(u"%s (%s, %s)" % (os.path.basename(out),
                                               fmt_size(out),
                                               fmt_time(self.elapsed())))
            # ---- DWFx
            if s.do_dwfx:
                vs = DB.ViewSet()
                n_sheets = 0
                if needs_3d:
                    vs.Insert(dwfx_view)
                if s.dwfx_content in (1, 2):
                    for sh in all_sheets():
                        vs.Insert(sh)
                        n_sheets += 1
                if vs.IsEmpty:
                    forms.alert(u"DWFx: no sheets or 3D view to export.")
                    return False, files
                what = []
                if needs_3d:
                    what.append(u"3D view, " + info)
                if n_sheets:
                    what.append(u"%d sheets" % n_sheets)
                self.step(u"Exporting DWFx (%s)" % u", ".join(what))
                doc.Export(folder, base, vs, dwfx_options())
                out = os.path.join(folder, base + u".dwfx")
                if self.cancel_requested:
                    return False, files
                if not os.path.exists(out):
                    forms.alert(u"DWFx export did not finish.")
                    return False, files
                files.append(u"%s (%s, %s)" % (os.path.basename(out),
                                               fmt_size(out),
                                               fmt_time(self.elapsed())))
            return True, files
        except Exception as ex:
            if self.cancel_requested:
                return False, files
            forms.alert(u"Export failed during: %s\n\n%s"
                        % (self._step, to_text(ex)))
            script.get_output().print_md("```\n%s\n```"
                                         % traceback.format_exc())
            return False, files
        finally:
            try:
                app.ProgressChanged -= handler
            except Exception:
                pass
            if tg.HasStarted() and not tg.HasEnded():
                tg.RollBack()                # removes the temporary view
            self.exporting = False
            self.cancel_btn.Visibility = DB_COLLAPSED
            self.main_grid.IsEnabled = True
            self.export_btn.IsEnabled = True

    def elapsed(self):
        return time.time() - self._step_start

    def step(self, text):
        self._step = text
        self._step_start = time.time()
        self.set_status(u"%s...  started %s"
                        % (text, datetime.datetime.now().strftime("%H:%M:%S")),
                        indeterminate=True)

    def on_progress(self, sender, args):
        """Revit's progress events during export - keep the window live."""
        try:
            if self.cancel_requested:
                try:
                    args.Cancel()
                except Exception:
                    pass
            now = time.time()
            if now - self._last_pump < 0.25:
                return
            self._last_pump = now
            pct = None
            try:
                if args.UpperRange > 0:
                    pct = 100.0 * args.Position / args.UpperRange
            except Exception:
                pass
            caption = to_text(args.Caption).strip()
            text = u"%s  \u00b7  %s elapsed" % (self._step,
                                               fmt_time(self.elapsed()))
            if caption:
                text += u"  \u00b7  " + caption
            if pct is not None:
                text += u"  %d%%" % pct
            self.set_status(text, value=pct, indeterminate=pct is None)
        except Exception:
            pass

    def cancel_click(self, sender, args):
        self.cancel_requested = True
        self.status_tb.Text = u"Cancelling - Revit stops at its next " \
                              u"progress step..."

    # -- status bar ----------------------------------------------------------
    def pump(self):
        """Let WPF redraw the window while Revit is busy."""
        try:
            self.Dispatcher.Invoke(Action(lambda: None),
                                   DispatcherPriority.Background)
        except Exception:
            pass

    def set_status(self, text, value=None, indeterminate=False):
        self.status_tb.Text = text
        self.progress_bar.Visibility = DB_VISIBLE
        self.progress_bar.IsIndeterminate = bool(indeterminate)
        if value is not None:
            self.progress_bar.Value = max(0.0, min(100.0, value))
        self.pump()

    def hide_progress(self, text=None):
        self.progress_bar.Visibility = DB_COLLAPSED
        if text is not None:
            self.status_tb.Text = text

    # -- chrome --------------------------------------------------------------
    def header_drag(self, sender, args):
        try:
            self.DragMove()
        except Exception:
            pass

    def minimize_click(self, sender, args):
        self.WindowState = WindowState.Minimized

    def close_click(self, sender, args):
        if getattr(self, "exporting", False):
            self.cancel_click(None, None)
            return
        self.Close()


try:
    CobieWindow().ShowDialog()
except Exception:
    forms.alert(u"COBie Export failed:\n\n" + traceback.format_exc())

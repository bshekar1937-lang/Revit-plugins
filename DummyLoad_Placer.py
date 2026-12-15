# -*- coding: utf-8 -*-
__title__ = "Dummy Load Placer"
__doc__ = (
    "Find the rooms whose Short Name parameter has a value (e.g. AK-B), "
    "place a dummy load family in each, circuit it to the DB "
    "already standing in that room and remove the DB's old bulk loads. "
    "Works level by level with a live 3D preview and Keep / Undo."
)

# =============================================================================
# DUMMY LOAD PLACER  -  fully automatic, nothing to pick
# -----------------------------------------------------------------------------
# What it does
#   1. ARCHITECTURAL MODEL - the rooms are read from the architectural link
#      (detected automatically the first time: AR / ARCH in its name, with
#      rooms; can be changed in the list or with "Pick link in view").
#      "This model + all linked models" and "This model only" are offered
#      too. Each linked room is mapped to the level of this model nearest
#      to its own level; the DB inside it is found through the link's
#      position.
#   2. ROOM FILTER - every room on the ticked LEVELS whose "Short Name"
#      parameter has a value (e.g. "AK-B") is used; rooms with an empty
#      Short Name are skipped. Optionally list short names ("AK-B, AK-C")
#      to use only those. Name-search rules are also available.
#   3. LOAD PER APARTMENT TYPE - the preview lists every Short Name value
#      (= apartment type) with its room type, number of loads, an editable
#      load value and the total. Each dummy load gets the load of its type;
#      empty = default load. Values are remembered.
#   4. PLACE - press Place loads: a dummy load is placed on the REFERENCE
#      POINT of every qualifying room. No picking or selecting.
#      PHASE by the DB: a load on a TPN board gets the 3-phase dummy
#      family, on an SPN board the single-phase one (TPN / SPN read from
#      the board's family / type name, else its distribution system).
#      Rooms without a DB fall back to room-name words (e.g. APARTMENT).
#   5. CONNECT - each dummy load is circuited to the room's DB, always on
#      the same level (L04 = H L04), whatever its distance to the load:
#        1. the DB inside the room OUTLINE (2D, read from the room's
#           boundary - independent of room height / volume / phase);
#        2. else the DB whose LOCATION names the room ("... ROOM 422");
#        3. else the DB numbered after the room (DB-A1-L01-21 -> 121);
#        4. else the room whose outline is nearest to the DB, up to the
#           distance set in the dialog (default 1500 mm) - boards in a
#           thick wall or recessed entrance. All rooms compete.
#      ("one load per DB" when a room has several; or <No circuit> / a
#      fixed panel.) The preview shows how each DB was matched.
#   6. REPLACE BULK / SPARE LOADS - spare circuits whose Load Name
#      contains one of the names (default "Bulk Load, Spare" - also empty
#      spares unless "Keep empty spare ways" is ticked) and families with
#      that name are
#      removed
#      from a DB only once its dummy load is CONNECTED (a full DB gets its
#      bulk load removed first and the connection retried - kept only if
#      it works). A DB whose dummy cannot connect keeps its bulk load.
#      Phase: TPN in the DB's TYPE name = 3-phase dummy, SPN = single-
#      phase (family name, then the distribution system, only when the type
#      name says neither). A DB without a system gets one of that phase;
#      if Revit still refuses, the load is swapped 1PH <-> 3PH and retried.
#      The log lists the bulk-load result per DB.
#      NO DISTRIBUTION SYSTEM - Revit refuses every circuit on a DB without
#      one. Such DBs get the system most used by boards of the same family
#      type (else the most used one of their phase, TPN = 3-ph / SPN =
#      1-ph), or a system chosen in the dialog - as the FIRST step, before
#      the loads are placed, so the 1PH / 3PH family follows the real
#      system and the assignment is kept even if a circuit fails.
#      SAFE TO RUN AGAIN - a room whose DB already has a dummy load is
#      skipped (no second dummy), but its bulk / spare loads are still
#      removed - so a second run just cleans up.
#   7. PREVIEW - live 3D view cut to the ticked levels (DBs blue, bulk loads
#      red), summary tiles and tables. After placing, a result window shows
#      the new loads (green = connected, orange = not): KEEP or UNDO ALL.
#   8. SAFE - one undo step for everything. Placing, bulk-load removal and
#      circuiting run as separate transactions with Revit errors resolved,
#      so a DB problem can never undo the placed loads. Workshared: DBs and
#      spares are borrowed first; anything owned by others is reported.
#      A per-room log (clickable ids) goes to the pyRevit output window and
#      the placed loads are selected and zoomed to when kept.
#
# Face-hosted and wall/ceiling-hosted dummy families are not listed: they
# need a host face.
#
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import (
    CircuitType, ElectricalPhase, ElectricalSystem, ElectricalSystemType,
    PanelScheduleView
)
from Autodesk.Revit.DB.Structure import StructuralType
from Autodesk.Revit.Exceptions import OperationCanceledException
from Autodesk.Revit.UI import PreviewControl
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType
from pyrevit import forms, revit, script

import clr
clr.AddReference("System")
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
from System.Collections.Generic import List
from System.Windows import (
    FontWeights, GridLength, GridUnitType, TextTrimming, TextWrapping,
    Thickness, VerticalAlignment, Visibility
)
from System.Windows.Controls import (
    Border, CheckBox, ColumnDefinition, Grid, TextBlock
)
from System.Windows.Media import BrushConverter


doc = revit.doc
uidoc = revit.uidoc

TITLE = "Dummy Load Placer"
PREVIEW_VIEW_NAME = "Dummy Load Preview"
MAX_WITHOUT_ASKING = 300        # confirm before placing more than this
STOREY_FALLBACK_MM = 4000.0     # section box height above the top level
MARGIN_MM = 2000.0              # section box margin around the work
SECOND_LOAD_STEP_MM = 600.0     # spacing of extra loads in a multi-DB room
ROOM_PROBE_MM = 500.0           # height above level used for room tests

PLACEABLE_CATEGORIES = (
    DB.BuiltInCategory.OST_ElectricalFixtures,
    DB.BuiltInCategory.OST_ElectricalEquipment,
    DB.BuiltInCategory.OST_MechanicalEquipment,
    DB.BuiltInCategory.OST_GenericModel,
    DB.BuiltInCategory.OST_LightingDevices,
)

# Family placement types that can be placed with a point + level.
FREE_PLACEMENT = (
    DB.FamilyPlacementType.OneLevelBased,
    DB.FamilyPlacementType.WorkPlaneBased,
    DB.FamilyPlacementType.TwoLevelsBased,
)

MODES = (
    "Rooms (architectural model)",
    "MEP spaces",
)
MODE_ROOMS, MODE_SPACES = range(2)
ROOM_MODES = (MODE_ROOMS, MODE_SPACES)

SOURCE_ALL = "This model + all linked models"
SOURCE_HOST = "This model only"

SHORT_MODES = (
    "Parameter has a value (list = only these values)",
    "Parameter contains a short name as a word",
    "Parameter contains a short name anywhere",
    "Parameter equals a short name",
)
SHORT_HAS_VALUE, SHORT_WORD, SHORT_ANYWHERE, SHORT_EQUALS = range(4)

NO_PANEL = "<No circuit>"
AUTO_DIST = "<Automatic - what boards of the same type use>"
NO_THREE_PHASE = "<None - single-phase everywhere>"
SAME_ROOM = "<DB in the same room>"

COLOR_PANEL = (37, 99, 235)         # blue   - DB receiving a dummy load
COLOR_BULK = (220, 38, 38)          # red    - bulk load to be removed
COLOR_LOAD_OK = (22, 163, 74)       # green  - load circuited
COLOR_LOAD_FREE = (234, 88, 12)     # orange - load not circuited

DEFAULT_SETTINGS = {
    "family_name": "",
    "family3_name": "",
    "three_phase_words": "APARTMENT",
    "phase_rule": "0",
    "read_from": "0",
    "levels": "",
    "short_param": "Short Name",
    "room_type_param": "Room Type",
    "arch_link": "",
    "shorts": "",
    "short_rule": "0",
    "circuit": SAME_ROOM,
    "one_per_panel": "1",
    "remove_bulk": "1",
    "remove_names": "Bulk Load, Spare",
    "keep_empty_spares": "0",
    "skip_existing": "1",
    "db_prefix": "DB-",
    "db_reach_mm": "1500",
    "assign_dist": "1",
    "fix_dist": "0",
    "dist_choice": AUTO_DIST,
    "offset_mm": "0",
    "load_param": "Apparent Load",
    "load_value": "1000",
    "type_loads": "",
    "mark_prefix": "DL-",
    "mark_start": "1",
    "comments": "Dummy load {short}",
}

COMMENT_TOKENS = "{room} {number} {short} {panel} {level} {mark}"


# =============================================================================
# Helpers
# =============================================================================
def mm_to_internal(value):
    return DB.UnitUtils.ConvertToInternalUnits(value, DB.UnitTypeId.Millimeters)


def element_id_value(element_id):
    """Revit 2024+ has ElementId.Value; IntegerValue was removed in 2026."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def element_name(element):
    parameter = element.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
    if parameter is not None and parameter.AsString():
        return parameter.AsString()
    return DB.Element.Name.GetValue(element)


def symbol_label(symbol):
    return u"{} : {} : {}".format(
        symbol.Category.Name if symbol.Category else "?",
        symbol.Family.Name,
        element_name(symbol),
    )


def family_and_type(element):
    """'Family : Type' of an instance (empty for non-family elements)."""
    symbol = getattr(element, "Symbol", None)
    if symbol is None:
        return element.Name or u""
    return u"{} : {}".format(symbol.Family.Name, element_name(symbol))


def parse_float(text, label, allow_negative=False, minimum=None):
    try:
        value = float(str(text).strip().replace(",", "."))
    except ValueError:
        raise ValueError(u"'{}' must be a number.".format(label))
    if not allow_negative and value < 0:
        raise ValueError(u"'{}' cannot be negative.".format(label))
    if minimum is not None and value < minimum:
        raise ValueError(u"'{}' must be at least {}.".format(label, minimum))
    return value


def parse_int(text, label):
    try:
        return int(str(text).strip())
    except ValueError:
        raise ValueError(u"'{}' must be a whole number.".format(label))


def normalise(text):
    return u" ".join((text or u"").split()).upper()


def parse_type_loads(text):
    """'AK-B=1500;AK-C=2000' -> {'AK-B': '1500', 'AK-C': '2000'}."""
    loads = {}
    for item in (text or u"").split(";"):
        if "=" in item:
            key, value = item.rsplit("=", 1)
            if key.strip():
                loads[normalise(key)] = value.strip()
    return loads


def format_type_loads(loads):
    return u";".join(u"{}={}".format(k, v) for k, v in sorted(loads.items())
                     if str(v).strip())


def load_for(target, values):
    """Load value for the target's apartment type, else the default."""
    return values["type_loads"].get(normalise(target.short),
                                    values["load_value"])


PHASE_HINT_3 = re.compile(r"(3\s*-?\s*PH|THREE|3P\b|TPN|400\s*V)")


def guess_three_phase(labels):
    """Index of the family type that looks 3-phase, -1 if none."""
    for index, label in enumerate(labels):
        if PHASE_HINT_3.search(label.upper()):
            return index
    return -1


PHASE_RULES = (
    "By the DB type name: TPN = 3-phase, SPN = single-phase",
    "By the room name (words below)",
)
PHASE_BY_DB, PHASE_BY_ROOM = range(2)
DB_HINT_3 = re.compile(r"(TPN|TP\s*&\s*N|3\s*-?\s*PH|THREE\s*PHASE|400\s*V)")
DB_HINT_1 = re.compile(r"(SPN|SP\s*&\s*N|1\s*-?\s*PH|SINGLE\s*PHASE|230\s*V)")
_db_phase_cache = {}


def dist_phase(dist):
    if dist is None:
        return None
    try:
        return 3 if dist.ElectricalPhase == ElectricalPhase.ThreePhase else 1
    except Exception:
        return None


def system_phase(panel):
    """Phase of the DB's distribution system, None when it has none."""
    try:
        parameter = panel.get_Parameter(
            DB.BuiltInParameter.RBS_FAMILY_CONTENT_DISTRIBUTION_SYSTEM)
        return dist_phase(doc.GetElement(parameter.AsElementId()))
    except Exception:
        return None


def db_phase(panel):
    """3 or 1 for a DB, None if unknown:
    1. TPN / SPN (or 3PH / 1PH, 400V / 230V...) in its family or type
       name - the rule: TPN board = 3-phase load, SPN board = 1-phase;
    2. else the phase of its distribution system."""
    if panel is None:
        return None
    key = element_id_value(panel.Id)
    if key in _db_phase_cache:
        return _db_phase_cache[key]
    phase = name_phase(panel)
    if phase is None:
        phase = system_phase(panel)
    _db_phase_cache[key] = phase
    return phase


def phase_source(panel):
    if panel is None:
        return u""
    phase = name_phase(panel)
    if phase is not None:
        return u"TPN" if phase == 3 else u"SPN"
    phase = system_phase(panel)
    if phase is not None:
        return u"3-ph system" if phase == 3 else u"1-ph system"
    return u""


def room_wants_three_phase(target, values):
    words = values.get("three_phase_words") or []
    if not words or target.area is None:
        return False
    name = normalise(parameter_text(target.area, "Name"))
    return any(word in name for word in words)


def is_three_phase_room(target, values):
    """By the DB (TPN = 3-phase, SPN = single-phase); a room without a DB,
    or a DB of unknown type, falls back to the room-name words."""
    if values.get("phase_rule", PHASE_BY_DB) == PHASE_BY_DB and \
            target.panel is not None:
        phase = db_phase(target.panel)
        if phase is not None:
            return phase == 3
    return room_wants_three_phase(target, values)


def symbol_for(target, values):
    if values.get("symbol3") is not None and is_three_phase_room(target,
                                                                 values):
        return values["symbol3"]
    return values["symbol"]


def phase_label(target, values):
    if values.get("symbol3") is None:
        return u"1PH"
    three = is_three_phase_room(target, values)
    label = u"3PH" if three else u"1PH"
    if values.get("phase_rule", PHASE_BY_DB) == PHASE_BY_DB and \
            target.panel is not None and db_phase(target.panel) is not None:
        return label + u" ({})".format(phase_source(target.panel))
    return label


def parameter_text(element, name):
    """Text of a named parameter; 'Name' / 'Number' / 'Panel Name' fall back
    to the built-ins so the defaults work in any Revit language."""
    parameter = element.LookupParameter(name)
    if parameter is None:
        fallback = {
            "name": DB.BuiltInParameter.ROOM_NAME,
            "number": DB.BuiltInParameter.ROOM_NUMBER,
            "panel name": DB.BuiltInParameter.RBS_ELEC_PANEL_NAME,
        }.get(name.strip().lower())
        if fallback is not None:
            parameter = element.get_Parameter(fallback)
    if parameter is None or not parameter.HasValue:
        return u""
    if parameter.StorageType == DB.StorageType.String:
        return parameter.AsString() or u""
    return parameter.AsValueString() or u""


def panel_label(panel):
    if panel is None:
        return u""
    return parameter_text(panel, "Panel Name") or u"{} [{}]".format(
        panel.Name, element_id_value(panel.Id))


def to_brush(rgb):
    return BrushConverter().ConvertFromString(
        "#{:02X}{:02X}{:02X}".format(*rgb))


def load_settings():
    settings = dict(DEFAULT_SETTINGS)
    try:
        config = script.get_config()
    except Exception:
        return settings, None
    for key in DEFAULT_SETTINGS:
        try:
            stored = config.get_option(key, None)
        except Exception:
            stored = None
        if stored is not None:
            settings[key] = stored
    return settings, config


def save_settings(config, settings):
    if config is None:
        return
    try:
        for key, value in settings.items():
            setattr(config, key, value)
        script.save_config()
    except Exception:
        pass    # remembering settings is only a convenience


# =============================================================================
# Model queries
# =============================================================================
def placeable_symbols():
    symbols = []
    for category in PLACEABLE_CATEGORIES:
        collector = (
            DB.FilteredElementCollector(doc)
            .OfCategory(category)
            .OfClass(DB.FamilySymbol)
        )
        for symbol in collector:
            try:
                if symbol.Family.FamilyPlacementType in FREE_PLACEMENT:
                    symbols.append(symbol)
            except Exception:
                continue

    def sort_key(symbol):
        label = symbol_label(symbol).lower()
        preferred = "dummy" in label
        return (0 if preferred else 1, label)

    return sorted(symbols, key=sort_key)


def all_levels():
    levels = DB.FilteredElementCollector(doc).OfClass(DB.Level).ToElements()
    return sorted(levels, key=level_z)


def all_panels():
    panels = (
        DB.FilteredElementCollector(doc)
        .OfCategory(DB.BuiltInCategory.OST_ElectricalEquipment)
        .WhereElementIsNotElementType()
        .ToElements()
    )
    return sorted(panels, key=lambda panel: panel_label(panel).lower())


def element_level_id(element):
    level_id = element.LevelId
    if level_id is not None and level_id != DB.ElementId.InvalidElementId:
        return level_id
    for built_in in (DB.BuiltInParameter.FAMILY_LEVEL_PARAM,
                     DB.BuiltInParameter.INSTANCE_REFERENCE_LEVEL_PARAM,
                     DB.BuiltInParameter.SCHEDULE_LEVEL_PARAM):
        parameter = element.get_Parameter(built_in)
        if parameter is not None:
            value = parameter.AsElementId()
            if value is not None and value != DB.ElementId.InvalidElementId:
                return value
    return DB.ElementId.InvalidElementId


def element_point(element):
    location = element.Location
    if isinstance(location, DB.LocationPoint):
        return location.Point
    box = element.get_BoundingBox(None)
    if box is not None:
        return (box.Min + box.Max) * 0.5
    return None


def is_placed_area(element):
    return (getattr(element, "Area", 0) > 0 and
            isinstance(element.Location, DB.LocationPoint))


class AreaRef(object):
    """A room or MEP space in this model OR in a linked model, with its
    position and level expressed in THIS model. Parameter reads are passed
    to the real element, so parameter_text() works on it."""

    def __init__(self, element, level, link=None, floor_z=None):
        self.element = element
        self.level = level                      # host Level
        self.link = link                        # RevitLinkInstance or None
        # Real floor height of the room in THIS model's coordinates.
        if floor_z is None and level is not None:
            floor_z = level_z(level)
        self.floor_z = floor_z
        if link is not None:
            self.transform = link.GetTotalTransform()
            self.inverse = self.transform.Inverse
        else:
            self.transform = self.inverse = None
        point = element.Location.Point
        self.point = self.transform.OfPoint(point) if self.transform \
            else point

    def LookupParameter(self, name):
        return self.element.LookupParameter(name)

    def get_Parameter(self, built_in):
        return self.element.get_Parameter(built_in)

    @property
    def key(self):
        link_id = element_id_value(self.link.Id) if self.link else 0
        return (link_id, element_id_value(self.element.Id))

    @property
    def source(self):
        return self.link.Name.split(":")[0].strip() if self.link else u""

    def contains(self, host_point):
        point = self.inverse.OfPoint(host_point) if self.inverse \
            else host_point
        try:
            if isinstance(self.element, DB.Architecture.Room):
                return self.element.IsPointInRoom(point)
            return self.element.IsPointInSpace(point)
        except Exception:
            return False

    @property
    def loops(self):
        """The room outline in plan, in THIS model's coordinates:
        [[(x, y), ...], ...] (curved edges tessellated). Read from the
        room's boundary, so it does not depend on room height, volume
        computation or phase."""
        if getattr(self, "_loops", None) is None:
            loops = []
            try:
                options = DB.SpatialElementBoundaryOptions()
                for loop in self.element.GetBoundarySegments(options):
                    points = []
                    for segment in loop:
                        for p in segment.GetCurve().Tessellate():
                            q = self.transform.OfPoint(p) if self.transform \
                                else p
                            if not points or \
                                    abs(points[-1][0] - q.X) > 1e-6 or \
                                    abs(points[-1][1] - q.Y) > 1e-6:
                                points.append((q.X, q.Y))
                    if len(points) >= 3:
                        loops.append(points)
            except Exception:
                loops = []
            self._loops = loops
        return self._loops

    def plan_distance(self, x, y):
        """0 when (x, y) is inside the outline (plan), else the distance to
        the nearest edge; None when the outline cannot be read."""
        loops = self.loops
        if not loops:
            return None
        inside = False
        best = None
        for points in loops:
            count = len(points)
            for i in range(count):
                x1, y1 = points[i]
                x2, y2 = points[(i + 1) % count]
                if (y1 > y) != (y2 > y):        # even-odd rule (holes ok)
                    cross = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
                    if x < cross:
                        inside = not inside
                dx, dy = x2 - x1, y2 - y1
                length = dx * dx + dy * dy
                t = 0.0 if length < 1e-12 else max(0.0, min(1.0, (
                    (x - x1) * dx + (y - y1) * dy) / length))
                px, py = x1 + t * dx - x, y1 + t * dy - y
                distance = (px * px + py * py) ** 0.5
                if best is None or distance < best:
                    best = distance
        return 0.0 if inside else best


def loaded_links():
    links = []
    for link in DB.FilteredElementCollector(doc).OfClass(
            DB.RevitLinkInstance):
        try:
            if link.GetLinkDocument() is not None:
                links.append(link)
        except Exception:
            continue
    return links


def level_z(level):
    """Level height in INTERNAL coordinates (the ones geometry uses).
    Level.Elevation follows the 'Elevation Base' (project base point /
    survey point), which differs between models - never compare that."""
    try:
        return level.ProjectElevation
    except Exception:
        return level.Elevation


LEVEL_TOLERANCE_MM = 300.0


def host_level_for(z, levels, name=None):
    """The level of THIS model a linked room belongs to:
    1. a level with the same name as the room's level in the link;
    2. else the highest level at or below the room's real height z
       (internal coordinates), with a small tolerance;
    3. else the nearest level."""
    if not levels:
        return None
    if name:
        key = normalise(name)
        for level in levels:
            if normalise(level.Name) == key:
                return level
    tolerance = mm_to_internal(LEVEL_TOLERANCE_MM)
    below = [l for l in levels if level_z(l) <= z + tolerance]
    if below:
        return max(below, key=level_z)
    return min(levels, key=lambda level: abs(level_z(level) - z))


def area_sources(source):
    """[(document, link instance or None)] to search for rooms / spaces.
    source: SOURCE_ALL, SOURCE_HOST or one RevitLinkInstance."""
    if source == SOURCE_HOST:
        return [(doc, None)]
    if source == SOURCE_ALL:
        return [(doc, None)] + [(l.GetLinkDocument(), l)
                                for l in loaded_links()]
    return [(source.GetLinkDocument(), source)]


def make_area(element, link, levels):
    """AreaRef with the element's level mapped to a level of THIS model."""
    if link is None:
        return AreaRef(element, doc.GetElement(element.LevelId))
    link_level = element.Document.GetElement(element.LevelId)
    if link_level is None:
        return None
    # Real height of the room's level in THIS model's coordinates.
    transform = link.GetTotalTransform()
    origin = element.Location.Point
    z = transform.OfPoint(DB.XYZ(origin.X, origin.Y,
                                 level_z(link_level))).Z
    return AreaRef(element, host_level_for(z, levels, link_level.Name), link,
                   floor_z=z)


def all_areas(category, source):
    """Every placed room / space in the chosen source(s), each mapped to a
    level of THIS model."""
    levels = all_levels()
    areas = []
    for source_doc, link in area_sources(source):
        if source_doc is None:
            continue
        for element in (DB.FilteredElementCollector(source_doc)
                        .OfCategory(category)
                        .WhereElementIsNotElementType()):
            if is_placed_area(element):
                area = make_area(element, link, levels)
                if area is not None:
                    areas.append(area)
    return areas


def same_height(level_a, level_b):
    """Two levels at the same height count as the same floor - a model can
    have e.g. 'L02' (electrical) and 'H L02' (copied from the arch link)."""
    if level_a is None or level_b is None:
        return False
    return abs(level_z(level_a) - level_z(level_b)) <= \
        mm_to_internal(LEVEL_TOLERANCE_MM)


def on_ticked_level(area, levels):
    return area.level is not None and any(
        same_height(area.level, level) for level in levels)


def areas_on_levels(category, level_ids, source):
    levels = [doc.GetElement(i) for i in level_ids]
    return [a for a in all_areas(category, source)
            if on_ticked_level(a, levels)]


def unloaded_link_names():
    names = []
    for link_type in DB.FilteredElementCollector(doc).OfClass(
            DB.RevitLinkType):
        try:
            if not DB.RevitLinkType.IsLoaded(doc, link_type.Id):
                names.append(element_name(link_type))
        except Exception:
            continue
    return names


ARCH_HINT = re.compile(r"(^|[^A-Z])(AR|ARC|ARCH|ARCHI|ARCHITECT\w*)"
                       r"([^A-Z]|$)")


def guess_arch_link(links):
    """Name of the link that looks architectural (AR / ARCH in its name)
    and has rooms; '' if none."""
    best = u""
    for link in links:
        name = link.Name
        if ARCH_HINT.search(name.upper()):
            try:
                has_rooms = DB.FilteredElementCollector(
                    link.GetLinkDocument()).OfCategory(
                    DB.BuiltInCategory.OST_Rooms).GetElementCount() > 0
            except Exception:
                has_rooms = False
            if has_rooms:
                return name
            best = best or name
    if best:
        return best
    for link in links:     # else the first link that has rooms
        try:
            if DB.FilteredElementCollector(link.GetLinkDocument()).OfCategory(
                    DB.BuiltInCategory.OST_Rooms).GetElementCount():
                return link.Name
        except Exception:
            continue
    return u""


class LinkFilter(ISelectionFilter):
    def AllowElement(self, element):
        return isinstance(element, DB.RevitLinkInstance)

    def AllowReference(self, reference, point):
        return False


def area_diagnostics(category, levels, room_filter, source):
    """Lines telling, per model, what was found - shown when nothing
    qualifies, so the reason is visible."""
    label = "rooms" if category == DB.BuiltInCategory.OST_Rooms \
        else "spaces"
    lines = []
    areas = all_areas(category, source)
    groups = {}
    for area in areas:
        groups.setdefault(area.source or u"This model", []).append(area)
    for source_doc, link in area_sources(source):
        name = link.Name.split(":")[0].strip() if link else u"This model"
        groups.setdefault(name, [])
    for name in sorted(groups):
        items = groups[name]
        on_levels = [a for a in items if on_ticked_level(a, levels)]
        with_param = [a for a in on_levels
                      if a.LookupParameter(room_filter.room_param)
                      is not None]
        with_value = [a for a in on_levels
                      if parameter_text(a, room_filter.room_param).strip()]
        lines.append(
            u"{}: {} {} - {} on the ticked levels, {} with a '{}' "
            u"parameter, {} with a value".format(
                name, len(items), label, len(on_levels), len(with_param),
                room_filter.room_param, len(with_value)))
    unloaded = unloaded_link_names()
    if unloaded:
        lines.append(u"Links NOT loaded (reload them in Manage Links): "
                     + u", ".join(unloaded))
    return u"\n".join(lines)


PANEL_RINGS_MM = (150.0, 300.0, 600.0)  # search rings around a DB
PANEL_LOCATION_PARAMS = ("Location", "Room", "Room Name")


def panel_probe_rings(panel):
    """[(distance mm, [points])] around the DB: its insertion point, then
    rings of 150 / 300 / 600 mm in 8 directions. In each ring the point in
    FRONT of the DB comes first (a wall-mounted board faces the room it
    serves), then the point behind it, then the others - so the front
    direction only decides between rooms reached at the same distance,
    and a family whose 'front' points into the wall still works."""
    point = element_point(panel)
    if point is None:
        return []
    front = None
    facing = getattr(panel, "FacingOrientation", None)
    if facing is not None:
        flat = DB.XYZ(facing.X, facing.Y, 0)
        if flat.GetLength() > 1e-6:
            front = flat.Normalize()
    if front is None:
        front = DB.XYZ.BasisX
    side = DB.XYZ(-front.Y, front.X, 0)
    directions = [front, front.Negate(), side, side.Negate(),
                  (front + side).Normalize(), (front - side).Normalize(),
                  (side - front).Normalize(), (front + side).Negate()
                  .Normalize()]
    rings = [(0.0, [point])]
    for distance in PANEL_RINGS_MM:
        step = mm_to_internal(distance)
        rings.append((distance, [point + d * step for d in directions]))
    return rings


def panel_floor_z(panel, levels):
    """Height of the floor the DB stands on (its level, else the level
    under its insertion point)."""
    level = doc.GetElement(element_level_id(panel))
    if isinstance(level, DB.Level):
        return level_z(level)
    point = element_point(panel)
    if point is None:
        return None
    level = host_level_for(point.Z, levels)
    return level_z(level) if level is not None else None


def panel_location_text(panel):
    for name in PANEL_LOCATION_PARAMS:
        text = parameter_text(panel, name).strip()
        if text:
            return normalise(text)
    return u""


def area_matches_text(area, text):
    """True when a DB's Location text names this room, e.g.
    'STANDARD TWIN ROOM 605' for room 605 'STANDARD TWIN ROOM'."""
    if not text:
        return False
    number = normalise(parameter_text(area, "Number"))
    name = normalise(parameter_text(area, "Name"))
    if number and re.search(u"(?<![A-Z0-9]){}(?![A-Z0-9])".format(
            re.escape(number)), text):
        return not name or name in text or len(number) >= 3
    return False


FLOOR_MERGE_MM = 50.0          # rooms within 50 mm height = one floor
ABOVE_FLOOR_MM = 300.0         # a DB may stand slightly below its floor


def room_floors(areas):
    """[(floor height, [rooms])] sorted by height - floors are taken from
    the ROOMS themselves (their level height in this model), so level
    names or a second set of levels do not matter."""
    floors = []
    merge = mm_to_internal(FLOOR_MERGE_MM)
    for area in sorted([a for a in areas if a.floor_z is not None],
                       key=lambda a: a.floor_z):
        z = area.floor_z
        if floors and abs(floors[-1][0] - z) <= merge:
            floors[-1][1].append(area)
        else:
            floors.append((z, [area]))
    return floors


def rooms_on_floor_of(panel, floors):
    """Rooms of the floor the DB really stands on: the highest room floor
    at or below the DB's insertion point (from its actual height - not
    from its level, which may differ from the rooms' level by a finish /
    slab offset)."""
    point = element_point(panel)
    if point is None or not floors:
        return []
    allowance = mm_to_internal(ABOVE_FLOOR_MM)
    below = [f for f in floors if f[0] <= point.Z + allowance]
    if not below:
        return []
    return below[-1][1]


def nearest_panel_text(area, panels):
    """'nearest: DB-.. 2.4 m, 0.1 m lower' - shown for a room without a DB
    so the reason is visible."""
    centre = area.point
    floor = area.floor_z if area.floor_z is not None else centre.Z
    best = None
    for panel in panels:
        point = element_point(panel)
        if point is None or not same_floor(panel, area):
            continue                    # only DBs of the room's own floor
        plan = area.plan_distance(point.X, point.Y)
        if plan is None:
            plan = DB.XYZ(point.X, point.Y, 0).DistanceTo(
                DB.XYZ(centre.X, centre.Y, 0))
        if best is None or plan < best[0]:
            best = (plan, panel, point.Z - floor)
    if best is None:
        return u"no DB on this floor (check 'DB name starts with')"
    to_m = 0.3048
    owner = PANEL_OWNER.get(element_id_value(best[1].Id))
    went = u", given to room {} by {}".format(*owner) if owner else \
        u", not matched to any room"
    return u"no DB in this room (nearest {} {:.2f} m from the outline{})".format(
        panel_label(best[1]), best[0] * to_m, went)


LEVEL_NUMBER = re.compile(r"(\d+)(?!.*\d)")


def level_number(name):
    """'L04' / 'H L04' / 'Level 4' -> 4; None when the name has no number."""
    match = LEVEL_NUMBER.search(name or u"")
    return int(match.group(1)) if match else None


def area_level_numbers(area):
    """Level numbers of a room: of its level in this model and of its own
    level in the link."""
    numbers = set()
    if area.level is not None:
        numbers.add(level_number(area.level.Name))
    try:
        own = area.element.Document.GetElement(area.element.LevelId)
        numbers.add(level_number(own.Name))
    except Exception:
        pass
    numbers.discard(None)
    return numbers


def panel_level_number(panel):
    level = doc.GetElement(element_level_id(panel))
    return level_number(level.Name) if isinstance(level, DB.Level) else None


def match_by_location(panel, areas, floor_rooms):
    """Room named in the DB's Location (e.g. 'STANDARD KING ROOM 422')
    ON THE DB'S LEVEL: first among the rooms of the floor the DB stands
    on, else among rooms whose level has the same number (L04 = H L04)."""
    text = panel_location_text(panel)
    if not text:
        return None
    for area in floor_rooms:
        if area_matches_text(area, text):
            return area
    number = panel_level_number(panel)
    if number is None:
        return None
    for area in areas:
        if number in area_level_numbers(area) and \
                area_matches_text(area, text):
            return area
    return None


def outline_distances(panel, floor_rooms):
    """[(distance, room)] from the DB to each room's outline in plan
    (0 = inside), nearest first. Rooms whose outline cannot be read fall
    back to Revit's room test."""
    point = element_point(panel)
    if point is None:
        return []
    found = []
    probe = mm_to_internal(ROOM_PROBE_MM)
    for area in floor_rooms:
        distance = area.plan_distance(point.X, point.Y)
        if distance is None:
            inside = area.contains(point) or area.contains(
                DB.XYZ(point.X, point.Y, area.floor_z + probe))
            distance = 0.0 if inside else None
        if distance is not None:
            found.append((distance, area))
    found.sort(key=lambda item: item[0])
    return found


def match_inside(panel, floor_rooms):
    """Room whose outline (plan) contains the DB."""
    found = outline_distances(panel, floor_rooms)
    if found and found[0][0] <= mm_to_internal(5.0):
        return found[0][1]
    return None


def match_nearest_outline(panel, floor_rooms, reach_mm):
    """Room whose outline is nearest to the DB, within reach_mm - a board
    in a thick wall or a recessed entrance, just outside the outline."""
    found = outline_distances(panel, floor_rooms)
    if found and found[0][0] <= mm_to_internal(reach_mm):
        return found[0][1]
    return None


def match_by_position(panel, floor_rooms, min_ring=0.0, max_ring=1e9):
    """Room whose outline contains the DB (at the DB's height and at the
    room's floor height), else the room reached first at 150 / 300 /
    600 mm around it (wall-mounted DBs sit in the wall)."""
    probe = mm_to_internal(ROOM_PROBE_MM)
    for distance, points in panel_probe_rings(panel):
        if distance < min_ring or distance > max_ring:
            continue
        for point in points:            # front first, then behind, sides
            for area in floor_rooms:
                if area.contains(point) or area.contains(
                        DB.XYZ(point.X, point.Y, area.floor_z + probe)):
                    return area
    return None


STOREY_MAX_MM = 6000.0         # a DB is never more than this above floor


def same_floor(panel, area):
    """Final check: the DB's level number agrees with the room's (when
    both are known) and the DB stands between the room's floor and one
    storey above it."""
    number = panel_level_number(panel)
    numbers = area_level_numbers(area)
    if number is not None and numbers and number not in numbers:
        return False
    point = element_point(panel)
    if point is None or area.floor_z is None:
        return True
    height = point.Z - area.floor_z
    return -mm_to_internal(ABOVE_FLOOR_MM) <= height <= \
        mm_to_internal(STOREY_MAX_MM)


STRICT_RING_MM = 150.0         # 'inside the room region'


def digits(text):
    return u"".join(ch for ch in (text or u"") if ch.isdigit())


def match_by_numbering(panel, floor_rooms):
    """Board numbered after its room: DB-A1-L01-21 on level 1 -> room 121,
    DB-D1-L10-05 on level 10 -> room 1005."""
    numbers = re.findall(r"\d+", panel_label(panel))
    if not numbers:
        return None
    tail = numbers[-1]
    level = panel_level_number(panel)
    if level is None:
        named = re.search(r"L(\d+)", normalise(panel_label(panel)))
        level = int(named.group(1)) if named else None
    if level is None:
        return None
    for area in floor_rooms:
        number = digits(parameter_text(area, "Number"))
        head = number[:-len(tail)] if number.endswith(tail) else u""
        if head and int(head) == level:
            return area
    return None


def assign_panels(areas, panels, reach_mm=1500.0):
    """{area key: [DBs]} - each DB goes to ONE room on its own level:
      1. POSITION: the room whose outline contains it (or within 150 mm);
      2. LOCATION: the room named in its Location parameter (L04 = H L04);
      3. NUMBERING: DB-..-L01-21 -> room 121;
      4. POSITION (wall): the room reached first at 300 / 600 mm around.
    All rooms on the levels compete, so a DB of a corridor / electrical
    room is never handed to an apartment."""
    result = {}
    methods = {}
    PANEL_OWNER.clear()
    floors = room_floors(areas)
    for panel in panels:
        floor_rooms = rooms_on_floor_of(panel, floors)
        number = panel_level_number(panel)
        if number is not None:
            # Hard rule: a DB on level 7 never serves a level 6 room.
            floor_rooms = [a for a in floor_rooms
                           if not area_level_numbers(a) or
                           number in area_level_numbers(a)]
        owner, method = None, u""
        for method, find in (
                (u"inside room", lambda: match_inside(panel, floor_rooms)),
                (u"position", lambda: match_by_position(
                    panel, floor_rooms, max_ring=STRICT_RING_MM)),
                (u"Location", lambda: match_by_location(
                    panel, areas, floor_rooms)),
                (u"numbering", lambda: match_by_numbering(
                    panel, floor_rooms)),
                (u"nearest outline", lambda: match_nearest_outline(
                    panel, floor_rooms, reach_mm))):
            owner = find()
            if owner is not None and not same_floor(panel, owner):
                owner = None            # safety net - wrong floor
            if owner is not None:
                break
        if owner is not None:
            result.setdefault(owner.key, []).append(panel)
            methods[element_id_value(panel.Id)] = method
            PANEL_OWNER[element_id_value(panel.Id)] = (
                parameter_text(owner, "Number"), method)
    for key, items in result.items():   # nearest to the room point first
        area = [a for a in areas if a.key == key][0]
        centre = area.point
        items.sort(key=lambda p: element_point(p).DistanceTo(
            DB.XYZ(centre.X, centre.Y, element_point(p).Z)))
    PANEL_MATCH_METHOD.clear()
    PANEL_MATCH_METHOD.update(methods)
    return result


PANEL_MATCH_METHOD = {}     # DB id -> 'Location' / 'position' (for tables)
PANEL_OWNER = {}            # DB id -> (room number, method)


# =============================================================================
# Short-name room filter
# =============================================================================
class RoomFilter(object):
    def __init__(self, room_param, shorts_text, mode):
        self.room_param = room_param
        self.mode = mode
        self.shorts = [normalise(s) for s in re.split(r"[,;\n]", shorts_text)
                       if s.strip()]

    @property
    def active(self):
        return self.mode == SHORT_HAS_VALUE or bool(self.shorts)

    def short_of(self, area):
        """The room's short name, '' if the room does not qualify.
        For the search rules with no list every room matches ('*')."""
        if area is None:
            return u""
        raw = parameter_text(area, self.room_param).strip()
        if self.mode == SHORT_HAS_VALUE:
            if not raw:
                return u""
            if self.shorts and normalise(raw) not in self.shorts:
                return u""
            return raw
        if not self.shorts:
            return u"*"
        value = normalise(raw)
        hits = []
        for short in self.shorts:
            if self.mode == SHORT_EQUALS:
                ok = value == short
            elif self.mode == SHORT_ANYWHERE:
                ok = short in value
            else:
                ok = re.search(u"(?<![A-Z0-9]){}(?![A-Z0-9])".format(
                    re.escape(short)), value) is not None
            if ok:
                hits.append(short)
        if not hits:
            return u""
        return max(hits, key=len)


# =============================================================================
# Bulk loads
# =============================================================================
def panel_circuits(panel):
    """Every circuit fed from the panel, INCLUDING spare circuits."""
    found = {}
    mep = panel.MEPModel
    if mep is not None:
        for getter in ("GetAssignedElectricalSystems", "GetElectricalSystems"):
            try:
                for system in getattr(mep, getter)():
                    if system.BaseEquipment is not None and \
                            system.BaseEquipment.Id == panel.Id:
                        found[element_id_value(system.Id)] = system
            except Exception:
                continue
    # Spare circuits are not always returned above - collect them directly.
    for system in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        try:
            if system.BaseEquipment is not None and \
                    system.BaseEquipment.Id == panel.Id:
                found[element_id_value(system.Id)] = system
        except Exception:
            continue
    return list(found.values())


def circuit_load_name(system):
    try:
        if system.LoadName:
            return system.LoadName
    except Exception:
        pass
    parameter = system.get_Parameter(DB.BuiltInParameter.RBS_ELEC_CIRCUIT_NAME)
    return (parameter.AsString() or u"") if parameter is not None else u""


def is_spare(system):
    try:
        return system.CircuitType == CircuitType.Spare
    except Exception:
        return False


def spare_load(system):
    """Apparent load on a spare circuit (any unit - only > 0 matters)."""
    try:
        return system.ApparentLoad
    except Exception:
        pass
    parameter = system.get_Parameter(DB.BuiltInParameter.RBS_ELEC_APPARENT_LOAD)
    try:
        return parameter.AsDouble() if parameter is not None else 0.0
    except Exception:
        return 0.0


def bulk_loads_on(panel, keyword, exclude_type_ids, loaded_only=True):
    """Bulk loads on the panel, two kinds:
      - SPARE circuits whose Load Name contains the keyword (a bulk load
        entered in the panel schedule, e.g. 'Bulk load' 2880 VA), and
      - load families circuited from the panel whose family / type name
        (or the circuit's Load Name) contains the keyword.
    Never returns the dummy load type being placed."""
    keys = [normalise(k) for k in re.split(r"[,;]", keyword or u"")
            if k.strip()]
    if not keys:
        return []
    found = []
    for system in panel_circuits(panel):
        load_name = normalise(circuit_load_name(system))
        name_hit = any(k in load_name for k in keys)
        if is_spare(system):
            if name_hit and (not loaded_only or spare_load(system) > 0):
                found.append(system)
            continue
        try:
            elements = list(system.Elements)
        except Exception:
            continue
        for element in elements:
            if element.Id == panel.Id:
                continue
            if element_id_value(element.GetTypeId()) in exclude_type_ids:
                continue
            if name_hit or any(k in normalise(family_and_type(element))
                               for k in keys):
                found.append(element)
    return found


def spare_va(system):
    try:
        return DB.UnitUtils.ConvertFromInternalUnits(
            spare_load(system), DB.UnitTypeId.VoltAmperes)
    except Exception:
        return None


def bulk_name(item):
    """Short name used for grouping: the spare's Load Name, or the
    family / type name of a load family."""
    if isinstance(item, ElectricalSystem):
        return circuit_load_name(item) or u"(no name)"
    return family_and_type(item)


def bulk_label(item):
    """'spare 'Bulk load' 2,880 VA' / 'family: Family : Type'."""
    if isinstance(item, ElectricalSystem):
        va = spare_va(item)
        return u"spare '{}'{}".format(
            circuit_load_name(item),
            u" {:,.0f} VA".format(va) if va else u"")
    return u"family " + family_and_type(item)


def schedule_views_of(panel):
    return [v for v in DB.FilteredElementCollector(doc).OfClass(
        PanelScheduleView) if not v.IsTemplate and v.GetPanel() == panel.Id]


def remove_spare(system):
    """Remove a spare circuit through the panel's schedule (the way Revit
    removes spares); a temporary schedule is made if the panel has none."""
    panel = system.BaseEquipment
    views = schedule_views_of(panel) if panel is not None else []
    temporary = None
    if panel is not None and not views:
        temporary = PanelScheduleView.CreateInstanceView(doc, panel.Id)
        views = [temporary]
    removed = False
    try:
        for view in views:
            body = view.GetTableData().GetSectionData(DB.SectionType.Body)
            for row in range(body.NumberOfRows):
                for column in range(body.NumberOfColumns):
                    try:
                        if view.GetCircuitIdByCell(row, column) != system.Id:
                            continue
                        if view.IsSpare(row, column):
                            view.RemoveSpare(row, column)
                            removed = True
                            break
                    except Exception:
                        continue
                if removed:
                    break
            if removed:
                break
    finally:
        if temporary is not None:
            try:
                doc.Delete(temporary.Id)
            except Exception:
                pass
    if not removed and doc.GetElement(system.Id) is not None:
        doc.Delete(system.Id)       # last resort
        removed = True
    return removed


def remove_bulk_loads(items):
    """Remove spare bulk-load circuits, delete bulk-load families and any
    circuit they leave empty. Returns (removed count, problems)."""
    problems = []
    removed = 0
    spares = [i for i in items if isinstance(i, ElectricalSystem)]
    elements = [i for i in items if not isinstance(i, ElectricalSystem)]

    seen = set()
    for system in spares:
        if element_id_value(system.Id) in seen:
            continue
        seen.add(element_id_value(system.Id))
        try:
            if remove_spare(system):
                removed += 1
        except Exception as error:
            problems.append(u"{}: {}".format(bulk_label(system), error))

    systems = {}
    for element in elements:
        mep = getattr(element, "MEPModel", None)
        try:
            for system in mep.GetElectricalSystems():
                systems[element_id_value(system.Id)] = system.Id
        except Exception:
            pass
    ids = List[DB.ElementId]()
    for element in elements:
        if element_id_value(element.Id) not in seen and \
                doc.GetElement(element.Id) is not None:
            seen.add(element_id_value(element.Id))
            ids.Add(element.Id)
    if ids.Count:
        try:
            doc.Delete(ids)
            removed += ids.Count
        except Exception as error:
            problems.append(str(error))
    doc.Regenerate()
    for system_id in systems.values():
        system = doc.GetElement(system_id)
        try:
            if system is not None and system.Elements.Size == 0:
                doc.Delete(system_id)
        except Exception:
            pass
    return removed, problems


# =============================================================================
# Targets
# =============================================================================
class Target(object):
    """One dummy load to place."""

    def __init__(self, point, level, area=None, short=u""):
        self.point = point
        self.level = level
        self.area = area
        self.short = short
        self.panel = None
        self.reason = ""
        self.instance = None
        self.mark = u""
        self.circuited = False
        self.circuit_error = ""
        self.place_error = ""
        self.phase = u""
        self.existing = None        # dummy already on this DB (skipped)
        self.load = None

    @property
    def room_label(self):
        if self.area is None:
            return u"-"
        return u"{} {}".format(
            parameter_text(self.area, "Number"),
            parameter_text(self.area, "Name")).strip() or u"-"

    def room_type(self, parameter_name):
        if self.area is None or not parameter_name:
            return u"-"
        return parameter_text(self.area, parameter_name).strip() or u"-"


def expand_targets(base_targets, values):
    """Filter by short name, attach the DB(s) in the room, and split a room
    with several DBs into one target per DB."""
    room_filter = values["room_filter"]
    circuit = values["circuit"]
    step = mm_to_internal(SECOND_LOAD_STEP_MM)
    result = []
    kept = []
    for target in base_targets:
        target.short = room_filter.short_of(target.area)
        if room_filter.active and not target.short:
            continue                    # room has no short name value
        if target.short == u"*":
            target.short = u""
        kept.append(target)
    owners = {}
    candidate_panels = []
    if circuit == SAME_ROOM:
        # ALL rooms on the levels compete for the DBs - so an SMDB in an
        # electrical room (no Short Name) belongs to that room and is never
        # handed to a neighbouring apartment.
        # ALL rooms of the model (every level): the floors must be complete,
        # else a DB on L09 would fall onto the only known floor (e.g. L06)
        # and be handed to the apartment stacked below it.
        rooms = all_areas(area_category(values["mode"]), values["source"])
        known = set(a.key for a in rooms)
        rooms += [t.area for t in kept
                  if t.area is not None and t.area.key not in known]
        prefixes = values.get("db_prefixes") or []
        candidate_panels = [p for p in values["panels"]
                            if not prefixes or any(
                                normalise(panel_label(p)).startswith(x)
                                for x in prefixes)]
        owners = assign_panels(rooms, candidate_panels,
                               values.get("db_reach_mm", 1500.0))
    for target in kept:
        if circuit is None:
            result.append(target)
            continue
        if circuit != SAME_ROOM:
            target.panel = circuit
            result.append(target)
            continue
        if target.area is None:
            target.reason = "not inside a room or space"
            result.append(target)
            continue
        panels = owners.get(target.area.key, [])
        if not panels:
            target.reason = nearest_panel_text(target.area, candidate_panels)
            result.append(target)
            continue
        if not values["one_per_panel"]:
            panels = panels[:1]
        for index, panel in enumerate(panels):
            point = target.point
            if index:
                point = DB.XYZ(point.X + index * step, point.Y, point.Z)
            level = target.level
            panel_level = doc.GetElement(element_level_id(panel))
            if isinstance(panel_level, DB.Level) and \
                    same_height(panel_level, level):
                level = panel_level     # keep the load on the DB's level
            copy = Target(point, level, target.area, target.short)
            copy.panel = panel
            if values.get("skip_existing", True):
                copy.existing = existing_dummy_on(panel, values)
            result.append(copy)
    return result


# =============================================================================
# Distribution system for DBs that have none
# =============================================================================
_dist_cache = {}


def panel_dist_system(panel):
    parameter = panel.get_Parameter(
        DB.BuiltInParameter.RBS_FAMILY_CONTENT_DISTRIBUTION_SYSTEM)
    if parameter is None:
        return None
    try:
        return doc.GetElement(parameter.AsElementId())
    except Exception:
        return None


def all_dist_systems():
    from Autodesk.Revit.DB.Electrical import DistributionSysType
    return sorted(DB.FilteredElementCollector(doc).OfClass(
        DistributionSysType).ToElements(), key=element_name)


def dist_usage():
    """{'type': {type id: {dist id: count}}, 'phase': {1|3: {dist id: n}}}
    from every DB that HAS a distribution system."""
    if "usage" in _dist_cache:
        return _dist_cache["usage"]
    by_type, by_phase = {}, {}
    for panel in all_panels():
        dist = panel_dist_system(panel)
        if dist is None:
            continue
        key = element_id_value(dist.Id)
        counts = by_type.setdefault(element_id_value(panel.GetTypeId()), {})
        counts[key] = counts.get(key, 0) + 1
        phase = 3 if dist.ElectricalPhase == ElectricalPhase.ThreePhase else 1
        counts = by_phase.setdefault(phase, {})
        counts[key] = counts.get(key, 0) + 1
    _dist_cache["usage"] = {"type": by_type, "phase": by_phase}
    return _dist_cache["usage"]


def name_phase(panel):
    """3 when the board's TYPE name says TPN (or 3PH / 400V...), 1 when it
    says SPN (or 1PH / 230V...); the family name is only checked when the
    type name says neither."""
    symbol = getattr(panel, "Symbol", None)
    names = []
    if symbol is not None:
        names.append(element_name(symbol))
        names.append(symbol.Family.Name)
    else:
        names.append(family_and_type(panel))
    for name in names:
        name = normalise(name)
        if DB_HINT_3.search(name):
            return 3
        if DB_HINT_1.search(name):
            return 1
    return None


def choose_dist_system(panel, values):
    """The distribution system to give a DB: it always has the phase the
    board's NAME asks for (TPN = 3-ph, SPN = 1-ph) when the name says so.
      1. the system chosen in the dialog (if its phase fits);
      2. the one most used by boards of the same family type, of that
         phase;
      3. the most used one of that phase in the model;
      4. the first system of that phase."""
    wanted = name_phase(panel)

    def fits(dist):
        return dist is not None and (wanted is None or
                                     dist_phase(dist) == wanted)
    fixed = values.get("dist_fixed")
    if fits(fixed):
        return fixed
    usage = dist_usage()

    def most_used(counts):
        best = None
        for key in sorted(counts, key=counts.get, reverse=True):
            dist = doc.GetElement(element_id_from_value(key))
            if fits(dist):
                best = dist
                break
        return best
    found = most_used(usage["type"].get(
        element_id_value(panel.GetTypeId()), {}))
    if found is None and wanted is not None:
        found = most_used(usage["phase"].get(wanted, {}))
    if found is None and wanted is not None:
        for dist in all_dist_systems():
            if dist_phase(dist) == wanted:
                found = dist
                break
    return found


def phase_conflict(panel):
    """Name says TPN but the system is 1-ph (or the reverse)."""
    named, system = name_phase(panel), system_phase(panel)
    return named is not None and system is not None and named != system


def element_id_from_value(value):
    """ElementId from an integer on every Revit version (Int64 from 2024)."""
    try:
        from System import Int64
        return DB.ElementId(Int64(value))
    except Exception:
        return DB.ElementId(int(value))


def dist_plan_text(panel, values):
    """Preview note for a DB without a distribution system."""
    if panel_dist_system(panel) is not None:
        if phase_conflict(panel):
            named = u"TPN" if name_phase(panel) == 3 else u"SPN"
            if values.get("fix_dist") and values.get("assign_dist", True):
                dist = choose_dist_system(panel, values)
                if dist is not None:
                    return u"  - {} board on a {}-ph system -> will get " \
                        u"'{}'".format(named, system_phase(panel),
                                       element_name(dist))
            return u"  - WARNING: {} board but its system is {}-phase".format(
                named, system_phase(panel))
        return u""
    if not values.get("assign_dist", True):
        return u"  - NO distribution system (cannot connect)"
    dist = choose_dist_system(panel, values)
    if dist is None:
        return u"  - NO distribution system, none to assign"
    return u"  - no distribution system -> will get '{}'".format(
        element_name(dist))


_existing_cache = {}


def existing_dummy_on(panel, values):
    """A dummy load (one of the chosen dummy types) already circuited to
    this DB - e.g. from an earlier run."""
    key = element_id_value(panel.Id)
    if key in _existing_cache:
        return _existing_cache[key]
    ids = set(element_id_value(s.Id) for s in
              (values["symbol"], values.get("symbol3")) if s is not None)
    found = None
    for system in panel_circuits(panel):
        try:
            for element in system.Elements:
                if element_id_value(element.GetTypeId()) in ids:
                    found = element
                    break
        except Exception:
            continue
        if found is not None:
            break
    _existing_cache[key] = found
    return found


def bulk_plan(targets, values):
    """{panel id: (panel, [bulk elements])} for the DBs receiving loads."""
    plan = {}
    if not values["remove_bulk"]:
        return plan
    exclude = set(element_id_value(s.Id) for s in
                  (values["symbol"], values.get("symbol3")) if s is not None)
    for target in targets:
        if target.panel is None:
            continue
        key = element_id_value(target.panel.Id)
        if key not in plan:
            plan[key] = (target.panel, bulk_loads_on(
                target.panel, values["bulk_keyword"], exclude,
                values.get("loaded_spares_only", False)))
    return plan


def bulk_elements(plan):
    elements = []
    for _, items in plan.values():
        elements.extend(items)
    return elements


# =============================================================================
# 3D preview view
# =============================================================================
def solid_fill_id():
    for pattern in DB.FilteredElementCollector(doc).OfClass(
            DB.FillPatternElement):
        try:
            if pattern.GetFillPattern().IsSolidFill:
                return pattern.Id
        except Exception:
            continue
    return DB.ElementId.InvalidElementId


def find_preview_view():
    for view in DB.FilteredElementCollector(doc).OfClass(DB.View3D):
        if not view.IsTemplate and view.Name == PREVIEW_VIEW_NAME:
            return view
    return None


def ensure_preview_view():
    """Return the reusable 3D view (creates it in its own transaction)."""
    view = find_preview_view()
    if view is not None:
        return view
    family_type = None
    for candidate in DB.FilteredElementCollector(doc).OfClass(
            DB.ViewFamilyType):
        if candidate.ViewFamily == DB.ViewFamily.ThreeDimensional:
            family_type = candidate
            break
    if family_type is None:
        return None
    with revit.Transaction("Create dummy load preview view"):
        view = DB.View3D.CreateIsometric(doc, family_type.Id)
        view.Name = PREVIEW_VIEW_NAME
        try:
            view.DisplayStyle = DB.DisplayStyle.ShadingWithEdges
            view.DetailLevel = DB.ViewDetailLevel.Fine
        except Exception:
            pass
    return view


def level_band(levels):
    bottom = min(level_z(level) for level in levels)
    highest = max(level_z(level) for level in levels)
    above = [level_z(level) for level in all_levels()
             if level_z(level) > highest + 1e-6]
    top = min(above) if above else highest + mm_to_internal(
        STOREY_FALLBACK_MM)
    return bottom - mm_to_internal(300), top


def frame_view(view, levels, points):
    """Section box around the points, cut to the level band."""
    points = [p for p in points if p is not None]
    if not levels or not points:
        view.IsSectionBoxActive = False
        return
    bottom, top = level_band(levels)
    margin = mm_to_internal(MARGIN_MM)
    box = DB.BoundingBoxXYZ()
    box.Min = DB.XYZ(min(p.X for p in points) - margin,
                     min(p.Y for p in points) - margin, bottom)
    box.Max = DB.XYZ(max(p.X for p in points) + margin,
                     max(p.Y for p in points) + margin, top)
    view.SetSectionBox(box)


def colour_override(rgb, fill_id):
    settings = DB.OverrideGraphicSettings()
    colour = DB.Color(*rgb)
    settings.SetProjectionLineColor(colour)
    if fill_id != DB.ElementId.InvalidElementId:
        settings.SetSurfaceForegroundPatternId(fill_id)
        settings.SetSurfaceForegroundPatternColor(colour)
        settings.SetCutForegroundPatternId(fill_id)
        settings.SetCutForegroundPatternColor(colour)
    return settings


def paint(view, coloured, reset_elements):
    """coloured: list of (element, rgb). reset_elements lose old colours."""
    fill_id = solid_fill_id()
    plain = DB.OverrideGraphicSettings()
    for element in reset_elements:
        try:
            view.SetElementOverrides(element.Id, plain)
        except Exception:
            pass
    for element, rgb in coloured:
        view.SetElementOverrides(element.Id, colour_override(rgb, fill_id))


class PreviewHost(object):
    """Embeds a live Revit PreviewControl in a WPF Border."""

    def __init__(self, border):
        self.border = border
        self.control = None

    def show(self, view):
        self.dispose()
        if view is None:
            return
        self.control = PreviewControl(doc, view.Id)
        self.border.Child = self.control

    def dispose(self):
        if self.control is not None:
            self.border.Child = None
            try:
                self.control.Dispose()
            except Exception:
                pass
            self.control = None


# =============================================================================
# Table rows built in code
# =============================================================================
ROW_LINE = (226, 232, 240)
ROW_ZEBRA = (248, 250, 252)
HEAD_BACK = (241, 245, 249)
HEAD_TEXT = (100, 116, 139)
ROW_PROBLEM = (255, 247, 237)


def table_row(cells, widths, header=False, accent=None, index=0):
    """A striped table row (or the header row) built in code."""
    grid = Grid()
    for width in widths:
        column = ColumnDefinition()
        column.Width = GridLength(width, GridUnitType.Star)
        grid.ColumnDefinitions.Add(column)
    for column_index, text in enumerate(cells):
        block = TextBlock()
        block.Text = text
        block.ToolTip = text
        block.Margin = Thickness(10, 6, 6, 6) if header else \
            Thickness(10, 5, 6, 5)
        block.TextTrimming = TextTrimming.CharacterEllipsis
        block.VerticalAlignment = VerticalAlignment.Center
        if header:
            block.FontWeight = FontWeights.SemiBold
            block.FontSize = 11
            block.Foreground = to_brush(HEAD_TEXT)
        elif accent is not None and column_index == len(cells) - 1:
            block.Foreground = to_brush(accent)
            block.FontWeight = FontWeights.SemiBold
        Grid.SetColumn(block, column_index)
        grid.Children.Add(block)
    border = Border()
    border.Child = grid
    border.BorderBrush = to_brush(ROW_LINE)
    border.BorderThickness = Thickness(0, 0, 0, 1)
    if header:
        border.Background = to_brush(HEAD_BACK)
    elif index % 2:
        border.Background = to_brush(ROW_ZEBRA)
    return border


# =============================================================================
# Shared look (same template as Cable Tray Auto Route Pro)
# =============================================================================
STYLES_XAML = """
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="16,14"/>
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
      <Setter Property="Margin" Value="0,10,0,5"/>
    </Style>
    <Style x:Key="Hint" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
      <Setter Property="Margin" Value="0,5,0,0"/>
    </Style>
    <Style x:Key="StatValue" TargetType="TextBlock">
      <Setter Property="FontSize" Value="20"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#0F172A"/>
    </Style>
    <Style x:Key="StatLabel" TargetType="TextBlock">
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="Foreground" Value="#64748B"/>
    </Style>
    <Style x:Key="Tile" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="8"/>
      <Setter Property="Padding" Value="12,8"/>
      <Setter Property="Margin" Value="0,0,8,0"/>
    </Style>
    <Style x:Key="Legend" TargetType="TextBlock">
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="Foreground" Value="#475569"/>
      <Setter Property="Margin" Value="5,0,14,0"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style TargetType="CheckBox">
      <Setter Property="Foreground" Value="#334155"/>
      <Setter Property="Margin" Value="0,8,0,0"/>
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
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Background" Value="#F1F5F9"/>
                <Setter Property="Foreground" Value="#94A3B8"/>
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
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    CornerRadius="8" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#1D4ED8"/>
              </Trigger>
              <Trigger Property="IsPressed" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#1E40AF"/>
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
      <Setter Property="Height" Value="36"/>
      <Setter Property="Padding" Value="16,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    BorderBrush="#CBD5E1" BorderThickness="1"
                    CornerRadius="8" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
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
    <Style x:Key="DangerButton" TargetType="Button" BasedOn="{StaticResource SecondaryButton}">
      <Setter Property="Foreground" Value="#B91C1C"/>
    </Style>
"""

HEADER_XAML = """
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
          <Path Fill="White" HorizontalAlignment="Center" VerticalAlignment="Center"
                Data="M 13,0 L 2,15 L 10,15 L 8,26 L 20,10 L 12,10 Z"/>
        </Border>
        <StackPanel VerticalAlignment="Center">
          <TextBlock Text="__TITLE__" FontSize="20" FontWeight="SemiBold"
                     Foreground="White"/>
          <TextBlock Text="__SUBTITLE__" FontSize="12" Foreground="#DBEAFE"
                     Margin="0,2,0,0"/>
        </StackPanel>
      </DockPanel>
    </Border>
"""

LEGEND_XAML = """
          <StackPanel Orientation="Horizontal" VerticalAlignment="Center">
            __ITEMS__
          </StackPanel>
"""


def legend_item(colour, text):
    return ('<Ellipse Width="10" Height="10" Fill="#{:02X}{:02X}{:02X}" '
            'VerticalAlignment="Center"/><TextBlock Style="{{StaticResource '
            'Legend}}" Text="{}"/>').format(colour[0], colour[1], colour[2],
                                            text)


def build_xaml(body, title, subtitle, legend):
    header = HEADER_XAML.replace("__TITLE__", title).replace(
        "__SUBTITLE__", subtitle)
    items = "".join(legend_item(c, t) for c, t in legend)
    return (body.replace("__STYLES__", STYLES_XAML)
            .replace("__HEADER__", header)
            .replace("__LEGEND__", LEGEND_XAML.replace("__ITEMS__", items)))


# =============================================================================
# Main dialog
# =============================================================================
FORM_BODY = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Dummy Load Placer" Width="1360" Height="920"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B" UseLayoutRounding="True">
  <Window.Resources>
__STYLES__
  </Window.Resources>
  <Grid>
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>
__HEADER__
    <Grid Grid.Row="1" Margin="20,16,20,4">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="440"/>
        <ColumnDefinition Width="16"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <!-- ===== Settings ===== -->
      <ScrollViewer Grid.Column="0" VerticalScrollBarVisibility="Auto">
        <StackPanel Margin="0,0,6,0">

          <Border Style="{StaticResource Card}">
            <StackPanel>
              <DockPanel>
                <Border Style="{StaticResource Badge}">
                  <TextBlock Text="1" Style="{StaticResource BadgeText}"/>
                </Border>
                <TextBlock Text="Architectural model" Style="{StaticResource CardTitle}"/>
              </DockPanel>
              <TextBlock Style="{StaticResource Label}" Text="Rooms from"/>
              <Grid>
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="*"/>
                  <ColumnDefinition Width="8"/>
                  <ColumnDefinition Width="Auto"/>
                </Grid.ColumnDefinitions>
                <ComboBox x:Name="cbSource" Grid.Column="0"
                          SelectionChanged="source_changed"/>
                <Button Grid.Column="2" Content="Pick link in view"
                        Style="{StaticResource SecondaryButton}" Height="32"
                        Padding="10,0" Click="pick_link_clicked"/>
              </Grid>
              <Border Background="#F8FAFC" CornerRadius="6" Padding="10,8" Margin="0,8,0,0">
                <TextBlock x:Name="txtLinkInfo" TextWrapping="Wrap" Foreground="#334155"/>
              </Border>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}">
            <StackPanel>
              <DockPanel>
                <Border Style="{StaticResource Badge}">
                  <TextBlock Text="2" Style="{StaticResource BadgeText}"/>
                </Border>
                <TextBlock Text="Rooms and levels" Style="{StaticResource CardTitle}"/>
              </DockPanel>
              <Grid>
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="*"/>
                  <ColumnDefinition Width="10"/>
                  <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <StackPanel Grid.Column="0">
                  <TextBlock Style="{StaticResource Label}" Text="Short name parameter"/>
                  <TextBox x:Name="tbRoomParam"/>
                </StackPanel>
                <StackPanel Grid.Column="2">
                  <TextBlock Style="{StaticResource Label}" Text="Room type parameter"/>
                  <TextBox x:Name="tbRoomTypeParam"/>
                </StackPanel>
              </Grid>
              <TextBlock Style="{StaticResource Label}" Text="Rule"/>
              <ComboBox x:Name="cbShortMode"/>
              <TextBlock Style="{StaticResource Label}" Text="Only these short names (optional)"/>
              <TextBox x:Name="tbShorts"/>
              <TextBlock Style="{StaticResource Hint}"
                         Text="Default: every room whose Short Name has a value (e.g. AK-B). Enter 'AK-B, AK-C' to use only those."/>
              <TextBlock Style="{StaticResource Label}" Text="Levels"/>
              <Border BorderBrush="#CBD5E1" BorderThickness="1" CornerRadius="6" MaxHeight="120">
                <ScrollViewer VerticalScrollBarVisibility="Auto">
                  <StackPanel x:Name="spLevels" Margin="8,4"/>
                </ScrollViewer>
              </Border>
              <TextBlock Style="{StaticResource Label}" Text="Read"/>
              <ComboBox x:Name="cbMode" SelectionChanged="mode_changed"/>
              <TextBlock Style="{StaticResource Hint}"
                         Text="Fully automatic: every room on the ticked levels with a Short Name gets a dummy load on its reference point - nothing to pick."/>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}">
            <StackPanel>
              <DockPanel>
                <Border Style="{StaticResource Badge}">
                  <TextBlock Text="3" Style="{StaticResource BadgeText}"/>
                </Border>
                <TextBlock Text="Dummy load family" Style="{StaticResource CardTitle}"/>
              </DockPanel>
              <TextBlock Style="{StaticResource Label}" Text="Single-phase family type (all other rooms)"/>
              <ComboBox x:Name="cbFamily"/>
              <TextBlock Style="{StaticResource Label}" Text="3-phase family type"/>
              <ComboBox x:Name="cbFamily3"/>
              <TextBlock Style="{StaticResource Label}" Text="Choose the phase"/>
              <ComboBox x:Name="cbPhaseRule"/>
              <TextBlock Style="{StaticResource Label}" Text="Room name words for 3-phase (rule 2, or when the DB type is unknown)"/>
              <TextBox x:Name="tbThreePhase"/>
              <TextBlock Style="{StaticResource Hint}"
                         Text="By the DB: the board's family / type name (TPN / SPN), else its distribution system, decides. Room words, e.g. 'APARTMENT', are used for rooms without a DB."/>
              <Grid>
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="*"/>
                  <ColumnDefinition Width="10"/>
                  <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <StackPanel Grid.Column="0">
                  <TextBlock Style="{StaticResource Label}" Text="Offset from level (mm)"/>
                  <TextBox x:Name="tbOffset"/>
                </StackPanel>
                <StackPanel Grid.Column="2">
                  <TextBlock Style="{StaticResource Label}" Text="Default load (VA)"/>
                  <TextBox x:Name="tbLoad"/>
                </StackPanel>
              </Grid>
              <TextBlock Style="{StaticResource Label}" Text="Load parameter (empty = keep family value)"/>
              <TextBox x:Name="tbLoadParam"/>
              <Grid>
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="*"/>
                  <ColumnDefinition Width="10"/>
                  <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <StackPanel Grid.Column="0">
                  <TextBlock Style="{StaticResource Label}" Text="Mark prefix"/>
                  <TextBox x:Name="tbMarkPrefix"/>
                </StackPanel>
                <StackPanel Grid.Column="2">
                  <TextBlock Style="{StaticResource Label}" Text="Mark start number"/>
                  <TextBox x:Name="tbMarkStart"/>
                </StackPanel>
              </Grid>
              <TextBlock Style="{StaticResource Label}" Text="Comments"/>
              <TextBox x:Name="tbComments"/>
              <TextBlock x:Name="txtTokens" Style="{StaticResource Hint}"/>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}">
            <StackPanel>
              <DockPanel>
                <Border Style="{StaticResource Badge}">
                  <TextBlock Text="4" Style="{StaticResource BadgeText}"/>
                </Border>
                <TextBlock Text="Connect to DB and clean up" Style="{StaticResource CardTitle}"/>
              </DockPanel>
              <TextBlock Style="{StaticResource Label}" Text="Circuit to"/>
              <ComboBox x:Name="cbCircuit" SelectionChanged="circuit_changed"/>
              <TextBlock Style="{StaticResource Label}" Text="Only DBs whose Panel Name starts with"/>
              <TextBox x:Name="tbDbPrefix"/>
              <TextBlock Style="{StaticResource Hint}"
                         Text="Comma separated, e.g. 'DB-'. SMDB / PDB / EDB boards are then never used. Empty = every DB."/>
              <TextBlock Style="{StaticResource Label}" Text="DB may stand outside the room outline up to (mm)"/>
              <TextBox x:Name="tbDbReach"/>
              <TextBlock Style="{StaticResource Hint}"
                         Text="A DB inside the room outline is always used, whatever the distance to the dummy load. This allows boards in a thick wall or a recessed entrance; the nearest room wins."/>
              <CheckBox x:Name="chkAssignDist"
                        Content="Give DBs without a distribution system one (else Revit cannot connect)"/>
              <ComboBox x:Name="cbDist" Margin="0,6,0,0"/>
              <CheckBox x:Name="chkFixDist"
                        Content="Also correct DBs whose system does not match TPN / SPN in their name"/>
              <CheckBox x:Name="chkOnePerPanel"
                        Content="One dummy load per DB when a room has several DBs"/>
              <CheckBox x:Name="chkSkipExisting"
                        Content="Skip rooms whose DB already has a dummy load (safe to run again)"/>
              <CheckBox x:Name="chkRemoveBulk"
                        Content="Remove bulk / spare loads on those DBs"/>
              <TextBlock Style="{StaticResource Label}" Text="Remove loads whose name contains (comma separated)"/>
              <TextBox x:Name="tbBulkKeyword"/>
              <CheckBox x:Name="chkLoadedSpares"
                        Content="Keep empty spare ways (remove only spares that carry a load)"/>
              <TextBlock Style="{StaticResource Hint}"
                         Text="e.g. 'Bulk Load, Spare': every spare circuit with that Load Name (also empty ones, unless ticked above) and families with that name are removed from a DB once its dummy load is connected. You confirm first."/>
            </StackPanel>
          </Border>
        </StackPanel>
      </ScrollViewer>

      <!-- ===== Preview ===== -->
      <Grid Grid.Column="2">
        <Grid.RowDefinitions>
          <RowDefinition Height="Auto"/>
          <RowDefinition Height="Auto"/>
          <RowDefinition Height="5*"/>
          <RowDefinition Height="Auto"/>
          <RowDefinition Height="4*"/>
        </Grid.RowDefinitions>

        <UniformGrid Grid.Row="0" Rows="1" Columns="5" Margin="0,0,-8,12">
          <Border Style="{StaticResource Tile}">
            <StackPanel>
              <TextBlock x:Name="txtStatRooms" Style="{StaticResource StatValue}" Text="-"/>
              <TextBlock Style="{StaticResource StatLabel}" Text="Rooms with short name"/>
            </StackPanel>
          </Border>
          <Border Style="{StaticResource Tile}">
            <StackPanel>
              <TextBlock x:Name="txtStatTypes" Style="{StaticResource StatValue}" Text="-"/>
              <TextBlock Style="{StaticResource StatLabel}" Text="Apartment types"/>
            </StackPanel>
          </Border>
          <Border Style="{StaticResource Tile}">
            <StackPanel>
              <TextBlock x:Name="txtStatDbs" Style="{StaticResource StatValue}" Text="-"/>
              <TextBlock Style="{StaticResource StatLabel}" Text="DBs to connect"/>
            </StackPanel>
          </Border>
          <Border Style="{StaticResource Tile}">
            <StackPanel>
              <TextBlock x:Name="txtStatBulk" Style="{StaticResource StatValue}" Text="-"
                         Foreground="#DC2626"/>
              <TextBlock Style="{StaticResource StatLabel}" Text="Bulk loads to remove"/>
            </StackPanel>
          </Border>
          <Border Style="{StaticResource Tile}">
            <StackPanel>
              <TextBlock x:Name="txtStatKva" Style="{StaticResource StatValue}" Text="-"
                         Foreground="#16A34A"/>
              <TextBlock Style="{StaticResource StatLabel}" Text="Total dummy load (kVA)"/>
            </StackPanel>
          </Border>
        </UniformGrid>

        <DockPanel Grid.Row="1" Margin="0,0,0,8">
          <Button DockPanel.Dock="Right" Content="Refresh preview"
                  Style="{StaticResource SecondaryButton}" Height="32"
                  Click="refresh_clicked"/>
          <TextBlock Text="3D preview" Style="{StaticResource CardTitle}" Margin="0,0,16,0"/>
__LEGEND__
        </DockPanel>
        <Border Grid.Row="2" Background="White" BorderBrush="#E2E8F0"
                BorderThickness="1" CornerRadius="10" Padding="2">
          <Border x:Name="previewBorder" Background="White"/>
        </Border>
        <Border Grid.Row="3" Background="#EFF6FF" BorderBrush="#BFDBFE"
                BorderThickness="1" CornerRadius="8" Padding="12,8" Margin="0,10,0,10">
          <TextBlock x:Name="txtPreviewSummary" TextWrapping="Wrap"
                     Foreground="#1E3A8A"/>
        </Border>
        <Grid Grid.Row="4">
          <Grid.ColumnDefinitions>
            <ColumnDefinition Width="420"/>
            <ColumnDefinition Width="12"/>
            <ColumnDefinition Width="*"/>
          </Grid.ColumnDefinitions>
          <Border Grid.Column="0" Background="White" BorderBrush="#E2E8F0"
                  BorderThickness="1" CornerRadius="10">
            <DockPanel>
              <DockPanel DockPanel.Dock="Top" Margin="12,10,12,8">
                <Button DockPanel.Dock="Right" Content="Default to all"
                        Style="{StaticResource SecondaryButton}" Height="28"
                        Padding="10,0" Click="default_all_clicked"/>
                <TextBlock Text="Load per apartment type" Style="{StaticResource CardTitle}"/>
              </DockPanel>
              <Border x:Name="typeHeader" DockPanel.Dock="Top"/>
              <Border DockPanel.Dock="Bottom" Background="#F8FAFC"
                      BorderBrush="#E2E8F0" BorderThickness="0,1,0,0"
                      CornerRadius="0,0,10,10" Padding="12,8">
                <TextBlock x:Name="txtTypeTotal" FontWeight="SemiBold"/>
              </Border>
              <ScrollViewer VerticalScrollBarVisibility="Auto">
                <StackPanel x:Name="spTypes"/>
              </ScrollViewer>
            </DockPanel>
          </Border>
          <Border Grid.Column="2" Background="White" BorderBrush="#E2E8F0"
                  BorderThickness="1" CornerRadius="10">
            <DockPanel>
              <TextBlock DockPanel.Dock="Top" Text="Rooms, DBs and bulk loads"
                         Style="{StaticResource CardTitle}" Margin="12,12,12,10"/>
              <Border x:Name="tableHeader" DockPanel.Dock="Top"/>
              <ScrollViewer VerticalScrollBarVisibility="Auto">
                <StackPanel x:Name="spTable"/>
              </ScrollViewer>
            </DockPanel>
          </Border>
        </Grid>
      </Grid>
    </Grid>

    <!-- ===== Footer ===== -->
    <Border Grid.Row="2" Background="White" BorderBrush="#E2E8F0"
            BorderThickness="0,1,0,0" Padding="20,14">
      <DockPanel>
        <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
          <Button Content="Cancel" Style="{StaticResource SecondaryButton}"
                  Margin="0,0,10,0" Click="cancel_clicked" IsCancel="True"/>
          <Button Content="Place loads" Style="{StaticResource PrimaryButton}"
                  Click="place_clicked" IsDefault="True"/>
        </StackPanel>
        <TextBlock VerticalAlignment="Center" TextWrapping="Wrap"
                   Foreground="#64748B" FontSize="11" Margin="0,0,16,0"
                   Text="Nothing is changed until you press Place loads. The result is shown in 3D before you keep it, and Undo all restores everything - including removed bulk loads."/>
      </DockPanel>
    </Border>
  </Grid>
</Window>
"""

FORM_XAML = build_xaml(
    FORM_BODY, "Dummy Load Placer",
    "Dummy loads in rooms with a Short Name - connected to the DB in the "
    "room, bulk loads removed",
    ((COLOR_PANEL, "DB"), (COLOR_BULK, "Bulk load to remove")))


PLAN_WIDTHS = (0.6, 1.5, 0.8, 0.6, 0.5, 0.5, 1.0, 1.9)
PLAN_HEADER = ("Level", "Room", "Room type", "Short", "Load", "Phase", "DB",
               "Bulk loads to remove")
TYPE_WIDTHS = (0.9, 1.1, 0.5, 0.9, 0.9)
TYPE_HEADER = ("Short Name", "Room type", "Loads", "Load each", "Total")


def format_load(value):
    if value is None:
        return u"-"
    return u"{:,.0f}".format(value)


def type_row(short, room_type, count, text, on_change, index=0):
    """One editable row of the apartment-type table; returns (row, box,
    total block)."""
    from System.Windows.Controls import TextBox
    grid = Grid()
    for width in TYPE_WIDTHS:
        column = ColumnDefinition()
        column.Width = GridLength(width, GridUnitType.Star)
        grid.ColumnDefinitions.Add(column)
    cells = []
    for column, value in enumerate((short, room_type, str(count))):
        block = TextBlock()
        block.Text = value
        block.ToolTip = value
        block.Margin = Thickness(10, 4, 6, 4)
        block.VerticalAlignment = VerticalAlignment.Center
        block.TextTrimming = TextTrimming.CharacterEllipsis
        if column == 0:
            block.FontWeight = FontWeights.SemiBold
        Grid.SetColumn(block, column)
        grid.Children.Add(block)
        cells.append(block)
    box = TextBox()
    box.Text = text
    box.Height = 28
    box.Margin = Thickness(2, 3, 6, 3)
    Grid.SetColumn(box, 3)
    grid.Children.Add(box)
    total = TextBlock()
    total.Margin = Thickness(10, 4, 6, 4)
    total.VerticalAlignment = VerticalAlignment.Center
    total.FontWeight = FontWeights.SemiBold
    Grid.SetColumn(total, 4)
    grid.Children.Add(total)
    box.TextChanged += lambda sender, args: on_change()
    border = Border()
    border.Child = grid
    border.BorderBrush = to_brush((226, 232, 240))
    border.BorderThickness = Thickness(0, 0, 0, 1)
    if index % 2:
        border.Background = to_brush(ROW_ZEBRA)
    return border, box, total


def matched_by(panel):
    method = PANEL_MATCH_METHOD.get(element_id_value(panel.Id))
    return u"  (by {})".format(method) if method else u""


def describe_bulk(items):
    """Every item to remove, e.g. "spare 'Bulk load' 2,880 VA + spare
    'Spare' 1,500 VA" - so it is clear why a DB has more than one."""
    if not items:
        return u"none"
    return u" + ".join(bulk_label(i) for i in items)


def bulk_breakdown(plan):
    """'51 loads on 47 DBs: 45 x 'Bulk load', 6 x 'Spare' - DBs with more
    than one: DB-.. (2), ...'"""
    items = []
    multi = []
    for panel, found in plan.values():
        items.extend(found)
        if len(found) > 1:
            multi.append(u"{} ({})".format(panel_label(panel), len(found)))
    if not items:
        return u"no bulk / spare load to remove"
    counts = {}
    for item in items:
        name = bulk_name(item)
        counts[name] = counts.get(name, 0) + 1
    dbs = len([1 for _, found in plan.values() if found])
    text = u"{} load(s) to remove on {} DB(s): {}".format(
        len(items), dbs, u", ".join(
            u"{} x '{}'".format(n, name) for name, n in
            sorted(counts.items(), key=lambda kv: -kv[1])))
    if multi:
        text += u" - DBs with more than one: " + u", ".join(sorted(multi)[:8])
        if len(multi) > 8:
            text += u" (+{} more)".format(len(multi) - 8)
    return text


def plan_rows(targets, plan, room_type_param, values):
    """(cells, accent colour, has_problem) per target. A DB's bulk loads are
    listed on its first row only."""
    rows = []
    listed = set()
    for target in targets:
        if target.panel is None:
            rows.append(((target.level.Name, target.room_label,
                          target.room_type(room_type_param),
                          target.short or "-", format_load(target.load),
                          phase_label(target, values),
                          target.reason or "-", "-"),
                         None, True))
            continue
        key = element_id_value(target.panel.Id)
        items = plan.get(key, (None, []))[1]
        if key in listed:
            bulk_text, accent = u"(same DB as above)", None
        else:
            listed.add(key)
            bulk_text = describe_bulk(items)
            accent = COLOR_BULK if items else None
        rows.append(((target.level.Name, target.room_label,
                      target.room_type(room_type_param),
                      target.short or "-", format_load(target.load),
                      phase_label(target, values),
                      panel_label(target.panel) + matched_by(target.panel) +
                      (u"  - already has a dummy load, skipped"
                       if target.existing is not None else u"") +
                      dist_plan_text(target.panel, values),
                      bulk_text), accent, False))
    return rows


class DummyLoadForm(forms.WPFWindow):
    def __init__(self, symbols, levels, panels, settings):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True)
        self.symbols = symbols
        self.levels = levels
        self.panels = panels
        self.values = None
        self.preview = PreviewHost(self.previewBorder)
        self.painted = []           # elements coloured in the preview
        self.type_text = parse_type_loads(settings["type_loads"])
        self.type_boxes = {}        # normalised short -> (TextBox, total, n)
        self.Closed += self.on_closed

        labels = [symbol_label(s) for s in symbols]
        self.cbFamily.SelectedIndex = self._fill(
            self.cbFamily, labels, settings["family_name"])
        wanted3 = settings["family3_name"]
        self.cbFamily3.SelectedIndex = self._fill(
            self.cbFamily3, [NO_THREE_PHASE] + labels, wanted3)
        if not wanted3:
            guess = guess_three_phase(labels)
            self.cbFamily3.SelectedIndex = guess + 1 if guess >= 0 else 0
        self.tbThreePhase.Text = settings["three_phase_words"]
        for rule in PHASE_RULES:
            self.cbPhaseRule.Items.Add(rule)
        self.cbPhaseRule.SelectedIndex = self._index(settings["phase_rule"],
                                                     len(PHASE_RULES))
        for mode in MODES:
            self.cbMode.Items.Add(mode)
        self.cbMode.SelectedIndex = self._index(settings["read_from"],
                                                len(MODES))
        for mode in SHORT_MODES:
            self.cbShortMode.Items.Add(mode)
        self.cbShortMode.SelectedIndex = self._index(
            settings["short_rule"], len(SHORT_MODES))
        self.cbCircuit.SelectedIndex = self._fill(
            self.cbCircuit,
            [SAME_ROOM, NO_PANEL] + [panel_label(p) for p in panels],
            settings["circuit"])

        ticked = set(n for n in settings["levels"].split("|") if n)
        if not ticked:
            view_level = getattr(doc.ActiveView, "GenLevel", None)
            if view_level is not None:
                ticked.add(view_level.Name)
            elif levels:
                ticked.add(levels[0].Name)
        self.level_boxes = []
        for level in levels:
            box = CheckBox()
            box.Content = level.Name
            box.IsChecked = level.Name in ticked
            box.Margin = Thickness(0, 2, 0, 2)
            self.spLevels.Children.Add(box)
            self.level_boxes.append((box, level))

        self.tbShorts.Text = settings["shorts"]
        self.tbRoomParam.Text = settings["short_param"]
        self.links = loaded_links()
        self.ready = False
        self.request = None
        self.pending_settings = None
        wanted = settings["arch_link"] or guess_arch_link(self.links)
        self.cbSource.SelectedIndex = self._fill(
            self.cbSource, [l.Name for l in self.links] +
            [SOURCE_ALL, SOURCE_HOST], wanted)
        if not wanted and self.links:
            self.cbSource.SelectedIndex = 0
        self.tbRoomTypeParam.Text = settings["room_type_param"]
        self.chkOnePerPanel.IsChecked = settings["one_per_panel"] == "1"
        self.chkRemoveBulk.IsChecked = settings["remove_bulk"] == "1"
        self.tbBulkKeyword.Text = settings["remove_names"]
        self.chkLoadedSpares.IsChecked = settings["keep_empty_spares"] == "1"
        self.chkSkipExisting.IsChecked = settings["skip_existing"] == "1"
        self.tbDbPrefix.Text = settings["db_prefix"]
        self.tbDbReach.Text = settings["db_reach_mm"]
        self.dist_systems = all_dist_systems()
        self.chkAssignDist.IsChecked = settings["assign_dist"] == "1"
        self.chkFixDist.IsChecked = settings["fix_dist"] == "1"
        self.cbDist.SelectedIndex = self._fill(
            self.cbDist, [AUTO_DIST] + [element_name(d)
                                        for d in self.dist_systems],
            settings["dist_choice"])
        self.tbOffset.Text = settings["offset_mm"]
        self.tbLoadParam.Text = settings["load_param"]
        self.tbLoad.Text = settings["load_value"]
        self.tbMarkPrefix.Text = settings["mark_prefix"]
        self.tbMarkStart.Text = settings["mark_start"]
        self.tbComments.Text = settings["comments"]
        self.txtTokens.Text = "Tokens: " + COMMENT_TOKENS
        self.tableHeader.Child = table_row(PLAN_HEADER, PLAN_WIDTHS,
                                           header=True)
        self.typeHeader.Child = table_row(TYPE_HEADER, TYPE_WIDTHS,
                                          header=True)
        self.tbLoad.TextChanged += \
            lambda sender, args: self.update_type_totals()
        self.mode_changed(None, None)
        self.circuit_changed(None, None)
        self.Loaded += self.on_loaded

    # ---- small helpers --------------------------------------------------
    @staticmethod
    def _fill(combo, names, wanted):
        selected = 0
        for index, name in enumerate(names):
            combo.Items.Add(name)
            if name == wanted:
                selected = index
        return selected

    @staticmethod
    def _index(text, count):
        try:
            return max(0, min(count - 1, int(text)))
        except ValueError:
            return 0

    def selected_source(self):
        index = self.cbSource.SelectedIndex
        if 0 <= index < len(self.links):
            return self.links[index]
        if self.cbSource.SelectedItem == SOURCE_HOST:
            return SOURCE_HOST
        return SOURCE_ALL

    def update_link_info(self):
        source = self.selected_source()
        param = self.tbRoomParam.Text.strip() or "Short Name"
        try:
            areas = all_areas(DB.BuiltInCategory.OST_Rooms, source)
        except Exception as error:
            self.txtLinkInfo.Text = u"Could not read rooms: {}".format(error)
            return
        with_value = len([a for a in areas
                          if parameter_text(a, param).strip()])
        if source in (SOURCE_ALL, SOURCE_HOST):
            name = source
        else:
            name = source.Name.split(":")[0].strip()
        lines = [u"{}  -  {} rooms, {} with a '{}' value".format(
            name, len(areas), with_value, param)]
        if not self.links:
            lines.append(u"No loaded Revit link found in this model.")
        unloaded = unloaded_link_names()
        if unloaded:
            lines.append(u"Not loaded: " + u", ".join(unloaded))
        self.txtLinkInfo.Text = u"\n".join(lines)

    def source_changed(self, sender, args):
        if self.ready:
            self.update_link_info()
            self.refresh_clicked(None, None)

    def pick_link_clicked(self, sender, args):
        """Close, let the user click the link in the view, then reopen."""
        self.pending_settings = self.collect_settings()
        self.request = "pick_link"
        self.Close()

    def ticked_levels(self):
        return [level for box, level in self.level_boxes if box.IsChecked]

    # ---- events ---------------------------------------------------------
    def on_loaded(self, sender, args):
        self.update_link_info()
        self.refresh_clicked(None, None)
        self.ready = True

    def on_closed(self, sender, args):
        self.preview.dispose()

    def mode_changed(self, sender, args):
        if getattr(self, "ready", False):
            self.refresh_clicked(None, None)

    def circuit_changed(self, sender, args):
        same_room = self.cbCircuit.SelectedItem == SAME_ROOM
        self.chkOnePerPanel.IsEnabled = same_room
        self.tbDbPrefix.IsEnabled = same_room
        self.tbDbReach.IsEnabled = same_room
        self.chkAssignDist.IsEnabled = self.cbCircuit.SelectedItem != NO_PANEL
        self.cbDist.IsEnabled = self.chkAssignDist.IsEnabled
        self.chkFixDist.IsEnabled = self.chkAssignDist.IsEnabled
        self.chkRemoveBulk.IsEnabled = \
            self.cbCircuit.SelectedItem != NO_PANEL
        self.tbBulkKeyword.IsEnabled = self.chkRemoveBulk.IsEnabled
        self.chkLoadedSpares.IsEnabled = self.chkRemoveBulk.IsEnabled
        self.chkSkipExisting.IsEnabled = same_room

    def cancel_clicked(self, sender, args):
        self.Close()

    def place_clicked(self, sender, args):
        try:
            self.values = self.read_values()
        except ValueError as error:
            forms.alert(str(error), title=TITLE, warn_icon=True)
            self.values = None
            return
        self.Close()

    def remember_type_text(self):
        for key, (box, _, _) in self.type_boxes.items():
            self.type_text[key] = box.Text.strip()

    def build_type_table(self, targets, room_type_param):
        """One row per apartment type (Short Name) found."""
        self.remember_type_text()
        self.spTypes.Children.Clear()
        self.type_boxes = {}
        counts, names, room_types = {}, {}, {}
        for target in targets:
            if not target.short:
                continue
            key = normalise(target.short)
            counts[key] = counts.get(key, 0) + 1
            names.setdefault(key, target.short)
            kinds = room_types.setdefault(key, {})
            kind = target.room_type(room_type_param)
            kinds[kind] = kinds.get(kind, 0) + 1
        for key in sorted(counts):
            kinds = room_types.get(key, {})
            kind = u", ".join(sorted(kinds, key=lambda k: -kinds[k])) \
                if kinds else u"-"
            row, box, total = type_row(
                names[key], kind, counts[key], self.type_text.get(key, u""),
                self.update_type_totals, index=len(self.type_boxes))
            self.spTypes.Children.Add(row)
            self.type_boxes[key] = (box, total, counts[key])
        if not counts:
            hint = TextBlock()
            hint.Margin = Thickness(8, 6, 8, 6)
            hint.TextWrapping = TextWrapping.Wrap
            hint.Text = ("Apartment types appear here after Refresh preview "
                         "(room modes only). Empty load = default load.")
            self.spTypes.Children.Add(hint)
        self.update_type_totals()

    def default_load(self):
        try:
            return float(self.tbLoad.Text.strip().replace(",", "."))
        except ValueError:
            return None

    def update_type_totals(self):
        default = self.default_load()
        grand, bad = 0.0, False
        for key, (box, total, count) in self.type_boxes.items():
            text = box.Text.strip()
            try:
                each = float(text.replace(",", ".")) if text else default
            except ValueError:
                each = None
            if each is None:
                total.Text = u"?"
                bad = True
                continue
            total.Text = format_load(each * count)
            grand += each * count
        if self.type_boxes:
            self.txtTypeTotal.Text = (
                u"Total: {} VA ({:,.1f} kVA){}".format(
                    format_load(grand), grand / 1000.0,
                    u"  - check the '?' rows" if bad else u""))
        else:
            self.txtTypeTotal.Text = u""

    def default_all_clicked(self, sender, args):
        for box, _, _ in self.type_boxes.values():
            box.Text = self.tbLoad.Text.strip()

    def read_type_loads(self):
        """{normalised short: float} from the type table + remembered."""
        self.remember_type_text()
        loads = {}
        for key, text in self.type_text.items():
            if not text:
                continue
            try:
                loads[key] = float(text.replace(",", "."))
            except ValueError:
                raise ValueError(u"Load for type '{}' must be a number.".format(
                    key))
            if loads[key] < 0:
                raise ValueError(u"Load for type '{}' cannot be negative."
                                 .format(key))
        return loads

    def refresh_clicked(self, sender, args):
        """Find the rooms, their DBs and bulk loads; update table and 3D."""
        self.spTable.Children.Clear()
        try:
            values = self.read_values()
        except ValueError as error:
            self.txtPreviewSummary.Text = str(error)
            return
        levels = values["levels"]
        area_mode = values["mode"] in ROOM_MODES
        targets, plan = [], {}
        if area_mode:
            targets = expand_targets(
                collect_area_targets(values), values)
            plan = bulk_plan(targets, values)
        for target in targets:
            target.load = (load_for(target, values)
                           if values["load_param"] else None)
        self.build_type_table(targets, values["room_type_param"])

        for number, (cells, accent, problem) in enumerate(plan_rows(
                targets, plan, values["room_type_param"], values)):
            row = table_row(cells, PLAN_WIDTHS, accent=accent, index=number)
            if problem and values["circuit"] == SAME_ROOM:
                row.Background = to_brush(ROW_PROBLEM)
            self.spTable.Children.Add(row)

        bulk = bulk_elements(plan)
        if area_mode:
            rooms = len(set(t.area.key for t in targets))
            new = [t for t in targets if t.existing is None]
            text = "{} room(s) found, {} dummy load(s) to place".format(
                rooms, len(new))
            if values.get("symbol3") is None:
                text += " - NO 3-phase family chosen (card 3): all loads " \
                    "will be single-phase"
            else:
                three = len([t for t in new
                             if is_three_phase_room(t, values)])
                text += " ({} x 3-phase, {} x single-phase)".format(
                    three, len(new) - three)
            if len(new) < len(targets):
                text += " ({} DB(s) already have one - skipped)".format(
                    len(targets) - len(new))
            if values["circuit"] == SAME_ROOM:
                no_db = len([t for t in targets if t.panel is None])
                text += ", {} DB(s) to connect".format(len(plan))
                if no_db:
                    text += ", {} room(s) without a DB".format(no_db)
            text += "."
            if values["remove_bulk"]:
                text += u"\n" + bulk_breakdown(plan) + u"."
            if not targets:
                text = u"Nothing qualifies. " + area_diagnostics(
                    area_category(values["mode"]), levels,
                    values["room_filter"], values["source"])
        else:
            text = ("Points are picked after you press Place loads; each one "
                    "uses the room it falls in. The preview shows the first "
                    "ticked level.")
        self.txtPreviewSummary.Text = text
        loads = [t.load for t in targets if t.load is not None]
        self.txtStatRooms.Text = str(len(set(t.area.key for t in targets
                                            if t.area is not None)))
        self.txtStatTypes.Text = str(len(set(normalise(t.short)
                                             for t in targets if t.short)))
        self.txtStatDbs.Text = str(len(plan)) if values["circuit"] \
            is not None else u"-"
        self.txtStatBulk.Text = str(len(bulk)) if values["remove_bulk"] \
            else u"-"
        self.txtStatKva.Text = u"{:,.1f}".format(sum(loads) / 1000.0) \
            if loads else u"-"

        self.preview.dispose()
        view = ensure_preview_view()
        if view is None:
            self.txtPreviewSummary.Text += "  (No 3D view type available.)"
            return
        coloured = [(panel, COLOR_PANEL) for panel, _ in plan.values()]
        coloured += [(element, COLOR_BULK) for element in bulk
                     if not isinstance(element, ElectricalSystem)]
        if area_mode:
            points = [t.point for t in targets]
            frame_levels = levels
        else:
            frame_levels = levels[:1]
            points = [a.point for a in areas_on_levels(
                DB.BuiltInCategory.OST_Rooms, [l.Id for l in frame_levels],
                values["source"])]
        points += [element_point(e) for e, _ in coloured]
        with revit.Transaction("Dummy load preview"):
            frame_view(view, frame_levels, points)
            paint(view, coloured, self.painted)
        self.painted = [e for e, _ in coloured]
        self.preview.show(view)

    # ---- values ---------------------------------------------------------
    def read_values(self):
        if self.cbFamily.SelectedIndex < 0:
            raise ValueError("Choose a dummy load family type.")
        levels = self.ticked_levels()
        if not levels:
            raise ValueError("Tick at least one level.")
        mode = self.cbMode.SelectedIndex
        circuit_item = self.cbCircuit.SelectedItem
        if circuit_item == SAME_ROOM:
            circuit = SAME_ROOM
        elif circuit_item in (None, NO_PANEL):
            circuit = None
        else:
            circuit = self.panels[self.cbCircuit.SelectedIndex - 2]
        room_param = self.tbRoomParam.Text.strip() or "Short Name"
        remove_bulk = bool(self.chkRemoveBulk.IsChecked) and circuit is not None
        bulk_keyword = self.tbBulkKeyword.Text.strip()
        if remove_bulk and not bulk_keyword:
            raise ValueError("Enter the bulk load name to search for.")

        values = {
            "symbol": self.symbols[self.cbFamily.SelectedIndex],
            "symbol3": (self.symbols[self.cbFamily3.SelectedIndex - 1]
                        if self.cbFamily3.SelectedIndex > 0 else None),
            "phase_rule": max(0, self.cbPhaseRule.SelectedIndex),
            "three_phase_words": [normalise(w) for w in
                                  self.tbThreePhase.Text.split(",")
                                  if w.strip()],
            "mode": mode,
            "levels": levels,
            "source": self.selected_source(),
            "room_type_param": self.tbRoomTypeParam.Text.strip(),
            "room_filter": RoomFilter(room_param, self.tbShorts.Text,
                                      self.cbShortMode.SelectedIndex),
            "panels": self.panels,
            "circuit": circuit,
            "one_per_panel": bool(self.chkOnePerPanel.IsChecked),
            "remove_bulk": remove_bulk,
            "bulk_keyword": bulk_keyword,
            "loaded_spares_only": bool(self.chkLoadedSpares.IsChecked),
            "skip_existing": bool(self.chkSkipExisting.IsChecked),
            "assign_dist": bool(self.chkAssignDist.IsChecked),
            "fix_dist": bool(self.chkFixDist.IsChecked),
            "dist_fixed": (self.dist_systems[self.cbDist.SelectedIndex - 1]
                           if self.cbDist.SelectedIndex > 0 else None),
            "db_reach_mm": parse_float(self.tbDbReach.Text or "0",
                                       "DB distance to the room outline"),
            "db_prefixes": [normalise(t) for t in
                            self.tbDbPrefix.Text.split(",") if t.strip()],
            "offset_mm": parse_float(self.tbOffset.Text, "Offset",
                                     allow_negative=True),
            "load_param": self.tbLoadParam.Text.strip(),
            "load_value": None,
            "mark_prefix": self.tbMarkPrefix.Text.strip(),
            "mark_start": parse_int(self.tbMarkStart.Text,
                                    "Mark start number"),
            "comments": self.tbComments.Text.strip(),
        }
        values["type_loads"] = {}
        if values["load_param"]:
            values["load_value"] = parse_float(self.tbLoad.Text,
                                               "Default load")
            values["type_loads"] = self.read_type_loads()

        values["settings"] = self.collect_settings()
        return values

    def collect_settings(self):
        """Current dialog state as text (no validation)."""
        self.remember_type_text()
        mode = self.cbMode.SelectedIndex
        return {
            "family_name": self.cbFamily.SelectedItem or u"",
            "family3_name": self.cbFamily3.SelectedItem or u"",
            "three_phase_words": self.tbThreePhase.Text,
            "phase_rule": str(max(0, self.cbPhaseRule.SelectedIndex)),
            "read_from": str(mode),
            "levels": "|".join(level.Name for level in self.ticked_levels()),
            "arch_link": self.cbSource.SelectedItem or u"",
            "room_type_param": self.tbRoomTypeParam.Text,
            "short_param": self.tbRoomParam.Text.strip() or "Short Name",
            "shorts": self.tbShorts.Text,
            "short_rule": str(self.cbShortMode.SelectedIndex),
            "circuit": self.cbCircuit.SelectedItem or SAME_ROOM,
            "one_per_panel": "1" if self.chkOnePerPanel.IsChecked else "0",
            "remove_bulk": "1" if self.chkRemoveBulk.IsChecked else "0",
            "remove_names": self.tbBulkKeyword.Text,
            "keep_empty_spares": "1" if self.chkLoadedSpares.IsChecked
            else "0",
            "skip_existing": "1" if self.chkSkipExisting.IsChecked else "0",
            "db_prefix": self.tbDbPrefix.Text,
            "db_reach_mm": self.tbDbReach.Text,
            "assign_dist": "1" if self.chkAssignDist.IsChecked else "0",
            "fix_dist": "1" if self.chkFixDist.IsChecked else "0",
            "dist_choice": self.cbDist.SelectedItem or AUTO_DIST,
            "offset_mm": self.tbOffset.Text,
            "load_param": self.tbLoadParam.Text,
            "load_value": self.tbLoad.Text,
            "type_loads": format_type_loads(self.type_text),
            "mark_prefix": self.tbMarkPrefix.Text,
            "mark_start": self.tbMarkStart.Text,
            "comments": self.tbComments.Text,
        }


# =============================================================================
# Collecting placement points
# =============================================================================
def area_category(mode):
    return (DB.BuiltInCategory.OST_MEPSpaces if mode == MODE_SPACES
            else DB.BuiltInCategory.OST_Rooms)


def collect_area_targets(values):
    """One target on the reference point of every room / space of the
    chosen model on the ticked levels (short-name filtering happens in
    expand_targets)."""
    category = area_category(values["mode"])
    level_ids = [level.Id for level in values["levels"]]
    areas = areas_on_levels(category, level_ids, values["source"])
    targets = [Target(a.point, a.level, a) for a in areas]
    order = dict((element_id_value(l.Id), i)
                 for i, l in enumerate(values["levels"]))
    targets.sort(key=lambda t: (order.get(element_id_value(t.level.Id), 0),
                                parameter_text(t.area, "Number")))
    return targets


# =============================================================================
# Placement
# =============================================================================
class WarningSwallower(DB.IFailuresPreprocessor):
    """Dismisses warnings and RESOLVES errors (Revit's default fix) so one
    bad element can never roll back the whole transaction silently."""

    def __init__(self):
        self.count = 0
        self.errors = []

    def PreprocessFailures(self, failures_accessor):
        resolved = False
        for message in list(failures_accessor.GetFailureMessages()):
            severity = message.GetSeverity()
            if severity == DB.FailureSeverity.Warning:
                failures_accessor.DeleteWarning(message)
                self.count += 1
            elif severity == DB.FailureSeverity.Error:
                try:
                    self.errors.append(message.GetDescriptionText())
                except Exception:
                    self.errors.append("Revit error")
                if message.HasResolutions():
                    failures_accessor.ResolveFailure(message)
                    resolved = True
        if resolved:
            return DB.FailureProcessingResult.ProceedWithCommit
        return DB.FailureProcessingResult.Continue


def borrow(elements):
    """Workshared models: borrow the elements before editing them.
    Returns (editable elements, [(element, reason)] not editable)."""
    if not doc.IsWorkshared or not elements:
        return elements, []
    ids = List[DB.ElementId]()
    for element in elements:
        ids.Add(element.Id)
    try:
        DB.WorksharingUtils.CheckoutElements(doc, ids)
    except Exception:
        pass
    editable, blocked = [], []
    for element in elements:
        try:
            status = DB.WorksharingUtils.GetCheckoutStatus(doc, element.Id)
        except Exception:
            editable.append(element)
            continue
        if status == DB.CheckoutStatus.OwnedByOtherUser:
            try:
                owner = DB.WorksharingUtils.GetWorksharingTooltipInfo(
                    doc, element.Id).Owner
            except Exception:
                owner = u"another user"
            blocked.append((element, u"owned by {}".format(owner)))
        else:
            editable.append(element)
    return editable, blocked


def safe_transaction(name):
    transaction = DB.Transaction(doc, name)
    options = transaction.GetFailureHandlingOptions()
    swallower = WarningSwallower()
    options.SetFailuresPreprocessor(swallower)
    options.SetClearAfterRollback(True)
    transaction.SetFailureHandlingOptions(options)
    return transaction, swallower


def create_instance(location, symbol, level):
    """Place the family, trying the ways Revit accepts for level-based and
    work-plane-based families. Returns (instance, error text)."""
    errors = []
    try:
        return doc.Create.NewFamilyInstance(
            location, symbol, level, StructuralType.NonStructural), ""
    except Exception as error:
        errors.append(str(error))
    try:
        plane = DB.Plane.CreateByNormalAndOrigin(
            DB.XYZ.BasisZ, DB.XYZ(0, 0, level_z(level)))
        sketch = DB.SketchPlane.Create(doc, plane)
        return doc.Create.NewFamilyInstance(
            sketch.GetPlaneReference(), location, DB.XYZ.BasisX,
            symbol), ""
    except Exception as error:
        errors.append(str(error))
    try:
        return doc.Create.NewFamilyInstance(
            location, symbol, StructuralType.NonStructural), ""
    except Exception as error:
        errors.append(str(error))
    return None, u" / ".join(e for e in errors if e) or u"unknown error"


def set_offset(instance, offset):
    """Set the offset from the level (always, also 0)."""
    done = False
    for built_in in (DB.BuiltInParameter.INSTANCE_ELEVATION_PARAM,
                     DB.BuiltInParameter.INSTANCE_FREE_HOST_OFFSET_PARAM):
        parameter = instance.get_Parameter(built_in)
        if parameter is not None and not parameter.IsReadOnly:
            try:
                parameter.Set(offset)
                done = True
            except Exception:
                pass
    return done


def fix_elevation(instance, level, offset):
    """Make sure the load really sits at level + offset. Work-plane based
    families read the placement height as an offset, so check the actual
    height and move the element if needed. Returns True when correct."""
    location = instance.Location
    if not isinstance(location, DB.LocationPoint):
        return True
    wanted = level_z(level) + offset
    error = wanted - location.Point.Z
    if abs(error) < mm_to_internal(1.0):
        return True
    set_offset(instance, offset)
    doc.Regenerate()
    error = wanted - instance.Location.Point.Z
    if abs(error) < mm_to_internal(1.0):
        return True
    try:
        DB.ElementTransformUtils.MoveElement(doc, instance.Id,
                                             DB.XYZ(0, 0, error))
        doc.Regenerate()
    except Exception:
        return False
    return abs(wanted - instance.Location.Point.Z) < mm_to_internal(1.0)


LOAD_NAME_HINTS = ("APPARENT LOAD", "JAC_EL_LOAD", "LOAD")


def find_load_parameter(instance):
    """The instance's load parameter when the named one is missing: an
    apparent-power / electrical-power parameter, else a writable number
    parameter whose name contains 'LOAD' (e.g. JAC_EL_Load)."""
    candidates = []
    for parameter in instance.Parameters:
        try:
            if parameter.IsReadOnly or \
                    parameter.StorageType != DB.StorageType.Double:
                continue
            name = normalise(parameter.Definition.Name)
            try:
                spec = parameter.Definition.GetDataType()
                power = spec in (DB.SpecTypeId.ApparentPower,
                                 DB.SpecTypeId.ElectricalPower)
            except Exception:
                power = False
            rank = None
            if power:
                rank = 0
            for index, hint in enumerate(LOAD_NAME_HINTS):
                if hint in name:
                    rank = index + 1 if rank is None else rank
                    break
            if rank is not None:
                candidates.append((rank, parameter))
        except Exception:
            continue
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1] if candidates else None


def set_load(instance, name, value):
    """Set a numeric load parameter on the instance. Electrical power
    parameters are converted from VA / W; other numbers use display units."""
    parameter = instance.LookupParameter(name) if name else None
    if parameter is None:
        parameter = find_load_parameter(instance)
    if parameter is None:
        return "not found on the instance (is it a type parameter?)"
    if parameter.IsReadOnly:
        return "read-only (driven by a formula or the type)"
    if parameter.StorageType == DB.StorageType.Integer:
        parameter.Set(int(round(value)))
        return None
    if parameter.StorageType == DB.StorageType.String:
        parameter.Set(str(value))
        return None
    if parameter.StorageType != DB.StorageType.Double:
        return "not a number parameter"
    unit_id = None
    try:
        unit_id = parameter.GetUnitTypeId()
        spec = parameter.Definition.GetDataType()
        if spec == DB.SpecTypeId.ApparentPower:
            unit_id = DB.UnitTypeId.VoltAmperes
        elif spec in (DB.SpecTypeId.ElectricalPower, DB.SpecTypeId.Wattage):
            unit_id = DB.UnitTypeId.Watts
    except Exception:
        pass
    if unit_id is not None:
        value = DB.UnitUtils.ConvertToInternalUnits(value, unit_id)
    parameter.Set(value)
    return None


def set_text(instance, built_in, text):
    parameter = instance.get_Parameter(built_in)
    if parameter is None or parameter.IsReadOnly:
        return False
    parameter.Set(text)
    return True


def format_comment(template, target):
    replacements = {
        "{room}": parameter_text(target.area, "Name") if target.area else "",
        "{number}": (parameter_text(target.area, "Number")
                     if target.area else ""),
        "{short}": target.short or "",
        "{panel}": panel_label(target.panel),
        "{level}": target.level.Name,
        "{mark}": target.mark,
    }
    text = template
    for token, value in replacements.items():
        text = text.replace(token, value or u"")
    return u" ".join(text.split())


def create_circuit(instance, panel):
    ids = List[DB.ElementId]()
    ids.Add(instance.Id)
    system = ElectricalSystem.Create(doc, ids, ElectricalSystemType.PowerCircuit)
    if system is None:
        raise Exception("the dummy family has no power connector")
    try:
        system.SelectPanel(panel)
    except Exception as error:
        detail = circuit_detail(system, panel)
        try:
            doc.Delete(system.Id)      # never leave a circuit without DB
        except Exception:
            pass
        raise Exception(u"{}{}".format(
            str(error).strip().rstrip(u"."),
            u" ({})".format(detail) if detail else u""))
    return system


def circuit_detail(system, panel):
    """'load 1-pole 230 V, DB system 400/230V 3-ph' - why Revit refused."""
    parts = []
    try:
        volts = DB.UnitUtils.ConvertFromInternalUnits(
            system.Voltage, DB.UnitTypeId.Volts)
        parts.append(u"load {}-pole {:.0f} V".format(system.PolesNumber,
                                                     volts))
    except Exception:
        pass
    try:
        parameter = panel.get_Parameter(
            DB.BuiltInParameter.RBS_FAMILY_CONTENT_DISTRIBUTION_SYSTEM)
        dist = doc.GetElement(parameter.AsElementId())
        if dist is None:
            parts.append(u"DB has NO distribution system")
        else:
            phase = u"3-ph" if dist.ElectricalPhase == \
                ElectricalPhase.ThreePhase else u"1-ph"
            parts.append(u"DB system {} {}".format(element_name(dist), phase))
    except Exception:
        pass
    return u", ".join(parts)


def other_symbol(instance, values):
    """The other dummy type (1PH <-> 3PH), None if there is none."""
    one, three = values["symbol"], values.get("symbol3")
    if three is None:
        return None
    current = element_id_value(instance.GetTypeId())
    if current == element_id_value(three.Id):
        return one
    if current == element_id_value(one.Id):
        return three
    return None


def symbol_phase(symbol, values):
    three = values.get("symbol3")
    return u"3PH" if three is not None and symbol.Id == three.Id else u"1PH"


def connect(target, values, offset):
    """Circuit the dummy load to its DB. If Revit refuses (e.g. 'The panel
    and circuit do not match'), place a NEW load of the other dummy type
    (1PH <-> 3PH) at the same spot and try that; the old load is deleted
    only when the new one connects. Both errors are kept."""
    current = doc.GetElement(target.instance.GetTypeId())
    try:
        create_circuit(target.instance, target.panel)
        return True
    except Exception as error:
        attempts = [u"{}: {}".format(symbol_phase(current, values), error)]
    swap = other_symbol(target.instance, values)
    if swap is not None:
        old = target.instance
        location = DB.XYZ(target.point.X, target.point.Y,
                          level_z(target.level))
        new, error = create_instance(location, swap, target.level)
        if new is None:
            attempts.append(u"{}: could not be placed ({})".format(
                symbol_phase(swap, values), error))
        else:
            target.instance = new
            try:
                doc.Regenerate()
                restore_instance(target, values, offset)
                create_circuit(new, target.panel)
                doc.Delete(old.Id)
                target.phase = symbol_phase(swap, values) + u" (swapped)"
                return True
            except Exception as error:
                attempts.append(u"{}: {}".format(symbol_phase(swap, values),
                                                 error))
                target.instance = old
                try:
                    doc.Delete(new.Id)
                except Exception:
                    pass
    target.circuit_error = u"  /  ".join(attempts)
    return False


def restore_instance(target, values, offset):
    """After a type change: height, load, mark and comments again."""
    fix_elevation(target.instance, target.level, offset)
    if values["load_param"] and target.load is not None:
        set_load(target.instance, values["load_param"], target.load)
    if target.mark:
        set_text(target.instance, DB.BuiltInParameter.ALL_MODEL_MARK,
                 target.mark)
    if values["comments"]:
        set_text(target.instance,
                 DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS,
                 format_comment(values["comments"], target))


def assign_distribution_systems(targets, values, report):
    """Step 0 - before anything is placed: every DB that will receive a
    dummy load and has NO distribution system gets one (Revit refuses
    every circuit on such a DB). Own transaction, so the assignment is
    kept even if a circuit fails later; the dummy family's phase is then
    chosen from the DB's real system."""
    panels = {}
    for target in targets:
        if target.panel is None:
            continue
        missing = panel_dist_system(target.panel) is None
        wrong = values.get("fix_dist") and phase_conflict(target.panel)
        if missing or wrong:
            panels[element_id_value(target.panel.Id)] = target.panel
    if not panels:
        return
    editable, blocked = borrow(list(panels.values()))
    for panel, why in blocked:
        report["dist_failed"].append(u"{} ({})".format(panel_label(panel),
                                                      why))
    if not editable:
        return
    transaction, swallower = safe_transaction("Assign distribution systems")
    transaction.Start()
    try:
        for panel in editable:
            dist = choose_dist_system(panel, values)
            parameter = panel.get_Parameter(
                DB.BuiltInParameter.RBS_FAMILY_CONTENT_DISTRIBUTION_SYSTEM)
            if dist is None or parameter is None or parameter.IsReadOnly:
                report["dist_failed"].append(u"{} (no system to assign)"
                                             .format(panel_label(panel)))
                continue
            try:
                parameter.Set(dist.Id)
                report["dist_assigned"].append(
                    (panel_label(panel), element_name(dist)))
            except Exception as error:
                report["dist_failed"].append(u"{} ({})".format(
                    panel_label(panel), error))
        status = transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    report["warnings"] += swallower.count
    report["errors"].extend(swallower.errors)
    if status != DB.TransactionStatus.Committed:
        report["dist_failed"].extend(name for name, _ in
                                     report["dist_assigned"])
        report["dist_assigned"] = []
    _db_phase_cache.clear()     # phase now comes from the real system


def place_loads(targets, values, plan):
    """0. give DBs without a distribution system one (own transaction),
    1. place the dummy loads (own transaction - nothing can undo it),
    2. connect them and replace the bulk / spare loads.
    Runs inside the caller's TransactionGroup (one undo step)."""
    offset = mm_to_internal(values["offset_mm"])
    report = {"failed": [], "offset": 0, "load": [], "warnings": 0,
              "removed": 0, "remove_error": "", "errors": [],
              "blocked": [], "bulk_by_db": {}, "dist_assigned": [],
              "dist_failed": []}

    # ---- 0. distribution systems first (own step) --------------------------
    if values.get("assign_dist", True):
        assign_distribution_systems(targets, values, report)

    # ---- 1. dummy loads in (nothing else, so nothing can undo it) ----------
    transaction, swallower = safe_transaction("Place dummy loads")
    transaction.Start()
    try:
        for symbol in (values["symbol"], values.get("symbol3")):
            if symbol is not None and not symbol.IsActive:
                symbol.Activate()
        doc.Regenerate()
        number = values["mark_start"]
        for target in targets:
            if target.existing is not None:
                continue                # DB already has a dummy load
            location = DB.XYZ(target.point.X, target.point.Y,
                              level_z(target.level))
            instance, error = create_instance(
                location, symbol_for(target, values), target.level)
            if instance is None:
                target.place_error = error
                report["failed"].append(error)
                continue
            target.instance = instance
            target.phase = phase_label(target, values)
            set_offset(instance, offset)    # checked after the loop
            if values["mark_prefix"]:
                target.mark = u"{}{:03d}".format(values["mark_prefix"], number)
                set_text(instance, DB.BuiltInParameter.ALL_MODEL_MARK,
                         target.mark)
                number += 1
            if values["comments"]:
                set_text(instance,
                         DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS,
                         format_comment(values["comments"], target))
            if values["load_param"]:
                target.load = load_for(target, values)
                problem = set_load(instance, values["load_param"],
                                   target.load)
                if problem:
                    report["load"].append(problem)
        # Check every load really sits at level + offset (see fix_elevation).
        doc.Regenerate()
        for target in targets:
            if target.instance is not None and not fix_elevation(
                    target.instance, target.level, offset):
                report["offset"] += 1
        status = transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    report["warnings"] += swallower.count
    report["errors"].extend(swallower.errors)
    if status != DB.TransactionStatus.Committed:
        for target in targets:
            target.instance = None
        report["failed"].append(u"Revit rolled the placement back: " +
                                (u"; ".join(swallower.errors[:3]) or
                                 str(status)))
        return report
    for target in targets:      # Revit may delete elements to fix errors
        if target.instance is not None and (
                not target.instance.IsValidObject or
                doc.GetElement(target.instance.Id) is None):
            target.instance = None
            target.place_error = "deleted by Revit while fixing an error"
            report["failed"].append(target.place_error)

    # ---- 2. connect, then replace the bulk loads ---------------------------
    to_circuit = [t for t in targets
                  if t.instance is not None and t.panel is not None]
    done_before = [t for t in targets
                   if t.existing is not None and t.panel is not None]
    panels = dict((element_id_value(t.panel.Id), t.panel)
                  for t in to_circuit + done_before)
    editable, blocked = borrow(list(panels.values()))
    if blocked:
        report["blocked"].extend(blocked)
        reasons = dict((element_id_value(e.Id), why) for e, why in blocked)
        for target in to_circuit:
            why = reasons.get(element_id_value(target.panel.Id))
            if why:
                target.circuit_error = u"DB is not editable: " + why
        to_circuit = [t for t in to_circuit
                      if element_id_value(t.panel.Id) not in reasons]
    # bulk loads per DB (only DBs we may edit)
    bulk_by_db = {}
    for key, (panel, items) in (plan or {}).items():
        if items and key in panels:
            items, item_blocked = borrow(list(items))
            if item_blocked:
                report["blocked"].extend(item_blocked)
            if items:
                bulk_by_db[key] = items
    if not to_circuit and not bulk_by_db:
        return report

    transaction, swallower = safe_transaction("Connect dummy loads")
    transaction.Start()
    try:
        # a) connect (with 1PH <-> 3PH retry)
        for target in to_circuit:
            target.circuited = connect(target, values, offset)
        # b) a DB that refused for another reason (e.g. no free way):
        #    remove its bulk loads and retry - kept only if it then works.
        for target in to_circuit:
            key = element_id_value(target.panel.Id)
            if target.circuited or key not in bulk_by_db:
                continue
            sub = DB.SubTransaction(doc)
            sub.Start()
            try:
                removed, problems = remove_bulk_loads(bulk_by_db[key])
                doc.Regenerate()
                if connect(target, values, offset):
                    sub.Commit()
                    target.circuited = True
                    report["bulk_by_db"][key] = (
                        target.panel, u"removed {} (freed a way)".format(
                            removed))
                    del bulk_by_db[key]
                else:
                    sub.RollBack()
            except Exception:
                if sub.GetStatus() == DB.TransactionStatus.Started:
                    sub.RollBack()
        # c) replace the bulk loads on every DB whose dummy is connected
        connected = set(element_id_value(t.panel.Id)
                        for t in to_circuit if t.circuited)
        connected |= set(element_id_value(t.panel.Id) for t in done_before)
        for key, items in list(bulk_by_db.items()):
            panel = panels[key]
            if key not in connected:
                report["bulk_by_db"][key] = (
                    panel, u"KEPT - dummy load not connected")
                continue
            try:
                removed, problems = remove_bulk_loads(items)
                report["removed"] += removed
                report["bulk_by_db"][key] = (
                    panel, u"removed {}".format(removed) + (
                        u" - " + u"; ".join(problems[:2])
                        if problems else u""))
                if problems:
                    report["remove_error"] = u"; ".join(problems[:3])
            except Exception as error:
                report["bulk_by_db"][key] = (
                    panel, u"NOT removed: {}".format(error))
                report["remove_error"] = str(error)
        status = transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    report["warnings"] += swallower.count
    report["errors"].extend(swallower.errors)
    if status != DB.TransactionStatus.Committed:
        for target in to_circuit:
            if target.circuited:
                target.circuited = False
                target.circuit_error = "circuit rolled back by Revit"
        report["removed"] = 0
        report["bulk_by_db"] = {}
        report["remove_error"] = u"Revit rolled the connection back: " + \
            u"; ".join(swallower.errors[:3])
    return report


def failure_reason(target):
    """Short, groupable reason why a placed load is not connected."""
    text = target.circuit_error or target.reason or u"not connected"
    if text.startswith(u"no DB"):
        return u"no DB found for the room"
    if text.startswith(u"DB is not editable"):
        return u"DB not editable (owned by another user)"
    return text.strip().rstrip(u".")[:160] or u"not connected"


def reason_groups(targets):
    """[(reason, count, [room labels])] for placed loads not connected,
    most frequent first."""
    groups = {}
    for target in targets:
        if target.instance is None or target.circuited:
            continue
        reason = failure_reason(target)
        entry = groups.setdefault(reason, [0, []])
        entry[0] += 1
        if len(entry[1]) < 6:
            entry[1].append(target.room_label)
    return sorted(((r, n, rooms) for r, (n, rooms) in groups.items()),
                  key=lambda item: -item[1])


def reasons_text(targets):
    groups = reason_groups(targets)
    if not groups:
        return u""
    total = sum(n for _, n, _ in groups)
    return u"{} not connected:  ".format(total) + u"   |   ".join(
        u"{} x {}".format(n, reason) for reason, n, _ in groups)


def save_csv(targets, values):
    """Full log as CSV next to the model (or in Documents); returns path."""
    import io
    import os
    folder = os.path.dirname(doc.PathName or u"")
    if not folder or not os.path.isdir(folder):
        folder = os.path.join(os.path.expanduser(u"~"), u"Documents")
    if not os.path.isdir(folder):
        folder = os.path.expanduser(u"~")
    path = os.path.join(folder, u"DummyLoadPlacer_log.csv")
    columns = [u"Level", u"Room", u"Short", u"Load", u"Phase", u"DB",
               u"Matched by", u"Dummy load id", u"Connected", u"Reason"]

    def cell(value):
        value = u"{}".format(value if value is not None else u"")
        return u'"' + value.replace(u'"', u'""') + u'"'
    lines = [u",".join(columns)]
    for target in targets:
        panel = target.panel
        lines.append(u",".join(cell(v) for v in (
            target.level.Name, target.room_label, target.short,
            format_load(target.load), target.phase,
            panel_label(panel) if panel is not None else u"",
            PANEL_MATCH_METHOD.get(element_id_value(panel.Id), u"")
            if panel is not None else u"",
            element_id_value(target.instance.Id)
            if target.instance is not None else u"",
            u"yes" if target.circuited else (
                u"already had dummy" if target.existing is not None
                else u"no"),
            u"" if target.circuited else failure_reason(target)
            if target.instance is not None else target.place_error)))
    try:
        with io.open(path, "w", encoding="utf-8-sig") as handle:
            handle.write(u"\n".join(lines))
        return path
    except Exception:
        return u""


def write_log(targets, values, report):
    """Line-by-line record in the pyRevit output window, with clickable
    element ids to zoom to each load."""
    try:
        output = script.get_output()
    except Exception:
        return
    try:
        output.print_md(u"## Dummy Load Placer - log")
        groups = reason_groups(targets)
        if groups:
            output.print_md(u"### Why loads are not connected")
            output.print_table(
                table_data=[[str(n), reason, u", ".join(rooms) + (
                    u" ..." if n > len(rooms) else u"")]
                    for reason, n, rooms in groups],
                columns=["Count", "Reason", "Rooms (examples)"])
        csv_path = save_csv(targets, values)
        if csv_path:
            output.print_md(u"Full log saved: **{}**".format(csv_path))
        rows = []
        for target in targets:
            if target.instance is not None:
                load_id = output.linkify(target.instance.Id)
                state = (u"connected to " + panel_label(target.panel)
                         if target.circuited else
                         u"NOT connected: " + (target.circuit_error or
                                               target.reason or u"-"))
            elif target.existing is not None:
                load_id = output.linkify(target.existing.Id)
                state = u"skipped - " + panel_label(target.panel) + \
                    u" already has this dummy load"
            else:
                load_id = u"-"
                state = u"NOT placed: " + (target.place_error or u"-")
            rows.append([target.level.Name, target.room_label,
                         target.short or u"-", format_load(target.load),
                         target.phase or phase_label(target, values),
                         load_id, state])
        output.print_table(table_data=rows, columns=[
            "Level", "Room", "Short", "Load", "Phase", "Dummy load",
            "Result"])
        if report.get("dist_assigned"):
            output.print_md(u"### Distribution system assigned")
            output.print_table(table_data=[list(r) for r in
                                           report["dist_assigned"]],
                               columns=["DB", "Distribution system"])
        if report.get("bulk_by_db"):
            output.print_md(u"### Bulk loads per DB")
            output.print_table(
                table_data=[[panel_label(panel), output.linkify(panel.Id),
                             state] for panel, state in sorted(
                    report["bulk_by_db"].values(),
                    key=lambda item: panel_label(item[0]))],
                columns=["DB", "Id", "Bulk load"])
        if report["errors"]:
            output.print_md(u"**Revit errors resolved:** " +
                            u"; ".join(sorted(set(report["errors"]))[:10]))
    except Exception:
        pass


# =============================================================================
# Results window: 3D preview + table, Keep / Undo all
# =============================================================================
RESULT_BODY = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Dummy Load Placer - result" Width="1320" Height="860"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B" UseLayoutRounding="True">
  <Window.Resources>
__STYLES__
  </Window.Resources>
  <Grid>
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>
__HEADER__
    <Grid Grid.Row="1" Margin="20,16,20,4">
      <Grid.RowDefinitions>
        <RowDefinition Height="Auto"/>
        <RowDefinition Height="Auto"/>
        <RowDefinition Height="Auto"/>
        <RowDefinition Height="*"/>
      </Grid.RowDefinitions>
      <UniformGrid Grid.Row="0" Rows="1" Columns="5" Margin="0,0,-8,12">
        <Border Style="{StaticResource Tile}">
          <StackPanel>
            <TextBlock x:Name="txtStatPlaced" Style="{StaticResource StatValue}"/>
            <TextBlock Style="{StaticResource StatLabel}" Text="Dummy loads placed"/>
          </StackPanel>
        </Border>
        <Border Style="{StaticResource Tile}">
          <StackPanel>
            <TextBlock x:Name="txtStatConnected" Style="{StaticResource StatValue}"
                       Foreground="#16A34A"/>
            <TextBlock Style="{StaticResource StatLabel}" Text="Connected to DB"/>
          </StackPanel>
        </Border>
        <Border Style="{StaticResource Tile}">
          <StackPanel>
            <TextBlock x:Name="txtStatFree" Style="{StaticResource StatValue}"
                       Foreground="#EA580C"/>
            <TextBlock Style="{StaticResource StatLabel}" Text="Not connected"/>
          </StackPanel>
        </Border>
        <Border Style="{StaticResource Tile}">
          <StackPanel>
            <TextBlock x:Name="txtStatRemoved" Style="{StaticResource StatValue}"
                       Foreground="#DC2626"/>
            <TextBlock Style="{StaticResource StatLabel}" Text="Bulk loads removed"/>
          </StackPanel>
        </Border>
        <Border Style="{StaticResource Tile}">
          <StackPanel>
            <TextBlock x:Name="txtStatKva" Style="{StaticResource StatValue}"/>
            <TextBlock Style="{StaticResource StatLabel}" Text="Total dummy load (kVA)"/>
          </StackPanel>
        </Border>
      </UniformGrid>
      <Border x:Name="reasonBanner" Grid.Row="1" Background="#FEF2F2"
              BorderBrush="#FECACA" BorderThickness="1" CornerRadius="8"
              Padding="14,10" Margin="0,0,0,12">
        <TextBlock x:Name="txtReasons" TextWrapping="Wrap" FontSize="15"
                   FontWeight="SemiBold" Foreground="#991B1B"/>
      </Border>
      <DockPanel Grid.Row="2" Margin="0,0,0,8">
        <TextBlock Text="Result in 3D" Style="{StaticResource CardTitle}" Margin="0,0,16,0"/>
__LEGEND__
      </DockPanel>
      <Grid Grid.Row="3">
        <Grid.ColumnDefinitions>
          <ColumnDefinition Width="5*"/>
          <ColumnDefinition Width="12"/>
          <ColumnDefinition Width="4*"/>
        </Grid.ColumnDefinitions>
        <Border Grid.Column="0" Background="White" BorderBrush="#E2E8F0"
                BorderThickness="1" CornerRadius="10" Padding="2">
          <Border x:Name="previewBorder" Background="White"/>
        </Border>
        <Border Grid.Column="2" Background="White" BorderBrush="#E2E8F0"
                BorderThickness="1" CornerRadius="10">
          <DockPanel>
            <TextBlock DockPanel.Dock="Top" Text="Placed dummy loads"
                       Style="{StaticResource CardTitle}" Margin="12,12,12,10"/>
            <Border x:Name="tableHeader" DockPanel.Dock="Top"/>
            <ScrollViewer VerticalScrollBarVisibility="Auto">
              <StackPanel x:Name="spTable"/>
            </ScrollViewer>
          </DockPanel>
        </Border>
      </Grid>
    </Grid>
    <Border Grid.Row="2" Background="White" BorderBrush="#E2E8F0"
            BorderThickness="0,1,0,0" Padding="20,14">
      <DockPanel>
        <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
          <Button Content="Undo all" Style="{StaticResource DangerButton}"
                  Margin="0,0,10,0" Click="undo_clicked"/>
          <Button Content="Keep" Style="{StaticResource PrimaryButton}"
                  IsDefault="True" Click="keep_clicked"/>
        </StackPanel>
        <TextBlock x:Name="txtSummary" VerticalAlignment="Center" TextWrapping="Wrap"
                   Foreground="#475569" Margin="0,0,16,0"/>
      </DockPanel>
    </Border>
  </Grid>
</Window>
"""

RESULT_XAML = build_xaml(
    RESULT_BODY, "Dummy Load Placer - result",
    "Check the new dummy loads, then Keep or Undo all",
    ((COLOR_LOAD_OK, "Connected to DB"), (COLOR_LOAD_FREE, "Not connected"),
     (COLOR_PANEL, "DB")))


RESULT_WIDTHS = (0.7, 0.8, 1.5, 0.9, 0.7, 0.6, 0.5, 1.4)


class ResultWindow(forms.WPFWindow):
    def __init__(self, view, targets, summary, room_type_param, report):
        forms.WPFWindow.__init__(self, RESULT_XAML, literal_string=True)
        placed = [t for t in targets if t.instance is not None]
        connected = [t for t in placed if t.circuited]
        loads = [t.load for t in placed if t.load is not None]
        self.txtStatPlaced.Text = str(len(placed))
        self.txtStatConnected.Text = str(len(connected))
        self.txtStatFree.Text = str(len(placed) - len(connected))
        self.txtStatRemoved.Text = str(report["removed"])
        self.txtStatKva.Text = u"{:,.1f}".format(sum(loads) / 1000.0) \
            if loads else u"-"
        self.room_type_param = room_type_param
        self.keep = True            # closing with X keeps the work
        self.preview = PreviewHost(self.previewBorder)
        self.Closed += self.on_closed
        self.txtSummary.Text = summary
        reasons = reasons_text(targets)
        if reasons:
            self.txtReasons.Text = reasons
        else:
            self.reasonBanner.Visibility = Visibility.Collapsed
        self.tableHeader.Child = table_row(
            ("Mark", "Level", "Room", "Room type", "Short", "Load", "Phase",
             "DB / status"),
            RESULT_WIDTHS, header=True)
        for number, target in enumerate(placed):
            if target.circuited:
                status, accent = panel_label(target.panel), COLOR_LOAD_OK
            elif target.panel is not None:
                status = u"{} - failed: {}".format(
                    panel_label(target.panel), target.circuit_error)
                accent = COLOR_LOAD_FREE
            else:
                status = target.reason or "not connected"
                accent = COLOR_LOAD_FREE
            self.spTable.Children.Add(table_row(
                (target.mark or "-", target.level.Name, target.room_label,
                 target.room_type(self.room_type_param),
                 target.short or "-", format_load(target.load),
                 target.phase or "-", status),
                RESULT_WIDTHS, accent=accent, index=number))
        self.preview.show(view)

    def on_closed(self, sender, args):
        self.preview.dispose()

    def undo_clicked(self, sender, args):
        self.keep = False
        self.Close()

    def keep_clicked(self, sender, args):
        self.keep = True
        self.Close()


def build_summary(targets, values, report):
    placed = [t for t in targets if t.instance is not None]
    lines = ["Placed {} dummy load(s).".format(len(placed))]
    skipped = len([t for t in targets if t.existing is not None])
    if skipped:
        lines.append("{} room(s) skipped - their DB already has a dummy "
                     "load.".format(skipped))
    three = len([t for t in placed if t.phase.startswith(u"3PH")])
    if values.get("symbol3") is not None:
        lines.append("{} x 3-phase, {} x single-phase.".format(
            three, len(placed) - three))
    if values["mark_prefix"] and placed:
        lines.append("Marks {} to {}.".format(placed[0].mark, placed[-1].mark))
    if values["circuit"] is not None:
        lines.append("Connected to a DB: {} of {}.".format(
            len([t for t in placed if t.circuited]), len(placed)))
    loaded = [t.load for t in placed if t.load is not None]
    if loaded:
        lines.append("Total dummy load: {:,.1f} kVA.".format(
            sum(loaded) / 1000.0))
    if values["remove_bulk"]:
        lines.append("Bulk loads removed: {}.".format(report["removed"]))
        kept = [1 for _, state in report.get("bulk_by_db", {}).values()
                if state.startswith(u"KEPT")]
        if kept:
            lines.append("{} DB(s) kept their bulk load because the dummy "
                         "load could not be connected.".format(len(kept)))
    if report.get("dist_assigned"):
        names = {}
        for _, dist in report["dist_assigned"]:
            names[dist] = names.get(dist, 0) + 1
        lines.append("Distribution system given to {} DB(s): {}.".format(
            len(report["dist_assigned"]), u", ".join(
                u"{} x '{}'".format(n, d) for d, n in names.items())))
    if report.get("dist_failed"):
        lines.append("{} DB(s) still have no distribution system: {}".format(
            len(report["dist_failed"]), u", ".join(report["dist_failed"][:5])))
    swapped = len([t for t in placed if u"swapped" in (t.phase or u"")])
    if swapped:
        lines.append("{} load(s) switched 1PH/3PH to match their DB.".format(
            swapped))
    if report.get("blocked"):
        names = sorted(set(u"{} ({})".format(
            panel_label(e.BaseEquipment) if isinstance(e, ElectricalSystem)
            and e.BaseEquipment is not None else
            (panel_label(e) if e.Category is not None and
             element_id_value(e.Category.Id) == element_id_value(DB.ElementId(
                 DB.BuiltInCategory.OST_ElectricalEquipment))
             else bulk_label(e)), why) for e, why in report["blocked"]))
        lines.append(u"Not editable (workshared - ask the owner to "
                     u"relinquish): " + u", ".join(names[:6]))
    if report["remove_error"]:
        lines.append("Bulk load removal failed: {}".format(
            report["remove_error"]))
    if report["failed"]:
        lines.append("{} could not be placed: {}".format(
            len(report["failed"]), report["failed"][0]))
    if report["offset"]:
        lines.append("{} load(s) could not be set to the level + offset "
                     "height.".format(report["offset"]))
    if report["load"]:
        lines.append(u"Load parameter '{}' not set on {}: {}".format(
            values["load_param"], len(report["load"]), report["load"][0]))
    if report["warnings"]:
        lines.append("{} Revit warning(s) dismissed.".format(
            report["warnings"]))
    return u"  ".join(lines)


# =============================================================================
# Main
# =============================================================================
def main():
    symbols = placeable_symbols()
    if not symbols:
        forms.alert(
            "No placeable (non-hosted) family types were found in the "
            "Electrical Fixtures, Electrical Equipment, Mechanical Equipment, "
            "Generic Models or Lighting Devices categories.\n\n"
            "Load your dummy load family first (Insert > Load Family).",
            title=TITLE, warn_icon=True)
        return
    levels = all_levels()
    panels = all_panels()
    settings, config = load_settings()

    while True:
        form = DummyLoadForm(symbols, levels, panels, settings)
        form.ShowDialog()
        if form.request != "pick_link":
            break
        settings.update(form.pending_settings)
        try:
            reference = uidoc.Selection.PickObject(
                ObjectType.Element, LinkFilter(),
                "Click the architectural link (any element of it)")
            settings["arch_link"] = doc.GetElement(reference).Name
        except OperationCanceledException:
            pass                    # keep the previous choice
    values = form.values
    if values is None:
        return
    save_settings(config, values["settings"])

    mode = values["mode"]
    base = collect_area_targets(values)

    targets = expand_targets(base, values)
    if not targets:
        message = u"Nothing to place."
        if mode in ROOM_MODES:
            message += u"\n\n" + area_diagnostics(
                area_category(mode), values["levels"],
                values["room_filter"], values["source"])
        forms.alert(message, title=TITLE)
        return
    if len(targets) > MAX_WITHOUT_ASKING and not forms.alert(
            "{} dummy loads will be placed. Continue?".format(
                len([t for t in targets if t.existing is None])),
            title=TITLE, yes=True, no=True):
        return

    plan = bulk_plan(targets, values)
    bulk = bulk_elements(plan)
    if bulk:
        lines = [bulk_breakdown(plan) + u".", u"",
                 "{} bulk load(s) will be REPLACED on {} DB(s) - each is "
                 "removed only when the dummy load connects to that DB:".format(
            len(bulk), len([1 for _, items in plan.values() if items]))]
        for panel, items in plan.values():
            if items:
                lines.append(u"  {}: {}".format(
                    panel_label(panel), describe_bulk(items)))
        lines.append("")
        lines.append("You can still Undo all from the result window. "
                     "Continue?")
        if not forms.alert("\n".join(lines[:25]), title=TITLE,
                           yes=True, no=True):
            return

    try:
        view = ensure_preview_view()
    except Exception:
        view = None
    group = DB.TransactionGroup(doc, "Place dummy loads")
    group.Start()
    try:
        report = place_loads(targets, values, plan)
    except Exception:
        if group.GetStatus() == DB.TransactionStatus.Started:
            group.RollBack()
        raise
    placed = [t for t in targets if t.instance is not None]
    write_log(targets, values, report)
    summary = build_summary(targets, values, report)
    if not placed:
        if report["removed"]:
            group.Assimilate()          # clean-up run: spares removed
            forms.alert(u"No new dummy load was needed (the DBs already "
                        u"have one).\n\n" + summary, title=TITLE)
            return
        group.RollBack()
        if all(t.existing is not None for t in targets):
            forms.alert(u"Every room's DB already has a dummy load and no "
                        u"bulk / spare load is left to remove.\n\n" +
                        summary, title=TITLE)
            return
        forms.alert(u"No dummy load could be placed.\n\n" + summary +
                    u"\n\nSee the pyRevit output window for each room.",
                    title=TITLE, warn_icon=True)
        return

    keep = True
    try:
        if view is not None:
            used_levels = []
            for target in placed:
                if element_id_value(target.level.Id) not in [
                        element_id_value(l.Id) for l in used_levels]:
                    used_levels.append(target.level)
            coloured = [(t.instance, COLOR_LOAD_OK if t.circuited
                         else COLOR_LOAD_FREE) for t in placed]
            panel_map = dict((element_id_value(t.panel.Id), t.panel)
                             for t in placed if t.panel is not None)
            coloured += [(p, COLOR_PANEL) for p in panel_map.values()]
            points = [t.point for t in placed]
            points += [element_point(p) for p in panel_map.values()]
            try:
                with revit.Transaction("Dummy load result preview"):
                    frame_view(view, used_levels, points)
                    paint(view, coloured, [])
            except Exception:
                pass                # colours are only a convenience

        result = ResultWindow(view, targets, summary,
                              values["room_type_param"], report)
        result.ShowDialog()
        keep = result.keep
    except Exception as error:
        # The result window failed - never lose the work because of it.
        keep = forms.alert(
            u"{}\n\n(The result preview could not be shown: {})\n\n"
            u"Keep the dummy loads?".format(summary, error),
            title=TITLE, yes=True, no=True)
    if keep:
        group.Assimilate()
        try:
            ids = List[DB.ElementId]()
            for target in placed:
                if target.instance.IsValidObject:
                    ids.Add(target.instance.Id)
            uidoc.Selection.SetElementIds(ids)   # show what was placed
            uidoc.ShowElements(ids)              # and zoom to them
        except Exception:
            pass
        kept = [t for t in placed if t.instance.IsValidObject]
        connected = len([t for t in kept if t.circuited])
        first = kept[0] if kept else None
        forms.alert(
            u"{} dummy load(s) kept and SELECTED in the model "
            u"({} connected to a DB).\n\n"
            u"Family: {}\nFirst one: id {} in room {} on {}\n\n"
            u"If you cannot see them, the family has no symbol visible in "
            u"this view (check Visibility/Graphics for its category and the "
            u"view range). The pyRevit output window lists every room."
            .format(len(kept), connected,
                    symbol_label(values["symbol"]) + (
                        u"  /  3-phase: " + symbol_label(values["symbol3"])
                        if values.get("symbol3") is not None else u""),
                    element_id_value(first.instance.Id) if first else "-",
                    first.room_label if first else "-",
                    first.level.Name if first else "-"),
            title=TITLE)
    else:
        group.RollBack()


main()

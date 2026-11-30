# -*- coding: utf-8 -*-
__title__ = "Panel Name\nfrom Room"
__doc__ = (
    "Name DB panels after the room they stand in (e.g. guest rooms). Rooms "
    "can come from this model or a linked model. Filter rooms by name / "
    "number / Short Name and panels by level / family, build the name from a template "
    "such as DB-{number}, review every change, then write Panel Name."
)

# =============================================================================
# PANEL NAME FROM ROOM
# -----------------------------------------------------------------------------
# What it does
#   1. A dialog collects:
#        ROOMS  - source (this model or a loaded Revit link), room name
#                 contains (default "GUEST"), room number contains, ignore
#                 case, only rooms whose "Short Name" parameter (name
#                 editable) has a value, optional Short Name contains,
#                 tick list of the Short Name values found in the rooms
#                 that hold panels (untick values to leave them out).
#        PANELS - scope (model / active view / selection), family or type
#                 contains (default "DB"), level and family tick lists,
#                 which panels may be renamed (all / only empty names /
#                 only names that differ).
#        NAME   - building prefix (default "DB-A2") and a template with
#                 tokens {prefix} {floor} {unit} {number} {name} {short}
#                 {level} {old} {mark}. Default "{prefix}-L{floor}-{unit}":
#                 room 304 -> floor 03, unit 04 -> "DB-A2-L03-04"
#                 (room 1204 -> "DB-A2-L12-04"). Optional A / B / C suffix
#                 when a room holds more than one panel; skip names that
#                 would duplicate another panel's name.
#   2. The room of each panel is found from its location point. Recessed /
#      wall-mounted panels whose point lies inside the wall are found by
#      probing a little in front of / behind the panel and higher up.
#   3. PREVIEW TABLE: every panel is listed with its EXISTING Panel Name
#      next to the NEW name built from its room, plus room number / name /
#      Short Name, level and status. Search, sort by any column, show or
#      hide unchanged / skipped panels, tick or untick rows - nothing is
#      written until you press "Rename ticked panels".
#   4. Panel Name is written in ONE transaction (a single Ctrl+Z undoes it).
#   5. Report in the pyRevit output window (clickable ids), optional CSV,
#      optional selection and 3D view of the renamed panels.
#
# MODIFIES THE MODEL - writes the Panel Name parameter of the panels you
# confirm (and may create / update the 3D view "Panel Name from Room").
#
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

import io
import string
import traceback

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Architecture import Room
from pyrevit import forms, revit, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
clr.AddReference("System.Data")
from System import Boolean, Int64, String
from System.Collections.Generic import List
from System.Data import DataTable
from System.Windows import SystemParameters, Thickness
from System.Windows.Controls import CheckBox, TextBlock
from System.Windows.Media import Brushes

TITLE = "Panel Name from Room"
VIEW_NAME_PREFIX = "Panel Name from Room"
SECTION_BOX_PADDING_MM = 1000.0
PROBE_OFFSETS_MM = (300.0, 600.0)          # in front of / behind the panel
PROBE_HEIGHTS_MM = (0.0, 500.0, 1500.0)    # above the location point
COLOUR_DONE = (40, 170, 70)
COLOUR_FAILED = (220, 30, 30)

TOGGLES = ["chkIgnoreCase", "chkShortName", "chkSuffix", "chkSkipDuplicates",
           "chkReport", "chkSelect", "chk3D", "chkCsv"]

DEFAULT_SETTINGS = {
    "source": "",
    "roomName": "GUEST",
    "roomNumber": "",
    "shortParam": "Short Name",
    "shortContains": "",
    "shortUnticked": "",
    "panelContains": "DB",
    "template": "{prefix}-L{floor}-{unit}",
    "prefix": "DB-A2",
    "unitDigits": "2",
    "floorDigits": "2",
    "separator": "-",
    "copyParams": "",
    "scope": "model",
    "rename": "differ",
    "chkIgnoreCase": "1",
    "chkShortName": "1",
    "chkSuffix": "1",
    "chkSkipDuplicates": "1",
    "chkReport": "1",
    "chkSelect": "1",
    "chk3D": "1",
    "chkCsv": "0",
}

TOKENS = ("prefix", "floor", "unit", "number", "name", "short", "level",
          "old", "mark")
OLD_DEFAULT_TEMPLATES = ("DB-{number}",)   # replaced by the new default


# =============================================================================
# Helpers
# =============================================================================
def element_id_value(element_id):
    """ElementId -> integer on every Revit version (2023 - 2027)."""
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


def id_list(element_ids):
    result = List[DB.ElementId]()
    for element_id in element_ids:
        result.Add(element_id)
    return result


def is_true(value):
    return str(value) in ("1", "True", "true")


def text_block(text):
    block = TextBlock()
    block.Text = text
    return block


def html_escape(text):
    return (u"{}".format(text).replace(u"&", u"&amp;")
            .replace(u"<", u"&lt;").replace(u">", u"&gt;"))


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
            settings[key] = str(stored)
    if settings["template"] in OLD_DEFAULT_TEMPLATES:
        settings["template"] = DEFAULT_SETTINGS["template"]
    return settings, config


def save_settings(config, settings):
    if config is None:
        return
    try:
        for key, value in settings.items():
            setattr(config, key, str(value))
        script.save_config()
    except Exception:
        pass


def suffix_letters(index):
    """0 -> A, 25 -> Z, 26 -> AA ..."""
    letters = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = string.ascii_uppercase[remainder] + letters
    return letters


def split_room_number(number, unit_digits, floor_digits):
    """'304' -> ('03', '04'); '1204' -> ('12', '04'); 'A-304' -> ('03', '04').
    Uses the last run of digits in the room number: the last <unit_digits>
    digits are the unit, the rest is the floor padded to <floor_digits>.
    Returns (None, None) when the number has too few digits."""
    digits = u""
    for character in reversed(number or u""):
        if character.isdigit():
            digits = character + digits
        elif digits:
            break
    if len(digits) <= unit_digits:
        return None, None
    floor = digits[:-unit_digits].lstrip(u"0") or u"0"
    return floor.zfill(floor_digits), digits[-unit_digits:]


def fill_template(template, values):
    result = template
    for token in TOKENS:
        result = result.replace(u"{" + token + u"}", values.get(token, u""))
    return result.strip()


# =============================================================================
# Panels
# =============================================================================
class PanelRecord(object):
    def __init__(self, doc, element):
        self.element = element
        self.id = element.Id
        self.id_int = element_id_value(element.Id)
        self.level = level_name(doc, element)
        self.family, self.type_name = family_and_type(doc, element)
        parameter = element.get_Parameter(
            DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
        self.name_parameter = parameter
        self.old_name = (parameter.AsString() or u"") if parameter else u""
        mark = element.get_Parameter(DB.BuiltInParameter.ALL_MODEL_MARK)
        self.mark = (mark.AsString() or u"") if mark else u""
        self.room = None            # RoomInfo
        self.new_name = None
        self.status = u""


class RoomInfo(object):
    def __init__(self, room, short_parameter):
        self.key = element_id_value(room.Id)
        self.number = room.Number or u""
        parameter = room.get_Parameter(DB.BuiltInParameter.ROOM_NAME)
        self.name = (parameter.AsString() or u"") if parameter else u""
        level = room.Level
        self.level = level.Name if level is not None else u""
        self.short = room_parameter_text(room, short_parameter)


def room_parameter_text(room, parameter_name):
    """Text of a room parameter ("Short Name"); "" when the room does not
    have it or it is empty."""
    if not parameter_name:
        return u""
    parameter = room.LookupParameter(parameter_name)
    if parameter is None or not parameter.HasValue:
        return u""
    if parameter.StorageType == DB.StorageType.String:
        value = parameter.AsString()
    else:
        value = parameter.AsValueString()
    return (value or u"").strip()


def level_name(doc, element):
    level_id = element.LevelId
    if level_id is None or level_id == DB.ElementId.InvalidElementId:
        for name in ("FAMILY_LEVEL_PARAM", "INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM",
                     "INSTANCE_REFERENCE_LEVEL_PARAM", "SCHEDULE_LEVEL_PARAM"):
            bip = getattr(DB.BuiltInParameter, name, None)
            if bip is None:
                continue
            parameter = element.get_Parameter(bip)
            if parameter is not None and parameter.HasValue:
                candidate = parameter.AsElementId()
                if candidate != DB.ElementId.InvalidElementId:
                    level_id = candidate
                    break
    if level_id is None or level_id == DB.ElementId.InvalidElementId:
        return "(No level)"
    level = doc.GetElement(level_id)
    return level.Name if level is not None else "(No level)"


def family_and_type(doc, element):
    element_type = doc.GetElement(element.GetTypeId())
    if element_type is None:
        return "(No family)", "(No type)"
    family = getattr(element_type, "FamilyName", None) or "(System family)"
    parameter = element_type.get_Parameter(
        DB.BuiltInParameter.SYMBOL_NAME_PARAM)
    type_name = parameter.AsString() if parameter is not None else ""
    return family, type_name or "(No type)"


def collect_panels(doc):
    panels = []
    for element in (DB.FilteredElementCollector(doc)
                    .OfCategory(DB.BuiltInCategory.OST_ElectricalEquipment)
                    .WhereElementIsNotElementType()):
        if not isinstance(element, DB.FamilyInstance):
            continue
        record = PanelRecord(doc, element)
        if record.name_parameter is None:
            continue
        panels.append(record)
    return panels


# =============================================================================
# Rooms
# =============================================================================
class RoomSource(object):
    """This model, or one loaded Revit link."""

    def __init__(self, label, room_doc, transform):
        self.label = label
        self.doc = room_doc
        self.to_local = transform.Inverse if transform is not None else None

    def room_at(self, point):
        if self.to_local is not None:
            point = self.to_local.OfPoint(point)
        try:
            room = self.doc.GetRoomAtPoint(point)
        except Exception:
            return None
        return room if isinstance(room, Room) else None


def room_sources(doc):
    sources = [RoomSource("This model", doc, None)]
    for link in DB.FilteredElementCollector(doc).OfClass(
            DB.RevitLinkInstance):
        link_doc = link.GetLinkDocument()
        if link_doc is None:
            continue
        sources.append(RoomSource(u"Link: {}".format(link.Name), link_doc,
                                  link.GetTotalTransform()))
    return sources


def probe_points(element):
    location = element.Location
    if not isinstance(location, DB.LocationPoint):
        box = element.get_BoundingBox(None)
        if box is None:
            return []
        origin = (box.Min + box.Max) * 0.5
    else:
        origin = location.Point
    try:
        facing = element.FacingOrientation
        facing = DB.XYZ(facing.X, facing.Y, 0.0)
        facing = facing.Normalize() if facing.GetLength() > 1e-9 else None
    except Exception:
        facing = None

    points = []
    for height in PROBE_HEIGHTS_MM:
        base = origin + DB.XYZ(0, 0, mm_to_internal(height))
        points.append(base)
        if facing is not None:
            for offset in PROBE_OFFSETS_MM:
                step = facing * mm_to_internal(offset)
                points.append(base + step)
                points.append(base - step)
    return points


ROOM_CACHE = {}


def find_room(source, panel):
    """Room holding the panel (cached per room source)."""
    key = (source.label, panel.id_int)
    if key not in ROOM_CACHE:
        try:
            ROOM_CACHE[key] = locate_room(source, panel)
        except Exception:
            ROOM_CACHE[key] = None
    return ROOM_CACHE[key]


def instance_room(element):
    """Revit's own room of a family instance (honours the family's Room
    Calculation Point). Read with get_Room(phase): in IronPython the plain
    .Room property can return an 'indexer' helper object instead of a room
    because FamilyInstance also has the indexed Room[Phase] property."""
    doc = element.Document
    phases = []
    try:
        created = doc.GetElement(element.CreatedPhaseId)
        if created is not None:
            phases.append(created)
    except Exception:
        pass
    try:
        if doc.Phases.Size > 0:
            phases.append(doc.Phases.get_Item(doc.Phases.Size - 1))
    except Exception:
        pass
    for phase in phases:
        try:
            room = element.get_Room(phase)
        except Exception:
            room = None
        if isinstance(room, Room):
            return room
    return None


def locate_room(source, panel):
    # Host-model rooms: Revit's own room of the instance first.
    if source.to_local is None:
        room = instance_room(panel.element)
        if room is not None:
            return room
    for point in probe_points(panel.element):
        room = source.room_at(point)
        if room is not None:
            return room
    return None


# =============================================================================
# Matching and naming
# =============================================================================
def text_match(value, wanted, ignore_case):
    wanted = wanted.strip()
    if not wanted:
        return True
    if ignore_case:
        return wanted.upper() in value.upper()
    return wanted in value


def propose(doc, uidoc, panels, source, options):
    """Fill room / new_name / status on the filtered panels.
    Returns (proposals, no_room, other_room, no_short)."""
    scope_ids = None
    if options["scope"] == "view":
        scope_ids = set(
            element_id_value(element_id) for element_id in
            DB.FilteredElementCollector(doc, doc.ActiveView.Id)
            .WhereElementIsNotElementType().ToElementIds())
    elif options["scope"] == "selection":
        scope_ids = set(element_id_value(element_id) for element_id in
                        uidoc.Selection.GetElementIds())

    ignore_case = options["chkIgnoreCase"]
    in_rooms = {}
    no_room, other_room, no_short = [], [], []
    for panel in panels:
        panel.room = None
        panel.new_name = None
        panel.status = u""
        if scope_ids is not None and panel.id_int not in scope_ids:
            continue
        if panel.level not in options["levels"]:
            continue
        if panel.family not in options["families"]:
            continue
        if not text_match(u"{} {}".format(panel.family, panel.type_name),
                          options["panelContains"], ignore_case):
            continue
        if options["rename"] == "empty" and panel.old_name.strip():
            continue
        room = find_room(source, panel)
        if room is None:
            no_room.append(panel)
            continue
        info = RoomInfo(room, options["shortParam"])
        if not (text_match(info.name, options["roomName"], ignore_case) and
                text_match(info.number, options["roomNumber"], ignore_case)):
            other_room.append(panel)
            continue
        if options["chkShortName"] and not info.short:
            panel.short_room = info
            no_short.append(panel)
            continue
        if not text_match(info.short, options["shortContains"], ignore_case):
            other_room.append(panel)
            continue
        if options["shortValues"] is not None and \
                info.short not in options["shortValues"]:
            other_room.append(panel)
            continue
        panel.room = info
        in_rooms.setdefault(info.key, []).append(panel)

    proposals = []
    for members in in_rooms.values():
        members.sort(key=lambda p: p.id_int)
        for index, panel in enumerate(members):
            floor, unit = split_room_number(panel.room.number,
                                            options["unitDigits"],
                                            options["floorDigits"])
            needs_split = (u"{floor}" in options["template"] or
                           u"{unit}" in options["template"])
            name = fill_template(options["template"], {
                "prefix": options["prefix"], "floor": floor or u"",
                "unit": unit or u"",
                "number": panel.room.number, "name": panel.room.name,
                "short": panel.room.short, "level": panel.room.level,
                "old": panel.old_name, "mark": panel.mark})
            if options["chkSuffix"] and len(members) > 1:
                name = u"{}{}{}".format(name, options["separator"],
                                        suffix_letters(index))
            panel.new_name = name
            if needs_split and floor is None:
                panel.status = u"Room number has too few digits"
            elif not name:
                panel.status = u"Empty name"
            elif name == panel.old_name:
                panel.status = u"Unchanged"
            proposals.append(panel)

    # Duplicate check against every other panel and between the proposals.
    if options["chkSkipDuplicates"]:
        changing = set(p.id_int for p in proposals if not p.status)
        taken = {}
        for panel in panels:
            if panel.id_int not in changing and panel.old_name:
                taken.setdefault(panel.old_name.upper(), []).append(panel)
        for panel in proposals:
            if panel.status:
                continue
            key = panel.new_name.upper()
            if key in taken:
                panel.status = u"Duplicate name"
            else:
                taken[key] = [panel]

    proposals.sort(key=lambda p: (p.level.upper(), p.room.number, p.id_int))
    return proposals, no_room, other_room, no_short


# =============================================================================
# Dialog
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Panel Name from Room" Width="860" SizeToContent="Height"
        ResizeMode="NoResize" WindowStartupLocation="CenterScreen"
        ShowInTaskbar="False" Background="#F1F4F9"
        FontFamily="Segoe UI" FontSize="12" Foreground="#1E293B"
        UseLayoutRounding="True">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="16,14"/>
      <Setter Property="Margin" Value="0,0,0,12"/>
    </Style>
    <Style x:Key="CardTitle" TargetType="TextBlock">
      <Setter Property="FontSize" Value="14"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#0F172A"/>
      <Setter Property="Margin" Value="0,0,0,8"/>
    </Style>
    <Style x:Key="Label" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#334155"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Margin" Value="0,8,0,4"/>
    </Style>
    <Style x:Key="Hint" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
      <Setter Property="Margin" Value="0,3,0,0"/>
    </Style>
    <Style TargetType="CheckBox">
      <Setter Property="Margin" Value="0,3,14,3"/>
    </Style>
    <Style TargetType="RadioButton">
      <Setter Property="Margin" Value="0,3,14,3"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Height" Value="28"/>
      <Setter Property="Padding" Value="6,0"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="28"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style x:Key="Small" TargetType="Button">
      <Setter Property="Padding" Value="8,1"/>
      <Setter Property="Margin" Value="6,0,0,0"/>
      <Setter Property="Background" Value="#F1F5F9"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
    </Style>
    <Style x:Key="TickList" TargetType="Border">
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="6"/>
      <Setter Property="Padding" Value="8,4"/>
      <Setter Property="Height" Value="110"/>
    </Style>
  </Window.Resources>

  <DockPanel Margin="16">
    <Grid DockPanel.Dock="Bottom" Margin="0,4,0,0">
      <TextBlock x:Name="tbStatus" VerticalAlignment="Center"
                 Foreground="#64748B" TextWrapping="Wrap" Margin="0,0,250,0"/>
      <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
        <Button x:Name="btnCancel" Content="Cancel" Width="90" Height="32"
                Margin="0,0,8,0" IsCancel="True"/>
        <Button x:Name="btnFind" Content="Preview changes" Width="150"
                Height="32" IsDefault="True" Background="#2563EB"
                Foreground="White" BorderBrush="#1D4ED8" FontWeight="SemiBold"/>
      </StackPanel>
    </Grid>

    <ScrollViewer VerticalScrollBarVisibility="Auto">
      <StackPanel>
        <Grid>
          <Grid.ColumnDefinitions>
            <ColumnDefinition Width="*"/>
            <ColumnDefinition Width="12"/>
            <ColumnDefinition Width="*"/>
          </Grid.ColumnDefinitions>

          <!-- Rooms + name -->
          <StackPanel Grid.Column="0">
            <Border Style="{StaticResource Card}">
              <StackPanel>
                <TextBlock Style="{StaticResource CardTitle}" Text="1  Rooms"/>
                <TextBlock Style="{StaticResource Label}" Text="Take rooms from" Margin="0,0,0,4"/>
                <ComboBox x:Name="cbSource"/>
                <TextBlock Style="{StaticResource Label}" Text="Room name contains"/>
                <TextBox x:Name="txtRoomName"/>
                <TextBlock Style="{StaticResource Label}" Text="Room number contains (optional)"/>
                <TextBox x:Name="txtRoomNumber"/>
                <TextBlock Style="{StaticResource Label}" Text="Short Name parameter"/>
                <TextBox x:Name="txtShortParam"/>
                <CheckBox x:Name="chkShortName" Content="Only rooms where this parameter has a value" Margin="0,6,0,0"/>
                <TextBlock Style="{StaticResource Label}" Text="Short Name contains (optional)"/>
                <TextBox x:Name="txtShortContains"/>
                <DockPanel Margin="0,8,0,4">
                  <StackPanel Orientation="Horizontal" DockPanel.Dock="Right">
                    <Button x:Name="btnShortAll" Content="All" Style="{StaticResource Small}"/>
                    <Button x:Name="btnShortNone" Content="None" Style="{StaticResource Small}"/>
                    <Button x:Name="btnShortReload" Content="Reload" Style="{StaticResource Small}"/>
                  </StackPanel>
                  <TextBlock Style="{StaticResource Label}" Text="Short Names of rooms with panels" Margin="0" VerticalAlignment="Center"/>
                </DockPanel>
                <Border Style="{StaticResource TickList}" Height="130">
                  <ScrollViewer VerticalScrollBarVisibility="Auto">
                    <StackPanel x:Name="spShort"/>
                  </ScrollViewer>
                </Border>
                <TextBlock x:Name="tbShortInfo" Style="{StaticResource Hint}"/>
                <CheckBox x:Name="chkIgnoreCase" Content="Ignore upper / lower case" Margin="0,8,0,0"/>
                <TextBlock Style="{StaticResource Hint}"
                           Text="Empty texts are not used as filters. The Short Name value is available as {short} in the name template."/>
              </StackPanel>
            </Border>

            <Border Style="{StaticResource Card}">
              <StackPanel>
                <TextBlock Style="{StaticResource CardTitle}" Text="3  New panel name"/>
                <Grid>
                  <Grid.ColumnDefinitions>
                    <ColumnDefinition Width="*"/>
                    <ColumnDefinition Width="10"/>
                    <ColumnDefinition Width="70"/>
                    <ColumnDefinition Width="10"/>
                    <ColumnDefinition Width="70"/>
                  </Grid.ColumnDefinitions>
                  <StackPanel Grid.Column="0">
                    <TextBlock Style="{StaticResource Label}" Text="Building prefix" Margin="0,0,0,4"/>
                    <TextBox x:Name="txtPrefix"/>
                  </StackPanel>
                  <StackPanel Grid.Column="2">
                    <TextBlock Style="{StaticResource Label}" Text="Unit digits" Margin="0,0,0,4"/>
                    <TextBox x:Name="txtUnitDigits"/>
                  </StackPanel>
                  <StackPanel Grid.Column="4">
                    <TextBlock Style="{StaticResource Label}" Text="Floor digits" Margin="0,0,0,4"/>
                    <TextBox x:Name="txtFloorDigits"/>
                  </StackPanel>
                </Grid>
                <TextBlock Style="{StaticResource Hint}"
                           Text="Room number 304 with 2 unit digits: floor = 03, unit = 04."/>
                <TextBlock Style="{StaticResource Label}" Text="Name template"/>
                <TextBox x:Name="txtTemplate"/>
                <TextBlock Style="{StaticResource Hint}"
                           Text="Tokens: {prefix} building prefix, {floor} floor from room number, {unit} unit from room number, {number} room number, {name} room name, {short} room Short Name, {level} room level, {old} current panel name, {mark} panel Mark."/>
                <TextBlock x:Name="tbExample" Style="{StaticResource Hint}" Foreground="#1D4ED8"/>
                <StackPanel Orientation="Horizontal" Margin="0,8,0,0">
                  <CheckBox x:Name="chkSuffix" Content="More than one panel in a room: add suffix A, B, C after" VerticalAlignment="Center"/>
                  <TextBox x:Name="txtSeparator" Width="36" Margin="4,0,0,0"/>
                </StackPanel>
                <CheckBox x:Name="chkSkipDuplicates" Content="Skip names already used by another panel"/>
                <TextBlock Style="{StaticResource Label}" Text="Also write the name to (optional)"/>
                <TextBox x:Name="txtCopyParams"/>
                <TextBlock Style="{StaticResource Hint}"
                           Text="Panel Name is always written. Add other text parameters here, e.g. Mark or a shared parameter your tag reads; separate several with ;"/>
              </StackPanel>
            </Border>
          </StackPanel>

          <!-- Panels -->
          <Border Grid.Column="2" Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Style="{StaticResource CardTitle}" Text="2  DB panels"/>
              <TextBlock Style="{StaticResource Label}" Text="Scope" Margin="0,0,0,4"/>
              <WrapPanel>
                <RadioButton x:Name="rbModel" GroupName="scope" Content="Entire model"/>
                <RadioButton x:Name="rbView" GroupName="scope" Content="Active view"/>
                <RadioButton x:Name="rbSelection" GroupName="scope" Content="Current selection"/>
              </WrapPanel>

              <TextBlock Style="{StaticResource Label}" Text="Family or type name contains"/>
              <TextBox x:Name="txtPanelContains"/>

              <TextBlock Style="{StaticResource Label}" Text="Rename"/>
              <WrapPanel>
                <RadioButton x:Name="rbRenameDiffer" GroupName="rename" Content="All panels found"/>
                <RadioButton x:Name="rbRenameEmpty" GroupName="rename" Content="Only panels with an empty name"/>
              </WrapPanel>

              <DockPanel Margin="0,8,0,4">
                <StackPanel Orientation="Horizontal" DockPanel.Dock="Right">
                  <Button x:Name="btnLevelsAll" Content="All" Style="{StaticResource Small}"/>
                  <Button x:Name="btnLevelsNone" Content="None" Style="{StaticResource Small}"/>
                </StackPanel>
                <TextBlock Style="{StaticResource Label}" Text="Levels" Margin="0" VerticalAlignment="Center"/>
              </DockPanel>
              <Border Style="{StaticResource TickList}">
                <ScrollViewer VerticalScrollBarVisibility="Auto">
                  <StackPanel x:Name="spLevels"/>
                </ScrollViewer>
              </Border>

              <DockPanel Margin="0,10,0,4">
                <StackPanel Orientation="Horizontal" DockPanel.Dock="Right">
                  <Button x:Name="btnFamiliesAll" Content="All" Style="{StaticResource Small}"/>
                  <Button x:Name="btnFamiliesNone" Content="None" Style="{StaticResource Small}"/>
                </StackPanel>
                <TextBlock Style="{StaticResource Label}" Text="Families" Margin="0" VerticalAlignment="Center"/>
              </DockPanel>
              <Border Style="{StaticResource TickList}" Height="140">
                <ScrollViewer VerticalScrollBarVisibility="Auto">
                  <StackPanel x:Name="spFamilies"/>
                </ScrollViewer>
              </Border>
            </StackPanel>
          </Border>
        </Grid>

        <Border Style="{StaticResource Card}">
          <StackPanel>
            <TextBlock Style="{StaticResource CardTitle}" Text="4  After renaming"/>
            <WrapPanel>
              <CheckBox x:Name="chkReport" Content="Report in output window"/>
              <CheckBox x:Name="chkSelect" Content="Select the renamed panels"/>
              <CheckBox x:Name="chk3D" Content="Show them in a 3D view (isolated, green)"/>
              <CheckBox x:Name="chkCsv" Content="Export CSV"/>
            </WrapPanel>
          </StackPanel>
        </Border>
      </StackPanel>
    </ScrollViewer>
  </DockPanel>
</Window>
"""


class RoomNameForm(forms.WPFWindow):
    def __init__(self, panels, sources, settings, has_selection, view_ok):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True)
        self.sources = sources
        self.panels = panels
        self.values = None
        self.short_boxes = []
        self.short_key = None       # (source, parameter) the list was built for
        self.short_unticked = set(v for v in settings["shortUnticked"].split("|")
                                  if v) if settings["shortUnticked"] else set()
        try:
            self.MaxHeight = SystemParameters.WorkArea.Height - 20
        except Exception:
            pass

        selected = 0
        for index, source in enumerate(sources):
            self.cbSource.Items.Add(source.label)
            if source.label == settings["source"]:
                selected = index
        self.cbSource.SelectedIndex = selected

        self.txtRoomName.Text = settings["roomName"]
        self.txtRoomNumber.Text = settings["roomNumber"]
        self.txtShortParam.Text = settings["shortParam"]
        self.txtShortContains.Text = settings["shortContains"]
        self.txtPanelContains.Text = settings["panelContains"]
        self.txtTemplate.Text = settings["template"]
        self.txtPrefix.Text = settings["prefix"]
        self.txtUnitDigits.Text = settings["unitDigits"]
        self.txtFloorDigits.Text = settings["floorDigits"]
        self.txtSeparator.Text = settings["separator"]
        self.txtCopyParams.Text = settings["copyParams"]
        for name in TOGGLES:
            getattr(self, name).IsChecked = is_true(settings[name])

        self.rbView.IsEnabled = view_ok
        self.rbSelection.IsEnabled = has_selection
        if settings["scope"] == "view" and view_ok:
            self.rbView.IsChecked = True
        elif settings["scope"] == "selection" and has_selection:
            self.rbSelection.IsChecked = True
        else:
            self.rbModel.IsChecked = True
        if settings["rename"] == "empty":
            self.rbRenameEmpty.IsChecked = True
        else:
            self.rbRenameDiffer.IsChecked = True

        self.level_boxes = self.fill_list(self.spLevels,
                                          [p.level for p in panels])
        self.family_boxes = self.fill_list(self.spFamilies,
                                           [p.family for p in panels])
        for prefix, boxes in (("Levels", self.level_boxes),
                              ("Families", self.family_boxes)):
            getattr(self, "btn" + prefix + "All").Click += \
                self.ticker(boxes, True)
            getattr(self, "btn" + prefix + "None").Click += \
                self.ticker(boxes, False)

        self.txtTemplate.TextChanged += self.update_example
        self.txtPrefix.TextChanged += self.update_example
        self.txtUnitDigits.TextChanged += self.update_example
        self.txtFloorDigits.TextChanged += self.update_example
        self.txtSeparator.TextChanged += self.update_example
        self.chkSuffix.Click += self.update_example
        self.update_example(None, None)

        self.btnShortAll.Click += self.ticker_short(True)
        self.btnShortNone.Click += self.ticker_short(False)
        self.btnShortReload.Click += self.load_short_names
        self.cbSource.SelectionChanged += self.load_short_names
        self.txtShortParam.LostFocus += self.reload_if_changed
        self.load_short_names(None, None)

        self.btnFind.Click += self.on_find
        self.btnCancel.Click += lambda s, e: self.Close()
        self.tbStatus.Text = u"{} electrical equipment element(s) with a " \
                             u"Panel Name in this model.".format(len(panels))

    @staticmethod
    def fill_list(panel, names):
        counts = {}
        for name in names:
            counts[name] = counts.get(name, 0) + 1
        boxes = []
        for name in sorted(counts, key=lambda n: n.upper()):
            box = CheckBox()
            box.Content = text_block(u"{}  ({})".format(name, counts[name]))
            box.Tag = name
            box.IsChecked = True
            box.Margin = Thickness(0, 2, 0, 2)
            panel.Children.Add(box)
            boxes.append(box)
        return boxes

    @staticmethod
    def ticker(boxes, state):
        def handler(sender, args):
            for box in boxes:
                box.IsChecked = state
        return handler

    def ticker_short(self, state):
        def handler(sender, args):
            for box in self.short_boxes:
                box.IsChecked = state
        return handler

    def current_short_key(self):
        return (self.cbSource.SelectedIndex,
                (self.txtShortParam.Text or u"").strip())

    def reload_if_changed(self, sender, args):
        if self.short_key != self.current_short_key():
            self.load_short_names(None, None)

    def load_short_names(self, sender, args):
        """Fill the Short Name tick list from the rooms that hold panels
        passing the current panel and room-name / number filters."""
        if self.short_boxes:        # keep what the user unticked
            self.short_unticked = set(b.Tag for b in self.short_boxes
                                      if not b.IsChecked)
        self.spShort.Children.Clear()
        self.short_boxes = []
        self.short_key = self.current_short_key()
        source = self.sources[self.cbSource.SelectedIndex]
        parameter = self.short_key[1]
        if not parameter:
            self.tbShortInfo.Text = u"Enter the Short Name parameter, then Reload."
            return
        ignore_case = bool(self.chkIgnoreCase.IsChecked)
        levels = set(b.Tag for b in self.level_boxes if b.IsChecked)
        families = set(b.Tag for b in self.family_boxes if b.IsChecked)
        counts = {}
        found = 0
        for panel in self.panels:
            if panel.level not in levels or panel.family not in families:
                continue
            if not text_match(u"{} {}".format(panel.family, panel.type_name),
                              self.txtPanelContains.Text or u"", ignore_case):
                continue
            room = find_room(source, panel)
            if room is None:
                continue
            info = RoomInfo(room, parameter)
            if not (text_match(info.name, self.txtRoomName.Text or u"",
                               ignore_case) and
                    text_match(info.number, self.txtRoomNumber.Text or u"",
                               ignore_case)):
                continue
            found += 1
            counts[info.short] = counts.get(info.short, 0) + 1
        for value in sorted(counts, key=lambda v: (v == u"", v.upper())):
            box = CheckBox()
            box.Content = text_block(u"{}  ({} panel{})".format(
                value or u"(empty)", counts[value],
                u"" if counts[value] == 1 else u"s"))
            box.Tag = value
            box.IsChecked = value not in self.short_unticked
            box.Margin = Thickness(0, 2, 0, 2)
            self.spShort.Children.Add(box)
            self.short_boxes.append(box)
        self.tbShortInfo.Text = (
            u"{} Short Name value(s) from {} panel(s) in matching rooms. "
            u"Press Reload after changing other filters.".format(
                len(counts), found))

    @staticmethod
    def read_digits(textbox, default):
        try:
            value = int((textbox.Text or u"").strip())
        except ValueError:
            return None
        return value if 1 <= value <= 6 else None

    def update_example(self, sender, args):
        unit_digits = self.read_digits(self.txtUnitDigits, 2) or 2
        floor_digits = self.read_digits(self.txtFloorDigits, 2) or 2
        floor, unit = split_room_number(u"304", unit_digits, floor_digits)
        sample = {"prefix": (self.txtPrefix.Text or u"").strip(),
                  "floor": floor or u"", "unit": unit or u"",
                  "number": u"304", "name": u"GUEST ROOM", "short": u"GR",
                  "level": u"Level 3", "old": u"DB-OLD", "mark": u"M1"}
        name = fill_template(self.txtTemplate.Text or u"", sample)
        text = u"Example (room 304 GUEST ROOM, Short Name GR): {}".format(
            name or u"(empty)")
        if self.chkSuffix.IsChecked:
            text += u"   two panels: {0}{1}A, {0}{1}B".format(
                name, self.txtSeparator.Text or u"")
        self.tbExample.Text = text

    def fail(self, message):
        self.tbStatus.Text = message
        self.tbStatus.Foreground = Brushes.Firebrick

    def on_find(self, sender, args):
        values = {}
        for name in TOGGLES:
            values[name] = bool(getattr(self, name).IsChecked)
        values["source"] = self.sources[self.cbSource.SelectedIndex].label
        values["source_index"] = self.cbSource.SelectedIndex
        values["roomName"] = self.txtRoomName.Text or u""
        values["roomNumber"] = self.txtRoomNumber.Text or u""
        values["shortParam"] = (self.txtShortParam.Text or u"").strip()
        values["shortContains"] = self.txtShortContains.Text or u""
        if self.short_key != self.current_short_key():
            self.load_short_names(None, None)
        ticked = set(b.Tag for b in self.short_boxes if b.IsChecked)
        unticked = set(b.Tag for b in self.short_boxes if not b.IsChecked)
        # All ticked = no filter, so rooms not in the list are not excluded.
        values["shortValues"] = ticked if unticked else None
        values["shortUnticked"] = u"|".join(sorted(unticked))
        values["panelContains"] = self.txtPanelContains.Text or u""
        values["template"] = (self.txtTemplate.Text or u"").strip()
        values["prefix"] = (self.txtPrefix.Text or u"").strip()
        values["unitDigits"] = self.read_digits(self.txtUnitDigits, 2)
        values["floorDigits"] = self.read_digits(self.txtFloorDigits, 2)
        values["separator"] = self.txtSeparator.Text or u""
        values["copyParams"] = (self.txtCopyParams.Text or u"").strip()
        if self.rbView.IsChecked:
            values["scope"] = "view"
        elif self.rbSelection.IsChecked:
            values["scope"] = "selection"
        else:
            values["scope"] = "model"
        values["rename"] = "empty" if self.rbRenameEmpty.IsChecked \
            else "differ"
        values["levels"] = set(b.Tag for b in self.level_boxes if b.IsChecked)
        values["families"] = set(b.Tag for b in self.family_boxes
                                 if b.IsChecked)

        if not values["template"]:
            return self.fail("Enter a name template, e.g. {prefix}-L{floor}-{unit}.")
        if values["unitDigits"] is None or values["floorDigits"] is None:
            return self.fail("Unit digits and floor digits must be whole "
                             "numbers from 1 to 6.")
        if u"{prefix}" in values["template"] and not values["prefix"]:
            return self.fail("Enter the building prefix, e.g. DB-A2.")
        if not any(u"{" + t + u"}" in values["template"]
                   for t in TOKENS if t != "prefix"):
            return self.fail("The template needs at least one token such as "
                             "{number} - otherwise every panel gets the same "
                             "name.")
        uses_short = (values["chkShortName"] or values["shortContains"].strip()
                      or u"{short}" in values["template"])
        if uses_short and not values["shortParam"]:
            return self.fail("Enter the room parameter name for Short Name.")
        if self.short_boxes and not ticked:
            return self.fail("Tick at least one Short Name value.")
        if not values["levels"]:
            return self.fail("Tick at least one level.")
        if not values["families"]:
            return self.fail("Tick at least one family.")
        self.values = values
        self.Close()


def write_copies(panel, parameter_names):
    """Write the new name into extra INSTANCE text parameters (type
    parameters are not touched - they would change every panel of the type).
    Returns the names that could not be written, with the reason."""
    problems = []
    for name in parameter_names:
        parameter = panel.element.LookupParameter(name)
        if parameter is None:
            problems.append(u"{} (not on the panel)".format(name))
        elif parameter.IsReadOnly:
            problems.append(u"{} (read-only)".format(name))
        elif parameter.StorageType != DB.StorageType.String:
            problems.append(u"{} (not a text parameter)".format(name))
        elif not parameter.Set(panel.new_name):
            problems.append(u"{} (could not be set)".format(name))
    return problems


# =============================================================================
# Confirmation list
# =============================================================================
PREVIEW_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Panel Name from Room - Preview" Width="1280" Height="780"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        Background="#EEF2F7" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B" UseLayoutRounding="True"
        TextOptions.TextFormattingMode="Display">
  <Window.Resources>
    <!-- Buttons -->
    <Style x:Key="BtnBase" TargetType="Button">
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Height" Value="34"/>
      <Setter Property="Padding" Value="16,0"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" CornerRadius="8" Background="{TemplateBinding Background}"
                    BorderBrush="{TemplateBinding BorderBrush}" BorderThickness="1"
                    Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Opacity" Value="0.88"/>
              </Trigger>
              <Trigger Property="IsPressed" Value="True">
                <Setter TargetName="bd" Property="Opacity" Value="0.75"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="BtnPrimary" TargetType="Button" BasedOn="{StaticResource BtnBase}">
      <Setter Property="Background" Value="#2563EB"/>
      <Setter Property="BorderBrush" Value="#1D4ED8"/>
      <Setter Property="Foreground" Value="White"/>
    </Style>
    <Style x:Key="BtnGhost" TargetType="Button" BasedOn="{StaticResource BtnBase}">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="Foreground" Value="#334155"/>
    </Style>

    <!-- Summary cards -->
    <Style x:Key="Stat" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="CornerRadius" Value="12"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="Padding" Value="16,12"/>
      <Setter Property="Margin" Value="0,0,12,0"/>
    </Style>
    <Style x:Key="StatNumber" TargetType="TextBlock">
      <Setter Property="FontSize" Value="26"/>
      <Setter Property="FontWeight" Value="Bold"/>
    </Style>
    <Style x:Key="StatLabel" TargetType="TextBlock">
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="Margin" Value="0,2,0,0"/>
    </Style>

    <!-- Grid cells -->
    <Style x:Key="Cell" TargetType="DataGridCell">
      <Setter Property="BorderThickness" Value="0"/>
      <Setter Property="FocusVisualStyle" Value="{x:Null}"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="DataGridCell">
            <Border Background="Transparent" Padding="10,0">
              <ContentPresenter VerticalAlignment="Center"/>
            </Border>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
      <Style.Triggers>
        <Trigger Property="IsSelected" Value="True">
          <Setter Property="Foreground" Value="#0F172A"/>
        </Trigger>
      </Style.Triggers>
    </Style>
    <Style x:Key="Muted" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="TextTrimming" Value="CharacterEllipsis"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
  </Window.Resources>

  <Grid Margin="18">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <!-- Header -->
    <Border Grid.Row="0" CornerRadius="14" Padding="22,18" Margin="0,0,0,14">
      <Border.Background>
        <LinearGradientBrush StartPoint="0,0" EndPoint="1,1">
          <GradientStop Color="#1E3A8A" Offset="0"/>
          <GradientStop Color="#2563EB" Offset="1"/>
        </LinearGradientBrush>
      </Border.Background>
      <DockPanel>
        <Border DockPanel.Dock="Left" Width="46" Height="46" CornerRadius="12"
                Background="#33FFFFFF" Margin="0,0,16,0">
          <TextBlock Text="DB" Foreground="White" FontWeight="Bold" FontSize="16"
                     HorizontalAlignment="Center" VerticalAlignment="Center"/>
        </Border>
        <StackPanel VerticalAlignment="Center">
          <TextBlock Text="Preview panel names" Foreground="White" FontSize="20"
                     FontWeight="SemiBold"/>
          <TextBlock x:Name="tbSummary" Foreground="#DBEAFE" FontSize="12"
                     Margin="0,3,0,0" TextWrapping="Wrap"/>
        </StackPanel>
      </DockPanel>
    </Border>

    <!-- Summary cards -->
    <UniformGrid Grid.Row="1" Columns="4" Margin="0,0,-12,14">
      <Border Style="{StaticResource Stat}">
        <StackPanel>
          <TextBlock x:Name="tbStatRename" Style="{StaticResource StatNumber}" Foreground="#16A34A"/>
          <TextBlock Style="{StaticResource StatLabel}" Text="Will be renamed"/>
        </StackPanel>
      </Border>
      <Border Style="{StaticResource Stat}">
        <StackPanel>
          <TextBlock x:Name="tbStatSame" Style="{StaticResource StatNumber}" Foreground="#475569"/>
          <TextBlock Style="{StaticResource StatLabel}" Text="Already correct"/>
        </StackPanel>
      </Border>
      <Border Style="{StaticResource Stat}">
        <StackPanel>
          <TextBlock x:Name="tbStatSkip" Style="{StaticResource StatNumber}" Foreground="#D97706"/>
          <TextBlock Style="{StaticResource StatLabel}" Text="Skipped (duplicate / invalid)"/>
        </StackPanel>
      </Border>
      <Border Style="{StaticResource Stat}">
        <StackPanel>
          <TextBlock x:Name="tbStatInfo" Style="{StaticResource StatNumber}" Foreground="#DC2626"/>
          <TextBlock Style="{StaticResource StatLabel}" Text="No matching room / Short Name"/>
        </StackPanel>
      </Border>
    </UniformGrid>

    <!-- Toolbar -->
    <DockPanel Grid.Row="2" Margin="0,0,0,10">
      <StackPanel Orientation="Horizontal" DockPanel.Dock="Right">
        <CheckBox x:Name="chkShowAll" VerticalAlignment="Center" Margin="14,0,14,0"
                  Content="Show unchanged / skipped panels"/>
        <Button x:Name="btnTickAll" Content="Tick all" Style="{StaticResource BtnGhost}" Margin="0,0,8,0"/>
        <Button x:Name="btnTickNone" Content="Untick all" Style="{StaticResource BtnGhost}"/>
      </StackPanel>
      <Border Background="White" CornerRadius="8" BorderBrush="#CBD5E1"
              BorderThickness="1" Height="34">
        <Grid>
          <TextBlock Text="&#x1F50D;" FontFamily="Segoe UI Emoji" Foreground="#94A3B8"
                     VerticalAlignment="Center" Margin="10,0,0,0"/>
          <TextBox x:Name="txtSearch" BorderThickness="0" Background="Transparent"
                   VerticalContentAlignment="Center" Margin="32,0,8,0"/>
          <TextBlock Text="Search panel name, room number, room name, Short Name, level..."
                     Foreground="#94A3B8" VerticalAlignment="Center" Margin="35,0,0,0"
                     IsHitTestVisible="False">
            <TextBlock.Style>
              <Style TargetType="TextBlock">
                <Setter Property="Visibility" Value="Collapsed"/>
                <Style.Triggers>
                  <DataTrigger Binding="{Binding Text, ElementName=txtSearch}" Value="">
                    <Setter Property="Visibility" Value="Visible"/>
                  </DataTrigger>
                </Style.Triggers>
              </Style>
            </TextBlock.Style>
          </TextBlock>
        </Grid>
      </Border>
    </DockPanel>

    <!-- Table -->
    <Border Grid.Row="3" Background="White" CornerRadius="12" BorderBrush="#E2E8F0"
            BorderThickness="1" Padding="2">
      <DataGrid x:Name="grid" AutoGenerateColumns="False" CanUserAddRows="False"
                CanUserDeleteRows="False" CanUserResizeRows="False"
                HeadersVisibility="Column" GridLinesVisibility="None"
                RowHeight="44" Background="White" BorderThickness="0"
                AlternationCount="2" SelectionMode="Extended" SelectionUnit="FullRow"
                CellStyle="{StaticResource Cell}" VerticalScrollBarVisibility="Auto">
        <DataGrid.ColumnHeaderStyle>
          <Style TargetType="DataGridColumnHeader">
            <Setter Property="Background" Value="#F8FAFC"/>
            <Setter Property="Foreground" Value="#475569"/>
            <Setter Property="FontWeight" Value="SemiBold"/>
            <Setter Property="FontSize" Value="11"/>
            <Setter Property="Height" Value="36"/>
            <Setter Property="Padding" Value="10,0"/>
            <Setter Property="BorderBrush" Value="#E2E8F0"/>
            <Setter Property="BorderThickness" Value="0,0,0,1"/>
          </Style>
        </DataGrid.ColumnHeaderStyle>
        <DataGrid.RowStyle>
          <Style TargetType="DataGridRow">
            <Setter Property="Background" Value="White"/>
            <Setter Property="BorderBrush" Value="#F1F5F9"/>
            <Setter Property="BorderThickness" Value="0,0,0,1"/>
            <Style.Triggers>
              <Trigger Property="ItemsControl.AlternationIndex" Value="1">
                <Setter Property="Background" Value="#FBFCFE"/>
              </Trigger>
              <DataTrigger Binding="{Binding CanApply}" Value="False">
                <Setter Property="Opacity" Value="0.72"/>
              </DataTrigger>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter Property="Background" Value="#EFF6FF"/>
              </Trigger>
              <Trigger Property="IsSelected" Value="True">
                <Setter Property="Background" Value="#DBEAFE"/>
              </Trigger>
            </Style.Triggers>
          </Style>
        </DataGrid.RowStyle>
        <DataGrid.Columns>
          <!-- Apply -->
          <DataGridTemplateColumn Header="APPLY" Width="62" SortMemberPath="Apply">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <CheckBox HorizontalAlignment="Center" VerticalAlignment="Center"
                          IsChecked="{Binding Apply, Mode=TwoWay, UpdateSourceTrigger=PropertyChanged}"
                          IsEnabled="{Binding CanApply}"/>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>

          <!-- Existing -->
          <DataGridTemplateColumn Header="EXISTING PANEL NAME" Width="190" SortMemberPath="Existing">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <TextBlock Text="{Binding Existing}" FontFamily="Consolas" FontSize="13"
                           Foreground="#64748B" TextTrimming="CharacterEllipsis"
                           VerticalAlignment="Center"/>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>

          <!-- Arrow -->
          <DataGridTemplateColumn Header="" Width="34" CanUserSort="False" CanUserResize="False">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <TextBlock Text="&#x2192;" FontSize="16" Foreground="#94A3B8"
                           HorizontalAlignment="Center" VerticalAlignment="Center"/>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>

          <!-- New -->
          <DataGridTemplateColumn Header="NEW PANEL NAME (FROM ROOM)" Width="210" SortMemberPath="New">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <Border x:Name="pill" CornerRadius="7" Padding="9,4" HorizontalAlignment="Left"
                        Background="#EFF6FF" BorderBrush="#BFDBFE" BorderThickness="1">
                  <TextBlock x:Name="txt" Text="{Binding New}" FontFamily="Consolas" FontSize="13"
                             FontWeight="Bold" Foreground="#1D4ED8"/>
                </Border>
                <DataTemplate.Triggers>
                  <DataTrigger Binding="{Binding CanApply}" Value="False">
                    <Setter TargetName="pill" Property="Background" Value="#F8FAFC"/>
                    <Setter TargetName="pill" Property="BorderBrush" Value="#E2E8F0"/>
                    <Setter TargetName="txt" Property="Foreground" Value="#64748B"/>
                  </DataTrigger>
                  <DataTrigger Binding="{Binding New}" Value="">
                    <Setter TargetName="pill" Property="Visibility" Value="Collapsed"/>
                  </DataTrigger>
                </DataTemplate.Triggers>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>

          <!-- Room -->
          <DataGridTemplateColumn Header="ROOM" Width="210" SortMemberPath="RoomNo">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <StackPanel VerticalAlignment="Center">
                  <TextBlock Text="{Binding RoomNo}" FontWeight="SemiBold" Foreground="#0F172A"/>
                  <TextBlock Text="{Binding RoomName}" FontSize="11" Foreground="#64748B"
                             TextTrimming="CharacterEllipsis"/>
                </StackPanel>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>

          <!-- Short Name -->
          <DataGridTemplateColumn Header="SHORT NAME" Width="105" SortMemberPath="Short">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <Border x:Name="pill" CornerRadius="10" Padding="8,2" HorizontalAlignment="Left"
                        Background="#F1F5F9">
                  <TextBlock Text="{Binding Short}" FontSize="11" FontWeight="SemiBold"
                             Foreground="#334155"/>
                </Border>
                <DataTemplate.Triggers>
                  <DataTrigger Binding="{Binding Short}" Value="">
                    <Setter TargetName="pill" Property="Visibility" Value="Collapsed"/>
                  </DataTrigger>
                </DataTemplate.Triggers>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>

          <!-- Level -->
          <DataGridTemplateColumn Header="LEVEL" Width="100" SortMemberPath="Level">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <TextBlock Text="{Binding Level}" Style="{StaticResource Muted}"/>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>

          <!-- Status -->
          <DataGridTemplateColumn Header="STATUS" Width="200" SortMemberPath="Status">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <Border x:Name="pill" CornerRadius="10" Padding="9,3" HorizontalAlignment="Left"
                        Background="#DCFCE7">
                  <StackPanel Orientation="Horizontal">
                    <Ellipse x:Name="dot" Width="7" Height="7" Fill="#16A34A"
                             VerticalAlignment="Center" Margin="0,0,6,0"/>
                    <TextBlock x:Name="txt" Text="{Binding Status}" FontSize="11"
                               FontWeight="SemiBold" Foreground="#166534"/>
                  </StackPanel>
                </Border>
                <DataTemplate.Triggers>
                  <DataTrigger Binding="{Binding Kind}" Value="same">
                    <Setter TargetName="pill" Property="Background" Value="#F1F5F9"/>
                    <Setter TargetName="dot" Property="Fill" Value="#94A3B8"/>
                    <Setter TargetName="txt" Property="Foreground" Value="#475569"/>
                  </DataTrigger>
                  <DataTrigger Binding="{Binding Kind}" Value="skip">
                    <Setter TargetName="pill" Property="Background" Value="#FEF3C7"/>
                    <Setter TargetName="dot" Property="Fill" Value="#D97706"/>
                    <Setter TargetName="txt" Property="Foreground" Value="#92400E"/>
                  </DataTrigger>
                  <DataTrigger Binding="{Binding Kind}" Value="info">
                    <Setter TargetName="pill" Property="Background" Value="#FEE2E2"/>
                    <Setter TargetName="dot" Property="Fill" Value="#DC2626"/>
                    <Setter TargetName="txt" Property="Foreground" Value="#991B1B"/>
                  </DataTrigger>
                </DataTemplate.Triggers>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>

          <!-- Family : Type -->
          <DataGridTemplateColumn Header="FAMILY : TYPE" Width="*" SortMemberPath="FamilyType">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <TextBlock Text="{Binding FamilyType}" Style="{StaticResource Muted}" FontSize="11"/>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>

          <!-- Id -->
          <DataGridTemplateColumn Header="ID" Width="80" SortMemberPath="Id">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <TextBlock Text="{Binding Id}" FontFamily="Consolas" FontSize="11"
                           Foreground="#94A3B8" VerticalAlignment="Center"/>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>
        </DataGrid.Columns>
      </DataGrid>
    </Border>

    <!-- Footer -->
    <Grid Grid.Row="4" Margin="0,14,0,0">
      <StackPanel Orientation="Horizontal" VerticalAlignment="Center">
        <Border Background="#DBEAFE" CornerRadius="10" Padding="10,4" Margin="0,0,10,0">
          <TextBlock x:Name="tbCount" Foreground="#1E3A8A" FontWeight="SemiBold"/>
        </Border>
        <TextBlock Text="Nothing is written until you press Rename. One Ctrl+Z undoes it."
                   Foreground="#64748B" VerticalAlignment="Center"/>
      </StackPanel>
      <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
        <Button x:Name="btnCancel" Content="Cancel" Style="{StaticResource BtnGhost}"
                Width="100" Margin="0,0,10,0" IsCancel="True"/>
        <Button x:Name="btnApply" Content="Rename ticked panels  &#x2192;"
                Style="{StaticResource BtnPrimary}" MinWidth="200" IsDefault="True"/>
      </StackPanel>
    </Grid>
  </Grid>
</Window>
"""

STATUS_WILL_RENAME = u"Will be renamed"


class PreviewWindow(forms.WPFWindow):
    """Existing value vs new value for every panel; returns the ids of the
    ticked rows in self.result_ids (None = cancelled)."""

    def __init__(self, changes, skipped, info_rows, source_label):
        forms.WPFWindow.__init__(self, PREVIEW_XAML, literal_string=True)
        self.result_ids = None
        try:
            self.MaxHeight = SystemParameters.WorkArea.Height - 20
        except Exception:
            pass

        table = DataTable("Preview")
        for name, kind in (("Apply", Boolean), ("CanApply", Boolean),
                           ("Existing", String), ("New", String),
                           ("RoomNo", String), ("RoomName", String),
                           ("Short", String), ("Level", String),
                           ("Status", String), ("Kind", String),
                           ("FamilyType", String), ("Id", Int64)):
            table.Columns.Add(name, kind)

        def add(panel, room, new_name, status, can_apply, kind):
            row = table.NewRow()
            row["Apply"] = can_apply
            row["CanApply"] = can_apply
            row["Existing"] = panel.old_name or u"(empty)"
            row["New"] = new_name or u""
            row["RoomNo"] = room.number if room else u""
            row["RoomName"] = room.name if room else u""
            row["Short"] = room.short if room else u""
            row["Level"] = panel.level
            row["Status"] = status
            row["Kind"] = kind
            row["FamilyType"] = u"{} : {}".format(panel.family,
                                                   panel.type_name)
            row["Id"] = panel.id_int
            table.Rows.Add(row)

        same = [p for p in skipped if p.status == u"Unchanged"]
        invalid = [p for p in skipped if p.status != u"Unchanged"]
        for panel in changes:
            add(panel, panel.room, panel.new_name, STATUS_WILL_RENAME, True,
                "rename")
        for panel in same:
            add(panel, panel.room, panel.new_name, u"Already correct", False,
                "same")
        for panel in invalid:
            add(panel, panel.room, panel.new_name, panel.status, False,
                "skip")
        for panel, room, status in info_rows:
            add(panel, room, u"", status, False, "info")

        self.tbStatRename.Text = str(len(changes))
        self.tbStatSame.Text = str(len(same))
        self.tbStatSkip.Text = str(len(invalid))
        self.tbStatInfo.Text = str(len(info_rows))

        self.table = table
        self.view = table.DefaultView
        self.view.Sort = "CanApply DESC, Level ASC, RoomNo ASC"
        self.grid.ItemsSource = self.view
        self.change_count = len(changes)
        self.count_brush = self.tbCount.Foreground

        self.tbSummary.Text = (
            u"Rooms from {}  \u2022  existing Panel Name on the left, the "
            u"new name built from the room in blue. Untick any row you want "
            u"to keep as it is.".format(source_label))

        table.ColumnChanged += self.on_column_changed
        self.txtSearch.TextChanged += self.apply_filter
        self.chkShowAll.Click += self.apply_filter
        self.btnTickAll.Click += self.tick_visible(True)
        self.btnTickNone.Click += self.tick_visible(False)
        self.btnApply.Click += self.on_apply
        self.btnCancel.Click += lambda s, e: self.Close()
        self.apply_filter(None, None)

    @staticmethod
    def like_text(text):
        text = text.replace(u"'", u"''")
        return u"".join(u"[" + c + u"]" if c in u"[]%*" else c for c in text)

    def apply_filter(self, sender, args):
        parts = []
        if not self.chkShowAll.IsChecked:
            parts.append(u"CanApply = true")
        search = (self.txtSearch.Text or u"").strip()
        if search:
            pattern = self.like_text(search)
            columns = ("Existing", "New", "RoomNo", "RoomName", "Short",
                       "Level", "Status", "FamilyType")
            parts.append(u"(" + u" OR ".join(
                u"[{}] LIKE '%{}%'".format(c, pattern) for c in columns) +
                u" OR CONVERT([Id], 'System.String') LIKE '%{}%')".format(
                    pattern))
        try:
            self.view.RowFilter = u" AND ".join(parts)
        except Exception:
            self.view.RowFilter = u"CanApply = true" \
                if not self.chkShowAll.IsChecked else u""
        self.update_count()

    def ticked_ids(self):
        return set(int(row["Id"]) for row in self.table.Rows
                   if row["CanApply"] and row["Apply"])

    def update_count(self):
        self.tbCount.Foreground = self.count_brush
        self.tbCount.Text = u"{} of {} ticked  \u2022  {} row(s) shown".format(
            len(self.ticked_ids()), self.change_count, self.view.Count)

    def on_column_changed(self, sender, args):
        if args.Column.ColumnName == "Apply":
            self.update_count()

    def tick_visible(self, state):
        def handler(sender, args):
            self.grid.CommitEdit()
            for row_view in list(self.view):
                if row_view.Row["CanApply"]:
                    row_view.Row["Apply"] = state
            self.update_count()
        return handler

    def on_apply(self, sender, args):
        self.grid.CommitEdit()
        ids = self.ticked_ids()
        if not ids:
            self.tbCount.Text = u"Tick at least one panel to rename."
            self.tbCount.Foreground = Brushes.Firebrick
            return
        self.result_ids = ids
        self.Close()


# =============================================================================
# Report, CSV, 3D
# =============================================================================
def print_report(done, skipped, failed, no_room, other_room, no_short,
                 source, short_parameter):
    output = script.get_output()
    output.set_title(TITLE)
    output.print_md("# Panel Name from Room")
    output.print_md(
        "Rooms from **{}**: **{}** panel(s) renamed, **{}** skipped, "
        "**{}** failed. Panels not in a matching room: **{}**, in a room "
        "without {}: **{}**, no room found: **{}**.".format(
            source, len(done), len(skipped), len(failed), len(other_room),
            short_parameter or "Short Name", len(no_short), len(no_room)))

    def table(title, rows_panels, with_change=True):
        if not rows_panels:
            return
        rows = []
        for p in rows_panels:
            room = p.room
            row = [output.linkify(p.id), p.old_name or u"-"]
            if with_change:
                row += [p.new_name or u"-", room.number if room else u"-",
                        room.name if room else u"-",
                        (room.short or u"-") if room else u"-", p.status]
            row += [p.level, p.family, p.type_name]
            rows.append(row)
        columns = ["Element", "Old name"]
        if with_change:
            columns += ["New name", "Room no.", "Room name", "Short Name",
                        "Status"]
        columns += ["Level", "Family", "Type"]
        output.print_md(u"## {}  {}".format(
            html_escape(title),
            output.linkify([p.id for p in rows_panels], title="select")))
        output.print_table(rows, columns=columns)

    table("Renamed", done)
    table("Skipped / failed", skipped + failed)
    if no_short:
        rows = []
        for p in no_short:
            room = p.short_room
            rows.append([output.linkify(p.id), p.old_name or u"-",
                         room.number, room.name, p.level, p.family,
                         p.type_name])
        output.print_md(u"## Room has no {}  {}".format(
            html_escape(short_parameter or u"Short Name"),
            output.linkify([p.id for p in no_short], title="select")))
        output.print_table(rows, columns=["Element", "Old name", "Room no.",
                                          "Room name", "Level", "Family",
                                          "Type"])
    table("No room found at the panel", no_room, with_change=False)


def csv_cell(value):
    text = u"{}".format(value if value is not None else u"")
    if any(c in text for c in u',"\n\r'):
        text = u'"' + text.replace(u'"', u'""') + u'"'
    return text


def export_csv(panels):
    path = forms.save_file(file_ext="csv", default_name="Panel_Name_from_Room")
    if not path:
        return None
    lines = [u"Element Id,Old name,New name,Room number,Room name,"
             u"Room Short Name,Room level,Status,Level,Family,Type"]
    for p in panels:
        room = p.room
        lines.append(u",".join(csv_cell(v) for v in (
            p.id_int, p.old_name, p.new_name,
            room.number if room else u"", room.name if room else u"",
            room.short if room else u"", room.level if room else u"", p.status, p.level, p.family,
            p.type_name)))
    with io.open(path, "w", encoding="utf-8-sig") as handle:
        handle.write(u"\n".join(lines) + u"\n")
    return path


def solid_fill_pattern_id(doc):
    for pattern_element in DB.FilteredElementCollector(doc).OfClass(
            DB.FillPatternElement):
        if pattern_element.GetFillPattern().IsSolidFill:
            return pattern_element.Id
    return DB.ElementId.InvalidElementId


def find_or_create_view(doc):
    try:
        user = doc.Application.Username
    except Exception:
        user = ""
    name = "{} - {}".format(VIEW_NAME_PREFIX, user) if user \
        else VIEW_NAME_PREFIX
    for view in DB.FilteredElementCollector(doc).OfClass(DB.View3D):
        if not view.IsTemplate and view.Name == name:
            return view
    view_type = None
    for candidate in DB.FilteredElementCollector(doc).OfClass(
            DB.ViewFamilyType):
        if candidate.ViewFamily == DB.ViewFamily.ThreeDimensional:
            view_type = candidate
            break
    if view_type is None:
        raise Exception("No 3D view type exists in this project.")
    view = DB.View3D.CreateIsometric(doc, view_type.Id)
    try:
        view.Name = name
    except Exception:
        view.Name = "{} ({})".format(name, element_id_value(view.Id))
    return view


def colour_settings(rgb, solid_id):
    colour = DB.Color(*rgb)
    settings = DB.OverrideGraphicSettings()
    settings.SetProjectionLineColor(colour)
    settings.SetProjectionLineWeight(6)
    if solid_id != DB.ElementId.InvalidElementId:
        settings.SetSurfaceForegroundPatternId(solid_id)
        settings.SetSurfaceForegroundPatternColor(colour)
    return settings


def show_in_3d(doc, uidoc, done, failed):
    shown = done + failed
    solid_id = solid_fill_pattern_id(doc)
    with revit.Transaction("Panel Name from Room - 3D view"):
        view = find_or_create_view(doc)
        if view.ViewTemplateId != DB.ElementId.InvalidElementId:
            view.ViewTemplateId = DB.ElementId.InvalidElementId
        if view.IsTemporaryHideIsolateActive():
            view.DisableTemporaryViewMode(
                DB.TemporaryViewMode.TemporaryHideIsolate)
        view.IsSectionBoxActive = False
        try:
            view.DetailLevel = DB.ViewDetailLevel.Fine
            view.DisplayStyle = DB.DisplayStyle.ShadingWithEdges
        except Exception:
            pass
        category = DB.Category.GetCategory(
            doc, DB.BuiltInCategory.OST_ElectricalEquipment)
        if category is not None and view.CanCategoryBeHidden(category.Id):
            view.SetCategoryHidden(category.Id, False)
        clean = DB.OverrideGraphicSettings()
        for element in (DB.FilteredElementCollector(doc)
                        .OfCategory(DB.BuiltInCategory.OST_ElectricalEquipment)
                        .WhereElementIsNotElementType()):
            view.SetElementOverrides(element.Id, clean)
        for panels, rgb in ((done, COLOUR_DONE), (failed, COLOUR_FAILED)):
            settings = colour_settings(rgb, solid_id)
            for panel in panels:
                view.SetElementOverrides(panel.id, settings)
        view.IsolateElementsTemporary(id_list([p.id for p in shown]))

        low = high = None
        padding = mm_to_internal(SECTION_BOX_PADDING_MM)
        for panel in shown:
            box = panel.element.get_BoundingBox(None)
            if box is None:
                continue
            if low is None:
                low, high = box.Min, box.Max
            else:
                low = DB.XYZ(min(low.X, box.Min.X), min(low.Y, box.Min.Y),
                             min(low.Z, box.Min.Z))
                high = DB.XYZ(max(high.X, box.Max.X), max(high.Y, box.Max.Y),
                              max(high.Z, box.Max.Z))
        if low is not None:
            section = DB.BoundingBoxXYZ()
            section.Min = low - DB.XYZ(padding, padding, padding)
            section.Max = high + DB.XYZ(padding, padding, padding)
            view.SetSectionBox(section)
            view.IsSectionBoxActive = True

    uidoc.ActiveView = view
    for ui_view in uidoc.GetOpenUIViews():
        if ui_view.ViewId == view.Id:
            ui_view.ZoomToFit()
            break


# =============================================================================
# Main
# =============================================================================
def main():
    doc = revit.doc
    uidoc = revit.uidoc
    if doc.IsFamilyDocument:
        forms.alert("Run this tool in a project, not in a family.",
                    title=TITLE, warn_icon=True)
        return

    panels = collect_panels(doc)
    if not panels:
        forms.alert("No electrical equipment with a Panel Name parameter "
                    "was found in this model.", title=TITLE)
        return
    sources = room_sources(doc)

    try:
        DB.FilteredElementCollector(doc, doc.ActiveView.Id)
        view_ok = True
    except Exception:
        view_ok = False
    has_selection = uidoc.Selection.GetElementIds().Count > 0

    settings, config = load_settings()
    while True:
        form = RoomNameForm(panels, sources, settings, has_selection, view_ok)
        form.show_dialog()
        options = form.values
        if options is None:
            return
        for key in DEFAULT_SETTINGS:
            value = options.get(key, settings[key])
            settings[key] = ("1" if value else "0") \
                if isinstance(value, bool) else value
        save_settings(config, settings)

        source = sources[options["source_index"]]
        proposals, no_room, other_room, no_short = propose(
            doc, uidoc, panels, source, options)
        changes = [p for p in proposals if not p.status]
        if changes:
            break
        message = ("No panel needs a new name.\n\n"
                   "Panels in matching rooms: {}  (unchanged / duplicate / "
                   "empty: {})\nPanels in other rooms: {}\nPanels in rooms "
                   "without {}: {}\nPanels where no room was found: {}".format(
                       len(proposals), len(proposals) - len(changes),
                       len(other_room), options["shortParam"] or "Short Name",
                       len(no_short), len(no_room)))
        if no_room and source.to_local is None and len(sources) > 1:
            message += ("\n\nTip: the rooms may be in a linked model - pick "
                        "the link under 'Take rooms from'.")
        if not forms.alert(message + "\n\nChange the options and try again?",
                           title=TITLE, yes=True, no=True):
            return

    skipped = [p for p in proposals if p.status]
    short_label = options["shortParam"] or u"Short Name"
    info_rows = ([(p, getattr(p, "short_room", None),
                   u"Room has no {}".format(short_label)) for p in no_short] +
                 [(p, None, u"Room does not match the filters")
                  for p in other_room] +
                 [(p, None, u"No room found") for p in no_room])
    preview = PreviewWindow(changes, skipped, info_rows, source.label)
    preview.show_dialog()
    if not preview.result_ids:
        return

    chosen_ids = preview.result_ids
    chosen = [p for p in changes if p.id_int in chosen_ids]
    for panel in changes:
        if panel.id_int not in chosen_ids:
            panel.status = u"Not ticked"
            skipped.append(panel)

    done, failed = [], []
    copy_names = [n.strip() for n in options["copyParams"].split(u";")
                  if n.strip()]
    with revit.Transaction("Panel Name from Room"):
        for panel in chosen:
            try:
                if panel.name_parameter.IsReadOnly:
                    raise Exception("Panel Name is read-only")
                panel.name_parameter.Set(panel.new_name)
                panel.status = u"Renamed"
                problems = write_copies(panel, copy_names)
                if problems:
                    panel.status = u"Renamed; not copied to {}".format(
                        u", ".join(problems))
                done.append(panel)
            except Exception as error:
                panel.status = u"Failed: {}".format(error)
                failed.append(panel)

    if options["chkReport"]:
        print_report(done, skipped, failed, no_room, other_room, no_short,
                     source.label, options["shortParam"])
    if options["chkCsv"]:
        try:
            path = export_csv(done + skipped + failed)
        except Exception as error:
            forms.alert("CSV export failed:\n{}".format(error), title=TITLE,
                        warn_icon=True)
        else:
            if path:
                print("CSV saved: {}".format(path))
    if options["chk3D"] and (done or failed):
        try:
            show_in_3d(doc, uidoc, done, failed)
        except Exception as error:
            forms.alert("The 3D view could not be created:\n{}".format(error),
                        title=TITLE, warn_icon=True)
    if options["chkSelect"] and done:
        uidoc.Selection.SetElementIds(id_list([p.id for p in done]))

    forms.alert(
        "{} panel(s) renamed.{}{}\n\nOne Undo (Ctrl+Z) reverts the renaming."
        .format(len(done),
                "\n{} failed - see the report.".format(len(failed))
                if failed else "",
                "\n{} skipped (unchanged / duplicate / not ticked).".format(
                    len(skipped)) if skipped else ""),
        title=TITLE)


try:
    main()
except Exception as main_error:
    print(traceback.format_exc())
    forms.alert("{} stopped with an error:\n\n{}\n\nThe full details are in "
                "the output window - please send a screenshot of its TOP "
                "part.".format(TITLE, main_error), title=TITLE, warn_icon=True)

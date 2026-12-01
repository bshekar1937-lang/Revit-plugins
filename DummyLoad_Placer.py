# -*- coding: utf-8 -*-
__title__ = "Dummy Load Placer"
__doc__ = (
    "Place a dummy electrical load family at picked points, at the centre "
    "of rooms or MEP spaces (level by level), or on a grid. Each load can "
    "be circuited to the panel whose name matches the room's short name. "
    "A live 3D preview shows the levels, matched panels and new loads, and "
    "everything can be kept or undone from the preview."
)

# =============================================================================
# DUMMY LOAD PLACER
# -----------------------------------------------------------------------------
# What it does
#   1. A dialog collects:
#        - the family type to place (Electrical Fixtures / Electrical
#          Equipment / Mechanical Equipment / Generic Models / Lighting
#          Devices; types whose name contains "load" or "dummy" come first),
#        - the placement mode and the LEVELS to work on (tick boxes),
#        - the offset from level (mm), the load value and its parameter,
#        - Mark prefix + start number, and Comments with tokens,
#        - how to circuit the loads:
#            <No circuit>
#            <Match room short name>  - see SHORT-NAME MATCHING below
#            a fixed panel            - every load on that panel
#   2. Placement modes
#        Pick points          - click points, Esc ends (first ticked level).
#        Room centres         - every room on the ticked levels, or only
#                               the selected rooms.
#        MEP space centres    - the same for MEP spaces.
#        Grid in a rectangle  - drag a box; loads are spaced X by Y mm
#                               (first ticked level).
#      Picked / grid points are matched to the room (or space) they fall in.
#   3. SHORT-NAME MATCHING
#      A short name is read from a room parameter (default "Name") by one
#      of these rules:
#        Whole value                - "DB-01"              -> DB-01
#        Text in brackets ( )       - "Office (DB-01)"     -> DB-01
#        Text before separator      - "DB-01 - Office"     -> DB-01
#        Text after last separator  - "Office - DB-01"     -> DB-01
#      (the separator is used exactly as typed, spaces included; the
#      default " - " keeps hyphens inside "DB-01" intact)
#        Room value contains panel  - any panel name found inside the room
#                                     value (longest match wins)
#      It is compared, ignoring case and extra spaces, with a panel
#      parameter (default "Panel Name"). When several panels match, one on
#      the room's level wins, then the nearest one. Tick "Panel must be on
#      the same level" to match level by level only.
#   4. PREVIEW
#      The dialog shows a live 3D view (a 3D view named "Dummy Load Preview"
#      is created / reused) cut to the ticked levels, with the matched
#      panels in blue, and a table Room -> short name -> panel. Press
#      "Refresh preview" after changing settings.
#      After placing, a results window shows the new loads in 3D - green
#      circuited, orange not circuited - with a table, and you choose
#      KEEP or UNDO ALL.
#   5. Everything is created in ONE undo step.
#
# Face-hosted and wall/ceiling-hosted families are not listed: they need a
# host face. Rooms / spaces must be in this model (not in a linked model).
#
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import ElectricalSystem, ElectricalSystemType
from Autodesk.Revit.DB.Structure import StructuralType
from Autodesk.Revit.Exceptions import OperationCanceledException
from Autodesk.Revit.UI import PreviewControl
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType, PickBoxStyle
from pyrevit import forms, revit, script

import clr
clr.AddReference("System")
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
from System.Collections.Generic import List
from System.Windows import (
    FontWeights, GridLength, GridUnitType, TextTrimming, Thickness,
    Visibility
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
    "Pick points (Esc to finish)",
    "Centre of rooms",
    "Centre of MEP spaces",
    "Grid inside a picked rectangle",
)
MODE_POINTS, MODE_ROOMS, MODE_SPACES, MODE_GRID = range(4)

RULES = (
    "Whole value",
    "Text in brackets ( )",
    "Text before separator",
    "Text after last separator",
    "Room value contains panel name",
)
RULE_WHOLE, RULE_BRACKETS, RULE_BEFORE, RULE_AFTER, RULE_CONTAINS = range(5)

NO_PANEL = "<No circuit>"
MATCH_PANEL = "<Match room short name>"

COLOR_PANEL = (37, 99, 235)         # blue   - matched panel
COLOR_LOAD_OK = (22, 163, 74)       # green  - load circuited
COLOR_LOAD_FREE = (234, 88, 12)     # orange - load not circuited

DEFAULT_SETTINGS = {
    "family_name": "",
    "mode": "1",
    "levels": "",
    "use_selection": "0",
    "offset_mm": "0",
    "load_param": "Apparent Load",
    "load_value": "1000",
    "mark_prefix": "DL-",
    "mark_start": "1",
    "comments": "Dummy load {short}",
    "spacing_x": "3000",
    "spacing_y": "3000",
    "circuit": MATCH_PANEL,
    "room_param": "Name",
    "rule": "0",
    "separator": " - ",
    "panel_param": "Panel Name",
    "same_level": "0",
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


def parameter_text(element, name):
    """Text of a named parameter; 'Name' / 'Number' fall back to the room
    built-ins so the defaults work on rooms and spaces in any language."""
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
        if stored is not None and str(stored).strip() != "":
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
        preferred = "dummy" in label or "load" in label
        return (0 if preferred else 1, label)

    return sorted(symbols, key=sort_key)


def all_levels():
    levels = DB.FilteredElementCollector(doc).OfClass(DB.Level).ToElements()
    return sorted(levels, key=lambda level: level.Elevation)


def all_panels():
    panels = (
        DB.FilteredElementCollector(doc)
        .OfCategory(DB.BuiltInCategory.OST_ElectricalEquipment)
        .WhereElementIsNotElementType()
        .ToElements()
    )
    named = []
    for panel in panels:
        name = parameter_text(panel, "Panel Name")
        named.append((name or u"{} [{}]".format(
            panel.Name, element_id_value(panel.Id)), panel))
    return sorted(named, key=lambda item: item[0].lower())


def element_level_id(element):
    level_id = element.LevelId
    if level_id is not None and level_id != DB.ElementId.InvalidElementId:
        return level_id
    for built_in in (DB.BuiltInParameter.FAMILY_LEVEL_PARAM,
                     DB.BuiltInParameter.INSTANCE_REFERENCE_LEVEL_PARAM,
                     DB.BuiltInParameter.SCHEDULE_LEVEL_PARAM):
        parameter = element.get_Parameter(built_in)
        if parameter is not None and parameter.AsElementId() is not None:
            if parameter.AsElementId() != DB.ElementId.InvalidElementId:
                return parameter.AsElementId()
    return DB.ElementId.InvalidElementId


def element_point(element):
    location = element.Location
    if isinstance(location, DB.LocationPoint):
        return location.Point
    box = element.get_BoundingBox(None)
    if box is not None:
        return (box.Min + box.Max) * 0.5
    return None


def areas_on_levels(category, level_ids):
    """Placed, bounded rooms / spaces on the given levels."""
    wanted = set(element_id_value(i) for i in level_ids)
    found = []
    collector = (
        DB.FilteredElementCollector(doc)
        .OfCategory(category)
        .WhereElementIsNotElementType()
    )
    for element in collector:
        if element_id_value(element.LevelId) not in wanted:
            continue
        if getattr(element, "Area", 0) <= 0:
            continue
        if not isinstance(element.Location, DB.LocationPoint):
            continue
        found.append(element)
    return found


# =============================================================================
# Short-name matching
# =============================================================================
class Matcher(object):
    """Finds the panel for a room from its short name."""

    def __init__(self, panels, room_param, rule, separator, panel_param,
                 same_level):
        self.room_param = room_param
        self.rule = rule
        self.separator = separator
        self.same_level = same_level
        self.panels = []        # (normalised key, panel, display name)
        for display, panel in panels:
            key = normalise(parameter_text(panel, panel_param))
            if key:
                self.panels.append((key, panel, display))

    def short_name(self, area):
        value = parameter_text(area, self.room_param).strip()
        if not value:
            return u""
        if self.rule == RULE_BRACKETS:
            found = re.findall(r"\(([^()]*)\)", value)
            return found[-1].strip() if found else u""
        if self.rule == RULE_BEFORE and self.separator:
            return value.split(self.separator)[0].strip()
        if self.rule == RULE_AFTER and self.separator:
            return value.split(self.separator)[-1].strip()
        if self.rule == RULE_CONTAINS:
            match = self._contained(value)
            return match[2] if match else u""
        return value

    def _contained(self, value):
        text = normalise(value)
        hits = [p for p in self.panels if p[0] and p[0] in text]
        if not hits:
            return None
        longest = max(len(p[0]) for p in hits)
        return [p for p in hits if len(p[0]) == longest][0]

    def panel_for(self, area, level_id, point):
        """(short name, panel or None, reason)."""
        if self.rule == RULE_CONTAINS:
            value = normalise(parameter_text(area, self.room_param))
            hits = [p for p in self.panels if p[0] and p[0] in value]
            if hits:
                longest = max(len(p[0]) for p in hits)
                hits = [p for p in hits if len(p[0]) == longest]
            short = hits[0][2] if hits else u""
        else:
            short = self.short_name(area)
            key = normalise(short)
            hits = [p for p in self.panels if key and p[0] == key]
        if not short:
            return short, None, "no short name"
        if not hits:
            return short, None, "no panel named '{}'".format(short)

        level_value = element_id_value(level_id)
        on_level = [p for p in hits
                    if element_id_value(element_level_id(p[1])) == level_value]
        if self.same_level:
            if not on_level:
                return short, None, "panel '{}' is on another level".format(
                    short)
            hits = on_level
        elif on_level:
            hits = on_level
        if len(hits) > 1 and point is not None:
            def distance(item):
                panel_point = element_point(item[1])
                return (panel_point.DistanceTo(point)
                        if panel_point is not None else 1e12)
            hits = sorted(hits, key=distance)
        return short, hits[0][1], ""


class Target(object):
    """One load to place."""

    def __init__(self, point, level, area=None):
        self.point = point
        self.level = level
        self.area = area
        self.short = u""
        self.panel = None
        self.reason = ""
        self.instance = None
        self.mark = u""
        self.circuited = False
        self.circuit_error = ""

    @property
    def room_label(self):
        if self.area is None:
            return u"-"
        return u"{} {}".format(
            parameter_text(self.area, "Number"),
            parameter_text(self.area, "Name")).strip() or u"-"

    @property
    def panel_label(self):
        if self.panel is None:
            return u""
        return parameter_text(self.panel, "Panel Name") or self.panel.Name


def area_at_point(point, level):
    probe = DB.XYZ(point.X, point.Y, level.Elevation + mm_to_internal(500))
    try:
        room = doc.GetRoomAtPoint(probe)
    except Exception:
        room = None
    if room is not None:
        return room
    try:
        return doc.GetSpaceAtPoint(probe)
    except Exception:
        return None


def resolve_circuits(targets, values):
    circuit = values["circuit"]
    for target in targets:
        if circuit == MATCH_PANEL:
            if target.area is None:
                target.reason = "not inside a room or space"
                continue
            target.short, target.panel, target.reason = (
                values["matcher"].panel_for(
                    target.area, target.level.Id, target.point))
        elif circuit is not None:
            target.panel = circuit
            if target.area is not None and values["matcher"] is not None:
                target.short = values["matcher"].short_name(target.area)
        elif target.area is not None and values["matcher"] is not None:
            target.short = values["matcher"].short_name(target.area)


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
    """(bottom, top) elevations covering the given levels."""
    all_sorted = all_levels()
    bottom = min(level.Elevation for level in levels)
    highest = max(level.Elevation for level in levels)
    above = [level.Elevation for level in all_sorted
             if level.Elevation > highest + 1e-6]
    top = min(above) if above else highest + mm_to_internal(
        STOREY_FALLBACK_MM)
    return bottom - mm_to_internal(300), top


def frame_view(view, levels, points):
    """Section box around the points, cut to the level band."""
    if not levels:
        return
    bottom, top = level_band(levels)
    if not points:
        view.IsSectionBoxActive = False
        return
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


def paint(view, coloured, all_panel_elements):
    """coloured: list of (element, rgb). Panels not listed are reset."""
    fill_id = solid_fill_id()
    plain = DB.OverrideGraphicSettings()
    for _, panel in all_panel_elements:
        view.SetElementOverrides(panel.Id, plain)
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
def table_row(cells, widths, header=False, accent=None):
    grid = Grid()
    for width in widths:
        column = ColumnDefinition()
        column.Width = GridLength(width, GridUnitType.Star)
        grid.ColumnDefinitions.Add(column)
    for index, text in enumerate(cells):
        block = TextBlock()
        block.Text = text
        block.Margin = Thickness(6, 3, 6, 3)
        block.TextTrimming = TextTrimming.CharacterEllipsis
        if header:
            block.FontWeight = FontWeights.SemiBold
        if accent is not None and index == len(cells) - 1:
            block.Foreground = to_brush(accent)
        Grid.SetColumn(block, index)
        grid.Children.Add(block)
    border = Border()
    border.Child = grid
    border.BorderBrush = to_brush((226, 232, 240))
    border.BorderThickness = Thickness(0, 0, 0, 1)
    if header:
        border.Background = to_brush((241, 245, 249))
    return border


# =============================================================================
# Main dialog
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Dummy Load Placer" Width="1180" Height="860"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="14,12"/>
      <Setter Property="Margin" Value="0,0,0,10"/>
    </Style>
    <Style x:Key="Title" TargetType="TextBlock">
      <Setter Property="FontSize" Value="14"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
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
      <Setter Property="Margin" Value="0,4,0,0"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Height" Value="28"/>
      <Setter Property="Padding" Value="6,0"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="28"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
  </Window.Resources>
  <Grid Margin="14">
    <Grid.ColumnDefinitions>
      <ColumnDefinition Width="430"/>
      <ColumnDefinition Width="14"/>
      <ColumnDefinition Width="*"/>
    </Grid.ColumnDefinitions>
    <Grid.RowDefinitions>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <ScrollViewer Grid.Column="0" VerticalScrollBarVisibility="Auto">
      <StackPanel Margin="0,0,6,0">
        <Border Style="{StaticResource Card}">
          <StackPanel>
            <TextBlock Style="{StaticResource Title}" Text="1  Family and placement"/>
            <TextBlock Style="{StaticResource Label}" Text="Family type" Margin="0,0,0,4"/>
            <ComboBox x:Name="cbFamily"/>
            <TextBlock Style="{StaticResource Label}" Text="Placement mode"/>
            <ComboBox x:Name="cbMode" SelectionChanged="mode_changed"/>
            <CheckBox x:Name="chkSelection" Margin="0,8,0,0"
                      Content="Only the selected rooms / spaces (else all on the ticked levels)"/>
            <TextBlock Style="{StaticResource Label}" Text="Levels"/>
            <Border BorderBrush="#CBD5E1" BorderThickness="1" CornerRadius="4"
                    MaxHeight="130">
              <ScrollViewer VerticalScrollBarVisibility="Auto">
                <StackPanel x:Name="spLevels" Margin="6,4"/>
              </ScrollViewer>
            </Border>
            <TextBlock x:Name="txtLevelHint" Style="{StaticResource Hint}"
                       Text="Pick points and Grid use the first ticked level."/>
            <TextBlock Style="{StaticResource Label}" Text="Offset from level (mm)"/>
            <TextBox x:Name="tbOffset"/>
            <Grid x:Name="gridSpacing">
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="10"/>
                <ColumnDefinition Width="*"/>
              </Grid.ColumnDefinitions>
              <StackPanel Grid.Column="0">
                <TextBlock Style="{StaticResource Label}" Text="Grid spacing X (mm)"/>
                <TextBox x:Name="tbSpacingX"/>
              </StackPanel>
              <StackPanel Grid.Column="2">
                <TextBlock Style="{StaticResource Label}" Text="Grid spacing Y (mm)"/>
                <TextBox x:Name="tbSpacingY"/>
              </StackPanel>
            </Grid>
          </StackPanel>
        </Border>

        <Border Style="{StaticResource Card}">
          <StackPanel>
            <TextBlock Style="{StaticResource Title}" Text="2  Circuit to panel"/>
            <ComboBox x:Name="cbCircuit" SelectionChanged="circuit_changed"/>
            <StackPanel x:Name="spMatch">
              <Grid>
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="*"/>
                  <ColumnDefinition Width="10"/>
                  <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <StackPanel Grid.Column="0">
                  <TextBlock Style="{StaticResource Label}" Text="Room parameter"/>
                  <TextBox x:Name="tbRoomParam"/>
                </StackPanel>
                <StackPanel Grid.Column="2">
                  <TextBlock Style="{StaticResource Label}" Text="Panel parameter"/>
                  <TextBox x:Name="tbPanelParam"/>
                </StackPanel>
              </Grid>
              <Grid>
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="*"/>
                  <ColumnDefinition Width="10"/>
                  <ColumnDefinition Width="70"/>
                </Grid.ColumnDefinitions>
                <StackPanel Grid.Column="0">
                  <TextBlock Style="{StaticResource Label}" Text="Short name rule"/>
                  <ComboBox x:Name="cbRule"/>
                </StackPanel>
                <StackPanel Grid.Column="2">
                  <TextBlock Style="{StaticResource Label}" Text="Separator"/>
                  <TextBox x:Name="tbSeparator"/>
                </StackPanel>
              </Grid>
              <CheckBox x:Name="chkSameLevel" Margin="0,8,0,0"
                        Content="Panel must be on the same level as the room"/>
              <TextBlock Style="{StaticResource Hint}"
                         Text="Example: room 'Office (DB-01)' with rule 'Text in brackets' is circuited to the panel named 'DB-01'. Case and extra spaces are ignored."/>
            </StackPanel>
          </StackPanel>
        </Border>

        <Border Style="{StaticResource Card}">
          <StackPanel>
            <TextBlock Style="{StaticResource Title}" Text="3  Load and data"/>
            <Grid>
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="10"/>
                <ColumnDefinition Width="*"/>
              </Grid.ColumnDefinitions>
              <StackPanel Grid.Column="0">
                <TextBlock Style="{StaticResource Label}" Text="Load parameter" Margin="0,0,0,4"/>
                <TextBox x:Name="tbLoadParam"/>
              </StackPanel>
              <StackPanel Grid.Column="2">
                <TextBlock Style="{StaticResource Label}" Text="Load value (VA / W)" Margin="0,0,0,4"/>
                <TextBox x:Name="tbLoad"/>
              </StackPanel>
            </Grid>
            <TextBlock Style="{StaticResource Hint}"
                       Text="Leave the parameter empty to keep the family's own load."/>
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
      </StackPanel>
    </ScrollViewer>

    <Grid Grid.Column="2">
      <Grid.RowDefinitions>
        <RowDefinition Height="Auto"/>
        <RowDefinition Height="3*"/>
        <RowDefinition Height="Auto"/>
        <RowDefinition Height="2*"/>
      </Grid.RowDefinitions>
      <DockPanel Grid.Row="0" Margin="0,0,0,8">
        <Button x:Name="btnRefresh" DockPanel.Dock="Right" Content="Refresh preview"
                Width="130" Height="28" Click="refresh_clicked"/>
        <TextBlock Style="{StaticResource Title}" Margin="0" VerticalAlignment="Center"
                   Text="3D preview  (blue = matched panel; orbit / zoom with the mouse)"/>
      </DockPanel>
      <Border x:Name="previewBorder" Grid.Row="1" Background="White"
              BorderBrush="#CBD5E1" BorderThickness="1"/>
      <TextBlock x:Name="txtPreviewSummary" Grid.Row="2" Margin="0,8,0,6"
                 FontWeight="SemiBold" TextWrapping="Wrap"/>
      <Border Grid.Row="3" Background="White" BorderBrush="#CBD5E1" BorderThickness="1">
        <DockPanel>
          <Border x:Name="tableHeader" DockPanel.Dock="Top"/>
          <ScrollViewer VerticalScrollBarVisibility="Auto">
            <StackPanel x:Name="spTable"/>
          </ScrollViewer>
        </DockPanel>
      </Border>
    </Grid>

    <StackPanel Grid.Row="1" Grid.ColumnSpan="3" Orientation="Horizontal"
                HorizontalAlignment="Right" Margin="0,12,0,0">
      <Button Content="Cancel" Width="100" Height="32" Margin="0,0,10,0"
              Click="cancel_clicked" IsCancel="True"/>
      <Button Content="Place loads" Width="130" Height="32"
              Click="place_clicked" IsDefault="True"/>
    </StackPanel>
  </Grid>
</Window>
"""

MATCH_WIDTHS = (1.0, 2.2, 1.2, 1.4)


class DummyLoadForm(forms.WPFWindow):
    def __init__(self, symbols, levels, panels, settings):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True)
        self.symbols = symbols
        self.levels = levels
        self.panels = panels
        self.values = None
        self.preview = PreviewHost(self.previewBorder)
        self.Closed += self.on_closed

        self.cbFamily.SelectedIndex = self._fill(
            self.cbFamily, [symbol_label(s) for s in symbols],
            settings["family_name"])
        for mode in MODES:
            self.cbMode.Items.Add(mode)
        self.cbMode.SelectedIndex = self._index(settings["mode"], len(MODES))
        for rule in RULES:
            self.cbRule.Items.Add(rule)
        self.cbRule.SelectedIndex = self._index(settings["rule"], len(RULES))
        self.cbCircuit.SelectedIndex = self._fill(
            self.cbCircuit,
            [NO_PANEL, MATCH_PANEL] + [name for name, _ in panels],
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

        self.chkSelection.IsChecked = settings["use_selection"] == "1"
        self.chkSameLevel.IsChecked = settings["same_level"] == "1"
        self.tbOffset.Text = settings["offset_mm"]
        self.tbSpacingX.Text = settings["spacing_x"]
        self.tbSpacingY.Text = settings["spacing_y"]
        self.tbLoadParam.Text = settings["load_param"]
        self.tbLoad.Text = settings["load_value"]
        self.tbMarkPrefix.Text = settings["mark_prefix"]
        self.tbMarkStart.Text = settings["mark_start"]
        self.tbComments.Text = settings["comments"]
        self.tbRoomParam.Text = settings["room_param"]
        self.tbPanelParam.Text = settings["panel_param"]
        self.tbSeparator.Text = settings["separator"]
        self.txtTokens.Text = "Tokens: " + COMMENT_TOKENS
        self.tableHeader.Child = table_row(
            ("Level", "Room", "Short name", "Panel"), MATCH_WIDTHS,
            header=True)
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

    def ticked_levels(self):
        return [level for box, level in self.level_boxes if box.IsChecked]

    # ---- events ---------------------------------------------------------
    def on_loaded(self, sender, args):
        self.refresh_clicked(None, None)

    def on_closed(self, sender, args):
        self.preview.dispose()

    def mode_changed(self, sender, args):
        mode = self.cbMode.SelectedIndex
        area_mode = mode in (MODE_ROOMS, MODE_SPACES)
        self.gridSpacing.Visibility = (
            Visibility.Visible if mode == MODE_GRID else Visibility.Collapsed)
        self.chkSelection.Visibility = (
            Visibility.Visible if area_mode else Visibility.Collapsed)
        self.txtLevelHint.Visibility = (
            Visibility.Collapsed if area_mode else Visibility.Visible)

    def circuit_changed(self, sender, args):
        self.spMatch.Visibility = (
            Visibility.Visible if self.cbCircuit.SelectedItem == MATCH_PANEL
            else Visibility.Collapsed)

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

    def refresh_clicked(self, sender, args):
        """Match rooms on the ticked levels and update the 3D preview."""
        self.spTable.Children.Clear()
        try:
            values = self.read_values()
        except ValueError as error:
            self.txtPreviewSummary.Text = str(error)
            return
        levels = values["levels"]
        targets = []
        if values["mode"] in (MODE_ROOMS, MODE_SPACES):
            targets = collect_area_targets(values, interactive=False)
            resolve_circuits(targets, values)

        matched = [t for t in targets if t.panel is not None]
        for target in targets:
            accent = (COLOR_LOAD_OK if target.panel is not None
                      else COLOR_LOAD_FREE)
            status = target.panel_label or (target.reason or "-")
            self.spTable.Children.Add(table_row(
                (target.level.Name, target.room_label, target.short or "-",
                 status), MATCH_WIDTHS, accent=accent))

        if values["mode"] in (MODE_ROOMS, MODE_SPACES):
            text = "{} load(s) to place on {} level(s)".format(
                len(targets), len(levels))
            if values["circuit"] == MATCH_PANEL:
                text += " - {} matched to a panel, {} not matched".format(
                    len(matched), len(targets) - len(matched))
            elif values["circuit"] is not None:
                text += " - all on the chosen panel"
        else:
            text = ("Points are picked after you press Place loads; each one "
                    "is matched to the room it falls in. The preview shows "
                    "the first ticked level.")
        self.txtPreviewSummary.Text = text

        # 3D: frame the work, colour matched panels.
        self.preview.dispose()
        view = ensure_preview_view()
        if view is None:
            self.txtPreviewSummary.Text += "  (No 3D view type available.)"
            return
        if values["mode"] in (MODE_ROOMS, MODE_SPACES):
            points = [t.point for t in targets]
        else:
            points = [element_point(a) for a in areas_on_levels(
                DB.BuiltInCategory.OST_Rooms, [l.Id for l in levels[:1]])]
        points += [element_point(t.panel) for t in matched
                   if element_point(t.panel) is not None]
        panels_used = dict((element_id_value(t.panel.Id), t.panel)
                           for t in matched)
        with revit.Transaction("Dummy load preview"):
            frame_view(view, levels if values["mode"] in (
                MODE_ROOMS, MODE_SPACES) else levels[:1],
                [p for p in points if p is not None])
            paint(view, [(p, COLOR_PANEL) for p in panels_used.values()],
                  self.panels)
        self.preview.show(view)

    # ---- values ---------------------------------------------------------
    def read_values(self):
        if self.cbFamily.SelectedIndex < 0:
            raise ValueError("Choose a family type.")
        levels = self.ticked_levels()
        if not levels:
            raise ValueError("Tick at least one level.")
        mode = self.cbMode.SelectedIndex
        circuit_item = self.cbCircuit.SelectedItem
        if circuit_item == MATCH_PANEL:
            circuit = MATCH_PANEL
        elif circuit_item in (None, NO_PANEL):
            circuit = None
        else:
            circuit = self.panels[self.cbCircuit.SelectedIndex - 2][1]

        room_param = self.tbRoomParam.Text.strip() or "Name"
        panel_param = self.tbPanelParam.Text.strip() or "Panel Name"
        rule = self.cbRule.SelectedIndex
        separator = self.tbSeparator.Text
        if rule in (RULE_BEFORE, RULE_AFTER) and not separator:
            raise ValueError("Enter the separator for the short name rule.")

        values = {
            "symbol": self.symbols[self.cbFamily.SelectedIndex],
            "mode": mode,
            "levels": levels,
            "use_selection": bool(self.chkSelection.IsChecked),
            "offset_mm": parse_float(self.tbOffset.Text, "Offset",
                                     allow_negative=True),
            "load_param": self.tbLoadParam.Text.strip(),
            "load_value": None,
            "mark_prefix": self.tbMarkPrefix.Text.strip(),
            "mark_start": parse_int(self.tbMarkStart.Text,
                                    "Mark start number"),
            "comments": self.tbComments.Text.strip(),
            "circuit": circuit,
            "matcher": Matcher(self.panels, room_param, rule,
                               separator, panel_param,
                               bool(self.chkSameLevel.IsChecked)),
            "spacing_x": None,
            "spacing_y": None,
        }
        if values["load_param"]:
            values["load_value"] = parse_float(self.tbLoad.Text, "Load value")
        if mode == MODE_GRID:
            values["spacing_x"] = parse_float(
                self.tbSpacingX.Text, "Grid spacing X", minimum=100)
            values["spacing_y"] = parse_float(
                self.tbSpacingY.Text, "Grid spacing Y", minimum=100)

        values["settings"] = {
            "family_name": self.cbFamily.SelectedItem,
            "mode": str(mode),
            "levels": "|".join(level.Name for level in levels),
            "use_selection": "1" if self.chkSelection.IsChecked else "0",
            "offset_mm": self.tbOffset.Text,
            "load_param": self.tbLoadParam.Text,
            "load_value": self.tbLoad.Text,
            "mark_prefix": self.tbMarkPrefix.Text,
            "mark_start": self.tbMarkStart.Text,
            "comments": self.tbComments.Text,
            "spacing_x": self.tbSpacingX.Text,
            "spacing_y": self.tbSpacingY.Text,
            "circuit": circuit_item or NO_PANEL,
            "room_param": room_param,
            "rule": str(rule),
            "separator": separator,
            "panel_param": panel_param,
            "same_level": "1" if self.chkSameLevel.IsChecked else "0",
        }
        return values


# =============================================================================
# Collecting targets
# =============================================================================
class CategoryFilter(ISelectionFilter):
    def __init__(self, category):
        self.category_id = element_id_value(DB.ElementId(category))

    def AllowElement(self, element):
        return (element.Category is not None and
                element_id_value(element.Category.Id) == self.category_id)

    def AllowReference(self, reference, point):
        return False


def area_category(mode):
    return (DB.BuiltInCategory.OST_Rooms if mode == MODE_ROOMS
            else DB.BuiltInCategory.OST_MEPSpaces)


def collect_area_targets(values, interactive=True):
    category = area_category(values["mode"])
    label = "rooms" if values["mode"] == MODE_ROOMS else "spaces"
    level_ids = [level.Id for level in values["levels"]]
    if values["use_selection"]:
        category_id = element_id_value(DB.ElementId(category))
        elements = [doc.GetElement(i)
                    for i in uidoc.Selection.GetElementIds()]
        elements = [e for e in elements if e is not None and
                    e.Category is not None and
                    element_id_value(e.Category.Id) == category_id]
        if not elements and interactive:
            try:
                references = uidoc.Selection.PickObjects(
                    ObjectType.Element, CategoryFilter(category),
                    "Select {} and press Finish".format(label))
            except OperationCanceledException:
                return []
            elements = [doc.GetElement(r) for r in references]
        wanted = set(element_id_value(i) for i in level_ids)
        elements = [e for e in elements
                    if element_id_value(e.LevelId) in wanted and
                    getattr(e, "Area", 0) > 0 and
                    isinstance(e.Location, DB.LocationPoint)]
    else:
        elements = areas_on_levels(category, level_ids)

    targets = [Target(e.Location.Point, doc.GetElement(e.LevelId), e)
               for e in elements]
    order = dict((element_id_value(l.Id), i)
                 for i, l in enumerate(values["levels"]))
    targets.sort(key=lambda t: (order.get(element_id_value(t.level.Id), 0),
                                parameter_text(t.area, "Number")))
    return targets


def ensure_work_plane(view, level):
    """PickPoint needs a work plane in the active view."""
    if view.SketchPlane is not None:
        return
    with revit.Transaction("Set work plane for dummy loads"):
        plane = DB.Plane.CreateByNormalAndOrigin(
            DB.XYZ.BasisZ, DB.XYZ(0, 0, level.Elevation))
        view.SketchPlane = DB.SketchPlane.Create(doc, plane)


def pick_targets(level):
    view = doc.ActiveView
    if not isinstance(view, DB.ViewPlan):
        raise ValueError("Open a floor / ceiling plan to pick points.")
    ensure_work_plane(view, level)
    targets = []
    while True:
        try:
            point = uidoc.Selection.PickPoint(
                "Pick dummy load location #{} (Esc to finish)".format(
                    len(targets) + 1))
        except OperationCanceledException:
            break
        targets.append(Target(point, level, area_at_point(point, level)))
    return targets


def grid_targets(level, spacing_x_mm, spacing_y_mm):
    view = doc.ActiveView
    if not isinstance(view, DB.ViewPlan):
        raise ValueError("Open a floor / ceiling plan to pick a rectangle.")
    try:
        box = uidoc.Selection.PickBox(
            PickBoxStyle.Directional, "Drag a rectangle for the load grid")
    except OperationCanceledException:
        return []
    min_x, max_x = sorted((box.Min.X, box.Max.X))
    min_y, max_y = sorted((box.Min.Y, box.Max.Y))
    step_x = mm_to_internal(spacing_x_mm)
    step_y = mm_to_internal(spacing_y_mm)
    count_x = max(1, int((max_x - min_x) / step_x))
    count_y = max(1, int((max_y - min_y) / step_y))
    start_x = min_x + ((max_x - min_x) - (count_x - 1) * step_x) / 2.0
    start_y = min_y + ((max_y - min_y) - (count_y - 1) * step_y) / 2.0
    targets = []
    for row in range(count_y):
        for column in range(count_x):
            point = DB.XYZ(start_x + column * step_x,
                           start_y + row * step_y, level.Elevation)
            targets.append(Target(point, level, area_at_point(point, level)))
    return targets


# =============================================================================
# Placement
# =============================================================================
class WarningSwallower(DB.IFailuresPreprocessor):
    def __init__(self):
        self.count = 0

    def PreprocessFailures(self, failures_accessor):
        for message in list(failures_accessor.GetFailureMessages()):
            if message.GetSeverity() == DB.FailureSeverity.Warning:
                failures_accessor.DeleteWarning(message)
                self.count += 1
        return DB.FailureProcessingResult.Continue


def set_offset(instance, offset):
    for built_in in (DB.BuiltInParameter.INSTANCE_ELEVATION_PARAM,
                     DB.BuiltInParameter.INSTANCE_FREE_HOST_OFFSET_PARAM):
        parameter = instance.get_Parameter(built_in)
        if parameter is not None and not parameter.IsReadOnly:
            parameter.Set(offset)
            return True
    return False


def set_load(instance, name, value):
    """Set a numeric load parameter on the instance. Electrical power
    parameters are converted from VA / W; other numbers use display units."""
    parameter = instance.LookupParameter(name)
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
        "{panel}": target.panel_label,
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
        raise Exception("the family has no power connector")
    system.SelectPanel(panel)
    return system


def place_loads(targets, values):
    """Runs inside the caller's TransactionGroup."""
    symbol = values["symbol"]
    offset = mm_to_internal(values["offset_mm"])
    report = {"failed": [], "offset": 0, "load": [], "warnings": 0}

    transaction = DB.Transaction(doc, "Place dummy loads")
    options = transaction.GetFailureHandlingOptions()
    swallower = WarningSwallower()
    options.SetFailuresPreprocessor(swallower)
    transaction.SetFailureHandlingOptions(options)
    transaction.Start()
    try:
        if not symbol.IsActive:
            symbol.Activate()
            doc.Regenerate()

        number = values["mark_start"]
        for target in targets:
            location = DB.XYZ(target.point.X, target.point.Y,
                              target.level.Elevation)
            try:
                instance = doc.Create.NewFamilyInstance(
                    location, symbol, target.level,
                    StructuralType.NonStructural)
            except Exception as error:
                report["failed"].append(str(error))
                continue
            target.instance = instance
            if offset and not set_offset(instance, offset):
                report["offset"] += 1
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
                problem = set_load(instance, values["load_param"],
                                   values["load_value"])
                if problem:
                    report["load"].append(problem)

        doc.Regenerate()
        for target in targets:
            if target.instance is None or target.panel is None:
                continue
            try:
                create_circuit(target.instance, target.panel)
                target.circuited = True
            except Exception as error:
                target.circuit_error = str(error)

        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    report["warnings"] = swallower.count
    return report


# =============================================================================
# Results window: 3D preview + table, Keep / Undo all
# =============================================================================
RESULT_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Dummy Load Placer - result" Width="1180" Height="800"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B">
  <Grid Margin="14">
    <Grid.ColumnDefinitions>
      <ColumnDefinition Width="3*"/>
      <ColumnDefinition Width="14"/>
      <ColumnDefinition Width="2*"/>
    </Grid.ColumnDefinitions>
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>
    <TextBlock Grid.Row="0" Grid.ColumnSpan="3" FontSize="14" FontWeight="SemiBold"
               Margin="0,0,0,8"
               Text="New loads: green = circuited, orange = not circuited; blue = panel"/>
    <Border x:Name="previewBorder" Grid.Row="1" Grid.Column="0" Background="White"
            BorderBrush="#CBD5E1" BorderThickness="1"/>
    <Border Grid.Row="1" Grid.Column="2" Background="White" BorderBrush="#CBD5E1"
            BorderThickness="1">
      <DockPanel>
        <Border x:Name="tableHeader" DockPanel.Dock="Top"/>
        <ScrollViewer VerticalScrollBarVisibility="Auto">
          <StackPanel x:Name="spTable"/>
        </ScrollViewer>
      </DockPanel>
    </Border>
    <DockPanel Grid.Row="2" Grid.ColumnSpan="3" Margin="0,12,0,0">
      <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
        <Button Content="Undo all" Width="110" Height="32" Margin="0,0,10,0"
                Click="undo_clicked"/>
        <Button Content="Keep" Width="130" Height="32" IsDefault="True"
                Click="keep_clicked"/>
      </StackPanel>
      <TextBlock x:Name="txtSummary" TextWrapping="Wrap" VerticalAlignment="Center"
                 Margin="0,0,12,0"/>
    </DockPanel>
  </Grid>
</Window>
"""

RESULT_WIDTHS = (0.9, 0.9, 1.8, 1.0, 1.6)


class ResultWindow(forms.WPFWindow):
    def __init__(self, view, targets, summary):
        forms.WPFWindow.__init__(self, RESULT_XAML, literal_string=True)
        self.keep = True            # closing with X keeps the loads
        self.preview = PreviewHost(self.previewBorder)
        self.Closed += self.on_closed
        self.txtSummary.Text = summary
        self.tableHeader.Child = table_row(
            ("Mark", "Level", "Room", "Short name", "Panel / status"),
            RESULT_WIDTHS, header=True)
        for target in targets:
            if target.instance is None:
                continue
            if target.circuited:
                status, accent = target.panel_label, COLOR_LOAD_OK
            elif target.panel is not None:
                status = u"{} - failed: {}".format(
                    target.panel_label, target.circuit_error)
                accent = COLOR_LOAD_FREE
            else:
                status = target.reason or "not circuited"
                accent = COLOR_LOAD_FREE
            self.spTable.Children.Add(table_row(
                (target.mark or "-", target.level.Name, target.room_label,
                 target.short or "-", status), RESULT_WIDTHS, accent=accent))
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
    lines = ["Placed {} x {}.".format(len(placed),
                                      symbol_label(values["symbol"]))]
    if values["mark_prefix"] and placed:
        lines.append("Marks {} to {}.".format(placed[0].mark, placed[-1].mark))
    if values["circuit"] is not None:
        lines.append("Circuited: {} of {}.".format(
            len([t for t in placed if t.circuited]), len(placed)))
    if report["failed"]:
        lines.append("{} could not be placed: {}".format(
            len(report["failed"]), report["failed"][0]))
    if report["offset"]:
        lines.append("{} load(s) have no writable offset.".format(
            report["offset"]))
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

    form = DummyLoadForm(symbols, levels, panels, settings)
    form.ShowDialog()
    values = form.values
    if values is None:
        return
    save_settings(config, values["settings"])

    mode = values["mode"]
    first_level = values["levels"][0]
    try:
        if mode == MODE_POINTS:
            targets = pick_targets(first_level)
        elif mode == MODE_GRID:
            targets = grid_targets(first_level, values["spacing_x"],
                                   values["spacing_y"])
        else:
            targets = collect_area_targets(values, interactive=True)
    except ValueError as error:
        forms.alert(str(error), title=TITLE, warn_icon=True)
        return

    if not targets:
        forms.alert("Nothing to place - no points, rooms or spaces found "
                    "on the ticked levels.", title=TITLE)
        return
    if len(targets) > MAX_WITHOUT_ASKING and not forms.alert(
            "{} dummy loads will be placed. Continue?".format(len(targets)),
            title=TITLE, yes=True, no=True):
        return

    resolve_circuits(targets, values)
    view = ensure_preview_view()

    group = DB.TransactionGroup(doc, "Place dummy loads")
    group.Start()
    try:
        report = place_loads(targets, values)
        placed = [t for t in targets if t.instance is not None]
        if view is not None and placed:
            used_levels = []
            for target in placed:
                if target.level.Id not in [l.Id for l in used_levels]:
                    used_levels.append(target.level)
            coloured = [(t.instance, COLOR_LOAD_OK if t.circuited
                         else COLOR_LOAD_FREE) for t in placed]
            panel_map = dict((element_id_value(t.panel.Id), t.panel)
                             for t in placed if t.circuited)
            coloured += [(p, COLOR_PANEL) for p in panel_map.values()]
            points = [t.point for t in placed]
            points += [element_point(p) for p in panel_map.values()]
            with revit.Transaction("Dummy load result preview"):
                frame_view(view, used_levels,
                           [p for p in points if p is not None])
                paint(view, coloured, panels)

        result = ResultWindow(view, targets,
                              build_summary(targets, values, report))
        result.ShowDialog()
        if result.keep:
            group.Assimilate()
        else:
            group.RollBack()
    except Exception:
        if group.GetStatus() == DB.TransactionStatus.Started:
            group.RollBack()
        raise


main()

# -*- coding: utf-8 -*-
__title__ = "Remove Duplicate\nBulk Load"
__doc__ = (
    "Pick DBs level by level and keep only the dummy load (e.g. "
    "'JAC_EL_Lighting') on each one. Every other load on the picked DBs, such "
    "as the old 'Total guest room load', is removed so it is not counted twice. "
    "A DB without the dummy load is connected to the dummy node in its own "
    "room. Only DBs in rooms with a 'Short Name' value can be changed."
)

# =============================================================================
# REMOVE DUPLICATE BULK LOAD  -  keep only the dummy load on the picked DBs
# -----------------------------------------------------------------------------
#   One window does everything:
#     - DUMMY LOAD: text that identifies the load to KEEP. It is searched (any
#       case, part of the name is enough) in the circuit Load Name and in the
#       family / type names of the connected elements.
#     - ROOM PARAMETER: only DBs standing in a room where this parameter
#       (normally 'Short Name') has a value can be changed. Every other DB in
#       the project is locked. Rooms are read from this model (Rooms, then
#       Spaces) and from loaded Revit links.
#     - LEVELS: tick the levels whose DBs you want to see.
#     - DB LIST: one row per DB, with what will be connected and deleted.
#       Filter by text and status, then tick the DBs to clean.
#   DB already has the dummy load : every other load on it is deleted.
#   DB has no dummy load          : the one free dummy node in the SAME ROOM is
#                                   connected to it, the other loads deleted.
#   Each DB is done completely or not at all: if the node cannot be connected
#   (voltage, distribution system...) or gives no load, its old loads stay.
#   Never deleted: a circuit feeding a panel that has circuits of its own, a
#   circuit checked out by someone else, and spares / spaces without load.
#   Never moved: a dummy node that is already connected to another DB.
#   Nothing changes in the model until you press Clean and confirm.
#   DB totals are reported before and after.
#
# MODIFIES THE MODEL in one transaction: a single Undo restores everything.
# Revit 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import (
    CircuitType, ElectricalSystem, ElectricalSystemType
)
from pyrevit import forms, revit, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
clr.AddReference("System.Data")
from System.Collections.Generic import List
from System import Boolean, DBNull, Double, Int32, String
from System.Data import DataTable
from System.Windows import SystemParameters, Thickness
from System.Windows.Controls import CheckBox

doc = revit.doc
output = script.get_output()

TITLE = "Remove Duplicate Bulk Load"
DEFAULT_DUMMY = "JAC_EL_Lighting"
DEFAULT_ROOM_PARAMETER = "Short Name"
MIN_LOAD_VA = 0.5
PANELBOARD_PART_TYPE = 14       # DB.PartType.PanelBoard
FRONT_STEPS = (0.5, 1.5)        # feet in front of / behind a wall-mounted DB
CHECK_HEIGHT = 3.0              # feet above the level, for ceiling nodes

STATUS_CLEAN = "OK - only the dummy load"


def id_value(element_id):
    """ElementId.IntegerValue was removed in Revit 2026."""
    if hasattr(element_id, "Value"):
        return element_id.Value
    return element_id.IntegerValue


def to_va(value):
    return DB.UnitUtils.ConvertFromInternalUnits(
        value, DB.UnitTypeId.VoltAmperes
    )


def kva_text(va):
    return "?" if va is None else "{:.2f}".format(va / 1000.0)


def circuit_load_va(circuit):
    """Connected apparent load, or None when Revit cannot give one."""
    try:
        return to_va(circuit.ApparentLoad)
    except Exception:
        return None


def panel_total_va(panel):
    parameter = panel.get_Parameter(
        DB.BuiltInParameter.RBS_ELEC_PANEL_TOTALLOAD_PARAM
    )
    if parameter is None or not parameter.HasValue:
        return None
    return to_va(parameter.AsDouble())


def host_level(panel):
    level = doc.GetElement(panel.LevelId)
    if level is None:
        parameter = panel.get_Parameter(
            DB.BuiltInParameter.INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM
        )
        if parameter is not None:
            level = doc.GetElement(parameter.AsElementId())
    return level


def level_of(panel):
    level = host_level(panel)
    if level is None:
        return "-", 0.0
    return level.Name, level.Elevation


def connected_elements(circuit):
    try:
        return list(circuit.Elements or [])
    except Exception:
        return []


def family_names(element):
    if not isinstance(element, DB.FamilyInstance):
        return []
    return [element.Symbol.FamilyName or "",
            DB.Element.Name.GetValue(element.Symbol) or ""]


def circuit_names(circuit):
    """Load name, then the family / type names of connected elements."""
    names = [circuit.LoadName or ""]
    for element in connected_elements(circuit):
        names.extend(family_names(element))
    return names


def matches(names, text):
    return text in "\n".join(names).lower()


def feeds_live_panel(circuit):
    """True when the circuit supplies equipment that has its own circuits."""
    for element in connected_elements(circuit):
        model = getattr(element, "MEPModel", None)
        if model is not None and model.GetAssignedElectricalSystems():
            return True
    return False


def owned_by_other(element_id):
    if not doc.IsWorkshared:
        return False
    status = DB.WorksharingUtils.GetCheckoutStatus(doc, element_id)
    return status == DB.CheckoutStatus.OwnedByOtherUser


def removable_family_ids(circuit):
    """Families used by this circuit alone and not inside a model group."""
    result = []
    for element in connected_elements(circuit):
        model = getattr(element, "MEPModel", None)
        if model is None:
            continue
        others = [
            system for system in (model.GetElectricalSystems() or [])
            if system.Id != circuit.Id
        ]
        grouped = element.GroupId != DB.ElementId.InvalidElementId
        if not others and not grouped and not owned_by_other(element.Id):
            result.append(element.Id)
    return result


def first_name(circuit):
    return next((name for name in circuit_names(circuit) if name), "-")


# =============================================================================
# ROOMS
# =============================================================================
def plain(name):
    """'Short Name', 'ShortName' and 'SHORT_NAME' are the same parameter."""
    return "".join(c for c in (name or "").lower() if c.isalnum())


class RoomInfo(object):
    def __init__(self, key, room, parameter_name):
        self.key = key
        number = room.Number or ""
        self.label = "{} {}".format(
            number, DB.Element.Name.GetValue(room) or "").strip()
        self.has_parameter = False
        self.short_name = ""
        for parameter in room.Parameters:
            if plain(parameter.Definition.Name) != plain(parameter_name):
                continue
            self.has_parameter = True
            value = parameter.AsString() or parameter.AsValueString() or ""
            if value.strip():
                self.short_name = value.strip()
                break


class RoomFinder(object):
    """Finds the room round an element, in this model and in loaded links."""

    def __init__(self, parameter_name):
        self.parameter_name = parameter_name
        self.cache = {}
        # (key, point -> source coordinates, lookup method, phases)
        self.sources = []
        self.add_source("room", None, doc, DB.BuiltInCategory.OST_Rooms,
                        doc.GetRoomAtPoint)
        self.add_source("space", None, doc, DB.BuiltInCategory.OST_MEPSpaces,
                        doc.GetSpaceAtPoint)
        for link in DB.FilteredElementCollector(doc).OfClass(
                DB.RevitLinkInstance):
            link_doc = link.GetLinkDocument()
            if link_doc is not None:
                # One link can be placed many times (typical floors), so the
                # link INSTANCE is part of the room key.
                self.add_source(
                    "link{}".format(id_value(link.Id)),
                    link.GetTotalTransform().Inverse, link_doc,
                    DB.BuiltInCategory.OST_Rooms, link_doc.GetRoomAtPoint)

    def add_source(self, key, transform, source_doc, category, lookup):
        found = DB.FilteredElementCollector(source_doc).OfCategory(
            category).WhereElementIsNotElementType().FirstElement()
        if found is not None:
            phases = list(source_doc.Phases)
            phases.reverse()        # newest phase first
            self.sources.append((key, transform, lookup, phases))

    @staticmethod
    def test_points(element):
        """Points to try, best first. A DB sits on or in the wall, so the
        points in front of it are tried before those behind it."""
        points = []
        if getattr(element, "HasSpatialElementCalculationPoint", False):
            points.append(element.GetSpatialElementCalculationPoint())
        location = getattr(element.Location, "Point", None)
        if location is not None:
            points.append(location)
            facing = getattr(element, "FacingOrientation", None)
            if facing is not None and abs(facing.Z) < 0.5:
                for side in (1.0, -1.0):
                    for step in FRONT_STEPS:
                        points.append(location + facing * (side * step))
        level = host_level(element)
        result = []
        for point in points:
            result.append(point)
            if level is not None:
                result.append(DB.XYZ(point.X, point.Y,
                                     level.ProjectElevation + CHECK_HEIGHT))
        return result

    def locate(self, element):
        """The room (at most one per source) that contains the element."""
        points = self.test_points(element)
        hits = []
        for key, transform, lookup, phases in self.sources:
            room = None
            for point in points:
                if transform is not None:
                    point = transform.OfPoint(point)
                for phase in phases:
                    room = lookup(point, phase)
                    if room is not None:
                        break
                if room is not None:
                    break
            if room is not None:
                room_key = "{}:{}".format(key, id_value(room.Id))
                if room_key not in self.cache:
                    self.cache[room_key] = RoomInfo(room_key, room,
                                                    self.parameter_name)
                hits.append(self.cache[room_key])
        return hits

    def best_room(self, element):
        hits = self.locate(element)
        for info in hits:
            if info.short_name:
                return info
        return hits[0] if hits else None


# =============================================================================
# DUMMY NODES AND PANELS
# =============================================================================
class DummyNode(object):
    """A dummy-load family instance and how it is connected now."""

    def __init__(self, element, finder):
        self.id = element.Id
        self.name = next((n for n in family_names(element) if n), "-")
        self.room_keys = [info.key for info in finder.locate(element)]
        self.circuit_id = None      # existing circuit that has no DB yet
        self.problem = ""
        systems = [
            system for system in (element.MEPModel.GetElectricalSystems()
                                  or [])
            if system.SystemType == ElectricalSystemType.PowerCircuit
        ]
        for system in systems:
            if system.BaseEquipment is not None:
                self.problem = "is already on {}".format(
                    system.PanelName or "another DB")
            elif len(systems) > 1 or len(connected_elements(system)) > 1:
                self.problem = "shares its circuit with other elements"
            else:
                self.circuit_id = system.Id
        if not self.problem and owned_by_other(element.Id):
            self.problem = "is checked out by another user"


def find_nodes(dummy_text, finder):
    nodes = []
    for element in DB.FilteredElementCollector(doc).OfClass(
            DB.FamilyInstance):
        if (matches(family_names(element), dummy_text)
                and getattr(element, "MEPModel", None) is not None):
            nodes.append(DummyNode(element, finder))
    return nodes


def distribution_system_set(panel):
    parameter = panel.get_Parameter(
        DB.BuiltInParameter.RBS_FAMILY_CONTENT_DISTRIBUTION_SYSTEM)
    return (parameter is not None
            and parameter.AsElementId() != DB.ElementId.InvalidElementId)


def is_panelboard(element):
    parameter = element.Symbol.Family.get_Parameter(
        DB.BuiltInParameter.FAMILY_CONTENT_PART_TYPE)
    return (parameter is not None
            and parameter.AsInteger() == PANELBOARD_PART_TYPE)


class PanelItem(object):
    """One DB: the dummy load it keeps or gets, and the circuits to delete."""

    def __init__(self, panel, circuits, dummy_text, finder, nodes):
        self.panel_id = panel.Id
        self.name = DB.Element.Name.GetValue(panel) or ""
        parameter = panel.get_Parameter(
            DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
        if parameter is not None and parameter.AsString():
            self.name = parameter.AsString()
        self.level, self.elevation = level_of(panel)
        self.total_va = panel_total_va(panel)
        room = finder.best_room(panel)
        self.room = room.label if room else ""
        self.short_name = room.short_name if room else ""
        self.node = None            # dummy node to connect to this DB

        dummies, extras, notes = [], [], []
        for circuit in circuits:
            if matches(circuit_names(circuit), dummy_text):
                dummies.append(circuit)
            elif (circuit.CircuitType != CircuitType.Circuit
                    and (circuit_load_va(circuit) or 0.0) < MIN_LOAD_VA):
                continue            # empty spare or space
            elif feeds_live_panel(circuit):
                notes.append("{} kept: feeds another panel".format(
                    first_name(circuit)))
            elif owned_by_other(circuit.Id):
                notes.append("{} kept: checked out by another user".format(
                    first_name(circuit)))
            else:
                extras.append(circuit)

        self.dummy_name = ", ".join(first_name(c) for c in dummies)
        self.dummy_va = None
        if dummies:
            self.dummy_va = sum(circuit_load_va(c) or 0.0 for c in dummies)
        self.extra_ids = [c.Id for c in extras]
        self.extra_va = sum(circuit_load_va(c) or 0.0 for c in extras)
        self.extra_names = ", ".join(
            "[{}] {}".format(c.CircuitNumber, first_name(c)) for c in extras
        )

        self.ready = False
        if room is None:
            self.status = "No room found at this DB"
        elif not room.has_parameter:
            self.status = "Room has no '{}' parameter".format(
                finder.parameter_name)
        elif not room.short_name:
            self.status = "Room '{}' is empty - not a guest room".format(
                finder.parameter_name)
        elif len(dummies) > 1:
            self.status = "{} circuits match the dummy load".format(
                len(dummies))
        elif not dummies:
            self.plan_connection(panel, room, nodes, notes)
        elif not extras:
            self.status = "; ".join(notes) or STATUS_CLEAN
        elif self.dummy_va < MIN_LOAD_VA:
            self.status = "Dummy load is ZERO"
        else:
            self.ready = True
            self.status = "; ".join(
                ["{} load(s) to delete".format(len(extras))] + notes)

    def plan_connection(self, panel, room, nodes, notes):
        """No dummy load on this DB: use the free node in the same room."""
        in_room = [n for n in nodes if room.key in n.room_keys]
        free = [n for n in in_room if not n.problem]
        if not in_room:
            self.status = "No dummy load, and no dummy node in this room"
        elif not free:
            self.status = "Dummy node in this room " + in_room[0].problem
        elif len(free) > 1:
            self.status = "{} free dummy nodes in this room".format(len(free))
        elif not distribution_system_set(panel):
            self.status = "DB has no distribution system set"
        else:
            self.node = free[0]
            self.dummy_name = "CONNECT: " + self.node.name
            self.ready = True
            self.status = "; ".join(
                ["Connect node, {} load(s) to delete".format(
                    len(self.extra_ids))] + notes)

    def block(self, status):
        self.ready = False
        self.node = None
        self.dummy_name = ""
        self.status = status


def find_panels(dummy_text, parameter_name):
    """Every DB with power circuits, plus DBs that have none yet."""
    panels = {}
    for circuit in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        if circuit.SystemType != ElectricalSystemType.PowerCircuit:
            continue
        panel = circuit.BaseEquipment
        if panel is not None:
            panels.setdefault(id_value(panel.Id), (panel, []))[1].append(
                circuit)
    for element in DB.FilteredElementCollector(doc).OfCategory(
            DB.BuiltInCategory.OST_ElectricalEquipment
    ).WhereElementIsNotElementType():
        if (id_value(element.Id) not in panels
                and isinstance(element, DB.FamilyInstance)
                and not matches(family_names(element), dummy_text)
                and is_panelboard(element)):
            panels[id_value(element.Id)] = (element, [])

    finder = RoomFinder(parameter_name)
    nodes = find_nodes(dummy_text, finder)
    items = [PanelItem(panel, circuits, dummy_text, finder, nodes)
             for panel, circuits in panels.values()]

    # Two DBs in one room cannot both have the same node: let the user decide.
    users = {}
    for item in items:
        if item.node is not None:
            users.setdefault(id_value(item.node.id), []).append(item)
    for sharing in users.values():
        if len(sharing) > 1:
            for item in sharing:
                item.block("{} DBs in this room need the same node".format(
                    len(sharing)))
    return sorted(items, key=lambda p: (p.elevation, p.level, p.name))


# =============================================================================
# DIALOG (WPF)
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Remove Duplicate Bulk Load" Width="1360" Height="740"
        MinWidth="900" MinHeight="480" ResizeMode="CanResize"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B" UseLayoutRounding="True">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="14"/>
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
      <Setter Property="Margin" Value="0,0,0,5"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Height" Value="30"/>
      <Setter Property="Padding" Value="6,0"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
    </Style>
    <Style x:Key="SecondaryButton" TargetType="Button">
      <Setter Property="Foreground" Value="#1E293B"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="Height" Value="30"/>
      <Setter Property="Padding" Value="12,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    BorderBrush="{TemplateBinding BorderBrush}"
                    BorderThickness="1" CornerRadius="6"
                    Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Opacity" Value="0.8"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Opacity" Value="0.4"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="PrimaryButton" TargetType="Button"
           BasedOn="{StaticResource SecondaryButton}">
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="Background" Value="#2563EB"/>
      <Setter Property="BorderBrush" Value="#2563EB"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
    </Style>
    <Style x:Key="DangerButton" TargetType="Button"
           BasedOn="{StaticResource PrimaryButton}">
      <Setter Property="Background" Value="#DC2626"/>
      <Setter Property="BorderBrush" Value="#DC2626"/>
      <Setter Property="Height" Value="36"/>
      <Setter Property="Padding" Value="20,0"/>
    </Style>
    <Style x:Key="NumberCell" TargetType="TextBlock">
      <Setter Property="HorizontalAlignment" Value="Right"/>
      <Setter Property="Margin" Value="0,0,8,0"/>
    </Style>
  </Window.Resources>
  <Grid Margin="16">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <Border Grid.Row="0" Style="{StaticResource Card}" Margin="0,0,0,12">
      <Grid>
        <Grid.ColumnDefinitions>
          <ColumnDefinition Width="2*"/>
          <ColumnDefinition Width="12"/>
          <ColumnDefinition Width="*"/>
          <ColumnDefinition Width="12"/>
          <ColumnDefinition Width="Auto"/>
        </Grid.ColumnDefinitions>
        <StackPanel Grid.Column="0">
          <TextBlock Style="{StaticResource Label}"
                     Text="Dummy load / node to KEEP (every other load on the ticked DBs is deleted)"/>
          <TextBox x:Name="tbDummy"/>
        </StackPanel>
        <StackPanel Grid.Column="2">
          <TextBlock Style="{StaticResource Label}"
                     Text="Room parameter that must have a value"/>
          <TextBox x:Name="tbRoomParam"
                   ToolTip="DBs in rooms where this parameter is empty are never changed"/>
        </StackPanel>
        <Button x:Name="btnFind" Grid.Column="4" Content="Find DBs"
                Style="{StaticResource PrimaryButton}" VerticalAlignment="Bottom"/>
      </Grid>
    </Border>

    <Grid Grid.Row="1">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="230"/>
        <ColumnDefinition Width="12"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <Border Grid.Column="0" Style="{StaticResource Card}">
        <DockPanel>
          <TextBlock DockPanel.Dock="Top" Style="{StaticResource CardTitle}" Text="Levels"/>
          <Grid DockPanel.Dock="Top" Margin="0,10">
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="*"/>
              <ColumnDefinition Width="8"/>
              <ColumnDefinition Width="*"/>
            </Grid.ColumnDefinitions>
            <Button x:Name="btnLevelsAll" Grid.Column="0" Content="All"
                    Style="{StaticResource SecondaryButton}"/>
            <Button x:Name="btnLevelsNone" Grid.Column="2" Content="None"
                    Style="{StaticResource SecondaryButton}"/>
          </Grid>
          <ScrollViewer VerticalScrollBarVisibility="Auto">
            <StackPanel x:Name="spLevels"/>
          </ScrollViewer>
        </DockPanel>
      </Border>

      <Border Grid.Column="2" Style="{StaticResource Card}">
        <DockPanel>
          <Grid DockPanel.Dock="Top" Margin="0,0,0,10">
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="Auto"/>
              <ColumnDefinition Width="*"/>
              <ColumnDefinition Width="Auto"/>
              <ColumnDefinition Width="Auto"/>
              <ColumnDefinition Width="Auto"/>
            </Grid.ColumnDefinitions>
            <TextBlock Style="{StaticResource CardTitle}" Text="Search DB" Margin="0,0,10,0"/>
            <TextBox x:Name="tbSearch" Grid.Column="1"
                     ToolTip="Part of the DB, room, short name or load name"/>
            <ComboBox x:Name="cbStatus" Grid.Column="2" Width="150" Height="30"
                      Margin="8,0" VerticalContentAlignment="Center" SelectedIndex="0">
              <ComboBoxItem Content="To clean"/>
              <ComboBoxItem Content="Not selectable / OK"/>
              <ComboBoxItem Content="All DBs"/>
            </ComboBox>
            <Button x:Name="btnTick" Grid.Column="3" Content="Tick all shown"
                    Style="{StaticResource SecondaryButton}" Margin="0,0,8,0"/>
            <Button x:Name="btnUntick" Grid.Column="4" Content="Untick all shown"
                    Style="{StaticResource SecondaryButton}"/>
          </Grid>
          <DataGrid x:Name="dgRows" AutoGenerateColumns="False" IsReadOnly="True"
                    CanUserAddRows="False" CanUserDeleteRows="False"
                    HeadersVisibility="Column" GridLinesVisibility="Horizontal"
                    HorizontalGridLinesBrush="#E2E8F0" BorderBrush="#E2E8F0"
                    Background="White" RowBackground="White"
                    AlternatingRowBackground="#F8FAFC" RowHeight="28"
                    SelectionMode="Single">
            <DataGrid.RowStyle>
              <Style TargetType="DataGridRow">
                <Style.Triggers>
                  <DataTrigger Binding="{Binding Ready}" Value="False">
                    <Setter Property="Foreground" Value="#94A3B8"/>
                  </DataTrigger>
                  <DataTrigger Binding="{Binding Pick}" Value="True">
                    <Setter Property="Background" Value="#FEE2E2"/>
                  </DataTrigger>
                </Style.Triggers>
              </Style>
            </DataGrid.RowStyle>
            <DataGrid.CellStyle>
              <Style TargetType="DataGridCell">
                <Setter Property="BorderThickness" Value="0"/>
                <Setter Property="VerticalContentAlignment" Value="Center"/>
                <Style.Triggers>
                  <Trigger Property="IsSelected" Value="True">
                    <Setter Property="Background" Value="#DBEAFE"/>
                    <Setter Property="Foreground" Value="#1E293B"/>
                  </Trigger>
                </Style.Triggers>
              </Style>
            </DataGrid.CellStyle>
            <DataGrid.Columns>
              <DataGridTemplateColumn Header="Clean" Width="55" SortMemberPath="Pick">
                <DataGridTemplateColumn.CellTemplate>
                  <DataTemplate>
                    <CheckBox HorizontalAlignment="Center" VerticalAlignment="Center"
                              IsEnabled="{Binding Ready}"
                              IsChecked="{Binding Pick, Mode=TwoWay, UpdateSourceTrigger=PropertyChanged}"/>
                  </DataTemplate>
                </DataGridTemplateColumn.CellTemplate>
              </DataGridTemplateColumn>
              <DataGridTextColumn Header="Level" Binding="{Binding Level}" SortMemberPath="LevelIndex" Width="100"/>
              <DataGridTextColumn Header="DB" Binding="{Binding Panel}" Width="120"/>
              <DataGridTextColumn Header="Room" Binding="{Binding Room}" Width="*"/>
              <DataGridTextColumn Header="Short name" Binding="{Binding ShortName}" Width="80"/>
              <DataGridTextColumn Header="Dummy load" Binding="{Binding Dummy}" Width="*"/>
              <DataGridTextColumn Header="Dummy kVA" Binding="{Binding DummyKva, StringFormat=N2}" Width="78" ElementStyle="{StaticResource NumberCell}"/>
              <DataGridTemplateColumn Header="Loads to DELETE" Width="1.6*" SortMemberPath="Extra">
                <DataGridTemplateColumn.CellTemplate>
                  <DataTemplate>
                    <TextBlock Text="{Binding Extra}" ToolTip="{Binding Extra}"
                               TextTrimming="CharacterEllipsis" VerticalAlignment="Center"/>
                  </DataTemplate>
                </DataGridTemplateColumn.CellTemplate>
              </DataGridTemplateColumn>
              <DataGridTextColumn Header="Delete kVA" Binding="{Binding ExtraKva, StringFormat=N2}" Width="75" ElementStyle="{StaticResource NumberCell}"/>
              <DataGridTextColumn Header="DB total" Binding="{Binding TotalKva, StringFormat=N2}" Width="70" ElementStyle="{StaticResource NumberCell}"/>
              <DataGridTextColumn Header="Status" Binding="{Binding Status}" Width="1.2*"/>
            </DataGrid.Columns>
          </DataGrid>
        </DockPanel>
      </Border>
    </Grid>

    <DockPanel Grid.Row="2" Margin="0,12,0,0" LastChildFill="True">
      <Button x:Name="btnRemove" DockPanel.Dock="Right" Content="Clean"
              Style="{StaticResource DangerButton}"/>
      <Button x:Name="btnCancel" DockPanel.Dock="Right" Content="Cancel"
              Height="36" IsCancel="True" Margin="12,0,8,0"
              Style="{StaticResource SecondaryButton}"/>
      <StackPanel VerticalAlignment="Center">
        <TextBlock x:Name="tbSummary" FontWeight="SemiBold" TextWrapping="Wrap"/>
        <CheckBox x:Name="cbFamilies" Margin="0,6,0,0"
                  Content="Also delete the families connected to the deleted circuits (off = they stay, uncircuited)"/>
      </StackPanel>
    </DockPanel>
  </Grid>
</Window>
"""

TABLE_COLUMNS = (
    ("Index", Int32), ("Pick", Boolean), ("Ready", Boolean),
    ("Show", Boolean), ("LevelIndex", Int32), ("Level", String),
    ("Panel", String), ("Room", String), ("ShortName", String),
    ("Dummy", String), ("DummyKva", Double),
    ("Extra", String), ("ExtraKva", Double), ("TotalKva", Double),
    ("Status", String)
)


def kva_cell(va):
    return DBNull.Value if va is None else va / 1000.0


class BulkLoadForm(forms.WPFWindow):
    def __init__(self, dummy_text, parameter_name):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True)
        try:
            self.MaxHeight = SystemParameters.WorkArea.Height
        except Exception:
            pass
        self.found = []
        self.level_boxes = []
        self.chosen = None          # set only when the user confirms Remove
        self.delete_families = False
        self.busy = True            # no refresh until fully built

        self.table = DataTable()
        for name, column_type in TABLE_COLUMNS:
            self.table.Columns.Add(name, clr.GetClrType(column_type))
        self.table.DefaultView.RowFilter = "Show = true"
        self.dgRows.ItemsSource = self.table.DefaultView

        self.tbDummy.Text = dummy_text
        self.tbRoomParam.Text = parameter_name

        self.table.ColumnChanged += self.on_cell_changed
        self.btnFind.Click += self.on_find
        self.tbDummy.TextChanged += self.on_name_changed
        self.tbRoomParam.TextChanged += self.on_name_changed
        self.btnLevelsAll.Click += self.on_levels_all
        self.btnLevelsNone.Click += self.on_levels_none
        self.tbSearch.TextChanged += self.on_filter_changed
        self.cbStatus.SelectionChanged += self.on_filter_changed
        self.btnTick.Click += self.on_tick_shown
        self.btnUntick.Click += self.on_untick_shown
        self.btnRemove.Click += self.on_remove
        self.btnCancel.Click += self.on_cancel
        self.busy = False
        self.load_rows()

    # ----- data -------------------------------------------------------------
    def load_rows(self):
        """Search the model and rebuild the level list and the DB list."""
        dummy_text = self.tbDummy.Text.strip().lower()
        self.busy = True
        self.found = []
        self.table.Rows.Clear()
        self.spLevels.Children.Clear()
        self.level_boxes = []
        parameter_name = self.tbRoomParam.Text.strip()
        if dummy_text and parameter_name:
            self.found = find_panels(dummy_text, parameter_name)

        levels = []
        for item in self.found:
            key = (item.elevation, item.level)
            if key not in levels:
                levels.append(key)
        for index, key in enumerate(levels):
            items = [p for p in self.found if (p.elevation, p.level) == key]
            ready = len([p for p in items if p.ready])
            box = CheckBox()
            # "__": a single underscore would become a WPF access key.
            box.Content = "{}   ({} of {})".format(
                key[1].replace("_", "__"), ready, len(items)
            )
            box.ToolTip = "{} to clean, {} DB(s) on this level".format(
                ready, len(items)
            )
            box.IsChecked = True
            box.Margin = Thickness(0, 4, 0, 4)
            box.Checked += self.on_filter_changed
            box.Unchecked += self.on_filter_changed
            self.spLevels.Children.Add(box)
            self.level_boxes.append(box)

        for index, item in enumerate(self.found):
            row = self.table.NewRow()
            row["Index"] = index
            row["Pick"] = False
            row["Ready"] = item.ready
            row["Show"] = True
            row["LevelIndex"] = levels.index((item.elevation, item.level))
            row["Level"] = item.level
            row["Panel"] = item.name
            row["Room"] = item.room
            row["ShortName"] = item.short_name
            row["Dummy"] = item.dummy_name
            row["DummyKva"] = kva_cell(item.dummy_va)
            row["Extra"] = item.extra_names
            row["ExtraKva"] = kva_cell(item.extra_va)
            row["TotalKva"] = kva_cell(item.total_va)
            row["Status"] = item.status
            self.table.Rows.Add(row)
        self.busy = False
        self.apply_filter()

    def rows(self):
        return list(self.table.Rows)

    def apply_filter(self):
        if self.busy:
            return
        self.busy = True
        search = (self.tbSearch.Text or "").strip().lower()
        status = self.cbStatus.SelectedIndex
        for row in self.rows():
            text = " ".join(
                [row["Panel"], row["Room"], row["ShortName"],
                 row["Dummy"], row["Extra"]]
            ).lower()
            row["Show"] = bool(
                self.level_boxes[row["LevelIndex"]].IsChecked
                and search in text
                and (status != 0 or row["Ready"])
                and (status != 1 or not row["Ready"])
            )
            row.EndEdit()
        self.busy = False
        self.update_summary()

    def tick_shown(self, value):
        self.busy = True
        for row in self.rows():
            if row["Show"] and row["Ready"]:
                row["Pick"] = value
                row.EndEdit()
        self.busy = False
        self.update_summary()

    def update_summary(self):
        rows = self.rows()
        picked = [r for r in rows if r["Pick"]]
        shown = len([r for r in rows if r["Show"]])
        hidden = len([r for r in picked if not r["Show"]])
        if not rows:
            text = "No DB was found."
        elif not any(item.short_name for item in self.found):
            text = ("No DB stands in a room where '{}' has a value, so every "
                    "DB is locked. Check the parameter name and that the "
                    "architectural link is loaded.".format(
                        self.tbRoomParam.Text))
        else:
            items = [self.found[r["Index"]] for r in picked]
            text = ("{} of {} DBs shown   |   {} ticked: {} node(s) to "
                    "connect, {} kVA to delete").format(
                shown, len(rows), len(picked),
                len([p for p in items if p.node is not None]),
                kva_text(sum(p.extra_va for p in items))
            )
            if hidden:
                text += "   |   {} ticked DB(s) HIDDEN by the filter".format(
                    hidden
                )
        self.tbSummary.Text = text
        self.btnRemove.Content = "Clean {} DB(s)".format(len(picked))
        self.btnRemove.IsEnabled = bool(picked)

    # ----- events -----------------------------------------------------------
    def on_cell_changed(self, sender, args):
        if not self.busy and args.Column.ColumnName == "Pick":
            self.update_summary()

    def on_find(self, sender, args):
        self.load_rows()

    def on_name_changed(self, sender, args):
        """The list no longer matches the name: make the user search again."""
        if self.found:
            self.busy = True
            self.found = []
            self.table.Rows.Clear()
            self.spLevels.Children.Clear()
            self.level_boxes = []
            self.busy = False
            self.update_summary()
        self.tbSummary.Text = "Name changed - press Find DBs."

    def set_levels(self, value):
        self.busy = True
        for box in self.level_boxes:
            box.IsChecked = value
        self.busy = False
        self.apply_filter()

    def on_levels_all(self, sender, args):
        self.set_levels(True)

    def on_levels_none(self, sender, args):
        self.set_levels(False)

    def on_filter_changed(self, sender, args):
        self.apply_filter()

    def on_tick_shown(self, sender, args):
        self.tick_shown(True)

    def on_untick_shown(self, sender, args):
        self.tick_shown(False)

    def on_remove(self, sender, args):
        picked = [self.found[r["Index"]] for r in self.rows()
                  if r["Pick"] and r["Ready"]]
        if not picked:
            return
        names = ["{} - {}: {}delete {}".format(
                     p.level, p.name, "connect node, " if p.node else "",
                     p.extra_names or "nothing")
                 for p in picked]
        if len(names) > 15:
            names = names[:15] + ["... and {} more".format(len(picked) - 15)]
        families = bool(self.cbFamilies.IsChecked)
        if forms.alert(
                "On {} DB(s): connect {} dummy node(s) and delete {} "
                "circuit(s){}?\n\n{}\n\nOne Undo restores them.".format(
                    len(picked), len([p for p in picked if p.node]),
                    sum(len(p.extra_ids) for p in picked),
                    " WITH their connected families" if families else "",
                    "\n".join(names)),
                title=TITLE, yes=True, no=True):
            self.chosen = picked
            self.delete_families = families
            self.Close()

    def on_cancel(self, sender, args):
        self.Close()


# =============================================================================
# MODEL CHANGE
# =============================================================================
def connect_node(item):
    """Circuit the dummy node to the DB. Raises when it does not work, so the
    caller rolls this DB back and its old loads stay."""
    panel = doc.GetElement(item.panel_id)
    if item.node.circuit_id is not None:
        circuit = doc.GetElement(item.node.circuit_id)
    else:
        circuit = ElectricalSystem.Create(
            doc, List[DB.ElementId]([item.node.id]),
            ElectricalSystemType.PowerCircuit)
    if circuit is None:
        raise ValueError("the dummy node has no free power connector")
    circuit.SelectPanel(panel)
    doc.Regenerate()
    if circuit.BaseEquipment is None or circuit.BaseEquipment.Id != panel.Id:
        raise ValueError("Revit did not connect the dummy node to the DB")
    if (circuit_load_va(circuit) or 0.0) < MIN_LOAD_VA:
        raise ValueError("the dummy node has ZERO load")


def clean_panels(chosen, delete_families):
    """Clean each DB fully or not at all; returns (cleaned, failures)."""
    cleaned, failures = [], []
    transaction = DB.Transaction(doc, TITLE)
    transaction.Start()
    try:
        for item in chosen:
            step = DB.SubTransaction(doc)
            step.Start()
            try:
                for circuit_id in item.extra_ids:
                    family_ids = []
                    if delete_families:
                        family_ids = removable_family_ids(
                            doc.GetElement(circuit_id)
                        )
                    doc.Delete(circuit_id)
                    for family_id in family_ids:
                        if doc.GetElement(family_id) is not None:
                            doc.Delete(family_id)
                if item.node is not None:
                    connect_node(item)
                step.Commit()
                cleaned.append(item)
            except Exception as error:
                step.RollBack()
                failures.append(
                    "{} - {}: {}".format(item.level, item.name, error))
        status = transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    if status != DB.TransactionStatus.Committed:
        forms.alert("Revit cancelled the change. Nothing was removed.",
                    title=TITLE, exitscript=True)
    return cleaned, failures


def report(cleaned, failures):
    if cleaned:
        output.print_table(
            [[p.level, p.name, p.short_name, "Yes" if p.node else "",
              len(p.extra_ids), kva_text(p.total_va),
              kva_text(panel_total_va(doc.GetElement(p.panel_id))),
              output.linkify(p.panel_id)] for p in cleaned],
            title="DB total connected load",
            columns=["Level", "DB", "Short name", "Node connected",
                     "Deleted", "Before kVA", "After kVA", "Select"]
        )
    for failure in failures:
        print("FAILED, left unchanged - " + failure)
    forms.alert(
        "{} DB(s) cleaned, {} failed.\n\nCompare the DB totals in the "
        "output window.".format(len(cleaned), len(failures)),
        title=TITLE
    )


def main():
    config = script.get_config()
    form = BulkLoadForm(
        config.get_option("dummy_text", DEFAULT_DUMMY),
        config.get_option("room_parameter", DEFAULT_ROOM_PARAMETER)
    )
    form.show_dialog()
    if not form.chosen:
        return
    config.dummy_text = form.tbDummy.Text.strip()
    config.room_parameter = form.tbRoomParam.Text.strip()
    script.save_config()
    report(*clean_panels(form.chosen, form.delete_families))


main()

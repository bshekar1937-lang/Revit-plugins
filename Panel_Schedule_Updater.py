# -*- coding: utf-8 -*-
__title__ = "Panel Schedule Updater"
__doc__ = (
    "Fill in panel schedules from each board's Panel Name. Pick the board "
    "types (SMDB, PDB, LDB ... add your own), set the DB Description, AFDD "
    "(Yes/No) and ELS Rating for each type, check everything in the live "
    "preview, then apply."
)

# =============================================================================
# PANEL SCHEDULE UPDATER  -  board types, live preview, one-click apply
# -----------------------------------------------------------------------------
# What it does
#   1. One window. LEFT: a table of board types. Each row is a code found in
#      the Panel Name and what to write for it:
#         [x] Include   Code   DB Description   AFDD          ELS Rating
#         [x]           SMDB   SUB MAIN DIST... Unchanged     (blank)
#         [x]           PDB    SMALL POWER      Yes           30mA
#         [x]           LDB    LIGHTING         No            30mA
#      Tick / untick types, edit any cell, add or remove types. The table is
#      remembered for next time.
#      A code must stand on its own in the Panel Name - separated by anything
#      that is not a letter: "PDB-01", "GF-LDB-2", "SMDB 1", "PDB1" match;
#      "SLDB" and "PDBX" do not, and "SMDB" is never read as "MDB". Names
#      holding two different codes are skipped, never guessed.
#   2. RIGHT: a live preview of every board and circuit that would be
#      touched - current value, new value and status (Change / OK / Keep /
#      Skip with the reason). Search by panel name, or show changes only.
#   3. What is written:
#         Board            JAC_EL_LS_DBDescription  <- DB Description
#         Every circuit    JAC_EL_LS_AFDD (Yes/No)  <- AFDD
#         (spares too,     ELS Rating               <- ELS Rating
#          not spaces)
#      A blank cell / "Unchanged" leaves that value alone. ELS Rating is
#      written to suit the parameter: as typed for text, or as a number
#      (mA / A converted for a Current parameter).
#      Parameter names can be changed under "Parameter names".
#   4. "Overwrite filled values" off = only empty descriptions / ELS
#      ratings are filled (AFDD is always set as chosen).
#   5. Apply writes everything in ONE transaction (a single Ctrl+Z undoes
#      it) and prints a report with clickable element links.
#
# Revit versions: 2023, 2024, 2025, 2026, 2027 (pyRevit, IronPython or
# CPython engine).
#   - Element ids are read through element_id_value(): ElementId.IntegerValue
#     was removed in Revit 2026 (ElementId.Value exists from 2024).
#   - Units use UnitTypeId / SpecTypeId (available from Revit 2021).
# =============================================================================

import json
import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import CircuitType
from pyrevit import forms, revit, script

import clr
clr.AddReference("System.Data")
clr.AddReference("PresentationFramework")
clr.AddReference("WindowsBase")
import System
from System import Action
from System.Data import DataTable
from System.Windows.Threading import DispatcherPriority

TITLE = __title__

# =============================================================================
# DEFAULTS (the window remembers your own table after the first apply)
# =============================================================================
DEFAULT_TYPES = [
    # include, code,  DB description,               AFDD,        ELS rating
    (True, "SMDB", "SUB MAIN DISTRIBUTION BOARD", "Unchanged", ""),
    (True, "PDB", "SMALL POWER", "Yes", "30mA"),
    (True, "LDB", "LIGHTING", "No", "30mA"),
]
DEFAULT_PARAMETERS = {
    "description": "JAC_EL_LS_DBDescription",
    "afdd": "JAC_EL_LS_AFDD",
    "els": "ELS Rating",
}
AFDD_OPTIONS = ["Yes", "No", "Unchanged"]

doc = revit.doc
uidoc = revit.uidoc
output = script.get_output()
config = script.get_config()


# =============================================================================
# Revit helpers
# =============================================================================
def element_id_value(element_id):
    """ElementId -> integer on every Revit version (2023 - 2027)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def code_pattern(code):
    """Code as its own word: no letter directly before or after it."""
    return re.compile(r"(?<![A-Z]){}(?![A-Z])".format(re.escape(code)),
                      re.IGNORECASE)


def panel_name(board):
    parameter = board.get_Parameter(DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
    if parameter is None or not parameter.HasValue:
        return ""
    return (parameter.AsString() or "").strip()


def is_board(element):
    category = element.Category if element is not None else None
    return (isinstance(element, DB.FamilyInstance)
            and category is not None
            and element_id_value(category.Id)
            == int(DB.BuiltInCategory.OST_ElectricalEquipment))


def all_boards():
    boards = (DB.FilteredElementCollector(doc)
              .OfCategory(DB.BuiltInCategory.OST_ElectricalEquipment)
              .WhereElementIsNotElementType()
              .ToElements())
    return [board for board in boards if isinstance(board, DB.FamilyInstance)]


def selected_boards():
    elements = [doc.GetElement(element_id)
                for element_id in uidoc.Selection.GetElementIds()]
    return [element for element in elements if is_board(element)]


def board_circuits(board):
    """Circuits fed FROM this board (its panel schedule rows), in slot
    order. Spaces are skipped; spares are kept."""
    mep = board.MEPModel
    if mep is None:
        return []
    try:
        systems = list(mep.GetAssignedElectricalSystems())
    except AttributeError:
        systems = list(mep.ElectricalSystems or [])
    circuits = []
    for system in systems:
        base = system.BaseEquipment
        if base is None or base.Id != board.Id:
            continue
        try:
            if system.CircuitType == CircuitType.Space:
                continue
        except AttributeError:
            pass
        circuits.append(system)

    def order(system):
        try:
            return (0, int(system.StartSlot))
        except Exception:
            return (1, 0)
    return sorted(circuits, key=order)


def circuit_label(circuit):
    try:
        number = circuit.CircuitNumber
    except Exception:
        number = ""
    return "Circuit {}".format(number or element_id_value(circuit.Id))


def find_parameter(element, name):
    """-> (parameter, None) or (None, reason)."""
    parameter = element.LookupParameter(name)
    if parameter is None:
        element_type = doc.GetElement(element.GetTypeId())
        if (element_type is not None
                and element_type.LookupParameter(name) is not None):
            return None, "{} is a TYPE parameter".format(name)
        return None, "no '{}' parameter".format(name)
    if parameter.IsReadOnly:
        return None, "{} is read-only".format(name)
    return parameter, None


def is_yes_no(parameter):
    try:
        return parameter.Definition.GetDataType() == DB.SpecTypeId.Boolean.YesNo
    except AttributeError:
        return parameter.Definition.ParameterType == DB.ParameterType.YesNo


def is_current(parameter):
    try:
        return parameter.Definition.GetDataType() == DB.SpecTypeId.Current
    except AttributeError:
        return False


def current_display(parameter):
    if not parameter.HasValue:
        return ""
    if parameter.StorageType == DB.StorageType.String:
        return (parameter.AsString() or "").strip()
    if parameter.StorageType == DB.StorageType.Integer and is_yes_no(parameter):
        return "Yes" if parameter.AsInteger() == 1 else "No"
    return (parameter.AsValueString() or "").strip()


def same_value(parameter, value):
    if not parameter.HasValue:
        return False
    storage = parameter.StorageType
    if storage == DB.StorageType.String:
        return (parameter.AsString() or "").strip() == value
    if storage == DB.StorageType.Integer:
        return parameter.AsInteger() == value
    if storage == DB.StorageType.Double:
        return abs(parameter.AsDouble() - value) < 1e-9
    return False


# --- value conversion: (value, error) --------------------------------------
def text_value(parameter, text):
    if parameter.StorageType != DB.StorageType.String:
        return None, "not a text parameter"
    return text, None


def afdd_value(parameter, yes):
    if parameter.StorageType == DB.StorageType.Integer:
        return (1 if yes else 0), None
    if parameter.StorageType == DB.StorageType.String:
        return ("Yes" if yes else "No"), None
    return None, "not a Yes/No parameter"


ELS_PATTERN = re.compile(r"^\s*([0-9]*\.?[0-9]+)\s*(mA|A)?\s*$", re.IGNORECASE)


def els_value(parameter, text):
    storage = parameter.StorageType
    if storage == DB.StorageType.String:
        return text, None
    match = ELS_PATTERN.match(text)
    if not match:
        return None, "'{}' is not a number for a numeric parameter".format(
            text)
    number = float(match.group(1))
    unit = (match.group(2) or "mA").lower()
    if storage == DB.StorageType.Double:
        if is_current(parameter):
            unit_id = (DB.UnitTypeId.Milliamperes if unit == "ma"
                       else DB.UnitTypeId.Amperes)
            return DB.UnitUtils.ConvertToInternalUnits(number, unit_id), None
        return number, None
    if storage == DB.StorageType.Integer and not is_yes_no(parameter):
        return int(round(number)), None
    return None, "cannot hold '{}'".format(text)


# =============================================================================
# Plan - one row per value (and per skipped board / item)
# =============================================================================
class Row(object):
    def __init__(self, element, board, board_type, item, label,
                 parameter=None, old="", new=None, new_display="",
                 status="Skip", note=""):
        self.element = element
        self.board = board
        self.board_type = board_type
        self.item = item
        self.label = label
        self.parameter = parameter
        self.old = old
        self.new = new
        self.new_display = new_display
        self.status = status
        self.note = note


def build_plan(boards, types, names, overwrite):
    """types: list of dicts (include, code, description, afdd, els) - all
    valid types, ticked or not, so unticked boards are named in the preview.
    -> (rows, circuit count)."""
    patterns = [(t, code_pattern(t["code"])) for t in types]
    rows = []
    circuit_count = 0

    def value_row(element, board, code, item, label, parameter, value,
                  display, can_keep):
        old = current_display(parameter)
        if same_value(parameter, value):
            status, note = "OK", "already set"
        elif can_keep and old and not overwrite:
            status, note = "Keep", "already filled - overwrite is off"
        else:
            status, note = "Change", ""
        rows.append(Row(element, board, code, item, label, parameter, old,
                        value, display, status, note))

    def skip(element, board, code, item, label, note):
        rows.append(Row(element, board, code, item, label, note=note))

    for board in boards:
        name = panel_name(board)
        if not name:
            skip(board, "", "", "Board", "", "no panel name")
            continue
        found = [t for t, pattern in patterns if pattern.search(name)]
        if not found:
            skip(board, name, "", "Board", "", "no board code in panel name")
            continue
        codes = sorted(set(t["code"].upper() for t in found))
        if len(codes) > 1:
            skip(board, name, "/".join(codes), "Board", "",
                 "panel name holds more than one code")
            continue
        board_type = found[0]
        code = board_type["code"].upper()
        if not board_type["include"]:
            skip(board, name, code, "Board", "", code + " is not ticked")
            continue

        # --- board: DB description ---------------------------------------
        description = board_type["description"]
        if description:
            parameter, error = find_parameter(board, names["description"])
            if parameter is not None:
                value, error = text_value(parameter, description)
            if error:
                skip(board, name, code, "Board", "DB Description", error)
            else:
                value_row(board, name, code, "Board", "DB Description",
                          parameter, value, value, True)

        # --- circuits: AFDD + ELS rating ---------------------------------
        afdd = board_type["afdd"]
        els = board_type["els"]
        if afdd == "Unchanged" and not els:
            continue
        circuits = board_circuits(board)
        if not circuits:
            skip(board, name, code, "Circuits", "", "no circuits on board")
        for circuit in circuits:
            circuit_count += 1
            item = circuit_label(circuit)
            if afdd in ("Yes", "No"):
                parameter, error = find_parameter(circuit, names["afdd"])
                if parameter is not None:
                    value, error = afdd_value(parameter, afdd == "Yes")
                if error:
                    skip(circuit, name, code, item, "AFDD", error)
                else:
                    value_row(circuit, name, code, item, "AFDD", parameter,
                              value, afdd, False)
            if els:
                parameter, error = find_parameter(circuit, names["els"])
                if parameter is not None:
                    value, error = els_value(parameter, els)
                if error:
                    skip(circuit, name, code, item, "ELS Rating", error)
                else:
                    value_row(circuit, name, code, item, "ELS Rating",
                              parameter, value, els, True)
    return rows, circuit_count


# =============================================================================
# Window
# =============================================================================
XAML = r"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        xmlns:sys="clr-namespace:System;assembly=mscorlib"
        Title="Panel Schedule Updater" Width="1280" Height="760"
        MinWidth="980" MinHeight="560"
        WindowStartupLocation="CenterScreen" Background="#F3F5F8"
        FontFamily="Segoe UI" FontSize="12">
  <Window.Resources>
    <x:Array x:Key="AfddOptions" Type="sys:String">
      <sys:String>Yes</sys:String>
      <sys:String>No</sys:String>
      <sys:String>Unchanged</sys:String>
    </x:Array>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="CornerRadius" Value="6"/>
      <Setter Property="BorderBrush" Value="#DDE2EA"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="Padding" Value="14"/>
    </Style>
    <Style x:Key="Heading" TargetType="TextBlock">
      <Setter Property="FontSize" Value="14"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#1F2A3A"/>
      <Setter Property="Margin" Value="0,0,0,6"/>
    </Style>
    <Style x:Key="Hint" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#6B7684"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
    </Style>
    <Style TargetType="Button">
      <Setter Property="Padding" Value="12,5"/>
      <Setter Property="Margin" Value="0,0,6,0"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#C4CCD8"/>
      <Setter Property="Cursor" Value="Hand"/>
    </Style>
    <Style x:Key="Primary" TargetType="Button" BasedOn="{StaticResource {x:Type Button}}">
      <Setter Property="Background" Value="#2B579A"/>
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="BorderBrush" Value="#2B579A"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Padding" Value="18,7"/>
    </Style>
    <Style x:Key="StatTile" TargetType="Border">
      <Setter Property="CornerRadius" Value="6"/>
      <Setter Property="Padding" Value="12,8"/>
      <Setter Property="Margin" Value="0,0,8,0"/>
      <Setter Property="MinWidth" Value="110"/>
    </Style>
    <Style x:Key="StatNumber" TargetType="TextBlock">
      <Setter Property="FontSize" Value="22"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
    </Style>
    <Style TargetType="DataGrid">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#DDE2EA"/>
      <Setter Property="GridLinesVisibility" Value="Horizontal"/>
      <Setter Property="HorizontalGridLinesBrush" Value="#EEF1F5"/>
      <Setter Property="HeadersVisibility" Value="Column"/>
      <Setter Property="RowHeight" Value="26"/>
      <Setter Property="AutoGenerateColumns" Value="False"/>
      <Setter Property="CanUserAddRows" Value="False"/>
      <Setter Property="CanUserDeleteRows" Value="False"/>
      <Setter Property="CanUserResizeRows" Value="False"/>
    </Style>
    <Style TargetType="DataGridColumnHeader">
      <Setter Property="Background" Value="#EEF2F7"/>
      <Setter Property="Foreground" Value="#3A4656"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Padding" Value="8,6"/>
      <Setter Property="BorderBrush" Value="#DDE2EA"/>
      <Setter Property="BorderThickness" Value="0,0,1,1"/>
    </Style>
  </Window.Resources>

  <DockPanel Margin="16">
    <!-- header -->
    <StackPanel DockPanel.Dock="Top" Margin="0,0,0,12">
      <TextBlock Text="Panel Schedule Updater" FontSize="20"
                 FontWeight="SemiBold" Foreground="#1F2A3A"/>
      <TextBlock Style="{StaticResource Hint}"
                 Text="Board type is read from the Panel Name (e.g. GF-PDB-01). Tick the types to update, edit what each one gets, check the preview, then Apply."/>
    </StackPanel>

    <!-- footer -->
    <Grid DockPanel.Dock="Bottom" Margin="0,12,0,0">
      <TextBlock x:Name="FooterText" VerticalAlignment="Center"
                 Style="{StaticResource Hint}"/>
      <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
        <Button x:Name="CancelButton" Content="Cancel" IsCancel="True"/>
        <Button x:Name="ApplyButton" Content="Apply" Margin="0"
                Style="{StaticResource Primary}"/>
      </StackPanel>
    </Grid>

    <Grid>
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="470"/>
        <ColumnDefinition Width="14"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <!-- ===================== LEFT: settings ===================== -->
      <ScrollViewer Grid.Column="0" VerticalScrollBarVisibility="Auto">
        <StackPanel>
          <Border Style="{StaticResource Card}" Margin="0,0,0,12">
            <StackPanel>
              <TextBlock Text="Board types" Style="{StaticResource Heading}"/>
              <TextBlock Style="{StaticResource Hint}" Margin="0,0,0,8"
                         Text="Blank description / ELS or AFDD 'Unchanged' leaves that value alone."/>
              <DataGrid x:Name="TypesGrid" Height="210"
                        SelectionMode="Single" SelectionUnit="FullRow">
                <DataGrid.Columns>
                  <DataGridCheckBoxColumn Header="Use" Width="40"
                      Binding="{Binding Include, UpdateSourceTrigger=PropertyChanged}"/>
                  <DataGridTextColumn Header="Code" Width="60"
                      Binding="{Binding Code, UpdateSourceTrigger=PropertyChanged}"/>
                  <DataGridTextColumn Header="DB Description" Width="*"
                      Binding="{Binding Description, UpdateSourceTrigger=PropertyChanged}"/>
                  <DataGridComboBoxColumn Header="AFDD" Width="85"
                      ItemsSource="{StaticResource AfddOptions}"
                      SelectedItemBinding="{Binding AFDD, UpdateSourceTrigger=PropertyChanged}"/>
                  <DataGridTextColumn Header="ELS" Width="60"
                      Binding="{Binding ELS, UpdateSourceTrigger=PropertyChanged}"/>
                </DataGrid.Columns>
              </DataGrid>
              <StackPanel Orientation="Horizontal" Margin="0,8,0,0">
                <Button x:Name="AddTypeButton" Content="+ Add type"/>
                <Button x:Name="RemoveTypeButton" Content="Remove"/>
                <Button x:Name="ResetTypesButton" Content="Reset defaults"/>
              </StackPanel>
              <TextBlock x:Name="TypesWarning" Foreground="#B54708"
                         TextWrapping="Wrap" Margin="0,6,0,0"/>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}" Margin="0,0,0,12">
            <StackPanel>
              <TextBlock Text="Boards" Style="{StaticResource Heading}"/>
              <RadioButton x:Name="ScopeSelected" GroupName="Scope"
                           Margin="0,2"/>
              <RadioButton x:Name="ScopeAll" GroupName="Scope" Margin="0,2"/>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}" Margin="0,0,0,12">
            <StackPanel>
              <TextBlock Text="Existing values" Style="{StaticResource Heading}"/>
              <CheckBox x:Name="OverwriteCheck" IsChecked="True"
                        Content="Overwrite descriptions / ELS ratings that are already filled"/>
              <TextBlock Style="{StaticResource Hint}" Margin="20,2,0,0"
                         Text="Off: only empty ones are filled. AFDD is always set as chosen."/>
            </StackPanel>
          </Border>

          <Border Style="{StaticResource Card}">
            <Expander Header="Parameter names">
              <Grid Margin="0,8,0,0">
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="140"/>
                  <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <Grid.RowDefinitions>
                  <RowDefinition/><RowDefinition/><RowDefinition/>
                </Grid.RowDefinitions>
                <TextBlock Text="DB Description (board)" VerticalAlignment="Center"/>
                <TextBox x:Name="ParamDescription" Grid.Column="1" Margin="0,2" Padding="3"/>
                <TextBlock Grid.Row="1" Text="AFDD (circuit)" VerticalAlignment="Center"/>
                <TextBox x:Name="ParamAfdd" Grid.Row="1" Grid.Column="1" Margin="0,2" Padding="3"/>
                <TextBlock Grid.Row="2" Text="ELS Rating (circuit)" VerticalAlignment="Center"/>
                <TextBox x:Name="ParamEls" Grid.Row="2" Grid.Column="1" Margin="0,2" Padding="3"/>
              </Grid>
            </Expander>
          </Border>
        </StackPanel>
      </ScrollViewer>

      <!-- ===================== RIGHT: preview ===================== -->
      <Border Grid.Column="2" Style="{StaticResource Card}">
        <DockPanel>
          <TextBlock DockPanel.Dock="Top" Text="Preview"
                     Style="{StaticResource Heading}"/>

          <StackPanel DockPanel.Dock="Top" Orientation="Horizontal"
                      Margin="0,0,0,10">
            <Border Style="{StaticResource StatTile}" Background="#EEF2F7">
              <StackPanel>
                <TextBlock x:Name="StatBoards" Text="0" Style="{StaticResource StatNumber}" Foreground="#1F2A3A"/>
                <TextBlock Text="boards" Style="{StaticResource Hint}"/>
              </StackPanel>
            </Border>
            <Border Style="{StaticResource StatTile}" Background="#EEF2F7">
              <StackPanel>
                <TextBlock x:Name="StatCircuits" Text="0" Style="{StaticResource StatNumber}" Foreground="#1F2A3A"/>
                <TextBlock Text="circuits" Style="{StaticResource Hint}"/>
              </StackPanel>
            </Border>
            <Border Style="{StaticResource StatTile}" Background="#E3F0FF">
              <StackPanel>
                <TextBlock x:Name="StatChanges" Text="0" Style="{StaticResource StatNumber}" Foreground="#1D4F91"/>
                <TextBlock Text="to change" Style="{StaticResource Hint}"/>
              </StackPanel>
            </Border>
            <Border Style="{StaticResource StatTile}" Background="#E8F5EC">
              <StackPanel>
                <TextBlock x:Name="StatOk" Text="0" Style="{StaticResource StatNumber}" Foreground="#256B3A"/>
                <TextBlock Text="already OK" Style="{StaticResource Hint}"/>
              </StackPanel>
            </Border>
            <Border Style="{StaticResource StatTile}" Background="#FFF4E0">
              <StackPanel>
                <TextBlock x:Name="StatKeep" Text="0" Style="{StaticResource StatNumber}" Foreground="#9A5B00"/>
                <TextBlock Text="kept" Style="{StaticResource Hint}"/>
              </StackPanel>
            </Border>
            <Border Style="{StaticResource StatTile}" Background="#F2F2F2">
              <StackPanel>
                <TextBlock x:Name="StatSkipped" Text="0" Style="{StaticResource StatNumber}" Foreground="#5F6670"/>
                <TextBlock Text="skipped" Style="{StaticResource Hint}"/>
              </StackPanel>
            </Border>
          </StackPanel>

          <Grid DockPanel.Dock="Top" Margin="0,0,0,8">
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="Auto"/>
              <ColumnDefinition Width="240"/>
              <ColumnDefinition Width="*"/>
              <ColumnDefinition Width="Auto"/>
            </Grid.ColumnDefinitions>
            <TextBlock Text="Search panel:" VerticalAlignment="Center" Margin="0,0,6,0"/>
            <TextBox x:Name="SearchBox" Grid.Column="1" Padding="4,3"/>
            <StackPanel Grid.Column="2" Orientation="Horizontal" Margin="14,0,0,0"
                        VerticalAlignment="Center">
              <CheckBox x:Name="ChangesOnly" Content="Changes only" Margin="0,0,14,0"/>
              <CheckBox x:Name="HideSkipped" Content="Hide skipped" IsChecked="True"/>
            </StackPanel>
            <Button x:Name="RefreshButton" Grid.Column="3" Content="Refresh" Margin="0"/>
          </Grid>

          <DataGrid x:Name="PreviewGrid" IsReadOnly="True"
                    SelectionMode="Extended">
            <DataGrid.RowStyle>
              <Style TargetType="DataGridRow">
                <Style.Triggers>
                  <DataTrigger Binding="{Binding Status}" Value="Change">
                    <Setter Property="Background" Value="#EAF3FF"/>
                  </DataTrigger>
                  <DataTrigger Binding="{Binding Status}" Value="Keep">
                    <Setter Property="Background" Value="#FFF6E5"/>
                  </DataTrigger>
                  <DataTrigger Binding="{Binding Status}" Value="Skip">
                    <Setter Property="Foreground" Value="#8A929C"/>
                  </DataTrigger>
                  <DataTrigger Binding="{Binding Status}" Value="OK">
                    <Setter Property="Foreground" Value="#4D7A5A"/>
                  </DataTrigger>
                </Style.Triggers>
              </Style>
            </DataGrid.RowStyle>
            <DataGrid.Columns>
              <DataGridTextColumn Header="Panel Name" Binding="{Binding PanelName}" Width="130"/>
              <DataGridTextColumn Header="Type" Binding="{Binding BoardType}" Width="60"/>
              <DataGridTextColumn Header="Item" Binding="{Binding Item}" Width="90"/>
              <DataGridTextColumn Header="Parameter" Binding="{Binding Parameter}" Width="110"/>
              <DataGridTextColumn Header="Current" Binding="{Binding Current}" Width="*"/>
              <DataGridTextColumn Header="New" Binding="{Binding New}" Width="*" FontWeight="SemiBold"/>
              <DataGridTextColumn Header="Status" Binding="{Binding Status}" Width="65"/>
              <DataGridTextColumn Header="Note" Binding="{Binding Note}" Width="1.3*"/>
            </DataGrid.Columns>
          </DataGrid>
        </DockPanel>
      </Border>
    </Grid>
  </DockPanel>
</Window>
"""


try:
    to_text = unicode          # IronPython 2.7
except NameError:
    to_text = str              # CPython 3


def is_null(value):
    return value is None or isinstance(value, System.DBNull)


def clr_type(name):
    return System.Type.GetType(name)


def load_saved_types():
    try:
        saved = json.loads(config.get_option("board_types", "") or "[]")
        types = [(bool(t[0]), str(t[1]), str(t[2]), str(t[3]), str(t[4]))
                 for t in saved]
        return types or list(DEFAULT_TYPES)
    except Exception:
        return list(DEFAULT_TYPES)


def load_saved_parameters():
    names = dict(DEFAULT_PARAMETERS)
    try:
        names.update(json.loads(config.get_option("parameters", "") or "{}"))
    except Exception:
        pass
    return names


def escape_like(text):
    out = []
    for char in text:
        if char in "[]*%":
            out.append("[" + char + "]")
        elif char == "'":
            out.append("''")
        else:
            out.append(char)
    return "".join(out)


class UpdaterWindow(forms.WPFWindow):
    def __init__(self, selected, everything):
        forms.WPFWindow.__init__(self, XAML, literal_string=True)
        self.selected = selected
        self.everything = everything
        self.rows = []
        self.circuit_count = 0
        self.board_count = 0
        self.apply = False
        self._refresh_pending = False

        # --- board types table --------------------------------------------
        self.types_table = DataTable("Types")
        self.types_table.Columns.Add("Include", clr_type("System.Boolean"))
        for column in ("Code", "Description", "AFDD", "ELS"):
            self.types_table.Columns.Add(column, clr_type("System.String"))
        self.fill_types(load_saved_types())
        self.TypesGrid.ItemsSource = self.types_table.DefaultView
        self.types_table.ColumnChanged += self.on_types_changed
        self.types_table.RowDeleted += self.on_types_changed

        # --- preview table -----------------------------------------------
        self.preview_table = DataTable("Preview")
        self.preview_table.Columns.Add("Index", clr_type("System.Int32"))
        for column in ("PanelName", "BoardType", "Item", "Parameter",
                       "Current", "New", "Status", "Note"):
            self.preview_table.Columns.Add(column, clr_type("System.String"))
        self.PreviewGrid.ItemsSource = self.preview_table.DefaultView

        # --- scope / options ---------------------------------------------
        self.ScopeSelected.Content = "Selected boards ({})".format(
            len(selected))
        self.ScopeAll.Content = "Whole project ({} boards)".format(
            len(everything))
        self.ScopeSelected.IsEnabled = bool(selected)
        if selected:
            self.ScopeSelected.IsChecked = True
        else:
            self.ScopeAll.IsChecked = True
            self.ScopeSelected.Content = "Selected boards (none selected)"

        names = load_saved_parameters()
        self.ParamDescription.Text = names["description"]
        self.ParamAfdd.Text = names["afdd"]
        self.ParamEls.Text = names["els"]

        # --- events --------------------------------------------------------
        for control in (self.ScopeSelected, self.ScopeAll):
            control.Checked += self.on_option_changed
        for control in (self.OverwriteCheck,):
            control.Checked += self.on_option_changed
            control.Unchecked += self.on_option_changed
        for control in (self.ChangesOnly, self.HideSkipped):
            control.Checked += self.on_filter_changed
            control.Unchecked += self.on_filter_changed
        self.SearchBox.TextChanged += self.on_filter_changed
        for control in (self.ParamDescription, self.ParamAfdd, self.ParamEls):
            control.LostFocus += self.on_option_changed
        self.AddTypeButton.Click += self.on_add_type
        self.RemoveTypeButton.Click += self.on_remove_type
        self.ResetTypesButton.Click += self.on_reset_types
        self.RefreshButton.Click += self.on_option_changed
        self.ApplyButton.Click += self.on_apply
        self.CancelButton.Click += self.on_cancel

        self.refresh()

    # ----------------------------------------------------------------------
    def fill_types(self, types):
        self.types_table.Rows.Clear()
        for include, code, description, afdd, els in types:
            row = self.types_table.NewRow()
            row["Include"] = include
            row["Code"] = code
            row["Description"] = description
            row["AFDD"] = afdd if afdd in AFDD_OPTIONS else "Unchanged"
            row["ELS"] = els
            self.types_table.Rows.Add(row)

    def read_types(self):
        """-> (valid types, warnings)."""
        types, warnings, seen = [], [], set()
        for row in self.types_table.Rows:
            if row.RowState == System.Data.DataRowState.Deleted:
                continue

            def text(column):
                value = row[column]
                if is_null(value):
                    return ""
                return to_text(value).strip()
            code = text("Code").upper()
            include = row["Include"]
            include = False if is_null(include) else bool(include)
            if not code:
                if text("Description") or text("ELS"):
                    warnings.append("A row has no code - ignored.")
                continue
            if not re.match(r"^[A-Z0-9]+$", code):
                warnings.append("'{}': letters and digits only.".format(code))
                continue
            if code in seen:
                warnings.append("'{}' is listed twice - first row used."
                                .format(code))
                continue
            seen.add(code)
            afdd = text("AFDD") or "Unchanged"
            types.append(dict(include=include, code=code,
                              description=text("Description"),
                              afdd=afdd if afdd in AFDD_OPTIONS
                              else "Unchanged",
                              els=text("ELS")))
        return types, warnings

    def parameter_names(self):
        names = dict(DEFAULT_PARAMETERS)
        for key, box in (("description", self.ParamDescription),
                         ("afdd", self.ParamAfdd), ("els", self.ParamEls)):
            if box.Text.strip():
                names[key] = box.Text.strip()
        return names

    def boards(self):
        if self.ScopeSelected.IsChecked and self.selected:
            return self.selected
        return self.everything

    # ----------------------------------------------------------------------
    def schedule_refresh(self):
        if self._refresh_pending:
            return
        self._refresh_pending = True
        self.Dispatcher.BeginInvoke(DispatcherPriority.Background,
                                    Action(self.refresh))

    def refresh(self):
        self._refresh_pending = False
        types, warnings = self.read_types()
        self.TypesWarning.Text = " ".join(warnings)
        boards = self.boards()
        self.board_count = len(boards)
        self.rows, self.circuit_count = build_plan(
            boards, types, self.parameter_names(),
            bool(self.OverwriteCheck.IsChecked))

        self.preview_table.BeginLoadData()
        self.preview_table.Rows.Clear()
        for index, row in enumerate(self.rows):
            self.preview_table.Rows.Add(
                index, row.board or "-", row.board_type or "-", row.item,
                row.label or "-", row.old or ("" if row.status == "Skip"
                                              else "(empty)"),
                row.new_display if row.status != "Skip" else "",
                row.status, row.note)
        self.preview_table.EndLoadData()
        self.apply_filter()

        count = dict((status, 0) for status in ("Change", "OK", "Keep",
                                                "Skip"))
        for row in self.rows:
            count[row.status] += 1
        self.StatBoards.Text = str(self.board_count)
        self.StatCircuits.Text = str(self.circuit_count)
        self.StatChanges.Text = str(count["Change"])
        self.StatOk.Text = str(count["OK"])
        self.StatKeep.Text = str(count["Keep"])
        self.StatSkipped.Text = str(count["Skip"])
        self.ApplyButton.Content = (
            "Apply {} change{}".format(count["Change"],
                                       "" if count["Change"] == 1 else "s")
            if count["Change"] else "Nothing to apply")
        self.ApplyButton.IsEnabled = count["Change"] > 0
        self.FooterText.Text = (
            "One transaction - a single Undo (Ctrl+Z) reverts everything.")

    def apply_filter(self):
        filters = []
        search = self.SearchBox.Text.strip()
        if search:
            filters.append("PanelName LIKE '%{}%'".format(escape_like(search)))
        if self.ChangesOnly.IsChecked:
            filters.append("Status = 'Change'")
        elif self.HideSkipped.IsChecked:
            filters.append("Status <> 'Skip'")
        self.preview_table.DefaultView.RowFilter = " AND ".join(filters)

    # --- events ---------------------------------------------------------
    def on_types_changed(self, sender, args):
        self.schedule_refresh()

    def on_option_changed(self, sender, args):
        self.schedule_refresh()

    def on_filter_changed(self, sender, args):
        self.apply_filter()

    def on_add_type(self, sender, args):
        row = self.types_table.NewRow()
        row["Include"] = True
        row["Code"] = ""
        row["Description"] = ""
        row["AFDD"] = "Unchanged"
        row["ELS"] = ""
        self.types_table.Rows.Add(row)
        self.TypesGrid.ScrollIntoView(self.TypesGrid.Items[
            self.TypesGrid.Items.Count - 1])

    def on_remove_type(self, sender, args):
        view = self.TypesGrid.SelectedItem
        if view is None:
            return
        self.TypesGrid.CommitEdit()
        view.Row.Delete()
        self.types_table.AcceptChanges()

    def on_reset_types(self, sender, args):
        self.fill_types(DEFAULT_TYPES)
        self.schedule_refresh()

    def on_apply(self, sender, args):
        self.TypesGrid.CommitEdit()
        self.refresh()
        if not any(row.status == "Change" for row in self.rows):
            return
        types, _ = self.read_types()
        config.board_types = json.dumps(
            [[t["include"], t["code"], t["description"], t["afdd"], t["els"]]
             for t in types])
        config.parameters = json.dumps(self.parameter_names())
        script.save_config()
        self.apply = True
        self.Close()

    def on_cancel(self, sender, args):
        self.Close()


# =============================================================================
# Run
# =============================================================================
everything = all_boards()
if not everything:
    forms.alert("No electrical equipment (distribution boards) found.",
                title=TITLE, exitscript=True)

window = UpdaterWindow(selected_boards(), everything)
window.ShowDialog()
if not window.apply:
    script.exit()

changes = [row for row in window.rows if row.status == "Change"]
updated, failed = [], []
transaction = DB.Transaction(doc, "Panel Schedule Updater")
transaction.Start()
try:
    for row in changes:
        try:
            if row.parameter.Set(row.new):
                updated.append(row)
            else:
                row.note = "Revit refused the value"
                failed.append(row)
        except Exception as error:
            row.note = str(error)
            failed.append(row)
    transaction.Commit()
except Exception as error:
    if transaction.GetStatus() == DB.TransactionStatus.Started:
        transaction.RollBack()
    forms.alert("Nothing was changed:\n{}".format(error),
                title=TITLE, warn_icon=True, exitscript=True)

# =============================================================================
# Report
# =============================================================================
output.print_md("## {}".format(TITLE))
output.print_md(
    "**{}** value(s) updated on {} board(s) / {} circuit(s) checked."
    .format(len(updated), window.board_count, window.circuit_count))
if updated:
    output.print_table(
        [[output.linkify(r.element.Id), r.board, r.board_type, r.item,
          r.label, r.old or "-", r.new_display] for r in updated],
        columns=["Element", "Panel Name", "Type", "Item", "Parameter",
                 "Old", "New"],
        title="Updated ({})".format(len(updated)))
if failed:
    output.print_table(
        [[output.linkify(r.element.Id), r.board, r.item, r.label, r.note]
         for r in failed],
        columns=["Element", "Panel Name", "Item", "Parameter", "Error"],
        title="Not updated ({})".format(len(failed)))
kept = [row for row in window.rows if row.status == "Keep"]
if kept:
    output.print_table(
        [[output.linkify(r.element.Id), r.board, r.item, r.label, r.old,
          r.new_display] for r in kept],
        columns=["Element", "Panel Name", "Item", "Parameter", "Kept",
                 "Would be"],
        title="Kept - already filled ({})".format(len(kept)))
skipped = [row for row in window.rows
           if row.status == "Skip" and row.board_type]
if skipped:
    output.print_table(
        [[output.linkify(r.element.Id), r.board, r.board_type, r.item,
          r.label or "-", r.note] for r in skipped],
        columns=["Element", "Panel Name", "Type", "Item", "Parameter",
                 "Skipped because"],
        title="Skipped ({})".format(len(skipped)))

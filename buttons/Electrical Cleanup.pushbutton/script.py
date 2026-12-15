# -*- coding: utf-8 -*-
__title__ = "Electrical\nCleanup"
__doc__ = (
    "Review and delete unwanted Load Classifications, Panel Schedules and "
    "Panel Schedule Templates. Every item shows where it is used; unused "
    "and orphaned items are highlighted. A dry-run check shows what each "
    "deletion would also remove before anything is changed."
)

# =============================================================================
# ELECTRICAL CLEANUP  -  Load Classifications & Panel Schedules
# -----------------------------------------------------------------------------
# What it does
#   One window with three tabs:
#     1. LOAD CLASSIFICATIONS   name, abbreviation, demand factor, and usage:
#          - circuits whose load includes the classification
#            (ElectricalSystem.LoadClassifications)
#          - elements / types / spaces with a parameter pointing at it
#          - Revit's own purge check (Revit 2024+, GetUnusedElements)
#     2. PANEL SCHEDULES        schedule name, panel, template, sheets.
#          - ORPHAN  = its panel no longer exists
#          - UNUSED  = not placed on any sheet
#     3. PANEL SCHEDULE TEMPLATES  type and how many schedules use it.
#
#   Rows are coloured: green = unused (safe candidate), amber = orphan,
#   white = in use, grey = protected (e.g. the active view).
#   Search, filter, tick boxes (or select rows and press SPACE), then:
#     - CHECK (dry run): each ticked item is deleted inside a transaction
#       group that is ALWAYS rolled back, so you see whether it can be
#       deleted and what else Revit would remove with it.
#     - DELETE: ticked items are deleted, one transaction each, grouped into
#       a single Undo (Ctrl+Z). Items Revit refuses are skipped and reported.
#
# MODIFIES THE MODEL only when you press Delete and confirm.
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")


def add_references(*names):
    """Load .NET assemblies that may or may not exist: type locations differ
    between .NET Framework 4.8 (Revit 2023-2024) and .NET 8 (Revit 2025+)."""
    for assembly in names:
        try:
            clr.AddReference(assembly)
        except Exception:
            pass


# DataTable: System.Data (.NET 4.8) / System.Data.Common (.NET 8)
add_references("System.Data", "System.Data.Common")
# HashSet: System.Core (.NET 4.8) / System.Collections (.NET 8)
add_references("System.Core", "System.Collections")

import System
from System.Data import DataTable
from System.Collections.Generic import List
try:
    from System.Collections.Generic import HashSet
except ImportError:
    HashSet = None      # only used for Revit's purge check (optional)
from System.Windows.Controls import DataGridEditingUnit
from System.Windows import Visibility
from System.Windows.Input import Key

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import (
    ElectricalLoadClassification, ElectricalSystem, PanelScheduleView,
    PanelScheduleTemplate, PanelScheduleSheetInstance
)
from pyrevit import forms, revit, script


doc = revit.doc
uidoc = revit.uidoc
TITLE = "Electrical Cleanup"

CANDIDATE_FLAGS = ("unused", "orphan")

# {load classification id value: {"circuits": [ElementId], "params":
#  [(ElementId, parameter name)]}} - filled by collect_load_classifications
LC_USAGE = {}


# =============================================================================
# Helpers
# =============================================================================
def element_id_value(element_id):
    """ElementId -> integer (Value on 2024+, IntegerValue on 2023)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def name_of(element):
    if element is None:
        return ""
    try:
        return element.Name or ""
    except Exception:
        try:
            return DB.Element.Name.GetValue(element) or ""
        except Exception:
            return ""


def try_attr(obj, *names):
    """First readable attribute / zero-arg method among names, else None."""
    for attr in names:
        try:
            value = getattr(obj, attr)
        except Exception:
            continue
        if callable(value):
            try:
                value = value()
            except Exception:
                continue
        if value is not None:
            return value
    return None


def is_valid_id(element_id):
    return element_id is not None and element_id != DB.ElementId.InvalidElementId


def revit_unused_ids():
    """Ids Revit's Purge Unused would remove (Revit 2024+), else None."""
    if HashSet is None:
        return None
    try:
        unused = doc.GetUnusedElements(HashSet[DB.ElementId]())
    except Exception:
        return None
    return set(element_id_value(i) for i in unused)


def split_names(text):
    if not text:
        return []
    return [p.strip() for p in text.replace(",", ";").split(";") if p.strip()]


def family_type_label(element):
    """'Family : Type' for instances and types, else the element name."""
    try:
        if isinstance(element, DB.FamilyInstance):
            return "{} : {}".format(element.Symbol.Family.Name,
                                    name_of(element.Symbol))
        if isinstance(element, DB.FamilySymbol):
            return "{} : {}".format(element.Family.Name, name_of(element))
    except Exception:
        pass
    return name_of(element) or element.GetType().Name


def classify_element(element):
    """('model' | 'view' | 'type' | 'internal', label) for a dependent."""
    category = element.Category
    if category is None:
        # No category: hidden Revit records (load-summary rows, schedule
        # field data, ...). Never visible, never model geometry.
        return "internal", element.GetType().Name
    if isinstance(element, DB.ElementType):
        return "type", category.Name + " type"
    if (category.CategoryType == DB.CategoryType.Model
            and not element.ViewSpecific):
        return "model", category.Name
    return "view", category.Name


def dependents_of(element):
    """{id value: (kind, label)} of what Revit deletes along with element.
    Read BEFORE deleting, so the elements still exist (Revit 2018.1+)."""
    result = {}
    try:
        ids = element.GetDependentElements(None)
    except Exception:
        return result
    for element_id in ids:
        if element_id == element.Id:
            continue
        dependent = doc.GetElement(element_id)
        if dependent is not None:
            result[element_id_value(element_id)] = classify_element(dependent)
    return result


def summarize_dependents(info, deleted_ids=None):
    """Readable text of what goes with an item, model elements first."""
    if deleted_ids is not None:
        keys = [element_id_value(i) for i in deleted_ids]
        info = dict((k, info.get(k, ("internal", "record"))) for k in keys)
    if not info:
        return ""
    groups = {}
    for kind, label in info.values():
        groups[(kind, label)] = groups.get((kind, label), 0) + 1
    parts = []
    model = sum(n for (kind, _), n in groups.items() if kind == "model")
    if model:
        parts.append("{} MODEL ELEMENT(S): ".format(model) + ", ".join(
            "{} {}".format(n, lbl) for (kind, lbl), n in groups.items()
            if kind == "model"))
    for kind in ("view", "type"):
        for (k, lbl), n in groups.items():
            if k == kind:
                parts.append("{} {}".format(n, lbl))
    internal = sum(n for (kind, _), n in groups.items() if kind == "internal")
    if internal:
        parts.append("{} hidden internal record(s) - not model elements"
                     .format(internal))
    return "; ".join(parts)


def model_count(info):
    return sum(1 for kind, _ in info.values() if kind == "model")


def describe_elements(ids):
    """'2 Panel Schedule Graphics, 1 Views' for a list of ElementIds."""
    groups = {}
    for element_id in ids:
        element = doc.GetElement(element_id)
        if element is None:
            continue
        if element.Category is not None:
            label = element.Category.Name
        else:
            label = element.GetType().Name
            if label in ("Element",):
                continue
        groups[label] = groups.get(label, 0) + 1
    if not groups:
        return ""
    ordered = sorted(groups.items(), key=lambda kv: -kv[1])
    text = ", ".join("{} {}".format(n, lbl) for lbl, n in ordered[:4])
    if len(ordered) > 4:
        text += ", ..."
    return text


class QuietFailures(DB.IFailuresPreprocessor):
    """Drops warnings; rolls back (instead of showing a dialog) on errors."""

    def __init__(self):
        self.errors = []

    def PreprocessFailures(self, accessor):
        has_error = False
        for failure in accessor.GetFailureMessages():
            if failure.GetSeverity() == DB.FailureSeverity.Warning:
                accessor.DeleteWarning(failure)
            else:
                has_error = True
                try:
                    self.errors.append(failure.GetDescriptionText())
                except Exception:
                    self.errors.append("Revit error")
        if has_error:
            return DB.FailureProcessingResult.ProceedWithRollBack
        return DB.FailureProcessingResult.Continue


def delete_one(element_id, label):
    """Delete inside its own transaction. Returns (ok, message, other_ids)."""
    preprocessor = QuietFailures()
    transaction = DB.Transaction(doc, "Delete " + label)
    options = transaction.GetFailureHandlingOptions()
    options.SetFailuresPreprocessor(preprocessor)
    options.SetClearAfterRollback(True)
    transaction.SetFailureHandlingOptions(options)
    transaction.Start()
    try:
        deleted = list(doc.Delete(element_id))
    except Exception as error:
        if transaction.HasStarted() and not transaction.HasEnded():
            transaction.RollBack()
        return False, str(error).strip() or "Revit refused to delete it", []
    status = transaction.Commit()
    if status != DB.TransactionStatus.Committed:
        message = "; ".join(preprocessor.errors) or "Revit rolled it back"
        return False, message, []
    others = [i for i in deleted if i != element_id]
    return True, "", others


# =============================================================================
# Data collection
# =============================================================================
def new_table(extra_columns):
    table = DataTable()
    table.Columns.Add("Select", clr.GetClrType(System.Boolean))
    table.Columns.Add("Id", clr.GetClrType(System.Int64))
    for column in extra_columns:
        table.Columns.Add(column, clr.GetClrType(System.String))
    for column in ("Status", "Check", "Flag", "SearchText"):
        table.Columns.Add(column, clr.GetClrType(System.String))
    return table


def add_row(table, element, flag, status, values, search_extra=""):
    row = table.NewRow()
    row["Select"] = False
    row["Id"] = System.Int64(element_id_value(element.Id))
    for key, value in values.items():
        row[key] = value or ""
    row["Status"] = status
    row["Check"] = ""
    row["Flag"] = flag
    row["SearchText"] = " ".join(
        [v or "" for v in values.values()] + [status, search_extra]
    )
    table.Rows.Add(row)


def collect_load_classifications(unused_ids):
    columns = ["Name", "Abbreviation", "DemandFactor"]
    table = new_table(columns)
    elements = {}
    classifications = list(
        DB.FilteredElementCollector(doc).OfClass(ElectricalLoadClassification)
    )
    if not classifications:
        return table, elements

    by_id = dict((element_id_value(c.Id), c) for c in classifications)
    LC_USAGE.clear()
    for key in by_id:
        LC_USAGE[key] = {"circuits": [], "params": []}
    id_by_name = {}
    for key, lc in by_id.items():
        id_by_name.setdefault(name_of(lc).strip().lower(), key)

    # 1. Circuits: ElectricalSystem.LoadClassifications is "Lighting; Power"
    for system in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        text = try_attr(system, "LoadClassifications")
        seen = set()
        for part in split_names(text):
            key = id_by_name.get(part.lower())
            if key is not None and key not in seen:
                LC_USAGE[key]["circuits"].append(system.Id)
                seen.add(key)

    # 2. Any ElementId parameter pointing at a classification
    categories = List[DB.BuiltInCategory]()
    for name in ("OST_ElectricalEquipment", "OST_ElectricalFixtures",
                 "OST_LightingFixtures", "OST_LightingDevices",
                 "OST_MechanicalEquipment", "OST_DataDevices",
                 "OST_FireAlarmDevices", "OST_CommunicationDevices",
                 "OST_SecurityDevices", "OST_NurseCallDevices",
                 "OST_TelephoneDevices", "OST_PlumbingFixtures",
                 "OST_MEPSpaces", "OST_ElectricalCircuit"):
        category = getattr(DB.BuiltInCategory, name, None)
        if category is not None:
            categories.Add(category)
    collector = DB.FilteredElementCollector(doc).WherePasses(
        DB.ElementMulticategoryFilter(categories)
    )
    for element in collector:
        try:
            parameters = element.Parameters
        except Exception:
            continue
        for parameter in parameters:
            try:
                if parameter.StorageType != DB.StorageType.ElementId:
                    continue
                key = element_id_value(parameter.AsElementId())
            except Exception:
                continue
            if key in by_id:
                LC_USAGE[key]["params"].append(
                    (element.Id, parameter.Definition.Name))

    for key, lc in sorted(by_id.items(), key=lambda kv: name_of(kv[1]).lower()):
        abbreviation = try_attr(lc, "Abbreviation") or ""
        demand = ""
        demand_id = try_attr(lc, "DemandFactorId")
        if is_valid_id(demand_id):
            demand = name_of(doc.GetElement(demand_id))

        circuits = len(LC_USAGE[key]["circuits"])
        holders = len(set(element_id_value(i)
                          for i, _ in LC_USAGE[key]["params"]))
        usage = []
        if circuits:
            usage.append("{} circuit(s)".format(circuits))
        if holders:
            usage.append("{} element(s)/type(s)".format(holders))
        if usage:
            flag, status = "used", "In use: " + ", ".join(usage)
        elif unused_ids is not None and key not in unused_ids:
            # Revit's purge never lists load classifications, so this is
            # not proof of use: no circuit or element was found using it.
            flag, status = "unused", "No usage found (purge keeps it)"
        else:
            flag, status = "unused", "Unused"

        add_row(table, lc, flag, status, {
            "Name": name_of(lc), "Abbreviation": abbreviation,
            "DemandFactor": demand,
        })
        elements[key] = lc
    return table, elements


def panel_schedule_placements():
    """{schedule id value: ['E-601 - Panel Schedules', ...]}"""
    placements = {}
    for instance in DB.FilteredElementCollector(doc).OfClass(
            PanelScheduleSheetInstance):
        schedule_id = try_attr(instance, "ScheduleId", "GetScheduleId")
        if not is_valid_id(schedule_id):
            continue
        sheet = doc.GetElement(instance.OwnerViewId)
        if isinstance(sheet, DB.ViewSheet):
            label = "{} - {}".format(sheet.SheetNumber, sheet.Name)
        else:
            label = name_of(sheet) or "?"
        placements.setdefault(element_id_value(schedule_id), []).append(label)
    return placements


def collect_panel_schedules():
    table = new_table(["Name", "Panel", "Template", "Sheets"])
    elements = {}
    placements = panel_schedule_placements()
    active_id = element_id_value(uidoc.ActiveView.Id) if uidoc else None

    views = [v for v in DB.FilteredElementCollector(doc).OfClass(PanelScheduleView)
             if not v.IsTemplate]
    for view in sorted(views, key=lambda v: name_of(v).lower()):
        key = element_id_value(view.Id)
        panel = None
        panel_id = try_attr(view, "GetPanel")
        if is_valid_id(panel_id):
            panel = doc.GetElement(panel_id)
        template_name = ""
        template_id = try_attr(view, "GetTemplate")
        if is_valid_id(template_id):
            template_name = name_of(doc.GetElement(template_id))
        sheets = sorted(set(placements.get(key, [])))

        if key == active_id:
            flag, status = "protected", "Active view - switch view to delete"
        elif panel is None:
            flag, status = "orphan", "Orphan - panel deleted"
        elif not sheets:
            flag, status = "unused", "Not placed on any sheet"
        else:
            flag, status = "used", "On {} sheet(s)".format(len(sheets))

        add_row(table, view, flag, status, {
            "Name": name_of(view),
            "Panel": name_of(panel) if panel is not None else "(missing)",
            "Template": template_name,
            "Sheets": ", ".join(sheets),
        })
        elements[key] = view
    return table, elements


def collect_templates(unused_ids):
    table = new_table(["Name", "Type", "UsedBy"])
    elements = {}
    usage = {}
    for view in DB.FilteredElementCollector(doc).OfClass(PanelScheduleView):
        template_id = try_attr(view, "GetTemplate")
        if is_valid_id(template_id):
            k = element_id_value(template_id)
            usage[k] = usage.get(k, 0) + 1

    templates = list(DB.FilteredElementCollector(doc).OfClass(PanelScheduleTemplate))
    for template in sorted(templates, key=lambda t: name_of(t).lower()):
        key = element_id_value(template.Id)
        kind = try_attr(template, "GetPanelScheduleType")
        kind = str(kind) if kind is not None else ""
        count = usage.get(key, 0)
        is_default = False
        try:
            is_default = bool(template.IsDefault)
        except Exception:
            pass
        if count:
            flag, status = "used", "Used by {} schedule(s)".format(count)
        elif is_default:
            flag, status = "protected", "Default template for its type"
        elif unused_ids is not None and key not in unused_ids:
            flag, status = "unused", "No schedule uses it (purge keeps it)"
        else:
            flag, status = "unused", "Unused"
        add_row(table, template, flag, status, {
            "Name": name_of(template), "Type": kind,
            "UsedBy": str(count) if count else "",
        })
        elements[key] = template
    return table, elements


# =============================================================================
# Window
# =============================================================================
TAB_SPECS = [
    {
        "prefix": "lc",
        "title": "Load Classifications",
        "hint": "Usage = circuits carrying this load + elements, types and "
                "spaces referencing it. Revit 2024+ also adds its own purge "
                "check. Deleting an in-use classification is not advised.",
        "columns": [("Name", "Name", "2*"), ("Abbr.", "Abbreviation", "80"),
                    ("Demand Factor", "DemandFactor", "1.4*")],
    },
    {
        "prefix": "ps",
        "title": "Panel Schedules",
        "hint": "Orphan = the panel it was made for no longer exists. "
                "Not placed = not on any sheet. Deleting a schedule also "
                "removes it from sheets - use Check to see this first.",
        "columns": [("Schedule", "Name", "1.6*"), ("Panel", "Panel", "1.2*"),
                    ("Template", "Template", "1.2*"),
                    ("Sheets", "Sheets", "1.6*")],
    },
    {
        "prefix": "pt",
        "title": "Panel Schedule Templates",
        "hint": "Templates not used by any panel schedule are marked unused. "
                "Revit keeps the default template of each type.",
        "columns": [("Template", "Name", "2*"), ("Type", "Type", "1*"),
                    ("Schedules", "UsedBy", "80")],
    },
]

TAB_XAML = """
<TabItem x:Name="@P@_tab">
  <TabItem.Header>
    <TextBlock x:Name="@P@_header" Text="@TITLE@" Margin="6,2"/>
  </TabItem.Header>
  <Grid Margin="0,12,0,0">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>
    <TextBlock Grid.Row="0" Text="@HINT@" Foreground="#64748B"
               TextWrapping="Wrap" Margin="2,0,0,10"/>
    <DockPanel Grid.Row="1" Margin="0,0,0,10" LastChildFill="False">
      <TextBlock Text="Search" VerticalAlignment="Center" Margin="2,0,8,0"
                 Foreground="#334155" FontWeight="SemiBold"/>
      <TextBox x:Name="@P@_search" Width="240"/>
      <TextBlock Text="Show" VerticalAlignment="Center" Margin="16,0,8,0"
                 Foreground="#334155" FontWeight="SemiBold"/>
      <ComboBox x:Name="@P@_filter" Width="210" SelectedIndex="0">
        <ComboBoxItem Content="All items"/>
        <ComboBoxItem Content="Unused / orphan only"/>
        <ComboBoxItem Content="In use only"/>
        <ComboBoxItem Content="Ticked only"/>
      </ComboBox>
      <Button x:Name="@P@_none" Content="Untick all" DockPanel.Dock="Right"
              Style="{StaticResource Ghost}"/>
      <Button x:Name="@P@_shown" Content="Tick shown" DockPanel.Dock="Right"
              Style="{StaticResource Ghost}"/>
      <Button x:Name="@P@_unused" Content="Tick unused / orphan"
              DockPanel.Dock="Right" Style="{StaticResource Ghost}"/>
    </DockPanel>
    <DataGrid x:Name="@P@_grid" Grid.Row="2" Style="{StaticResource Grid}">
      <DataGrid.Columns>
        <DataGridTemplateColumn Width="40" CanUserSort="True"
                                SortMemberPath="Select">
          <DataGridTemplateColumn.CellTemplate>
            <DataTemplate>
              <CheckBox IsChecked="{Binding Select, Mode=TwoWay, UpdateSourceTrigger=PropertyChanged}"
                        HorizontalAlignment="Center" VerticalAlignment="Center"
                        Focusable="False"/>
            </DataTemplate>
          </DataGridTemplateColumn.CellTemplate>
        </DataGridTemplateColumn>
@COLUMNS@
        <DataGridTextColumn Header="Status" Binding="{Binding Status}"
                            Width="1.8*" IsReadOnly="True"/>
        <DataGridTextColumn Header="Check result" Binding="{Binding Check}"
                            Width="1.8*" IsReadOnly="True"/>
        <DataGridTextColumn Header="Id" Binding="{Binding Id}"
                            Width="80" IsReadOnly="True"/>
      </DataGrid.Columns>
    </DataGrid>
    <TextBlock x:Name="@P@_status" Grid.Row="3" Margin="2,8,0,0"
               Foreground="#475569"/>
  </Grid>
</TabItem>
"""

WINDOW_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Electrical Cleanup - Load Classifications &amp; Panel Schedules"
        Width="1180" Height="720" MinWidth="900" MinHeight="480"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B" UseLayoutRounding="True">
  <Window.Resources>
    <Style TargetType="TextBox">
      <Setter Property="Height" Value="30"/>
      <Setter Property="Padding" Value="8,0"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="30"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style x:Key="BaseButton" TargetType="Button">
      <Setter Property="Height" Value="32"/>
      <Setter Property="Padding" Value="16,0"/>
      <Setter Property="Margin" Value="8,0,0,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    BorderBrush="{TemplateBinding BorderBrush}"
                    BorderThickness="{TemplateBinding BorderThickness}"
                    CornerRadius="6" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Opacity" Value="0.85"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Opacity" Value="0.45"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Ghost" TargetType="Button" BasedOn="{StaticResource BaseButton}">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="Foreground" Value="#1E293B"/>
      <Setter Property="FontWeight" Value="Normal"/>
      <Setter Property="Height" Value="30"/>
      <Setter Property="Padding" Value="12,0"/>
    </Style>
    <Style x:Key="Primary" TargetType="Button" BasedOn="{StaticResource BaseButton}">
      <Setter Property="Background" Value="#2563EB"/>
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="BorderThickness" Value="0"/>
    </Style>
    <Style x:Key="Danger" TargetType="Button" BasedOn="{StaticResource BaseButton}">
      <Setter Property="Background" Value="#DC2626"/>
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="BorderThickness" Value="0"/>
    </Style>
    <Style x:Key="Grid" TargetType="DataGrid">
      <Setter Property="AutoGenerateColumns" Value="False"/>
      <Setter Property="CanUserAddRows" Value="False"/>
      <Setter Property="CanUserDeleteRows" Value="False"/>
      <Setter Property="CanUserResizeRows" Value="False"/>
      <Setter Property="SelectionMode" Value="Extended"/>
      <Setter Property="SelectionUnit" Value="FullRow"/>
      <Setter Property="HeadersVisibility" Value="Column"/>
      <Setter Property="GridLinesVisibility" Value="Horizontal"/>
      <Setter Property="HorizontalGridLinesBrush" Value="#E2E8F0"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="RowHeight" Value="28"/>
      <Setter Property="ColumnHeaderHeight" Value="32"/>
      <Setter Property="RowStyle">
        <Setter.Value>
          <Style TargetType="DataGridRow">
            <Style.Triggers>
              <DataTrigger Binding="{Binding Flag}" Value="unused">
                <Setter Property="Background" Value="#ECFDF5"/>
              </DataTrigger>
              <DataTrigger Binding="{Binding Flag}" Value="orphan">
                <Setter Property="Background" Value="#FFF7ED"/>
              </DataTrigger>
              <DataTrigger Binding="{Binding Flag}" Value="protected">
                <Setter Property="Background" Value="#F1F5F9"/>
                <Setter Property="Foreground" Value="#94A3B8"/>
              </DataTrigger>
              <Trigger Property="IsSelected" Value="True">
                <Setter Property="Background" Value="#DBEAFE"/>
                <Setter Property="Foreground" Value="#0F172A"/>
              </Trigger>
            </Style.Triggers>
          </Style>
        </Setter.Value>
      </Setter>
      <Setter Property="CellStyle">
        <Setter.Value>
          <Style TargetType="DataGridCell">
            <Setter Property="BorderThickness" Value="0"/>
            <Setter Property="Padding" Value="6,0"/>
            <Setter Property="VerticalContentAlignment" Value="Center"/>
            <Setter Property="Template">
              <Setter.Value>
                <ControlTemplate TargetType="DataGridCell">
                  <Border Padding="6,0" Background="Transparent">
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
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Chip" TargetType="Border">
      <Setter Property="CornerRadius" Value="4"/>
      <Setter Property="Width" Value="14"/>
      <Setter Property="Height" Value="14"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="Margin" Value="0,0,6,0"/>
    </Style>
  </Window.Resources>

  <Grid Margin="20,16,20,16">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <StackPanel Grid.Row="0" Margin="0,0,0,12">
      <TextBlock Text="Electrical Cleanup" FontSize="20" FontWeight="SemiBold"
                 Foreground="#0F172A"/>
      <TextBlock x:Name="subtitle" Foreground="#64748B" Margin="0,2,0,0"/>
    </StackPanel>

    <Border Grid.Row="1" Background="White" CornerRadius="10"
            BorderBrush="#E2E8F0" BorderThickness="1" Padding="14,10,14,12">
      <TabControl x:Name="tabs" BorderThickness="0" Background="Transparent">
@TABS@
      </TabControl>
    </Border>

    <DockPanel Grid.Row="2" Margin="0,14,0,0" LastChildFill="False">
      <StackPanel Orientation="Horizontal" VerticalAlignment="Center">
        <Border Style="{StaticResource Chip}" Background="#ECFDF5"/>
        <TextBlock Text="Unused" Margin="0,0,16,0"/>
        <Border Style="{StaticResource Chip}" Background="#FFF7ED"/>
        <TextBlock Text="Orphan (panel deleted)" Margin="0,0,16,0"/>
        <Border Style="{StaticResource Chip}" Background="White"/>
        <TextBlock Text="In use" Margin="0,0,16,0"/>
        <Border Style="{StaticResource Chip}" Background="#F1F5F9"/>
        <TextBlock Text="Protected" Margin="0,0,16,0"/>
        <TextBlock Text="Tip: select rows and press SPACE to tick / untick."
                   Foreground="#94A3B8"/>
      </StackPanel>
      <Button x:Name="close_btn" Content="Close" DockPanel.Dock="Right"
              Style="{StaticResource Ghost}" Height="32" IsCancel="True"/>
      <Button x:Name="delete_btn" Content="Delete ticked" DockPanel.Dock="Right"
              Style="{StaticResource Danger}"/>
      <Button x:Name="check_btn" Content="Check ticked (dry run)"
              DockPanel.Dock="Right" Style="{StaticResource Primary}"/>
      <Button x:Name="refresh_btn" Content="Refresh" DockPanel.Dock="Right"
              Style="{StaticResource Ghost}" Height="32"/>
      <Button x:Name="replace_btn" Content="Replace with..."
              DockPanel.Dock="Right" Style="{StaticResource Ghost}" Height="32"
              ToolTip="Move everything using the ticked / selected load classification to another one"/>
      <Button x:Name="whereused_btn" Content="Where used"
              DockPanel.Dock="Right" Style="{StaticResource Ghost}" Height="32"
              ToolTip="List the circuits and elements using the ticked / selected load classifications"/>
    </DockPanel>
  </Grid>
</Window>
"""


def xml_escape(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def build_xaml():
    tabs = []
    for spec in TAB_SPECS:
        columns = "\n".join(
            '        <DataGridTextColumn Header="{}" Binding="{{Binding {}}}" '
            'Width="{}" IsReadOnly="True"/>'.format(xml_escape(h), b, w)
            for h, b, w in spec["columns"]
        )
        tabs.append(
            TAB_XAML.replace("@P@", spec["prefix"])
            .replace("@TITLE@", xml_escape(spec["title"]))
            .replace("@HINT@", xml_escape(spec["hint"]))
            .replace("@COLUMNS@", columns)
        )
    return WINDOW_XAML.replace("@TABS@", "\n".join(tabs))


def like_escape(text):
    out = []
    for ch in text:
        if ch in "[]*%":
            out.append("[" + ch + "]")
        elif ch == "'":
            out.append("''")
        else:
            out.append(ch)
    return "".join(out)


class TabPage(object):
    """One tab: its DataTable, the Revit elements behind it, its controls."""

    def __init__(self, window, spec):
        self.window = window
        self.spec = spec
        self.prefix = spec["prefix"]
        self.table = None
        self.elements = {}
        find = window.FindName
        self.grid = find(self.prefix + "_grid")
        self.search = find(self.prefix + "_search")
        self.filter = find(self.prefix + "_filter")
        self.header = find(self.prefix + "_header")
        self.status = find(self.prefix + "_status")
        self.search.TextChanged += lambda s, e: self.apply_filter()
        self.filter.SelectionChanged += lambda s, e: self.apply_filter()
        find(self.prefix + "_shown").Click += lambda s, e: self.tick_shown(True)
        find(self.prefix + "_none").Click += lambda s, e: self.tick_all(False)
        find(self.prefix + "_unused").Click += lambda s, e: self.tick_unused()
        self.grid.PreviewKeyDown += self.on_key

    # --- data -------------------------------------------------------------
    def load(self, table, elements):
        self.table = table
        self.elements = elements
        self.table.ColumnChanged += self.on_column_changed
        self.grid.ItemsSource = self.table.DefaultView
        self.apply_filter()

    def commit(self):
        try:
            self.grid.CommitEdit(DataGridEditingUnit.Row, True)
        except Exception:
            pass
        if self.table is not None:
            for row_view in self.table.DefaultView:
                if row_view.IsEdit:
                    row_view.EndEdit()

    def rows(self):
        return list(self.table.Rows) if self.table is not None else []

    def ticked_rows(self):
        self.commit()
        return [r for r in self.rows() if bool(r["Select"])]

    def element_for(self, row):
        return self.elements.get(int(row["Id"]))

    # --- filtering & ticking ----------------------------------------------
    def apply_filter(self):
        if self.table is None:
            return
        self.commit()
        parts = []
        text = (self.search.Text or "").strip()
        if text:
            parts.append("SearchText LIKE '%{}%'".format(like_escape(text)))
        index = self.filter.SelectedIndex
        if index == 1:
            parts.append("Flag IN ('unused','orphan')")
        elif index == 2:
            parts.append("Flag = 'used'")
        elif index == 3:
            parts.append("Select = true")
        self.table.DefaultView.RowFilter = " AND ".join(parts)
        self.update_status()

    def tick_shown(self, value):
        self.commit()
        for row_view in list(self.table.DefaultView):
            if row_view.Row["Flag"] != "protected" or not value:
                row_view.Row["Select"] = value

    def tick_all(self, value):
        self.commit()
        for row in self.rows():
            row["Select"] = value

    def tick_unused(self):
        self.commit()
        for row_view in list(self.table.DefaultView):
            if row_view.Row["Flag"] in CANDIDATE_FLAGS:
                row_view.Row["Select"] = True

    def on_key(self, sender, args):
        if args.Key != Key.Space or self.grid.SelectedItems.Count == 0:
            return
        selected = [item.Row for item in self.grid.SelectedItems]
        new_value = not all(bool(r["Select"]) for r in selected)
        for row in selected:
            row["Select"] = new_value
        args.Handled = True

    def on_column_changed(self, sender, args):
        if args.Column.ColumnName == "Select":
            self.update_status()

    def update_status(self):
        if self.table is None:
            return
        rows = self.rows()
        total = len(rows)
        shown = self.table.DefaultView.Count
        ticked = sum(1 for r in rows if bool(r["Select"]))
        candidates = sum(1 for r in rows if r["Flag"] in CANDIDATE_FLAGS)
        self.status.Text = (
            "{} items  |  {} shown  |  {} unused / orphan  |  {} ticked"
            .format(total, shown, candidates, ticked)
        )
        self.header.Text = "{}  ({})".format(self.spec["title"], total)
        self.window.update_buttons()


class CleanupWindow(forms.WPFWindow):
    def __init__(self):
        forms.WPFWindow.__init__(self, build_xaml(), literal_string=True)
        self.pages = [TabPage(self, spec) for spec in TAB_SPECS]
        self.log = []          # (kind, name, id, result)
        self.FindName("subtitle").Text = (
            "Model: {}   -   tick items, Check them (dry run), then Delete. "
            "All deletions are one Undo.".format(doc.Title)
        )
        self.FindName("tabs").SelectionChanged += lambda s, e: self.update_buttons()
        self.FindName("check_btn").Click += self.on_check
        self.FindName("whereused_btn").Click += self.on_where_used
        self.FindName("replace_btn").Click += self.on_replace
        self.select_on_close = None
        self.FindName("delete_btn").Click += self.on_delete
        self.FindName("refresh_btn").Click += lambda s, e: self.reload()
        self.FindName("close_btn").Click += lambda s, e: self.Close()
        self.reload()

    def reload(self):
        unused = revit_unused_ids()
        tables = [collect_load_classifications(unused),
                  collect_panel_schedules(),
                  collect_templates(unused)]
        for page, (table, elements) in zip(self.pages, tables):
            page.load(table, elements)
        self.update_buttons()

    def current_page(self):
        index = self.FindName("tabs").SelectedIndex
        return self.pages[index if index >= 0 else 0]

    def update_buttons(self):
        pages = getattr(self, "pages", None)
        if not pages:
            return
        page = self.current_page()
        if page.table is None:
            return
        ticked = sum(1 for r in page.rows() if bool(r["Select"]))
        check, delete = self.FindName("check_btn"), self.FindName("delete_btn")
        check.IsEnabled = delete.IsEnabled = ticked > 0
        delete.Content = "Delete ticked ({})".format(ticked) if ticked else "Delete ticked"
        on_lc = page.prefix == "lc"
        for name in ("whereused_btn", "replace_btn"):
            self.FindName(name).Visibility = (
                Visibility.Visible if on_lc else Visibility.Collapsed)

    def target_rows(self, page):
        """Rows highlighted in the grid; if none, the ticked rows."""
        page.commit()
        selected = [item.Row for item in page.grid.SelectedItems]
        return selected or page.ticked_rows()

    # --- where used (load classifications) ----------------------------------
    def on_where_used(self, sender, args):
        page = self.pages[0]
        rows = self.target_rows(page)
        if not rows:
            forms.alert("Select or tick a load classification first.",
                        title=TITLE)
            return
        output = script.get_output()
        output.set_title("Electrical Cleanup - where used")
        selectable = []
        for row in rows:
            usage = LC_USAGE.get(int(row["Id"]), {"circuits": [], "params": []})
            output.print_md("## Load classification: **{}**".format(row["Name"]))
            if not usage["circuits"] and not usage["params"]:
                output.print_md("No circuit or element uses it - "
                                "safe to delete.")
                continue

            if usage["circuits"]:
                circuit_rows = []
                families = {}
                for system_id in usage["circuits"]:
                    system = doc.GetElement(system_id)
                    if system is None:
                        continue
                    devices = list(system.Elements) if system.Elements else []
                    for device in devices:
                        label = family_type_label(device)
                        families[label] = families.get(label, 0) + 1
                    circuit_rows.append([
                        try_attr(system, "PanelName") or "",
                        try_attr(system, "CircuitNumber") or "",
                        try_attr(system, "LoadName") or "",
                        try_attr(system, "LoadClassifications") or "",
                        str(len(devices)),
                        output.linkify(system_id),
                    ])
                    selectable.append(system_id)
                output.print_table(
                    table_data=sorted(circuit_rows),
                    title="Circuits carrying this load ({})"
                    .format(len(circuit_rows)),
                    columns=["Panel", "Circuit", "Load name",
                             "All classifications", "Devices", "Id"],
                )
                output.print_table(
                    table_data=sorted([[k, str(v)] for k, v in families.items()],
                                      key=lambda r: -int(r[1])),
                    title="Families connected to those circuits - the load "
                          "classification is set on the electrical connector "
                          "of one of these families",
                    columns=["Family : Type", "Instances"],
                )

            if usage["params"]:
                param_rows = []
                for element_id, parameter_name in usage["params"]:
                    element = doc.GetElement(element_id)
                    if element is None:
                        continue
                    is_type = isinstance(element, DB.ElementType)
                    param_rows.append([
                        element.Category.Name if element.Category else "",
                        family_type_label(element),
                        "Type" if is_type else "Instance",
                        parameter_name,
                        output.linkify(element_id),
                    ])
                    if not is_type:
                        selectable.append(element_id)
                output.print_table(
                    table_data=sorted(param_rows),
                    title="Elements / types with a parameter set to it ({})"
                    .format(len(param_rows)),
                    columns=["Category", "Family : Type", "Kind",
                             "Parameter", "Id"],
                )
        output.print_md(
            "---\n**How to free a load classification:**\n"
            "1. *Replace with...* in the tool moves every parameter above to "
            "another classification in one step.\n"
            "2. Classifications that come only from circuits are set on the "
            "electrical connector inside the family: Edit Family > select the "
            "connector > Load Classification > choose another > Load into "
            "Project (overwrite).\n"
            "3. Refresh the tool - when nothing uses it, delete it."
        )

        unique = []
        for element_id in selectable:
            if element_id not in unique:
                unique.append(element_id)
        if unique and forms.alert(
                "The report is in the pyRevit output window.\n\n"
                "Close this tool and select the {} circuit(s) / element(s) "
                "in Revit?".format(len(unique)),
                title=TITLE, yes=True, no=True):
            self.select_on_close = unique
            self.Close()

    # --- replace (load classifications) -------------------------------------
    def on_replace(self, sender, args):
        page = self.pages[0]
        rows = self.target_rows(page)
        if not rows:
            forms.alert("Select or tick the load classification(s) to "
                        "replace first.", title=TITLE)
            return
        source_ids = set(int(r["Id"]) for r in rows)
        choices = sorted(
            [name_of(e) for k, e in page.elements.items()
             if k not in source_ids],
            key=lambda n: n.lower())
        target_name = forms.SelectFromList.show(
            choices, multiselect=False, button_name="Replace",
            title="Replace '{}' with:".format(
                "', '".join(r["Name"] for r in rows)),
        )
        if not target_name:
            return
        target = [e for k, e in page.elements.items()
                  if k not in source_ids and name_of(e) == target_name][0]

        changed, read_only, failed = 0, 0, []
        transaction = DB.Transaction(doc, "Replace load classification")
        options = transaction.GetFailureHandlingOptions()
        preprocessor = QuietFailures()
        options.SetFailuresPreprocessor(preprocessor)
        transaction.SetFailureHandlingOptions(options)
        transaction.Start()
        done = set()
        for key in source_ids:
            for element_id, _ in LC_USAGE.get(key, {}).get("params", []):
                if element_id_value(element_id) in done:
                    continue
                done.add(element_id_value(element_id))
                element = doc.GetElement(element_id)
                if element is None:
                    continue
                for parameter in element.Parameters:
                    try:
                        if (parameter.StorageType != DB.StorageType.ElementId
                                or element_id_value(parameter.AsElementId())
                                not in source_ids):
                            continue
                        if parameter.IsReadOnly:
                            read_only += 1
                        elif parameter.Set(target.Id):
                            changed += 1
                        else:
                            read_only += 1
                    except Exception as error:
                        failed.append(str(error))
        status = transaction.Commit()
        if status != DB.TransactionStatus.Committed:
            forms.alert("Revit rolled the change back:\n" +
                        "\n".join(preprocessor.errors), title=TITLE)
            return

        self.log.append(("Load Classifications",
                         ", ".join(r["Name"] for r in rows), "",
                         "Replaced with {} on {} parameter(s)"
                         .format(target_name, changed)))
        self.reload()
        circuits_left = sum(len(LC_USAGE.get(k, {}).get("circuits", []))
                            for k in source_ids)
        message = ["Replaced with '{}' on {} parameter(s).".format(
            target_name, changed)]
        if read_only:
            message.append("{} read-only parameter(s) could not be changed."
                           .format(read_only))
        if failed:
            message.append("{} error(s): {}".format(len(failed), failed[0]))
        if circuits_left:
            message.append(
                "\n{} circuit(s) still carry it. That classification is set "
                "on the electrical connector inside the family - use 'Where "
                "used' to see which families, then edit the connector there."
                .format(circuits_left))
        forms.alert("\n".join(message), title=TITLE)

    # --- dry run ----------------------------------------------------------
    def on_check(self, sender, args):
        page = self.current_page()
        rows = page.ticked_rows()
        if not rows:
            return
        ok_count = 0
        results = []
        for row in rows:
            element = page.element_for(row)
            if element is None or not element.IsValidObject:
                results.append((row, False, "No longer exists", ([], {})))
                continue
            # Each item is deleted (and committed, so Revit's own checks run)
            # inside its own group, which is then ALWAYS rolled back.
            info = dependents_of(element)
            group = DB.TransactionGroup(doc, "Electrical Cleanup - dry run")
            group.Start()
            try:
                ok, message, others = delete_one(element.Id, row["Name"])
            finally:
                if group.HasStarted() and not group.HasEnded():
                    group.RollBack()
            results.append((row, ok, message, (others, info)))

        for row, ok, message, (others, info) in results:
            if ok:
                ok_count += 1
                extra = summarize_dependents(info, others)
                row["Check"] = ("OK - also removes: " + extra) if extra \
                    else "OK - deletes only itself"
            else:
                row["Check"] = "Cannot delete: " + message
        page.update_status()
        forms.alert(
            "Dry run finished - nothing was changed.\n\n"
            "{} of {} ticked item(s) can be deleted.\n"
            "See the 'Check result' column for details."
            .format(ok_count, len(rows)),
            title=TITLE,
        )

    # --- delete -----------------------------------------------------------
    def on_delete(self, sender, args):
        page = self.current_page()
        rows = page.ticked_rows()
        if not rows:
            return
        in_use = [r for r in rows if r["Flag"] == "used"]
        protected = [r for r in rows if r["Flag"] == "protected"]
        lines = ["Delete {} {}?".format(len(rows), page.spec["title"].lower()),
                 ""]
        lines += ["  - " + r["Name"] for r in rows[:15]]
        if len(rows) > 15:
            lines.append("  ... and {} more".format(len(rows) - 15))
        if in_use:
            lines += ["", "WARNING: {} of them are IN USE. Revit may remove "
                      "or reassign what depends on them.".format(len(in_use))]
        if protected:
            lines += ["", "{} protected item(s) will most likely be refused."
                      .format(len(protected))]
        # What Revit would delete along with each item, read beforehand
        infos = {}
        for row in rows:
            element = page.element_for(row)
            if element is not None and element.IsValidObject:
                infos[int(row["Id"])] = dependents_of(element)
        risky = [r for r in rows if model_count(infos.get(int(r["Id"]), {}))]
        if risky:
            lines += ["", "DANGER: {} item(s) would ALSO DELETE MODEL "
                      "ELEMENTS:".format(len(risky))]
            lines += ["  - {}: {}".format(
                r["Name"], summarize_dependents(infos[int(r["Id"])]))
                for r in risky[:8]]
        lines += ["", "You can undo this with a single Ctrl+Z."]
        if not forms.alert("\n".join(lines), title=TITLE, yes=True, no=True,
                           warn_icon=bool(in_use or risky)):
            return
        if risky and forms.alert(
                "Skip the {} item(s) that would delete model elements and "
                "delete only the rest?\n\nYes = skip them (recommended)\n"
                "No = delete them too, with their model elements"
                .format(len(risky)), title=TITLE, yes=True, no=True,
                warn_icon=True):
            risky_ids = set(int(r["Id"]) for r in risky)
            rows = [r for r in rows if int(r["Id"]) not in risky_ids]
            if not rows:
                return

        deleted, failed = [], []
        group = DB.TransactionGroup(doc, "Electrical Cleanup - delete {}"
                                    .format(page.spec["title"]))
        group.Start()
        try:
            for row in rows:
                element = page.element_for(row)
                name, id_value = row["Name"], int(row["Id"])
                if element is None or not element.IsValidObject:
                    deleted.append((name, id_value, "already removed"))
                    continue
                info = infos.get(id_value) or dependents_of(element)
                ok, message, others = delete_one(element.Id, name)
                if ok:
                    extra = summarize_dependents(info, others) \
                        if others else ""
                    deleted.append((name, id_value, extra))
                else:
                    failed.append((name, id_value, message))
            group.Assimilate()
        except Exception:
            if group.HasStarted() and not group.HasEnded():
                group.RollBack()
            raise

        kind = page.spec["title"]
        self.log += [(kind, n, i, "Deleted" + (" (+ " + x + ")" if x else ""))
                     for n, i, x in deleted]
        self.log += [(kind, n, i, "FAILED: " + m) for n, i, m in failed]

        self.reload()
        message = "Deleted: {}\nFailed: {}".format(len(deleted), len(failed))
        if failed:
            message += "\n\nNot deleted:\n" + "\n".join(
                "  - {}: {}".format(n, m) for n, _, m in failed[:10])
        forms.alert(message, title=TITLE)


# =============================================================================
# Run
# =============================================================================
if doc.IsFamilyDocument:
    forms.alert("Open a project (not a family) to use this tool.",
                title=TITLE, exitscript=True)

window = CleanupWindow()
window.show_dialog()

if window.select_on_close:
    uidoc.Selection.SetElementIds(List[DB.ElementId](window.select_on_close))

if window.log:
    output = script.get_output()
    output.print_md("## Electrical Cleanup - report")
    output.print_table(
        table_data=[[k, n, str(i), r] for k, n, i, r in window.log],
        columns=["Category", "Name", "Id", "Result"],
    )

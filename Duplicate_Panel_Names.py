# -*- coding: utf-8 -*-
__title__ = "Duplicate Panel Names"
__doc__ = (
    "Find electrical panels that share the same Panel Name. Filter by "
    "scope, category, level, family and name, then review the duplicates "
    "in a report and in a dedicated 3D view where every duplicate group is "
    "isolated, coloured and boxed in for easy finding."
)

# =============================================================================
# DUPLICATE PANEL NAMES
# -----------------------------------------------------------------------------
# What it does
#   1. A dialog collects the search and filter options:
#        - parameter to compare (blank = built-in "Panel Name")
#        - categories (Electrical Equipment, Electrical Fixtures)
#        - scope (entire model / active view / current selection)
#        - levels and families to include (tick lists)
#        - name matching: ignore case, ignore leading / trailing spaces,
#          treat "DB-01", "DB 01", "DB_01" and "DB.01" as the same name,
#          skip empty names, "name contains" text
#        - skip elements in secondary design options / demolished elements
#   2. Elements are grouped by the (normalised) name; every group with two
#      or more elements is a duplicate.
#   3. You pick which duplicate groups to show (all are ticked by default).
#   4. REPORT: the pyRevit output window lists every group with a colour
#      swatch and clickable element ids (click = select + zoom in Revit).
#      Optionally the result is also exported to CSV.
#   5. 3D PREVIEW: a 3D view "Duplicate Panel Names - <user>" is created (or
#      reused). Each group gets its own solid colour, everything else is
#      either temporarily hidden (isolate) or shown halftone, a section box
#      is fitted around the duplicates, the view is opened, zoomed and the
#      elements are selected.
#
# MODIFIES THE MODEL ONLY BY creating / updating that one 3D view (graphic
# overrides, temporary isolate, section box). No element parameter is ever
# changed. Elements in linked models are not searched.
#
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
#   - Element ids are read through element_id_value(): ElementId.IntegerValue
#     was removed in Revit 2026 (ElementId.Value exists from 2024).
# =============================================================================

import io
import re

from Autodesk.Revit import DB
from pyrevit import forms, revit, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
from System.Collections.Generic import List
from System.Windows import SystemParameters, Thickness
from System.Windows.Controls import CheckBox, TextBlock
from System.Windows.Media import Brushes

TITLE = "Duplicate Panel Names"
VIEW_NAME_PREFIX = "Duplicate Panel Names"
SECTION_BOX_PADDING_MM = 1000.0

CATEGORY_OPTIONS = [
    # (dialog checkbox name, built-in category, label)
    ("chkEquipment", DB.BuiltInCategory.OST_ElectricalEquipment,
     "Electrical Equipment"),
    ("chkFixtures", DB.BuiltInCategory.OST_ElectricalFixtures,
     "Electrical Fixtures"),
]

# Distinct, readable colours - one per duplicate group (cycled).
GROUP_COLOURS = [
    (230, 25, 75), (60, 180, 75), (0, 130, 200), (245, 130, 48),
    (145, 30, 180), (70, 200, 200), (240, 50, 230), (210, 180, 0),
    (0, 128, 128), (170, 110, 40), (128, 0, 0), (0, 0, 128),
    (128, 128, 0), (255, 105, 180), (100, 100, 255), (0, 200, 120),
]

DEFAULT_SETTINGS = {
    "parameter": "",
    "chkEquipment": "1",
    "chkFixtures": "0",
    "scope": "model",
    "contains": "",
    "chkIgnoreCase": "1",
    "chkTrim": "1",
    "chkSeparators": "0",
    "chkSkipEmpty": "1",
    "chkDesignOptions": "1",
    "chkDemolished": "1",
    "preview": "isolate",
    "chkColour": "1",
    "chkSectionBox": "1",
    "chkSelect": "1",
    "chkReport": "1",
    "chkCsv": "0",
}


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
    """CheckBox content as a TextBlock so underscores are shown literally
    (a plain string would turn the first '_' into an access key)."""
    block = TextBlock()
    block.Text = text
    return block


def builtin_parameter(name):
    return getattr(DB.BuiltInParameter, name, None)


# =============================================================================
# Settings (remembered between runs)
# =============================================================================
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


# =============================================================================
# Reading panel data
# =============================================================================
class PanelRecord(object):
    def __init__(self, element, category_label, level, family, type_name):
        self.element = element
        self.id = element.Id
        self.id_int = element_id_value(element.Id)
        self.category = category_label
        self.level = level
        self.family = family
        self.type_name = type_name
        self.raw_name = None        # value of the compared parameter
        self.key = None             # normalised grouping key


def read_name(element, parameter_name):
    """Text of the compared parameter, or None if the element has no such
    parameter (then it is not counted at all)."""
    parameter = None
    if parameter_name:
        parameter = element.LookupParameter(parameter_name)
        if parameter is None:
            element_type = element.Document.GetElement(element.GetTypeId())
            if element_type is not None:
                parameter = element_type.LookupParameter(parameter_name)
    else:
        parameter = element.get_Parameter(
            DB.BuiltInParameter.RBS_ELEC_PANEL_NAME
        )
        if parameter is None:
            parameter = element.LookupParameter("Panel Name")
    if parameter is None:
        return None
    if parameter.StorageType == DB.StorageType.String:
        value = parameter.AsString()
    else:
        value = parameter.AsValueString()
    return value if value is not None else ""


def level_name(doc, element):
    level_id = element.LevelId
    if level_id is None or level_id == DB.ElementId.InvalidElementId:
        for name in ("FAMILY_LEVEL_PARAM", "INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM",
                     "INSTANCE_REFERENCE_LEVEL_PARAM", "SCHEDULE_LEVEL_PARAM"):
            bip = builtin_parameter(name)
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
        DB.BuiltInParameter.SYMBOL_NAME_PARAM
    )
    type_name = parameter.AsString() if parameter is not None else ""
    return family, type_name or "(No type)"


def collect_records(doc):
    """Every instance of the supported categories (all scopes), read once."""
    records = []
    for checkbox_name, bic, label in CATEGORY_OPTIONS:
        collector = (DB.FilteredElementCollector(doc)
                     .OfCategory(bic)
                     .WhereElementIsNotElementType())
        for element in collector:
            family, type_name = family_and_type(doc, element)
            record = PanelRecord(element, label, level_name(doc, element),
                                 family, type_name)
            record.checkbox = checkbox_name
            records.append(record)
    return records


def is_secondary_design_option(element):
    try:
        option = element.DesignOption
    except Exception:
        return False
    return option is not None and not option.IsPrimary


def is_demolished(element):
    parameter = element.get_Parameter(
        DB.BuiltInParameter.PHASE_DEMOLISHED
    )
    if parameter is None:
        return False
    demolished_id = parameter.AsElementId()
    return (demolished_id is not None
            and demolished_id != DB.ElementId.InvalidElementId)


SEPARATORS = re.compile(r"[\s\-_\.]+", re.UNICODE)


def name_key(name, options):
    key = name
    if options["chkTrim"]:
        key = key.strip()
    if options["chkSeparators"]:
        key = SEPARATORS.sub("", key)
    if options["chkIgnoreCase"]:
        key = key.upper()
    return key


def find_duplicates(doc, uidoc, records, options):
    """Apply the dialog filters, return (groups, counted_records).
    groups = list of (display_name, [PanelRecord...]) sorted by name."""
    scope_ids = None
    if options["scope"] == "view":
        scope_ids = set(
            element_id_value(element_id) for element_id in
            DB.FilteredElementCollector(doc, doc.ActiveView.Id)
            .WhereElementIsNotElementType().ToElementIds()
        )
    elif options["scope"] == "selection":
        scope_ids = set(element_id_value(element_id) for element_id in
                        uidoc.Selection.GetElementIds())

    contains = options["contains"].strip()
    contains_key = name_key(contains, options) if contains else ""
    by_key = {}
    counted = 0
    for record in records:
        if not options[record.checkbox]:
            continue
        if scope_ids is not None and record.id_int not in scope_ids:
            continue
        if record.level not in options["levels"]:
            continue
        if record.family not in options["families"]:
            continue
        if options["chkDesignOptions"] and \
                is_secondary_design_option(record.element):
            continue
        if options["chkDemolished"] and is_demolished(record.element):
            continue
        raw = read_name(record.element, options["parameter"])
        if raw is None:
            continue
        key = name_key(raw, options)
        if options["chkSkipEmpty"] and not key.strip():
            continue
        if contains_key and contains_key not in key:
            continue
        record.raw_name = raw
        record.key = key
        counted += 1
        by_key.setdefault(key, []).append(record)

    groups = []
    for key, members in by_key.items():
        if len(members) < 2:
            continue
        members.sort(key=lambda r: (r.level, r.id_int))
        spellings = sorted(set(m.raw_name for m in members))
        display = " / ".join(spellings) if spellings != [""] else "(empty)"
        groups.append((display, members))
    groups.sort(key=lambda g: g[0].upper())
    return groups, counted


# =============================================================================
# Dialog
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Duplicate Panel Names" Width="820" SizeToContent="Height"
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
      <Setter Property="Margin" Value="0,0,0,10"/>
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
      <Setter Property="Margin" Value="0,3,0,3"/>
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
      <Setter Property="Height" Value="130"/>
    </Style>
  </Window.Resources>

  <DockPanel Margin="16">
    <!-- Buttons -->
    <Grid DockPanel.Dock="Bottom" Margin="0,4,0,0">
      <TextBlock x:Name="tbStatus" VerticalAlignment="Center"
                 Foreground="#64748B" TextWrapping="Wrap" Margin="0,0,220,0"/>
      <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
        <Button x:Name="btnCancel" Content="Cancel" Width="90" Height="32"
                Margin="0,0,8,0" IsCancel="True"/>
        <Button x:Name="btnFind" Content="Find duplicates" Width="130"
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

          <!-- Search -->
          <Border Grid.Column="0" Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Style="{StaticResource CardTitle}" Text="1  What to search"/>
              <TextBlock Style="{StaticResource Label}" Text="Parameter to compare" Margin="0,0,0,4"/>
              <TextBox x:Name="txtParameter"/>
              <TextBlock Style="{StaticResource Hint}"
                         Text="Leave blank for the built-in Panel Name, or type any text parameter name (e.g. Mark)."/>

              <TextBlock Style="{StaticResource Label}" Text="Categories"/>
              <CheckBox x:Name="chkEquipment" Content="Electrical Equipment"/>
              <CheckBox x:Name="chkFixtures" Content="Electrical Fixtures"/>

              <TextBlock Style="{StaticResource Label}" Text="Scope"/>
              <WrapPanel>
                <RadioButton x:Name="rbModel" GroupName="scope" Content="Entire model"/>
                <RadioButton x:Name="rbView" GroupName="scope" Content="Active view"/>
                <RadioButton x:Name="rbSelection" GroupName="scope" Content="Current selection"/>
              </WrapPanel>

              <TextBlock Style="{StaticResource Label}" Text="Name matching"/>
              <CheckBox x:Name="chkIgnoreCase" Content="Ignore upper / lower case (db-01 = DB-01)"/>
              <CheckBox x:Name="chkTrim" Content="Ignore leading / trailing spaces"/>
              <CheckBox x:Name="chkSeparators" Content="Ignore spaces, - _ . inside names (DB-01 = DB 01 = DB01)"/>
              <CheckBox x:Name="chkSkipEmpty" Content="Skip elements with an empty name"/>
              <CheckBox x:Name="chkDesignOptions" Content="Skip secondary design options"/>
              <CheckBox x:Name="chkDemolished" Content="Skip demolished elements"/>

              <TextBlock Style="{StaticResource Label}" Text="Name contains (optional)"/>
              <TextBox x:Name="txtContains"/>
            </StackPanel>
          </Border>

          <!-- Filters -->
          <Border Grid.Column="2" Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Style="{StaticResource CardTitle}" Text="2  Filter by level and family"/>
              <DockPanel Margin="0,0,0,4">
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
              <Border Style="{StaticResource TickList}" Height="170">
                <ScrollViewer VerticalScrollBarVisibility="Auto">
                  <StackPanel x:Name="spFamilies"/>
                </ScrollViewer>
              </Border>
              <TextBlock Style="{StaticResource Hint}"
                         Text="Numbers in brackets count all elements of the ticked categories in the model."/>
            </StackPanel>
          </Border>
        </Grid>

        <!-- Preview -->
        <Border Style="{StaticResource Card}">
          <StackPanel>
            <TextBlock Style="{StaticResource CardTitle}" Text="3  Show results"/>
            <WrapPanel>
              <RadioButton x:Name="rbIsolate" GroupName="preview" Content="3D view: isolate duplicates (hide everything else)"/>
              <RadioButton x:Name="rbHalftone" GroupName="preview" Content="3D view: show everything else halftone"/>
              <RadioButton x:Name="rbNoView" GroupName="preview" Content="No 3D view"/>
            </WrapPanel>
            <WrapPanel Margin="0,4,0,0">
              <CheckBox x:Name="chkColour" Content="Colour each group" Margin="0,3,18,3"/>
              <CheckBox x:Name="chkSectionBox" Content="Section box around duplicates" Margin="0,3,18,3"/>
              <CheckBox x:Name="chkSelect" Content="Select the elements" Margin="0,3,18,3"/>
              <CheckBox x:Name="chkReport" Content="Report in output window" Margin="0,3,18,3"/>
              <CheckBox x:Name="chkCsv" Content="Export CSV" Margin="0,3,18,3"/>
            </WrapPanel>
          </StackPanel>
        </Border>
      </StackPanel>
    </ScrollViewer>
  </DockPanel>
</Window>
"""

TOGGLES = ["chkEquipment", "chkFixtures", "chkIgnoreCase", "chkTrim",
           "chkSeparators", "chkSkipEmpty", "chkDesignOptions",
           "chkDemolished", "chkColour", "chkSectionBox", "chkSelect",
           "chkReport", "chkCsv"]


class DuplicateForm(forms.WPFWindow):
    def __init__(self, records, settings, has_selection, view_ok):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True)
        self.records = records
        self.values = None
        try:
            self.MaxHeight = SystemParameters.WorkArea.Height - 20
        except Exception:
            pass

        self.txtParameter.Text = settings["parameter"]
        self.txtContains.Text = settings["contains"]
        for name in TOGGLES:
            getattr(self, name).IsChecked = is_true(settings[name])

        self.rbView.IsEnabled = view_ok
        self.rbSelection.IsEnabled = has_selection
        scope = settings["scope"]
        if scope == "view" and view_ok:
            self.rbView.IsChecked = True
        elif scope == "selection" and has_selection:
            self.rbSelection.IsChecked = True
        else:
            self.rbModel.IsChecked = True
        if not has_selection:
            self.rbSelection.ToolTip = "Nothing is selected in Revit."

        preview = settings["preview"]
        {"halftone": self.rbHalftone,
         "none": self.rbNoView}.get(preview, self.rbIsolate).IsChecked = True

        self.level_boxes = self.fill_list(self.spLevels,
                                          [r.level for r in records])
        self.family_boxes = self.fill_list(self.spFamilies,
                                           [r.family for r in records])

        self.btnLevelsAll.Click += lambda s, e: self.tick(self.level_boxes, True)
        self.btnLevelsNone.Click += lambda s, e: self.tick(self.level_boxes, False)
        self.btnFamiliesAll.Click += lambda s, e: self.tick(self.family_boxes, True)
        self.btnFamiliesNone.Click += lambda s, e: self.tick(self.family_boxes, False)
        self.btnFind.Click += self.on_find
        self.btnCancel.Click += lambda s, e: self.Close()

        self.tbStatus.Text = "{} element(s) found in the supported categories.".format(
            len(records))

    @staticmethod
    def fill_list(panel, names):
        counts = {}
        for name in names:
            counts[name] = counts.get(name, 0) + 1
        boxes = []
        for name in sorted(counts, key=lambda n: n.upper()):
            box = CheckBox()
            box.Content = text_block("{}  ({})".format(name, counts[name]))
            box.Tag = name
            box.IsChecked = True
            box.Margin = Thickness(0, 2, 0, 2)
            panel.Children.Add(box)
            boxes.append(box)
        return boxes

    @staticmethod
    def tick(boxes, state):
        for box in boxes:
            box.IsChecked = state

    def on_find(self, sender, args):
        values = {}
        for name in TOGGLES:
            values[name] = bool(getattr(self, name).IsChecked)
        values["parameter"] = (self.txtParameter.Text or "").strip()
        values["contains"] = self.txtContains.Text or ""
        if self.rbView.IsChecked:
            values["scope"] = "view"
        elif self.rbSelection.IsChecked:
            values["scope"] = "selection"
        else:
            values["scope"] = "model"
        if self.rbHalftone.IsChecked:
            values["preview"] = "halftone"
        elif self.rbNoView.IsChecked:
            values["preview"] = "none"
        else:
            values["preview"] = "isolate"
        values["levels"] = set(b.Tag for b in self.level_boxes if b.IsChecked)
        values["families"] = set(b.Tag for b in self.family_boxes
                                 if b.IsChecked)

        problem = None
        if not (values["chkEquipment"] or values["chkFixtures"]):
            problem = "Tick at least one category."
        elif not values["levels"]:
            problem = "Tick at least one level."
        elif not values["families"]:
            problem = "Tick at least one family."
        if problem:
            self.tbStatus.Text = problem
            self.tbStatus.Foreground = Brushes.Firebrick
            return
        self.values = values
        self.Close()


# =============================================================================
# Group picker
# =============================================================================
class GroupItem(forms.TemplateListItem):
    @property
    def name(self):
        display, members = self.item
        levels = sorted(set(m.level for m in members))
        return u"{}    x{}    [{}]".format(display, len(members),
                                           u", ".join(levels))


# =============================================================================
# Report and CSV
# =============================================================================
def html_escape(text):
    return (u"{}".format(text).replace(u"&", u"&amp;")
            .replace(u"<", u"&lt;").replace(u">", u"&gt;"))


def colour_for(index):
    return GROUP_COLOURS[index % len(GROUP_COLOURS)]


def print_report(groups, counted, options):
    output = script.get_output()
    output.set_title(TITLE)
    parameter = options["parameter"] or "Panel Name"
    output.print_md("# Duplicate {} values".format(parameter))
    output.print_md(
        "**{}** element(s) checked, **{}** duplicate group(s), "
        "**{}** element(s) involved.".format(
            counted, len(groups), sum(len(m) for _, m in groups)))
    output.print_md("Click an element id to select and zoom to it in Revit.")

    for index, (display, members) in enumerate(groups):
        red, green, blue = colour_for(index)
        output.print_html(
            u'<div style="margin-top:14px;font-size:14px;font-weight:600">'
            u'<span style="display:inline-block;width:14px;height:14px;'
            u'margin-right:8px;vertical-align:middle;border-radius:3px;'
            u'background:rgb({},{},{})"></span>{}  &nbsp;({} elements) '
            u'&nbsp;{}</div>'.format(
                red, green, blue, html_escape(display), len(members),
                output.linkify([m.id for m in members], title="select all")))
        rows = []
        for member in members:
            rows.append([output.linkify(member.id), member.raw_name,
                         member.level, member.family, member.type_name,
                         member.category])
        output.print_table(rows, columns=["Element", "Name", "Level",
                                          "Family", "Type", "Category"])


def csv_cell(value):
    text = u"{}".format(value if value is not None else u"")
    if any(c in text for c in u',"\n\r'):
        text = u'"' + text.replace(u'"', u'""') + u'"'
    return text


def export_csv(groups):
    path = forms.save_file(file_ext="csv", default_name="Duplicate_Panel_Names")
    if not path:
        return None
    lines = [u"Group,Name,Element Id,Level,Family,Type,Category"]
    for display, members in groups:
        for member in members:
            lines.append(u",".join(csv_cell(v) for v in (
                display, member.raw_name, member.id_int, member.level,
                member.family, member.type_name, member.category)))
    with io.open(path, "w", encoding="utf-8-sig") as handle:
        handle.write(u"\n".join(lines) + u"\n")
    return path


# =============================================================================
# 3D preview
# =============================================================================
def solid_fill_pattern_id(doc):
    for pattern_element in DB.FilteredElementCollector(doc).OfClass(
            DB.FillPatternElement):
        pattern = pattern_element.GetFillPattern()
        if pattern.IsSolidFill:
            return pattern_element.Id
    return DB.ElementId.InvalidElementId


def preview_view_name(doc):
    try:
        user = doc.Application.Username
    except Exception:
        user = ""
    return "{} - {}".format(VIEW_NAME_PREFIX, user) if user else VIEW_NAME_PREFIX


def find_or_create_view(doc, name):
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


def reset_view(doc, view):
    """Undo everything an earlier run did to this view."""
    if view.ViewTemplateId != DB.ElementId.InvalidElementId:
        view.ViewTemplateId = DB.ElementId.InvalidElementId
    if view.IsTemporaryHideIsolateActive():
        view.DisableTemporaryViewMode(
            DB.TemporaryViewMode.TemporaryHideIsolate)
    view.IsSectionBoxActive = False
    doc.Regenerate()
    clean = DB.OverrideGraphicSettings()
    for element_id in DB.FilteredElementCollector(doc, view.Id) \
            .WhereElementIsNotElementType().ToElementIds():
        view.SetElementOverrides(element_id, clean)


def combined_box(elements, padding):
    low = high = None
    for element in elements:
        box = element.get_BoundingBox(None)
        if box is None:
            continue
        if low is None:
            low = [box.Min.X, box.Min.Y, box.Min.Z]
            high = [box.Max.X, box.Max.Y, box.Max.Z]
        else:
            low = [min(low[0], box.Min.X), min(low[1], box.Min.Y),
                   min(low[2], box.Min.Z)]
            high = [max(high[0], box.Max.X), max(high[1], box.Max.Y),
                    max(high[2], box.Max.Z)]
    if low is None:
        return None
    result = DB.BoundingBoxXYZ()
    result.Min = DB.XYZ(low[0] - padding, low[1] - padding, low[2] - padding)
    result.Max = DB.XYZ(high[0] + padding, high[1] + padding,
                        high[2] + padding)
    return result


def build_preview(doc, groups, options):
    """Create / update the 3D view. Returns the view."""
    all_members = [m for _, members in groups for m in members]
    all_ids = [m.id for m in all_members]
    solid_id = solid_fill_pattern_id(doc)

    with revit.Transaction("Duplicate Panel Names - 3D preview"):
        view = find_or_create_view(doc, preview_view_name(doc))
        reset_view(doc, view)

        try:
            view.DetailLevel = DB.ViewDetailLevel.Fine
            view.DisplayStyle = DB.DisplayStyle.ShadingWithEdges
        except Exception:
            pass
        for _, bic, _ in CATEGORY_OPTIONS:
            category = DB.Category.GetCategory(doc, bic)
            if category is not None and view.CanCategoryBeHidden(category.Id):
                view.SetCategoryHidden(category.Id, False)

        if options["chkColour"]:
            for index, (_, members) in enumerate(groups):
                red, green, blue = colour_for(index)
                colour = DB.Color(red, green, blue)
                settings = DB.OverrideGraphicSettings()
                settings.SetProjectionLineColor(colour)
                settings.SetProjectionLineWeight(6)
                settings.SetCutLineColor(colour)
                if solid_id != DB.ElementId.InvalidElementId:
                    settings.SetSurfaceForegroundPatternId(solid_id)
                    settings.SetSurfaceForegroundPatternColor(colour)
                    settings.SetCutForegroundPatternId(solid_id)
                    settings.SetCutForegroundPatternColor(colour)
                for member in members:
                    view.SetElementOverrides(member.id, settings)

        if options["preview"] == "isolate":
            view.IsolateElementsTemporary(id_list(all_ids))
        else:
            wanted = set(element_id_value(i) for i in all_ids)
            halftone = DB.OverrideGraphicSettings()
            halftone.SetHalftone(True)
            for element_id in DB.FilteredElementCollector(doc, view.Id) \
                    .WhereElementIsNotElementType().ToElementIds():
                if element_id_value(element_id) not in wanted:
                    view.SetElementOverrides(element_id, halftone)

        if options["chkSectionBox"]:
            box = combined_box([m.element for m in all_members],
                               mm_to_internal(SECTION_BOX_PADDING_MM))
            if box is not None:
                view.SetSectionBox(box)
                view.IsSectionBoxActive = True
    return view


def open_preview(uidoc, view, element_ids, select):
    uidoc.ActiveView = view
    if select:
        uidoc.Selection.SetElementIds(id_list(element_ids))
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

    records = collect_records(doc)
    if not records:
        forms.alert("No Electrical Equipment or Electrical Fixtures were "
                    "found in this model.", title=TITLE)
        return

    try:
        DB.FilteredElementCollector(doc, doc.ActiveView.Id)
        view_ok = True
    except Exception:
        view_ok = False
    has_selection = uidoc.Selection.GetElementIds().Count > 0

    settings, config = load_settings()
    while True:
        form = DuplicateForm(records, settings, has_selection, view_ok)
        form.show_dialog()
        options = form.values
        if options is None:
            return

        for key in DEFAULT_SETTINGS:
            value = options.get(key, settings[key])
            settings[key] = ("1" if value else "0") if isinstance(value, bool) \
                else value
        save_settings(config, settings)

        groups, counted = find_duplicates(doc, uidoc, records, options)
        if groups:
            break
        if not forms.alert(
                "No duplicate names were found among the {} element(s) "
                "that match the filters.\n\nChange the filters and search "
                "again?".format(counted),
                title=TITLE, yes=True, no=True):
            return

    items = [GroupItem(group, checked=True) for group in groups]
    chosen = forms.SelectFromList.show(
        items, multiselect=True, title="{} - {} duplicate group(s) found".format(
            TITLE, len(groups)),
        button_name="Show selected groups", width=700, height=600)
    if not chosen:
        return

    if options["chkReport"]:
        print_report(chosen, counted, options)

    if options["chkCsv"]:
        try:
            path = export_csv(chosen)
        except Exception as error:
            forms.alert("CSV export failed:\n{}".format(error), title=TITLE,
                        warn_icon=True)
        else:
            if path:
                print("CSV saved: {}".format(path))

    if options["preview"] == "none":
        if options["chkSelect"]:
            uidoc.Selection.SetElementIds(
                id_list([m.id for _, members in chosen for m in members]))
        return

    try:
        view = build_preview(doc, chosen, options)
    except Exception as error:
        forms.alert("The 3D preview could not be created:\n{}".format(error),
                    title=TITLE, warn_icon=True)
        return
    open_preview(uidoc, view,
                 [m.id for _, members in chosen for m in members],
                 options["chkSelect"])


main()

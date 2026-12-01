# -*- coding: utf-8 -*-
__title__ = "Uncircuited Fixtures"
__doc__ = (
    "Find fixtures and devices whose electrical connectors are not assigned "
    "to any circuit. Checkbox filters for categories, circuit types, levels, "
    "families and scope; results are listed in a report and shown coloured "
    "in a dedicated 3D view for easy finding."
)

# =============================================================================
# UNCIRCUITED FIXTURES
# -----------------------------------------------------------------------------
# What it does
#   1. A dialog with checkbox filters:
#        - scope (entire model / active view / current selection)
#        - connector types to check (Power, Data, Communication, Fire Alarm,
#          Telephone, Security, Nurse Call, Controls)
#        - include "partially circuited" elements (some connectors on a
#          circuit, others not)
#        - skip secondary design options / demolished elements / nested
#          shared sub-components
#        - tick lists for categories, levels and families
#   2. Every element of the ticked categories is checked connector by
#      connector. A connector counts as circuited when it belongs to an
#      electrical circuit (ElectricalSystem). Elements without a connector of
#      the ticked types are ignored (counted separately in the report).
#   3. REPORT: the pyRevit output window lists the elements per level with
#      clickable element ids (click = select + zoom in Revit). Optional CSV.
#   4. 3D PREVIEW: a 3D view "Uncircuited Fixtures - <user>" is created (or
#      reused). Not circuited = red, partially circuited = orange; everything
#      else is temporarily hidden (isolate) or halftone, a section box is
#      fitted around the results, the view is opened, zoomed and the elements
#      are selected.
#
# MODIFIES THE MODEL ONLY BY creating / updating that one 3D view. No
# element or circuit is changed. Elements in linked models are not checked.
#
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

import io

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import ElectricalSystem
from pyrevit import forms, revit, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
from System.Collections.Generic import List
from System.Windows import SystemParameters, Thickness
from System.Windows.Controls import CheckBox, TextBlock
from System.Windows.Media import Brushes

TITLE = "Uncircuited Fixtures"
VIEW_NAME_PREFIX = "Uncircuited Fixtures"
SECTION_BOX_PADDING_MM = 1000.0

# Categories offered in the dialog: (BuiltInCategory name, ticked by default).
# Names missing in a Revit version are skipped automatically.
CATEGORY_CHOICES = [
    ("OST_ElectricalFixtures", True),
    ("OST_LightingFixtures", True),
    ("OST_LightingDevices", True),
    ("OST_CommunicationDevices", False),
    ("OST_DataDevices", False),
    ("OST_FireAlarmDevices", False),
    ("OST_NurseCallDevices", False),
    ("OST_SecurityDevices", False),
    ("OST_TelephoneDevices", False),
    ("OST_AudioVisualDevices", False),
    ("OST_ElectricalEquipment", False),
    ("OST_MechanicalEquipment", False),
]

# Dialog checkbox -> ElectricalSystemType names it covers.
SYSTEM_GROUPS = [
    ("chkPower", "Power",
     ("PowerCircuit", "PowerBalanced", "PowerUnBalanced")),
    ("chkData", "Data", ("Data",)),
    ("chkCommunication", "Communication", ("Communication",)),
    ("chkFireAlarm", "Fire Alarm", ("FireAlarm",)),
    ("chkTelephone", "Telephone", ("Telephone",)),
    ("chkSecurity", "Security", ("Security",)),
    ("chkNurseCall", "Nurse Call", ("NurseCall",)),
    ("chkControls", "Controls", ("Controls",)),
]

STATUS_NONE = "Not circuited"
STATUS_PARTIAL = "Partially circuited"
STATUS_COLOURS = {
    STATUS_NONE: (220, 30, 30),
    STATUS_PARTIAL: (245, 140, 20),
}

TOGGLES = ["chkPower", "chkData", "chkCommunication", "chkFireAlarm",
           "chkTelephone", "chkSecurity", "chkNurseCall", "chkControls",
           "chkPartial", "chkDesignOptions", "chkDemolished", "chkNested",
           "chkColour", "chkSectionBox", "chkSelect", "chkReport", "chkCsv"]

DEFAULT_SETTINGS = {
    "scope": "model",
    "categories": "|".join(n for n, on in CATEGORY_CHOICES if on),
    "preview": "isolate",
    "chkPower": "1", "chkData": "0", "chkCommunication": "0",
    "chkFireAlarm": "0", "chkTelephone": "0", "chkSecurity": "0",
    "chkNurseCall": "0", "chkControls": "0",
    "chkPartial": "1", "chkDesignOptions": "1", "chkDemolished": "1",
    "chkNested": "0",
    "chkColour": "1", "chkSectionBox": "1", "chkSelect": "1",
    "chkReport": "1", "chkCsv": "0",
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
    """CheckBox content as a TextBlock so underscores are shown literally."""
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
# Reading elements and connectors
# =============================================================================
class FixtureRecord(object):
    def __init__(self, element, category, level, family, type_name):
        self.element = element
        self.id = element.Id
        self.id_int = element_id_value(element.Id)
        self.category = category
        self.level = level
        self.family = family
        self.type_name = type_name
        # [(system type name, circuited?)] for every electrical connector
        self.connectors = []
        self.status = None
        self.missing = ""           # unconnected connector types, for report
        self.circuits = ""          # circuits it is already on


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
        DB.BuiltInParameter.SYMBOL_NAME_PARAM
    )
    type_name = parameter.AsString() if parameter is not None else ""
    return family, type_name or "(No type)"


def element_systems(element):
    """Electrical circuits the element belongs to."""
    model = getattr(element, "MEPModel", None)
    if model is None:
        return []
    for method in ("GetElectricalSystems", "GetAssignedElectricalSystems"):
        try:
            systems = getattr(model, method)()
        except Exception:
            continue
        if systems is not None:
            return list(systems)
    return []


def connector_circuited(connector):
    try:
        for reference in connector.AllRefs:
            if isinstance(reference.Owner, ElectricalSystem):
                return True
    except Exception:
        pass
    return False


def read_connectors(element):
    """[(system type name, circuited?)] for the element's electrical
    connectors. A connector also counts as circuited when the element sits
    on a circuit of the same system type (covers families whose connector
    references are not exposed)."""
    model = getattr(element, "MEPModel", None)
    if model is None:
        return [], []
    manager = getattr(model, "ConnectorManager", None)
    if manager is None:
        return [], []
    systems = element_systems(element)
    system_types = set(str(s.SystemType) for s in systems)
    result = []
    for connector in manager.Connectors:
        try:
            if connector.Domain != DB.Domain.DomainElectrical:
                continue
            type_name = str(connector.ElectricalSystemType)
        except Exception:
            continue
        circuited = connector_circuited(connector) or type_name in system_types
        result.append((type_name, circuited))
    return result, systems


def circuit_label(system):
    parts = []
    try:
        if system.PanelName:
            parts.append(system.PanelName)
    except Exception:
        pass
    try:
        if system.CircuitNumber:
            parts.append(system.CircuitNumber)
    except Exception:
        pass
    return "/".join(parts) or "circuit {}".format(element_id_value(system.Id))


def category_choices(doc):
    """[(bic name, label, BuiltInCategory, default ticked)] that exist."""
    result = []
    for name, ticked in CATEGORY_CHOICES:
        bic = getattr(DB.BuiltInCategory, name, None)
        if bic is None:
            continue
        try:
            category = DB.Category.GetCategory(doc, bic)
        except Exception:
            category = None
        if category is None:
            continue
        result.append((name, category.Name, bic, ticked))
    return result


def collect_records(doc, categories):
    records = []
    for name, label, bic, _ in categories:
        for element in (DB.FilteredElementCollector(doc).OfCategory(bic)
                        .WhereElementIsNotElementType()):
            if not isinstance(element, DB.FamilyInstance):
                continue
            family, type_name = family_and_type(doc, element)
            record = FixtureRecord(element, label, level_name(doc, element),
                                   family, type_name)
            record.category_key = name
            records.append(record)
    return records


def is_secondary_design_option(element):
    try:
        option = element.DesignOption
    except Exception:
        return False
    return option is not None and not option.IsPrimary


def is_demolished(element):
    parameter = element.get_Parameter(DB.BuiltInParameter.PHASE_DEMOLISHED)
    if parameter is None:
        return False
    demolished_id = parameter.AsElementId()
    return (demolished_id is not None
            and demolished_id != DB.ElementId.InvalidElementId)


def find_uncircuited(doc, uidoc, records, options):
    """Return (results, stats). results = FixtureRecords to report."""
    scope_ids = None
    if options["scope"] == "view":
        scope_ids = set(
            element_id_value(element_id) for element_id in
            DB.FilteredElementCollector(doc, doc.ActiveView.Id)
            .WhereElementIsNotElementType().ToElementIds())
    elif options["scope"] == "selection":
        scope_ids = set(element_id_value(element_id) for element_id in
                        uidoc.Selection.GetElementIds())

    wanted_types = set()
    for checkbox, _, type_names in SYSTEM_GROUPS:
        if options[checkbox]:
            wanted_types.update(type_names)

    stats = {"checked": 0, "no_connector": 0, "circuited": 0,
             STATUS_NONE: 0, STATUS_PARTIAL: 0}
    results = []
    for record in records:
        if record.category_key not in options["categories"]:
            continue
        if scope_ids is not None and record.id_int not in scope_ids:
            continue
        if record.level not in options["levels"]:
            continue
        if record.family not in options["families"]:
            continue
        element = record.element
        if options["chkDesignOptions"] and is_secondary_design_option(element):
            continue
        if options["chkDemolished"] and is_demolished(element):
            continue
        if options["chkNested"] and element.SuperComponent is not None:
            continue

        connectors, systems = read_connectors(element)
        connectors = [c for c in connectors if c[0] in wanted_types]
        stats["checked"] += 1
        if not connectors:
            stats["no_connector"] += 1
            continue
        connected = [c for c in connectors if c[1]]
        if len(connected) == len(connectors):
            stats["circuited"] += 1
            continue
        status = STATUS_NONE if not connected else STATUS_PARTIAL
        stats[status] += 1
        if status == STATUS_PARTIAL and not options["chkPartial"]:
            continue
        record.connectors = connectors
        record.status = status
        record.missing = ", ".join(sorted(set(
            c[0] for c in connectors if not c[1])))
        record.circuits = ", ".join(sorted(set(
            circuit_label(s) for s in systems)))
        results.append(record)

    results.sort(key=lambda r: (r.level.upper(), r.category, r.family,
                                r.id_int))
    return results, stats


# =============================================================================
# Dialog
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Uncircuited Fixtures" Width="860" SizeToContent="Height"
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
      <Setter Property="Height" Value="120"/>
    </Style>
  </Window.Resources>

  <DockPanel Margin="16">
    <Grid DockPanel.Dock="Bottom" Margin="0,4,0,0">
      <TextBlock x:Name="tbStatus" VerticalAlignment="Center"
                 Foreground="#64748B" TextWrapping="Wrap" Margin="0,0,240,0"/>
      <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
        <Button x:Name="btnCancel" Content="Cancel" Width="90" Height="32"
                Margin="0,0,8,0" IsCancel="True"/>
        <Button x:Name="btnFind" Content="Find uncircuited" Width="140"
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

          <Border Grid.Column="0" Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Style="{StaticResource CardTitle}" Text="1  What to check"/>

              <TextBlock Style="{StaticResource Label}" Text="Scope" Margin="0,0,0,4"/>
              <WrapPanel>
                <RadioButton x:Name="rbModel" GroupName="scope" Content="Entire model"/>
                <RadioButton x:Name="rbView" GroupName="scope" Content="Active view"/>
                <RadioButton x:Name="rbSelection" GroupName="scope" Content="Current selection"/>
              </WrapPanel>

              <TextBlock Style="{StaticResource Label}" Text="Connector types that must be on a circuit"/>
              <UniformGrid Columns="2">
                <CheckBox x:Name="chkPower" Content="Power"/>
                <CheckBox x:Name="chkData" Content="Data"/>
                <CheckBox x:Name="chkCommunication" Content="Communication"/>
                <CheckBox x:Name="chkFireAlarm" Content="Fire Alarm"/>
                <CheckBox x:Name="chkTelephone" Content="Telephone"/>
                <CheckBox x:Name="chkSecurity" Content="Security"/>
                <CheckBox x:Name="chkNurseCall" Content="Nurse Call"/>
                <CheckBox x:Name="chkControls" Content="Controls"/>
              </UniformGrid>
              <TextBlock Style="{StaticResource Hint}"
                         Text="Elements with no connector of the ticked types are ignored."/>

              <TextBlock Style="{StaticResource Label}" Text="Options"/>
              <CheckBox x:Name="chkPartial" Content="Include partially circuited elements"/>
              <CheckBox x:Name="chkDesignOptions" Content="Skip secondary design options"/>
              <CheckBox x:Name="chkDemolished" Content="Skip demolished elements"/>
              <CheckBox x:Name="chkNested" Content="Skip nested shared sub-components"/>
            </StackPanel>
          </Border>

          <Border Grid.Column="2" Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Style="{StaticResource CardTitle}" Text="2  Filter fixtures"/>

              <DockPanel Margin="0,0,0,4">
                <StackPanel Orientation="Horizontal" DockPanel.Dock="Right">
                  <Button x:Name="btnCategoriesAll" Content="All" Style="{StaticResource Small}"/>
                  <Button x:Name="btnCategoriesNone" Content="None" Style="{StaticResource Small}"/>
                </StackPanel>
                <TextBlock Style="{StaticResource Label}" Text="Categories" Margin="0" VerticalAlignment="Center"/>
              </DockPanel>
              <Border Style="{StaticResource TickList}">
                <ScrollViewer VerticalScrollBarVisibility="Auto">
                  <StackPanel x:Name="spCategories"/>
                </ScrollViewer>
              </Border>

              <DockPanel Margin="0,10,0,4">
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
              <Border Style="{StaticResource TickList}" Height="150">
                <ScrollViewer VerticalScrollBarVisibility="Auto">
                  <StackPanel x:Name="spFamilies"/>
                </ScrollViewer>
              </Border>
              <TextBlock Style="{StaticResource Hint}"
                         Text="Numbers in brackets count all elements of the listed categories in the model."/>
            </StackPanel>
          </Border>
        </Grid>

        <Border Style="{StaticResource Card}">
          <StackPanel>
            <TextBlock Style="{StaticResource CardTitle}" Text="3  Show results"/>
            <WrapPanel>
              <RadioButton x:Name="rbIsolate" GroupName="preview" Content="3D view: isolate results (hide everything else)"/>
              <RadioButton x:Name="rbHalftone" GroupName="preview" Content="3D view: show everything else halftone"/>
              <RadioButton x:Name="rbNoView" GroupName="preview" Content="No 3D view"/>
            </WrapPanel>
            <WrapPanel Margin="0,4,0,0">
              <CheckBox x:Name="chkColour" Content="Colour (red = not circuited, orange = partial)"/>
              <CheckBox x:Name="chkSectionBox" Content="Section box around results"/>
              <CheckBox x:Name="chkSelect" Content="Select the elements"/>
              <CheckBox x:Name="chkReport" Content="Report in output window"/>
              <CheckBox x:Name="chkCsv" Content="Export CSV"/>
            </WrapPanel>
          </StackPanel>
        </Border>
      </StackPanel>
    </ScrollViewer>
  </DockPanel>
</Window>
"""


class UncircuitedForm(forms.WPFWindow):
    def __init__(self, records, categories, settings, has_selection,
                 view_ok):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True)
        self.values = None
        try:
            self.MaxHeight = SystemParameters.WorkArea.Height - 20
        except Exception:
            pass

        for name in TOGGLES:
            getattr(self, name).IsChecked = is_true(settings[name])

        self.rbView.IsEnabled = view_ok
        self.rbSelection.IsEnabled = has_selection
        if not has_selection:
            self.rbSelection.ToolTip = "Nothing is selected in Revit."
        scope = settings["scope"]
        if scope == "view" and view_ok:
            self.rbView.IsChecked = True
        elif scope == "selection" and has_selection:
            self.rbSelection.IsChecked = True
        else:
            self.rbModel.IsChecked = True
        {"halftone": self.rbHalftone,
         "none": self.rbNoView}.get(settings["preview"],
                                    self.rbIsolate).IsChecked = True

        # Categories: label (count), ticked as last time.
        counts = {}
        for record in records:
            counts[record.category_key] = counts.get(record.category_key, 0) + 1
        ticked = set(settings["categories"].split("|"))
        self.category_boxes = []
        for name, label, _, _ in categories:
            box = self.make_box(u"{}  ({})".format(label, counts.get(name, 0)),
                                name, name in ticked)
            self.spCategories.Children.Add(box)
            self.category_boxes.append(box)

        self.level_boxes = self.fill_list(self.spLevels,
                                          [r.level for r in records])
        self.family_boxes = self.fill_list(self.spFamilies,
                                           [r.family for r in records])

        for prefix, boxes in (("Categories", self.category_boxes),
                              ("Levels", self.level_boxes),
                              ("Families", self.family_boxes)):
            getattr(self, "btn" + prefix + "All").Click += \
                self.ticker(boxes, True)
            getattr(self, "btn" + prefix + "None").Click += \
                self.ticker(boxes, False)
        self.btnFind.Click += self.on_find
        self.btnCancel.Click += lambda s, e: self.Close()
        self.tbStatus.Text = u"{} element(s) found in the listed categories.".format(
            len(records))

    @staticmethod
    def make_box(text, tag, checked):
        box = CheckBox()
        box.Content = text_block(text)
        box.Tag = tag
        box.IsChecked = checked
        box.Margin = Thickness(0, 2, 0, 2)
        return box

    def fill_list(self, panel, names):
        counts = {}
        for name in names:
            counts[name] = counts.get(name, 0) + 1
        boxes = []
        for name in sorted(counts, key=lambda n: n.upper()):
            box = self.make_box(u"{}  ({})".format(name, counts[name]),
                                name, True)
            panel.Children.Add(box)
            boxes.append(box)
        return boxes

    @staticmethod
    def ticker(boxes, state):
        def handler(sender, args):
            for box in boxes:
                box.IsChecked = state
        return handler

    def on_find(self, sender, args):
        values = {}
        for name in TOGGLES:
            values[name] = bool(getattr(self, name).IsChecked)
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
        values["categories"] = set(b.Tag for b in self.category_boxes
                                   if b.IsChecked)
        values["levels"] = set(b.Tag for b in self.level_boxes if b.IsChecked)
        values["families"] = set(b.Tag for b in self.family_boxes
                                 if b.IsChecked)

        problem = None
        if not any(values[c] for c, _, _ in SYSTEM_GROUPS):
            problem = "Tick at least one connector type."
        elif not values["categories"]:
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
# Report and CSV
# =============================================================================
def print_report(results, stats):
    output = script.get_output()
    output.set_title(TITLE)
    output.print_md("# Uncircuited fixtures")
    output.print_md(
        "**{}** element(s) checked: **{}** not circuited, **{}** partially "
        "circuited, **{}** fully circuited, **{}** without a connector of "
        "the ticked types.".format(
            stats["checked"], stats[STATUS_NONE], stats[STATUS_PARTIAL],
            stats["circuited"], stats["no_connector"]))
    if not results:
        return
    output.print_md("{}  Click an element id to select and zoom to it.".format(
        output.linkify([r.id for r in results], title="Select all results")))

    by_category = {}
    for record in results:
        by_category[record.category] = by_category.get(record.category, 0) + 1
    output.print_table(sorted(by_category.items()),
                       columns=["Category", "Elements"],
                       title="Per category")

    levels = []
    for record in results:
        if record.level not in levels:
            levels.append(record.level)
    for level in levels:
        members = [r for r in results if r.level == level]
        output.print_html(
            u'<div style="margin-top:14px;font-size:14px;font-weight:600">'
            u'{}  &nbsp;({} elements) &nbsp;{}</div>'.format(
                html_escape(level), len(members),
                output.linkify([m.id for m in members], title="select level")))
        rows = []
        for member in members:
            red, green, blue = STATUS_COLOURS[member.status]
            status = (u'<span style="color:rgb({},{},{});font-weight:600">'
                      u'{}</span>'.format(red, green, blue, member.status))
            rows.append([output.linkify(member.id), status, member.category,
                         member.family, member.type_name, member.missing,
                         member.circuits or u"-"])
        output.print_table(rows, columns=[
            "Element", "Status", "Category", "Family", "Type",
            "Unconnected", "On circuit"])


def csv_cell(value):
    text = u"{}".format(value if value is not None else u"")
    if any(c in text for c in u',"\n\r'):
        text = u'"' + text.replace(u'"', u'""') + u'"'
    return text


def export_csv(results):
    path = forms.save_file(file_ext="csv", default_name="Uncircuited_Fixtures")
    if not path:
        return None
    lines = [u"Element Id,Status,Level,Category,Family,Type,"
             u"Unconnected,On circuit"]
    for r in results:
        lines.append(u",".join(csv_cell(v) for v in (
            r.id_int, r.status, r.level, r.category, r.family, r.type_name,
            r.missing, r.circuits)))
    with io.open(path, "w", encoding="utf-8-sig") as handle:
        handle.write(u"\n".join(lines) + u"\n")
    return path


# =============================================================================
# 3D preview
# =============================================================================
def solid_fill_pattern_id(doc):
    for pattern_element in DB.FilteredElementCollector(doc).OfClass(
            DB.FillPatternElement):
        if pattern_element.GetFillPattern().IsSolidFill:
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


def build_preview(doc, results, categories, options):
    all_ids = [r.id for r in results]
    solid_id = solid_fill_pattern_id(doc)

    with revit.Transaction("Uncircuited Fixtures - 3D preview"):
        view = find_or_create_view(doc, preview_view_name(doc))
        reset_view(doc, view)
        try:
            view.DetailLevel = DB.ViewDetailLevel.Fine
            view.DisplayStyle = DB.DisplayStyle.ShadingWithEdges
        except Exception:
            pass
        for name, _, bic, _ in categories:
            if name not in options["categories"]:
                continue
            category = DB.Category.GetCategory(doc, bic)
            if category is not None and view.CanCategoryBeHidden(category.Id):
                view.SetCategoryHidden(category.Id, False)

        if options["chkColour"]:
            for status, (red, green, blue) in STATUS_COLOURS.items():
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
                for record in results:
                    if record.status == status:
                        view.SetElementOverrides(record.id, settings)

        if options["preview"] == "isolate":
            view.IsolateElementsTemporary(id_list(all_ids))
        else:
            wanted = set(r.id_int for r in results)
            halftone = DB.OverrideGraphicSettings()
            halftone.SetHalftone(True)
            for element_id in DB.FilteredElementCollector(doc, view.Id) \
                    .WhereElementIsNotElementType().ToElementIds():
                if element_id_value(element_id) not in wanted:
                    view.SetElementOverrides(element_id, halftone)

        if options["chkSectionBox"]:
            box = combined_box([r.element for r in results],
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

    categories = category_choices(doc)
    records = collect_records(doc, categories)
    if not records:
        forms.alert("No fixtures or devices were found in this model.",
                    title=TITLE)
        return

    try:
        DB.FilteredElementCollector(doc, doc.ActiveView.Id)
        view_ok = True
    except Exception:
        view_ok = False
    has_selection = uidoc.Selection.GetElementIds().Count > 0

    settings, config = load_settings()
    while True:
        form = UncircuitedForm(records, categories, settings, has_selection,
                               view_ok)
        form.show_dialog()
        options = form.values
        if options is None:
            return

        for key in DEFAULT_SETTINGS:
            value = options.get(key, settings[key])
            if isinstance(value, bool):
                value = "1" if value else "0"
            elif isinstance(value, set):
                value = "|".join(sorted(value))
            settings[key] = value
        save_settings(config, settings)

        results, stats = find_uncircuited(doc, uidoc, records, options)
        if results:
            break
        if not forms.alert(
                "Every checked element is on a circuit.\n\n"
                "{} element(s) checked, {} fully circuited, {} without a "
                "connector of the ticked types.\n\nChange the filters and "
                "check again?".format(stats["checked"], stats["circuited"],
                                      stats["no_connector"]),
                title=TITLE, yes=True, no=True):
            return

    if options["chkReport"]:
        print_report(results, stats)

    if options["chkCsv"]:
        try:
            path = export_csv(results)
        except Exception as error:
            forms.alert("CSV export failed:\n{}".format(error), title=TITLE,
                        warn_icon=True)
        else:
            if path:
                print("CSV saved: {}".format(path))

    ids = [r.id for r in results]
    if options["preview"] == "none":
        if options["chkSelect"]:
            uidoc.Selection.SetElementIds(id_list(ids))
        return

    try:
        view = build_preview(doc, results, categories, options)
    except Exception as error:
        forms.alert("The 3D preview could not be created:\n{}".format(error),
                    title=TITLE, warn_icon=True)
        return
    open_preview(uidoc, view, ids, options["chkSelect"])


main()

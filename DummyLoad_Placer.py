# -*- coding: utf-8 -*-
__title__ = "Dummy Load Placer"
__doc__ = (
    "Place a dummy electrical load family at picked points, at the centre "
    "of selected rooms or MEP spaces, or on a grid inside a picked "
    "rectangle. Sets the mounting height, the load value, a running Mark "
    "number and Comments, and can circuit every load to a panel."
)

# =============================================================================
# DUMMY LOAD PLACER
# -----------------------------------------------------------------------------
# What it does
#   1. A dialog collects:
#        - the family type to place (Electrical Fixtures / Electrical
#          Equipment / Mechanical Equipment / Generic Models / Lighting
#          Devices; types whose name contains "load" or "dummy" are listed
#          first),
#        - the placement mode,
#        - the level and the offset from it (mm),
#        - the load value and the name of the instance parameter that holds
#          it (default "Apparent Load", in VA),
#        - a Mark prefix + start number (DL-001, DL-002 ...) and Comments,
#        - an optional panel to circuit every load to (one circuit each).
#   2. Placement modes
#        Pick points          - click as many points as you like, Esc ends.
#        Room centres         - the selected rooms (or pick them).
#        MEP space centres    - the selected spaces (or pick them).
#        Grid in a rectangle  - drag a box; loads are spaced X by Y mm.
#      Rooms and spaces place the load on THEIR OWN level; the other modes
#      use the level chosen in the dialog.
#   3. Everything is created in ONE transaction - a single Undo removes it.
#
# Face-hosted and wall/ceiling-hosted families are not listed: they need a
# host face. Use a non-hosted (level based or work-plane based) family.
#
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import ElectricalSystem, ElectricalSystemType
from Autodesk.Revit.DB.Structure import StructuralType
from Autodesk.Revit.Exceptions import OperationCanceledException
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType, PickBoxStyle
from pyrevit import forms, revit, script

import clr
clr.AddReference("System")
from System.Collections.Generic import List


doc = revit.doc
uidoc = revit.uidoc

TITLE = "Dummy Load Placer"
MAX_WITHOUT_ASKING = 300        # confirm before placing more than this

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

DEFAULT_SETTINGS = {
    "family_name": "",
    "mode": "0",
    "level_name": "",
    "offset_mm": "0",
    "load_param": "Apparent Load",
    "load_value": "1000",
    "mark_prefix": "DL-",
    "mark_start": "1",
    "comments": "Dummy load",
    "spacing_x": "3000",
    "spacing_y": "3000",
    "panel_name": "",
}
NO_PANEL = "<No circuit>"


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
            settings[key] = str(stored)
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
        mark = panel.get_Parameter(DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
        name = mark.AsString() if mark is not None else None
        named.append((name or u"{} [{}]".format(
            panel.Name, element_id_value(panel.Id)), panel))
    return sorted(named, key=lambda item: item[0].lower())


def default_level(levels):
    view_level = getattr(doc.ActiveView, "GenLevel", None)
    if view_level is not None:
        return view_level.Name
    return levels[0].Name if levels else ""


# =============================================================================
# Dialog
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Dummy Load Placer" Width="560" SizeToContent="Height"
        ResizeMode="NoResize" WindowStartupLocation="CenterScreen"
        ShowInTaskbar="False" Background="#F1F4F9"
        FontFamily="Segoe UI" FontSize="12" Foreground="#1E293B">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="16,14"/>
      <Setter Property="Margin" Value="0,0,0,12"/>
    </Style>
    <Style x:Key="Title" TargetType="TextBlock">
      <Setter Property="FontSize" Value="14"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Margin" Value="0,0,0,10"/>
    </Style>
    <Style x:Key="Label" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#334155"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Margin" Value="0,0,0,4"/>
    </Style>
    <Style x:Key="Hint" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
      <Setter Property="Margin" Value="0,4,0,0"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Height" Value="30"/>
      <Setter Property="Padding" Value="6,0"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="30"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
  </Window.Resources>
  <StackPanel Margin="16">
    <Border Style="{StaticResource Card}">
      <StackPanel>
        <TextBlock Style="{StaticResource Title}" Text="1  Family and placement"/>
        <TextBlock Style="{StaticResource Label}" Text="Family type"/>
        <ComboBox x:Name="cbFamily"/>
        <TextBlock Style="{StaticResource Label}" Text="Placement mode" Margin="0,10,0,4"/>
        <ComboBox x:Name="cbMode" SelectionChanged="mode_changed"/>
        <Grid Margin="0,10,0,0">
          <Grid.ColumnDefinitions>
            <ColumnDefinition Width="*"/>
            <ColumnDefinition Width="12"/>
            <ColumnDefinition Width="*"/>
          </Grid.ColumnDefinitions>
          <StackPanel Grid.Column="0">
            <TextBlock Style="{StaticResource Label}" Text="Level"/>
            <ComboBox x:Name="cbLevel"/>
          </StackPanel>
          <StackPanel Grid.Column="2">
            <TextBlock Style="{StaticResource Label}" Text="Offset from level (mm)"/>
            <TextBox x:Name="tbOffset"/>
          </StackPanel>
        </Grid>
        <TextBlock x:Name="txtLevelHint" Style="{StaticResource Hint}"
                   Text="Rooms and spaces use their own level; the offset still applies."/>
        <Grid x:Name="gridSpacing" Margin="0,10,0,0">
          <Grid.ColumnDefinitions>
            <ColumnDefinition Width="*"/>
            <ColumnDefinition Width="12"/>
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
        <TextBlock Style="{StaticResource Title}" Text="2  Load and data"/>
        <Grid>
          <Grid.ColumnDefinitions>
            <ColumnDefinition Width="*"/>
            <ColumnDefinition Width="12"/>
            <ColumnDefinition Width="*"/>
          </Grid.ColumnDefinitions>
          <StackPanel Grid.Column="0">
            <TextBlock Style="{StaticResource Label}" Text="Load parameter name"/>
            <TextBox x:Name="tbLoadParam"/>
          </StackPanel>
          <StackPanel Grid.Column="2">
            <TextBlock Style="{StaticResource Label}" Text="Load value (VA / W)"/>
            <TextBox x:Name="tbLoad"/>
          </StackPanel>
        </Grid>
        <TextBlock Style="{StaticResource Hint}"
                   Text="Leave the parameter name empty to keep the family's own load. Power values are entered in VA (apparent) or W (real)."/>
        <Grid Margin="0,10,0,0">
          <Grid.ColumnDefinitions>
            <ColumnDefinition Width="*"/>
            <ColumnDefinition Width="12"/>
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
        <TextBlock Style="{StaticResource Hint}" Text="Leave the prefix empty to leave Mark untouched."/>
        <TextBlock Style="{StaticResource Label}" Text="Comments" Margin="0,10,0,4"/>
        <TextBox x:Name="tbComments"/>
      </StackPanel>
    </Border>
    <Border Style="{StaticResource Card}">
      <StackPanel>
        <TextBlock Style="{StaticResource Title}" Text="3  Circuit (optional)"/>
        <TextBlock Style="{StaticResource Label}" Text="Panel"/>
        <ComboBox x:Name="cbPanel"/>
        <TextBlock Style="{StaticResource Hint}"
                   Text="Each load gets its own power circuit on this panel. The family needs a power connector that matches the panel's distribution system."/>
      </StackPanel>
    </Border>
    <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
      <Button x:Name="btnCancel" Content="Cancel" Width="100" Height="32"
              Margin="0,0,10,0" Click="cancel_clicked" IsCancel="True"/>
      <Button x:Name="btnPlace" Content="Place loads" Width="130" Height="32"
              Click="place_clicked" IsDefault="True"/>
    </StackPanel>
  </StackPanel>
</Window>
"""


class DummyLoadForm(forms.WPFWindow):
    def __init__(self, symbols, levels, panels, settings):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True)
        self.symbols = symbols
        self.levels = levels
        self.panels = panels
        self.values = None

        self.cbFamily.SelectedIndex = self._fill(
            self.cbFamily, [symbol_label(s) for s in symbols],
            settings["family_name"])
        for mode in MODES:
            self.cbMode.Items.Add(mode)
        try:
            self.cbMode.SelectedIndex = max(0, min(3, int(settings["mode"])))
        except ValueError:
            self.cbMode.SelectedIndex = 0
        self.cbLevel.SelectedIndex = self._fill(
            self.cbLevel, [level.Name for level in levels],
            settings["level_name"] or default_level(levels))
        self.cbPanel.SelectedIndex = self._fill(
            self.cbPanel, [NO_PANEL] + [name for name, _ in panels],
            settings["panel_name"])

        self.tbOffset.Text = settings["offset_mm"]
        self.tbSpacingX.Text = settings["spacing_x"]
        self.tbSpacingY.Text = settings["spacing_y"]
        self.tbLoadParam.Text = settings["load_param"]
        self.tbLoad.Text = settings["load_value"]
        self.tbMarkPrefix.Text = settings["mark_prefix"]
        self.tbMarkStart.Text = settings["mark_start"]
        self.tbComments.Text = settings["comments"]
        self.mode_changed(None, None)

    @staticmethod
    def _fill(combo, names, wanted):
        selected = 0
        for index, name in enumerate(names):
            combo.Items.Add(name)
            if name == wanted:
                selected = index
        return selected

    def mode_changed(self, sender, args):
        mode = self.cbMode.SelectedIndex
        from System.Windows import Visibility
        self.gridSpacing.Visibility = (
            Visibility.Visible if mode == MODE_GRID else Visibility.Collapsed)
        self.txtLevelHint.Visibility = (
            Visibility.Visible if mode in (MODE_ROOMS, MODE_SPACES)
            else Visibility.Collapsed)
        self.cbLevel.IsEnabled = mode not in (MODE_ROOMS, MODE_SPACES)

    def cancel_clicked(self, sender, args):
        self.Close()

    def place_clicked(self, sender, args):
        try:
            self.values = self._read()
        except ValueError as error:
            forms.alert(str(error), title=TITLE, warn_icon=True)
            return
        self.Close()

    def _read(self):
        if self.cbFamily.SelectedIndex < 0:
            raise ValueError("Choose a family type.")
        mode = self.cbMode.SelectedIndex
        values = {
            "symbol": self.symbols[self.cbFamily.SelectedIndex],
            "mode": mode,
            "level": (self.levels[self.cbLevel.SelectedIndex]
                      if self.cbLevel.SelectedIndex >= 0 else None),
            "offset_mm": parse_float(self.tbOffset.Text, "Offset",
                                     allow_negative=True),
            "load_param": self.tbLoadParam.Text.strip(),
            "load_value": None,
            "mark_prefix": self.tbMarkPrefix.Text.strip(),
            "mark_start": parse_int(self.tbMarkStart.Text, "Mark start number"),
            "comments": self.tbComments.Text.strip(),
            "panel": None,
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
        if mode in (MODE_POINTS, MODE_GRID) and values["level"] is None:
            raise ValueError("Choose a level.")
        if self.cbPanel.SelectedIndex > 0:
            values["panel"] = self.panels[self.cbPanel.SelectedIndex - 1][1]

        values["settings"] = {
            "family_name": self.cbFamily.SelectedItem,
            "mode": str(mode),
            "level_name": self.cbLevel.SelectedItem or "",
            "offset_mm": self.tbOffset.Text,
            "load_param": self.tbLoadParam.Text,
            "load_value": self.tbLoad.Text,
            "mark_prefix": self.tbMarkPrefix.Text,
            "mark_start": self.tbMarkStart.Text,
            "comments": self.tbComments.Text,
            "spacing_x": self.tbSpacingX.Text,
            "spacing_y": self.tbSpacingY.Text,
            "panel_name": self.cbPanel.SelectedItem or NO_PANEL,
        }
        return values


# =============================================================================
# Collecting placement points  ->  list of (XYZ, Level)
# =============================================================================
class CategoryFilter(ISelectionFilter):
    def __init__(self, category):
        self.category_id = element_id_value(DB.ElementId(category))

    def AllowElement(self, element):
        return (element.Category is not None and
                element_id_value(element.Category.Id) == self.category_id)

    def AllowReference(self, reference, point):
        return False


def ensure_work_plane(view, level):
    """PickPoint needs a work plane in the active view."""
    if view.SketchPlane is not None:
        return
    with revit.Transaction("Set work plane for dummy loads"):
        plane = DB.Plane.CreateByNormalAndOrigin(
            DB.XYZ.BasisZ, DB.XYZ(0, 0, level.Elevation))
        view.SketchPlane = DB.SketchPlane.Create(doc, plane)


def pick_points(level):
    view = doc.ActiveView
    if not isinstance(view, DB.ViewPlan):
        raise ValueError("Open a floor / ceiling plan to pick points.")
    ensure_work_plane(view, level)
    points = []
    while True:
        try:
            point = uidoc.Selection.PickPoint(
                "Pick dummy load location #{} (Esc to finish)".format(
                    len(points) + 1))
        except OperationCanceledException:
            break
        points.append((point, level))
    return points


def area_centres(category, label):
    selected = [doc.GetElement(i) for i in uidoc.Selection.GetElementIds()]
    category_id = element_id_value(DB.ElementId(category))
    elements = [e for e in selected if e is not None and e.Category is not None
                and element_id_value(e.Category.Id) == category_id]
    if not elements:
        try:
            references = uidoc.Selection.PickObjects(
                ObjectType.Element, CategoryFilter(category),
                "Select {} and press Finish".format(label))
        except OperationCanceledException:
            return []
        elements = [doc.GetElement(r) for r in references]

    points = []
    skipped = 0
    for element in elements:
        location = element.Location
        level = doc.GetElement(element.LevelId)
        if (getattr(element, "Area", 0) <= 0 or level is None or
                not isinstance(location, DB.LocationPoint)):
            skipped += 1        # unplaced / unbounded
            continue
        points.append((location.Point, level))
    if skipped:
        forms.alert("{} unplaced or unbounded {} skipped.".format(
            skipped, label), title=TITLE)
    return points


def grid_points(level, spacing_x_mm, spacing_y_mm):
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
    # Centre the grid in the rectangle.
    start_x = min_x + ((max_x - min_x) - (count_x - 1) * step_x) / 2.0
    start_y = min_y + ((max_y - min_y) - (count_y - 1) * step_y) / 2.0
    points = []
    for row in range(count_y):
        for column in range(count_x):
            points.append((DB.XYZ(start_x + column * step_x,
                                  start_y + row * step_y, 0.0), level))
    return points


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
    parameters are converted from VA / W; other numbers are set as typed."""
    parameter = instance.LookupParameter(name)
    if parameter is None:
        return "not found on the instance (is it a type parameter?)"
    if parameter.IsReadOnly:
        return "read-only (driven by a formula or the type)"
    if parameter.StorageType == DB.StorageType.Integer:
        parameter.Set(int(round(value)))
        return None
    if parameter.StorageType != DB.StorageType.Double:
        if parameter.StorageType == DB.StorageType.String:
            parameter.Set(str(value))
            return None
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


def create_circuit(instance, panel):
    ids = List[DB.ElementId]()
    ids.Add(instance.Id)
    system = ElectricalSystem.Create(doc, ids, ElectricalSystemType.PowerCircuit)
    if system is None:
        raise Exception("no power connector")
    system.SelectPanel(panel)
    return system


def place_loads(points, values):
    symbol = values["symbol"]
    offset = mm_to_internal(values["offset_mm"])
    report = {"placed": [], "offset": 0, "load": [], "circuit": [],
              "failed": [], "warnings": 0}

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
        for point, level in points:
            location = DB.XYZ(point.X, point.Y, level.Elevation)
            try:
                instance = doc.Create.NewFamilyInstance(
                    location, symbol, level, StructuralType.NonStructural)
            except Exception as error:
                report["failed"].append(str(error))
                continue
            report["placed"].append(instance)
            if offset and not set_offset(instance, offset):
                report["offset"] += 1
            if values["mark_prefix"]:
                set_text(instance, DB.BuiltInParameter.ALL_MODEL_MARK,
                         u"{}{:03d}".format(values["mark_prefix"], number))
                number += 1
            if values["comments"]:
                set_text(instance,
                         DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS,
                         values["comments"])
            if values["load_param"]:
                problem = set_load(instance, values["load_param"],
                                   values["load_value"])
                if problem:
                    report["load"].append(problem)

        if values["panel"] is not None and report["placed"]:
            doc.Regenerate()
            for instance in report["placed"]:
                try:
                    create_circuit(instance, values["panel"])
                except Exception as error:
                    report["circuit"].append(str(error))

        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    report["warnings"] = swallower.count
    return report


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
    settings, config = load_settings()

    form = DummyLoadForm(symbols, levels, all_panels(), settings)
    form.ShowDialog()
    values = form.values
    if values is None:
        return
    save_settings(config, values["settings"])

    mode = values["mode"]
    try:
        if mode == MODE_POINTS:
            points = pick_points(values["level"])
        elif mode == MODE_ROOMS:
            points = area_centres(DB.BuiltInCategory.OST_Rooms, "rooms")
        elif mode == MODE_SPACES:
            points = area_centres(DB.BuiltInCategory.OST_MEPSpaces, "spaces")
        else:
            points = grid_points(values["level"], values["spacing_x"],
                                 values["spacing_y"])
    except ValueError as error:
        forms.alert(str(error), title=TITLE, warn_icon=True)
        return

    if not points:
        return
    if len(points) > MAX_WITHOUT_ASKING and not forms.alert(
            "{} dummy loads will be placed. Continue?".format(len(points)),
            title=TITLE, yes=True, no=True):
        return

    report = place_loads(points, values)

    summary = ["Placed {} x {}".format(
        len(report["placed"]), symbol_label(values["symbol"]))]
    if values["mark_prefix"] and report["placed"]:
        summary.append("Marks {}{:03d} to {}{:03d}".format(
            values["mark_prefix"], values["mark_start"],
            values["mark_prefix"],
            values["mark_start"] + len(report["placed"]) - 1))
    if values["panel"] is not None:
        summary.append("Circuited to panel: {} of {}".format(
            len(report["placed"]) - len(report["circuit"]),
            len(report["placed"])))
    if report["failed"]:
        summary.append("")
        summary.append("{} could not be placed: {}".format(
            len(report["failed"]), report["failed"][0]))
    if report["offset"]:
        summary.append("")
        summary.append("{} load(s) have no writable offset parameter - they "
                       "sit on the level.".format(report["offset"]))
    if report["load"]:
        summary.append("")
        summary.append(u"Load parameter '{}' not set on {} load(s): {}".format(
            values["load_param"], len(report["load"]), report["load"][0]))
    if report["circuit"]:
        summary.append("")
        summary.append("{} circuit(s) failed: {}".format(
            len(report["circuit"]), report["circuit"][0]))
    if report["warnings"]:
        summary.append("")
        summary.append("{} Revit warning(s) dismissed.".format(
            report["warnings"]))
    forms.alert("\n".join(summary), title=TITLE)


main()

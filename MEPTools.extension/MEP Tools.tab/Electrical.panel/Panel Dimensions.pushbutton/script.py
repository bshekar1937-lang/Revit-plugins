# -*- coding: utf-8 -*-
__title__ = "Panel\nDimensions"
__doc__ = (
    "Measure the length, width and height of every electrical panel with "
    "its Panel Name - in the current model or in many models at once "
    "(opened in the background, never shown, closed without saving). "
    "Filter by category, family, panel name and level; review in a "
    "sortable table; export everything to one CSV."
)
# Runs with no model open too, so the batch mode can be used straight away.
__context__ = "zero-doc"

# =============================================================================
# PANEL DIMENSIONS
# -----------------------------------------------------------------------------
# What it does
#   1. SOURCE
#        - Current model: entire model / active view / current selection.
#        - Several models: add .rvt files or a whole folder (with
#          subfolders), filter the list by model name, tick the models to
#          read. Each model is opened in the BACKGROUND (no window, no
#          views), workshared models are DETACHED (the central file is never
#          touched or locked), the data is read and the model is closed
#          WITHOUT saving. Backup files (*.0001.rvt) are ignored.
#   2. FILTERS - categories, family / type contains, panel name contains,
#      level contains (several values separated by ;), only elements with a
#      Panel Name, skip nested sub-components, skip secondary design options.
#   3. MEASURING
#        - Geometry (default): the real 3D shape of the panel, measured in
#          the family's own axes, so rotated panels measure correctly:
#              Length = across the panel face (family X)
#              Width  = depth into the wall  (family Y)
#              Height = vertical             (family Z)
#        - Parameters first: read the family's size parameters (names are
#          editable), geometry for any that are missing.
#      Units: mm, cm, m, ft or in, with your choice of decimals.
#   4. RESULTS - a table with search, sort, summary cards, "Select in model"
#      (current model) and CSV export; optional size summary in the pyRevit
#      output window (how many panels of each size per family / type).
#
# READ-ONLY - no model is changed or saved.
#
# Revit versions: 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

import io
import os
import re
import traceback

from Autodesk.Revit import DB
from pyrevit import HOST_APP, forms, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
clr.AddReference("System.Data")
from System import Boolean, Double, Int64, String
from System.Collections.Generic import List
from System.Data import DataTable
from System.Windows import SystemParameters, Thickness, Visibility
from System.Windows.Controls import CheckBox, TextBlock
from System.Windows.Media import Brushes

TITLE = "Panel Dimensions"

CATEGORY_OPTIONS = [
    ("chkEquipment", DB.BuiltInCategory.OST_ElectricalEquipment,
     "Electrical Equipment"),
    ("chkFixtures", DB.BuiltInCategory.OST_ElectricalFixtures,
     "Electrical Fixtures"),
    ("chkMechanical", DB.BuiltInCategory.OST_MechanicalEquipment,
     "Mechanical Equipment"),
]

UNITS = [
    # label, factor from internal feet, default decimals
    ("mm", 304.8, 0),
    ("cm", 30.48, 1),
    ("m", 0.3048, 3),
    ("ft", 1.0, 2),
    ("in", 12.0, 1),
]

BACKUP_FILE = re.compile(r"\.\d{4}\.rvt$", re.IGNORECASE)

TOGGLES = ["chkEquipment", "chkFixtures", "chkMechanical", "chkOnlyNamed",
           "chkSkipNested", "chkDesignOptions", "chkSubfolders",
           "chkAllWorksets", "chkReport"]

DEFAULT_SETTINGS = {
    "source": "current",
    "scope": "model",
    "files": "",
    "modelFilter": "",
    "family": "",
    "panelName": "",
    "level": "",
    "method": "geometry",
    "paramLength": "Width;Panel Width;Length",
    "paramWidth": "Depth;Panel Depth",
    "paramHeight": "Height;Panel Height",
    "units": "mm",
    "decimals": "0",
    "chkEquipment": "1", "chkFixtures": "0", "chkMechanical": "0",
    "chkOnlyNamed": "0", "chkSkipNested": "1", "chkDesignOptions": "1",
    "chkSubfolders": "1", "chkAllWorksets": "1", "chkReport": "1",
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


def id_list(values):
    result = List[DB.ElementId]()
    for value in values:
        result.Add(value)
    return result


def is_true(value):
    return str(value) in ("1", "True", "true")


def text_block(text):
    block = TextBlock()
    block.Text = text
    return block


def split_terms(text):
    return [t.strip().upper() for t in (text or u"").split(u";") if t.strip()]


def matches_any(value, terms):
    """True when no terms are given or any term is contained in value."""
    if not terms:
        return True
    value = (value or u"").upper()
    return any(term in value for term in terms)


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
# Reading one element
# =============================================================================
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
        return u"(No level)"
    level = doc.GetElement(level_id)
    return level.Name if level is not None else u"(No level)"


def family_and_type(doc, element):
    element_type = doc.GetElement(element.GetTypeId())
    if element_type is None:
        return u"(No family)", u"(No type)"
    family = getattr(element_type, "FamilyName", None) or u"(System family)"
    parameter = element_type.get_Parameter(
        DB.BuiltInParameter.SYMBOL_NAME_PARAM)
    type_name = parameter.AsString() if parameter is not None else u""
    return family, type_name or u"(No type)"


def panel_name(element):
    parameter = element.get_Parameter(DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
    if parameter is None:
        parameter = element.LookupParameter("Panel Name")
    if parameter is None:
        return u""
    return (parameter.AsString() or u"").strip()


def is_secondary_design_option(element):
    try:
        option = element.DesignOption
    except Exception:
        return False
    return option is not None and not option.IsPrimary


GEOMETRY_OPTIONS = DB.Options()
GEOMETRY_OPTIONS.DetailLevel = DB.ViewDetailLevel.Fine
GEOMETRY_OPTIONS.IncludeNonVisibleObjects = False
GEOMETRY_OPTIONS.ComputeReferences = False


def collect_points(geometry, points):
    """All solid / mesh vertices of an element, in model coordinates."""
    if geometry is None:
        return
    for item in geometry:
        if isinstance(item, DB.Solid):
            if item.Faces.Size == 0:
                continue
            for edge in item.Edges:
                points.extend(edge.Tessellate())
        elif isinstance(item, DB.GeometryInstance):
            collect_points(item.GetInstanceGeometry(), points)
        elif isinstance(item, DB.Mesh):
            points.extend(item.Vertices)


def geometry_size(element):
    """(length, width, height) in feet along the family's own X / Y / Z,
    or None when the element has no 3D geometry."""
    points = []
    try:
        collect_points(element.get_Geometry(GEOMETRY_OPTIONS), points)
    except Exception:
        points = []
    if not points:
        return None
    try:
        to_local = element.GetTransform().Inverse
    except Exception:
        to_local = DB.Transform.Identity
    xs, ys, zs = [], [], []
    for point in points:
        local = to_local.OfPoint(point)
        xs.append(local.X)
        ys.append(local.Y)
        zs.append(local.Z)
    return (max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))


def box_size(element):
    box = element.get_BoundingBox(None)
    if box is None:
        return None
    return (box.Max.X - box.Min.X, box.Max.Y - box.Min.Y,
            box.Max.Z - box.Min.Z)


def length_parameter(element, names):
    """First length parameter found (instance, then type), in feet."""
    element_type = element.Document.GetElement(element.GetTypeId())
    for name in names:
        for owner in (element, element_type):
            if owner is None:
                continue
            parameter = owner.LookupParameter(name)
            if parameter is not None and parameter.HasValue and \
                    parameter.StorageType == DB.StorageType.Double:
                value = parameter.AsDouble()
                if value > 0:
                    return value
    return None


def measure(element, options):
    """Return ((length, width, height) in feet, source text)."""
    if options["method"] == "parameters":
        values = [length_parameter(element, options[key]) for key in
                  ("paramLength", "paramWidth", "paramHeight")]
        if all(v is not None for v in values):
            return tuple(values), u"Parameters"
        shape = geometry_size(element) or box_size(element)
        if shape is None:
            return None, u"No geometry"
        mixed = tuple(v if v is not None else s
                      for v, s in zip(values, shape))
        return mixed, (u"Parameters + geometry"
                       if any(v is not None for v in values) else u"Geometry")
    shape = geometry_size(element)
    if shape is not None:
        return shape, u"Geometry"
    shape = box_size(element)
    if shape is not None:
        return shape, u"Bounding box"
    return None, u"No geometry"


# =============================================================================
# Reading one model
# =============================================================================
class PanelRow(object):
    pass


def read_model(doc, model_name, options, scope_ids=None, is_current=False):
    """Measure every matching element of one document."""
    family_terms = split_terms(options["family"])
    name_terms = split_terms(options["panelName"])
    level_terms = split_terms(options["level"])
    rows = []
    for checkbox, bic, label in CATEGORY_OPTIONS:
        if not options[checkbox]:
            continue
        for element in (DB.FilteredElementCollector(doc).OfCategory(bic)
                        .WhereElementIsNotElementType()):
            if not isinstance(element, DB.FamilyInstance):
                continue
            element_id = element_id_value(element.Id)
            if scope_ids is not None and element_id not in scope_ids:
                continue
            if options["chkSkipNested"] and element.SuperComponent is not None:
                continue
            if options["chkDesignOptions"] and \
                    is_secondary_design_option(element):
                continue
            name = panel_name(element)
            if options["chkOnlyNamed"] and not name:
                continue
            if not matches_any(name, name_terms):
                continue
            family, type_name = family_and_type(doc, element)
            if not matches_any(u"{} {}".format(family, type_name),
                               family_terms):
                continue
            level = level_name(doc, element)
            if not matches_any(level, level_terms):
                continue

            size, source = measure(element, options)
            row = PanelRow()
            row.model = model_name
            row.panel_name = name
            row.category = label
            row.family = family
            row.type_name = type_name
            row.level = level
            row.size = size
            row.source = source
            row.id = element_id
            row.element_id = element.Id if is_current else None
            row.is_current = is_current
            rows.append(row)
    return rows


def model_name_of(path_or_doc):
    if isinstance(path_or_doc, DB.Document):
        return path_or_doc.Title
    return os.path.splitext(os.path.basename(path_or_doc))[0]


def suppress_dialog(sender, args):
    """Close pop-ups Revit may show while opening models in the
    background (missing links, upgrade notes...)."""
    try:
        args.OverrideResult(1)
    except Exception:
        pass


def delete_warnings(sender, args):
    try:
        accessor = args.GetFailuresAccessor()
        accessor.DeleteAllWarnings()
    except Exception:
        pass


def read_files(paths, options):
    """Open each model in the background, read it, close without saving.
    Returns (rows, report) - report = [(model, status)]."""
    app = HOST_APP.app
    uiapp = HOST_APP.uiapp
    try:
        app_version = int(app.VersionNumber)
    except Exception:
        app_version = None
    rows, report = [], []

    uiapp.DialogBoxShowing += suppress_dialog
    app.FailuresProcessing += delete_warnings
    try:
        with forms.ProgressBar(title="Reading models...", cancellable=True,
                               step=1) as progress:
            for index, path in enumerate(paths):
                if progress.cancelled:
                    report.append((model_name_of(path), u"Cancelled"))
                    continue
                name = model_name_of(path)
                progress.title = u"Reading {} ({} of {})".format(
                    name, index + 1, len(paths))
                progress.update_progress(index, len(paths))
                try:
                    found = read_one_file(app, app_version, path, name,
                                          options)
                    rows.extend(found)
                    report.append((name, u"{} panel(s)".format(len(found))))
                except Exception as error:
                    report.append((name, u"Not read: {}".format(error)))
            progress.update_progress(len(paths), len(paths))
    finally:
        uiapp.DialogBoxShowing -= suppress_dialog
        app.FailuresProcessing -= delete_warnings
    return rows, report


def read_one_file(app, app_version, path, name, options):
    if not os.path.isfile(path):
        raise Exception("file not found")

    # Already open in this Revit session? Read it without closing.
    for open_doc in app.Documents:
        try:
            if open_doc.PathName and os.path.normcase(
                    os.path.abspath(open_doc.PathName)) == \
                    os.path.normcase(os.path.abspath(path)):
                return read_model(open_doc, name, options)
        except Exception:
            continue

    info = DB.BasicFileInfo.Extract(path)
    try:
        file_version = int(info.Format)
    except Exception:
        file_version = None
    if app_version and file_version and file_version > app_version:
        raise Exception("saved in Revit {} - open it with that version"
                        .format(file_version))

    open_options = DB.OpenOptions()
    if info.IsWorkshared:
        open_options.DetachFromCentralOption = \
            DB.DetachFromCentralOption.DetachAndPreserveWorksets
        worksets = (DB.WorksetConfigurationOption.OpenAllWorksets
                    if options["chkAllWorksets"]
                    else DB.WorksetConfigurationOption.CloseAllWorksets)
        open_options.SetOpenWorksetsConfiguration(
            DB.WorksetConfiguration(worksets))
    model_path = DB.ModelPathUtils.ConvertUserVisiblePathToModelPath(path)
    doc = app.OpenDocumentFile(model_path, open_options)
    try:
        return read_model(doc, name, options)
    finally:
        doc.Close(False)


# =============================================================================
# Settings dialog
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Panel Dimensions" Width="900" SizeToContent="Height"
        ResizeMode="NoResize" WindowStartupLocation="CenterScreen"
        ShowInTaskbar="False" Background="#EEF2F7"
        FontFamily="Segoe UI" FontSize="12" Foreground="#1E293B"
        UseLayoutRounding="True">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="12"/>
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
      <Setter Property="Padding" Value="10,3"/>
      <Setter Property="Margin" Value="0,0,6,0"/>
      <Setter Property="Background" Value="#F1F5F9"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
    </Style>
  </Window.Resources>

  <DockPanel Margin="16">
    <Border DockPanel.Dock="Top" CornerRadius="12" Padding="20,14" Margin="0,0,0,12">
      <Border.Background>
        <LinearGradientBrush StartPoint="0,0" EndPoint="1,1">
          <GradientStop Color="#1E3A8A" Offset="0"/>
          <GradientStop Color="#2563EB" Offset="1"/>
        </LinearGradientBrush>
      </Border.Background>
      <StackPanel>
        <TextBlock Text="Panel Dimensions" Foreground="White" FontSize="18" FontWeight="SemiBold"/>
        <TextBlock Foreground="#DBEAFE" Margin="0,3,0,0" TextWrapping="Wrap"
                   Text="Length, width and height of every panel with its Panel Name - in this model or in many models at once. Nothing is changed or saved."/>
      </StackPanel>
    </Border>

    <Grid DockPanel.Dock="Bottom" Margin="0,4,0,0">
      <TextBlock x:Name="tbStatus" VerticalAlignment="Center" Foreground="#64748B"
                 TextWrapping="Wrap" Margin="0,0,230,0"/>
      <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
        <Button x:Name="btnCancel" Content="Cancel" Width="90" Height="32"
                Margin="0,0,8,0" IsCancel="True"/>
        <Button x:Name="btnRun" Content="Measure panels" Width="140" Height="32"
                IsDefault="True" Background="#2563EB" Foreground="White"
                BorderBrush="#1D4ED8" FontWeight="SemiBold"/>
      </StackPanel>
    </Grid>

    <ScrollViewer VerticalScrollBarVisibility="Auto">
      <Grid>
        <Grid.ColumnDefinitions>
          <ColumnDefinition Width="*"/>
          <ColumnDefinition Width="12"/>
          <ColumnDefinition Width="*"/>
        </Grid.ColumnDefinitions>

        <!-- Source -->
        <Border Grid.Column="0" Style="{StaticResource Card}">
          <StackPanel>
            <TextBlock Style="{StaticResource CardTitle}" Text="1  Models"/>
            <RadioButton x:Name="rbCurrent" GroupName="source" Content="Current model"/>
            <WrapPanel x:Name="wpScope" Margin="22,0,0,0">
              <RadioButton x:Name="rbModel" GroupName="scope" Content="Entire model"/>
              <RadioButton x:Name="rbView" GroupName="scope" Content="Active view"/>
              <RadioButton x:Name="rbSelection" GroupName="scope" Content="Selection"/>
            </WrapPanel>
            <RadioButton x:Name="rbBatch" GroupName="source" Margin="0,8,0,3"
                         Content="Several models (opened in the background)"/>
            <StackPanel x:Name="spBatch" Margin="22,4,0,0">
              <WrapPanel>
                <Button x:Name="btnAddFiles" Content="Add files..." Style="{StaticResource Small}"/>
                <Button x:Name="btnAddFolder" Content="Add folder..." Style="{StaticResource Small}"/>
                <Button x:Name="btnClearFiles" Content="Clear" Style="{StaticResource Small}"/>
                <CheckBox x:Name="chkSubfolders" Content="Include subfolders" VerticalAlignment="Center"/>
              </WrapPanel>
              <TextBlock Style="{StaticResource Label}" Text="Model name contains (; for several)"/>
              <TextBox x:Name="txtModelFilter"/>
              <DockPanel Margin="0,8,0,4">
                <StackPanel Orientation="Horizontal" DockPanel.Dock="Right">
                  <Button x:Name="btnFilesAll" Content="All" Style="{StaticResource Small}"/>
                  <Button x:Name="btnFilesNone" Content="None" Style="{StaticResource Small}" Margin="0"/>
                </StackPanel>
                <TextBlock x:Name="tbFileCount" Style="{StaticResource Label}" Margin="0" VerticalAlignment="Center"/>
              </DockPanel>
              <Border BorderBrush="#CBD5E1" BorderThickness="1" CornerRadius="6" Padding="8,4" Height="170">
                <ScrollViewer VerticalScrollBarVisibility="Auto">
                  <StackPanel x:Name="spFiles"/>
                </ScrollViewer>
              </Border>
              <CheckBox x:Name="chkAllWorksets" Margin="0,8,0,0"
                        Content="Open all worksets (complete; closing them is faster but hides elements)"/>
              <TextBlock Style="{StaticResource Hint}"
                         Text="Workshared models are detached - the central file is never locked or changed. Every model is closed without saving."/>
            </StackPanel>
          </StackPanel>
        </Border>

        <StackPanel Grid.Column="2">
          <!-- Filters -->
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Style="{StaticResource CardTitle}" Text="2  Filters"/>
              <WrapPanel>
                <CheckBox x:Name="chkEquipment" Content="Electrical Equipment"/>
                <CheckBox x:Name="chkFixtures" Content="Electrical Fixtures"/>
                <CheckBox x:Name="chkMechanical" Content="Mechanical Equipment"/>
              </WrapPanel>
              <TextBlock Style="{StaticResource Label}" Text="Family or type contains"/>
              <TextBox x:Name="txtFamily"/>
              <TextBlock Style="{StaticResource Label}" Text="Panel Name contains"/>
              <TextBox x:Name="txtPanelName"/>
              <TextBlock Style="{StaticResource Label}" Text="Level contains"/>
              <TextBox x:Name="txtLevel"/>
              <TextBlock Style="{StaticResource Hint}"
                         Text="Leave empty for all. Separate several values with ;  e.g.  DB;SMDB"/>
              <CheckBox x:Name="chkOnlyNamed" Content="Only elements with a Panel Name" Margin="0,8,0,3"/>
              <CheckBox x:Name="chkSkipNested" Content="Skip nested shared sub-components"/>
              <CheckBox x:Name="chkDesignOptions" Content="Skip secondary design options"/>
            </StackPanel>
          </Border>

          <!-- Measuring -->
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Style="{StaticResource CardTitle}" Text="3  Measuring"/>
              <RadioButton x:Name="rbGeometry" GroupName="method"
                           Content="Real 3D shape of the panel (recommended)"/>
              <RadioButton x:Name="rbParameters" GroupName="method"
                           Content="Family size parameters first, 3D shape if missing"/>
              <Grid x:Name="gridParams" Margin="22,4,0,0">
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="60"/>
                  <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <Grid.RowDefinitions>
                  <RowDefinition/><RowDefinition/><RowDefinition/>
                </Grid.RowDefinitions>
                <TextBlock Text="Length" VerticalAlignment="Center"/>
                <TextBox x:Name="txtParamLength" Grid.Column="1" Margin="0,2"/>
                <TextBlock Text="Width" Grid.Row="1" VerticalAlignment="Center"/>
                <TextBox x:Name="txtParamWidth" Grid.Row="1" Grid.Column="1" Margin="0,2"/>
                <TextBlock Text="Height" Grid.Row="2" VerticalAlignment="Center"/>
                <TextBox x:Name="txtParamHeight" Grid.Row="2" Grid.Column="1" Margin="0,2"/>
              </Grid>
              <TextBlock Style="{StaticResource Hint}"
                         Text="Length = across the panel face, Width = depth into the wall, Height = vertical - measured in the panel's own axes, so rotated panels are correct."/>
              <StackPanel Orientation="Horizontal" Margin="0,10,0,0">
                <TextBlock Text="Units" VerticalAlignment="Center" FontWeight="SemiBold" Margin="0,0,8,0"/>
                <ComboBox x:Name="cbUnits" Width="70"/>
                <TextBlock Text="Decimals" VerticalAlignment="Center" FontWeight="SemiBold" Margin="18,0,8,0"/>
                <TextBox x:Name="txtDecimals" Width="40"/>
              </StackPanel>
              <CheckBox x:Name="chkReport" Margin="0,10,0,0"
                        Content="Size summary in the output window"/>
            </StackPanel>
          </Border>
        </StackPanel>
      </Grid>
    </ScrollViewer>
  </DockPanel>
</Window>
"""


class SettingsForm(forms.WPFWindow):
    def __init__(self, settings, has_doc, has_selection, view_ok):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True)
        self.values = None
        self.file_boxes = []
        try:
            self.MaxHeight = SystemParameters.WorkArea.Height - 20
        except Exception:
            pass

        for name in TOGGLES:
            getattr(self, name).IsChecked = is_true(settings[name])
        self.txtModelFilter.Text = settings["modelFilter"]
        self.txtFamily.Text = settings["family"]
        self.txtPanelName.Text = settings["panelName"]
        self.txtLevel.Text = settings["level"]
        self.txtParamLength.Text = settings["paramLength"]
        self.txtParamWidth.Text = settings["paramWidth"]
        self.txtParamHeight.Text = settings["paramHeight"]
        self.txtDecimals.Text = settings["decimals"]
        for label, _, _ in UNITS:
            self.cbUnits.Items.Add(label)
        labels = [u[0] for u in UNITS]
        self.cbUnits.SelectedIndex = labels.index(settings["units"]) \
            if settings["units"] in labels else 0

        self.rbCurrent.IsEnabled = has_doc
        self.rbView.IsEnabled = has_doc and view_ok
        self.rbSelection.IsEnabled = has_doc and has_selection
        if settings["source"] == "batch" or not has_doc:
            self.rbBatch.IsChecked = True
        else:
            self.rbCurrent.IsChecked = True
        if settings["scope"] == "view" and self.rbView.IsEnabled:
            self.rbView.IsChecked = True
        elif settings["scope"] == "selection" and self.rbSelection.IsEnabled:
            self.rbSelection.IsChecked = True
        else:
            self.rbModel.IsChecked = True
        if settings["method"] == "parameters":
            self.rbParameters.IsChecked = True
        else:
            self.rbGeometry.IsChecked = True

        for path in [p for p in settings["files"].split("|") if p]:
            self.add_file(path)
        self.refresh_files()

        self.rbCurrent.Click += self.update_enabled
        self.rbBatch.Click += self.update_enabled
        self.rbGeometry.Click += self.update_enabled
        self.rbParameters.Click += self.update_enabled
        self.btnAddFiles.Click += self.on_add_files
        self.btnAddFolder.Click += self.on_add_folder
        self.btnClearFiles.Click += self.on_clear_files
        self.btnFilesAll.Click += self.tick_files(True)
        self.btnFilesNone.Click += self.tick_files(False)
        self.txtModelFilter.TextChanged += lambda s, e: self.refresh_files()
        self.btnRun.Click += self.on_run
        self.btnCancel.Click += lambda s, e: self.Close()
        self.update_enabled(None, None)

    # ----- file list -------------------------------------------------------
    def add_file(self, path):
        if not path.lower().endswith(".rvt") or BACKUP_FILE.search(path):
            return
        key = os.path.normcase(os.path.abspath(path))
        if any(os.path.normcase(os.path.abspath(b.Tag)) == key
               for b in self.file_boxes):
            return
        box = CheckBox()
        box.Content = text_block(model_name_of(path))
        box.ToolTip = path
        box.Tag = path
        box.IsChecked = True
        box.Margin = Thickness(0, 2, 0, 2)
        box.Click += lambda s, e: self.refresh_files()
        self.spFiles.Children.Add(box)
        self.file_boxes.append(box)

    def refresh_files(self):
        terms = split_terms(self.txtModelFilter.Text)
        shown = ticked = 0
        for box in self.file_boxes:
            visible = matches_any(model_name_of(box.Tag), terms)
            box.Visibility = Visibility.Visible if visible \
                else Visibility.Collapsed
            if visible:
                shown += 1
                if box.IsChecked:
                    ticked += 1
        self.tbFileCount.Text = u"{} model(s) ticked of {} shown ({} in list)" \
            .format(ticked, shown, len(self.file_boxes))

    def selected_files(self):
        return [b.Tag for b in self.file_boxes
                if b.Visibility == Visibility.Visible and b.IsChecked]

    def tick_files(self, state):
        def handler(sender, args):
            for box in self.file_boxes:
                if box.Visibility == Visibility.Visible:
                    box.IsChecked = state
            self.refresh_files()
        return handler

    def on_add_files(self, sender, args):
        paths = forms.pick_file(file_ext="rvt", multi_file=True,
                                title="Select Revit models")
        for path in paths or []:
            self.add_file(path)
        self.refresh_files()

    def on_add_folder(self, sender, args):
        folder = forms.pick_folder(title="Folder with Revit models")
        if not folder:
            return
        if self.chkSubfolders.IsChecked:
            for root, _, names in os.walk(folder):
                for name in sorted(names):
                    self.add_file(os.path.join(root, name))
        else:
            for name in sorted(os.listdir(folder)):
                self.add_file(os.path.join(folder, name))
        self.refresh_files()

    def on_clear_files(self, sender, args):
        self.spFiles.Children.Clear()
        self.file_boxes = []
        self.refresh_files()

    # ----- state -----------------------------------------------------------
    def update_enabled(self, sender, args):
        batch = bool(self.rbBatch.IsChecked)
        self.spBatch.IsEnabled = batch
        self.wpScope.IsEnabled = not batch
        self.gridParams.IsEnabled = bool(self.rbParameters.IsChecked)

    def fail(self, message):
        self.tbStatus.Text = message
        self.tbStatus.Foreground = Brushes.Firebrick

    def on_run(self, sender, args):
        values = {}
        for name in TOGGLES:
            values[name] = bool(getattr(self, name).IsChecked)
        values["source"] = "batch" if self.rbBatch.IsChecked else "current"
        if self.rbView.IsChecked:
            values["scope"] = "view"
        elif self.rbSelection.IsChecked:
            values["scope"] = "selection"
        else:
            values["scope"] = "model"
        values["files"] = u"|".join(b.Tag for b in self.file_boxes)
        values["file_list"] = self.selected_files()
        values["modelFilter"] = self.txtModelFilter.Text or u""
        values["family"] = self.txtFamily.Text or u""
        values["panelName"] = self.txtPanelName.Text or u""
        values["level"] = self.txtLevel.Text or u""
        values["method"] = "parameters" if self.rbParameters.IsChecked \
            else "geometry"
        for key, box in (("paramLength", self.txtParamLength),
                         ("paramWidth", self.txtParamWidth),
                         ("paramHeight", self.txtParamHeight)):
            values[key] = box.Text or u""
        unit = UNITS[self.cbUnits.SelectedIndex]
        values["units"] = unit[0]
        values["factor"] = unit[1]
        try:
            values["decimals"] = max(0, min(4, int(self.txtDecimals.Text)))
        except ValueError:
            values["decimals"] = unit[2]

        if not any(values[c] for c, _, _ in CATEGORY_OPTIONS):
            return self.fail("Tick at least one category.")
        if values["source"] == "batch" and not values["file_list"]:
            return self.fail("Add and tick at least one model.")
        self.values = values
        self.Close()


# =============================================================================
# Results window
# =============================================================================
RESULTS_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Panel Dimensions - Results" Width="1280" Height="780"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        Background="#EEF2F7" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B" UseLayoutRounding="True">
  <Window.Resources>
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
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Opacity" Value="0.45"/>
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
    </Style>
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
    </Style>
    <Style x:Key="Num" TargetType="TextBlock">
      <Setter Property="FontFamily" Value="Consolas"/>
      <Setter Property="FontSize" Value="13"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="HorizontalAlignment" Value="Right"/>
      <Setter Property="Foreground" Value="#0F172A"/>
    </Style>
    <Style x:Key="Muted" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="TextTrimming" Value="CharacterEllipsis"/>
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

    <Border Grid.Row="0" CornerRadius="14" Padding="22,16" Margin="0,0,0,14">
      <Border.Background>
        <LinearGradientBrush StartPoint="0,0" EndPoint="1,1">
          <GradientStop Color="#1E3A8A" Offset="0"/>
          <GradientStop Color="#2563EB" Offset="1"/>
        </LinearGradientBrush>
      </Border.Background>
      <DockPanel>
        <Border DockPanel.Dock="Left" Width="46" Height="46" CornerRadius="12"
                Background="#33FFFFFF" Margin="0,0,16,0">
          <TextBlock Text="L·W·H" Foreground="White" FontWeight="Bold" FontSize="11"
                     HorizontalAlignment="Center" VerticalAlignment="Center"/>
        </Border>
        <StackPanel VerticalAlignment="Center">
          <TextBlock Text="Panel dimensions" Foreground="White" FontSize="20" FontWeight="SemiBold"/>
          <TextBlock x:Name="tbSummary" Foreground="#DBEAFE" Margin="0,3,0,0" TextWrapping="Wrap"/>
        </StackPanel>
      </DockPanel>
    </Border>

    <UniformGrid Grid.Row="1" Columns="4" Margin="0,0,-12,14">
      <Border Style="{StaticResource Stat}">
        <StackPanel>
          <TextBlock x:Name="tbStatPanels" Style="{StaticResource StatNumber}" Foreground="#2563EB"/>
          <TextBlock Style="{StaticResource StatLabel}" Text="Panels measured"/>
        </StackPanel>
      </Border>
      <Border Style="{StaticResource Stat}">
        <StackPanel>
          <TextBlock x:Name="tbStatModels" Style="{StaticResource StatNumber}" Foreground="#7C3AED"/>
          <TextBlock Style="{StaticResource StatLabel}" Text="Models"/>
        </StackPanel>
      </Border>
      <Border Style="{StaticResource Stat}">
        <StackPanel>
          <TextBlock x:Name="tbStatSizes" Style="{StaticResource StatNumber}" Foreground="#16A34A"/>
          <TextBlock Style="{StaticResource StatLabel}" Text="Different sizes"/>
        </StackPanel>
      </Border>
      <Border Style="{StaticResource Stat}">
        <StackPanel>
          <TextBlock x:Name="tbStatUnnamed" Style="{StaticResource StatNumber}" Foreground="#D97706"/>
          <TextBlock Style="{StaticResource StatLabel}" Text="Without Panel Name"/>
        </StackPanel>
      </Border>
    </UniformGrid>

    <Border Grid.Row="2" Background="White" CornerRadius="8" BorderBrush="#CBD5E1"
            BorderThickness="1" Height="34" Margin="0,0,0,10">
      <Grid>
        <TextBlock Text="&#x1F50D;" FontFamily="Segoe UI Emoji" Foreground="#94A3B8"
                   VerticalAlignment="Center" Margin="10,0,0,0"/>
        <TextBox x:Name="txtSearch" BorderThickness="0" Background="Transparent"
                 VerticalContentAlignment="Center" Margin="32,0,8,0"/>
        <TextBlock Text="Search model, panel name, family, type, level, size..."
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

    <Border Grid.Row="3" Background="White" CornerRadius="12" BorderBrush="#E2E8F0"
            BorderThickness="1" Padding="2">
      <DataGrid x:Name="grid" AutoGenerateColumns="False" CanUserAddRows="False"
                CanUserDeleteRows="False" IsReadOnly="True" HeadersVisibility="Column"
                GridLinesVisibility="None" RowHeight="36" Background="White"
                BorderThickness="0" AlternationCount="2" SelectionMode="Extended"
                SelectionUnit="FullRow" CellStyle="{StaticResource Cell}">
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
          <DataGridTemplateColumn Header="MODEL" Width="150" SortMemberPath="Model">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <TextBlock Text="{Binding Model}" Style="{StaticResource Muted}"/>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>
          <DataGridTemplateColumn Header="PANEL NAME" Width="160" SortMemberPath="PanelName">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <Border x:Name="pill" CornerRadius="7" Padding="9,3" HorizontalAlignment="Left"
                        Background="#EFF6FF" BorderBrush="#BFDBFE" BorderThickness="1">
                  <TextBlock Text="{Binding PanelName}" FontFamily="Consolas" FontSize="13"
                             FontWeight="Bold" Foreground="#1D4ED8"/>
                </Border>
                <DataTemplate.Triggers>
                  <DataTrigger Binding="{Binding PanelName}" Value="">
                    <Setter TargetName="pill" Property="Visibility" Value="Collapsed"/>
                  </DataTrigger>
                </DataTemplate.Triggers>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>
          <DataGridTemplateColumn Header="LENGTH" Width="90" SortMemberPath="Length">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <TextBlock Text="{Binding LengthText}" Style="{StaticResource Num}"/>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>
          <DataGridTemplateColumn Header="WIDTH" Width="90" SortMemberPath="Width">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <TextBlock Text="{Binding WidthText}" Style="{StaticResource Num}"/>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>
          <DataGridTemplateColumn Header="HEIGHT" Width="90" SortMemberPath="Height">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <TextBlock Text="{Binding HeightText}" Style="{StaticResource Num}"/>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>
          <DataGridTemplateColumn Header="LEVEL" Width="110" SortMemberPath="Level">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <TextBlock Text="{Binding Level}" Style="{StaticResource Muted}"/>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>
          <DataGridTemplateColumn Header="FAMILY : TYPE" Width="*" SortMemberPath="FamilyType">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <StackPanel VerticalAlignment="Center">
                  <TextBlock Text="{Binding Family}" Foreground="#0F172A" TextTrimming="CharacterEllipsis"/>
                  <TextBlock Text="{Binding Type}" FontSize="11" Foreground="#64748B" TextTrimming="CharacterEllipsis"/>
                </StackPanel>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>
          <DataGridTemplateColumn Header="CATEGORY" Width="140" SortMemberPath="Category">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <TextBlock Text="{Binding Category}" Style="{StaticResource Muted}" FontSize="11"/>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>
          <DataGridTemplateColumn Header="MEASURED FROM" Width="130" SortMemberPath="Source">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <Border CornerRadius="10" Padding="8,2" HorizontalAlignment="Left" Background="#F1F5F9">
                  <TextBlock Text="{Binding Source}" FontSize="11" Foreground="#334155"/>
                </Border>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>
          <DataGridTemplateColumn Header="ID" Width="80" SortMemberPath="Id">
            <DataGridTemplateColumn.CellTemplate>
              <DataTemplate>
                <TextBlock Text="{Binding Id}" FontFamily="Consolas" FontSize="11" Foreground="#94A3B8"/>
              </DataTemplate>
            </DataGridTemplateColumn.CellTemplate>
          </DataGridTemplateColumn>
        </DataGrid.Columns>
      </DataGrid>
    </Border>

    <Grid Grid.Row="4" Margin="0,14,0,0">
      <Border Background="#DBEAFE" CornerRadius="10" Padding="10,4" HorizontalAlignment="Left"
              VerticalAlignment="Center">
        <TextBlock x:Name="tbCount" Foreground="#1E3A8A" FontWeight="SemiBold"/>
      </Border>
      <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
        <Button x:Name="btnSelect" Content="Select in model" Style="{StaticResource BtnGhost}" Margin="0,0,10,0"/>
        <Button x:Name="btnExport" Content="Export CSV" Style="{StaticResource BtnGhost}" Margin="0,0,10,0"/>
        <Button x:Name="btnClose" Content="Close" Style="{StaticResource BtnPrimary}" Width="110" IsCancel="True"/>
      </StackPanel>
    </Grid>
  </Grid>
</Window>
"""


def format_value(value, options):
    return u"{:.{}f}".format(value * options["factor"], options["decimals"])


def size_text(row, options):
    if row.size is None:
        return u""
    return u" x ".join(format_value(v, options) for v in row.size)


class ResultsWindow(forms.WPFWindow):
    def __init__(self, rows, options, uidoc):
        forms.WPFWindow.__init__(self, RESULTS_XAML, literal_string=True)
        self.rows = rows
        self.options = options
        self.uidoc = uidoc
        try:
            self.MaxHeight = SystemParameters.WorkArea.Height - 20
        except Exception:
            pass
        unit = options["units"]
        # Columns 2-4 are Length / Width / Height (see RESULTS_XAML).
        for index, label in ((2, u"LENGTH"), (3, u"WIDTH"), (4, u"HEIGHT")):
            self.grid.Columns[index].Header = u"{} ({})".format(label, unit)

        table = DataTable("Panels")
        for name, kind in (("Model", String), ("PanelName", String),
                           ("Length", Double), ("Width", Double),
                           ("Height", Double), ("LengthText", String),
                           ("WidthText", String), ("HeightText", String),
                           ("Size", String), ("Level", String),
                           ("Family", String), ("Type", String),
                           ("FamilyType", String), ("Category", String),
                           ("Source", String), ("Id", Int64),
                           ("Current", Boolean)):
            table.Columns.Add(name, kind)
        for row in rows:
            record = table.NewRow()
            record["Model"] = row.model
            record["PanelName"] = row.panel_name
            values = [round(v * options["factor"], options["decimals"])
                      for v in row.size] if row.size else [0.0, 0.0, 0.0]
            for key, value in zip(("Length", "Width", "Height"), values):
                record[key] = value
                record[key + "Text"] = u"{:.{}f}".format(
                    value, options["decimals"]) if row.size else u"-"
            record["Size"] = size_text(row, options)
            record["Level"] = row.level
            record["Family"] = row.family
            record["Type"] = row.type_name
            record["FamilyType"] = u"{} : {}".format(row.family, row.type_name)
            record["Category"] = row.category
            record["Source"] = row.source
            record["Id"] = row.id
            record["Current"] = row.is_current
            table.Rows.Add(record)
        self.table = table
        self.view = table.DefaultView
        self.view.Sort = "Model ASC, PanelName ASC"
        self.grid.ItemsSource = self.view

        models = set(r.model for r in rows)
        sizes = set((r.family, size_text(r, options)) for r in rows)
        self.tbStatPanels.Text = str(len(rows))
        self.tbStatModels.Text = str(len(models))
        self.tbStatSizes.Text = str(len(sizes))
        self.tbStatUnnamed.Text = str(sum(1 for r in rows if not r.panel_name))
        self.tbSummary.Text = (
            u"Length = across the panel face, Width = depth, Height = "
            u"vertical  •  in {}  •  click a column header to "
            u"sort".format(unit))

        self.btnSelect.IsEnabled = uidoc is not None and \
            any(r.is_current for r in rows)
        self.txtSearch.TextChanged += self.apply_filter
        self.btnExport.Click += self.on_export
        self.btnSelect.Click += self.on_select
        self.btnClose.Click += lambda s, e: self.Close()
        self.apply_filter(None, None)

    @staticmethod
    def like_text(text):
        text = text.replace(u"'", u"''")
        return u"".join(u"[" + c + u"]" if c in u"[]%*" else c for c in text)

    def apply_filter(self, sender, args):
        search = (self.txtSearch.Text or u"").strip()
        if search:
            pattern = self.like_text(search)
            columns = ("Model", "PanelName", "Size", "Level", "Family",
                       "Type", "Category", "Source")
            rule = u" OR ".join(u"[{}] LIKE '%{}%'".format(c, pattern)
                                for c in columns)
            rule += u" OR CONVERT([Id], 'System.String') LIKE '%{}%'".format(
                pattern)
            try:
                self.view.RowFilter = rule
            except Exception:
                self.view.RowFilter = u""
        else:
            self.view.RowFilter = u""
        self.tbCount.Text = u"{} of {} panel(s) shown".format(
            self.view.Count, len(self.rows))

    def on_export(self, sender, args):
        path = forms.save_file(file_ext="csv", default_name="Panel_Dimensions")
        if not path:
            return
        unit = self.options["units"]
        header = [u"Model", u"Panel Name", u"Length ({})".format(unit),
                  u"Width ({})".format(unit), u"Height ({})".format(unit),
                  u"Size (L x W x H)", u"Level", u"Family", u"Type",
                  u"Category", u"Measured from", u"Element Id"]
        lines = [u",".join(csv_cell(h) for h in header)]
        for row_view in self.view:
            r = row_view.Row
            lines.append(u",".join(csv_cell(v) for v in (
                r["Model"], r["PanelName"], r["LengthText"], r["WidthText"],
                r["HeightText"], r["Size"], r["Level"], r["Family"],
                r["Type"], r["Category"], r["Source"], r["Id"])))
        try:
            with io.open(path, "w", encoding="utf-8-sig") as handle:
                handle.write(u"\n".join(lines) + u"\n")
            self.tbCount.Text = u"Saved {} row(s) to {}".format(
                self.view.Count, path)
        except Exception as error:
            self.tbCount.Text = u"Could not save: {}".format(error)

    def on_select(self, sender, args):
        ids = []
        for item in self.grid.SelectedItems:
            if item.Row["Current"]:
                ids.append(DB.ElementId(Int64(item.Row["Id"]))
                           if hasattr(DB.ElementId, "Value")
                           else DB.ElementId(int(item.Row["Id"])))
        if not ids:
            self.tbCount.Text = u"Select rows of the current model first."
            return
        self.uidoc.Selection.SetElementIds(id_list(ids))
        self.tbCount.Text = u"{} panel(s) selected in Revit - close this " \
                            u"window to see them.".format(len(ids))


def csv_cell(value):
    text = u"{}".format(value if value is not None else u"")
    if any(c in text for c in u',"\n\r'):
        text = u'"' + text.replace(u'"', u'""') + u'"'
    return text


# =============================================================================
# Output report
# =============================================================================
def print_report(rows, report, options):
    output = script.get_output()
    output.set_title(TITLE)
    output.print_md("# Panel dimensions ({})".format(options["units"]))
    if report:
        output.print_table([[name, status] for name, status in report],
                           columns=["Model", "Result"], title="Models read")
    groups = {}
    for row in rows:
        key = (row.model, row.family, row.type_name, size_text(row, options))
        groups.setdefault(key, []).append(row)
    table = []
    for key in sorted(groups):
        members = groups[key]
        names = sorted(set(r.panel_name for r in members if r.panel_name))
        shown = u", ".join(names[:8]) + (u" ..." if len(names) > 8 else u"")
        table.append([key[0], key[1], key[2], key[3] or u"-",
                      len(members), shown])
    output.print_table(table, columns=[
        "Model", "Family", "Type",
        "Size L x W x H ({})".format(options["units"]), "Count",
        "Panel names"], title="Size summary")


# =============================================================================
# Main
# =============================================================================
def main():
    uidoc = HOST_APP.uidoc
    doc = uidoc.Document if uidoc is not None else None
    has_doc = doc is not None and not doc.IsFamilyDocument
    view_ok = False
    has_selection = False
    if has_doc:
        try:
            DB.FilteredElementCollector(doc, doc.ActiveView.Id)
            view_ok = True
        except Exception:
            pass
        has_selection = uidoc.Selection.GetElementIds().Count > 0

    settings, config = load_settings()
    form = SettingsForm(settings, has_doc, has_selection, view_ok)
    form.show_dialog()
    options = form.values
    if options is None:
        return
    for key in DEFAULT_SETTINGS:
        value = options.get(key, settings[key])
        settings[key] = ("1" if value else "0") if isinstance(value, bool) \
            else u"{}".format(value)
    save_settings(config, settings)
    for key in ("paramLength", "paramWidth", "paramHeight"):
        options[key] = [n.strip() for n in options[key].split(";")
                        if n.strip()]

    report = []
    if options["source"] == "current":
        scope_ids = None
        if options["scope"] == "view":
            scope_ids = set(element_id_value(i) for i in
                            DB.FilteredElementCollector(doc, doc.ActiveView.Id)
                            .WhereElementIsNotElementType().ToElementIds())
        elif options["scope"] == "selection":
            scope_ids = set(element_id_value(i) for i in
                            uidoc.Selection.GetElementIds())
        rows = read_model(doc, model_name_of(doc), options, scope_ids,
                          is_current=True)
    else:
        rows, report = read_files(options["file_list"], options)

    if not rows:
        message = "No panels match the filters."
        if report:
            message += "\n\n" + "\n".join(u"{}: {}".format(n, s)
                                          for n, s in report)
        forms.alert(message, title=TITLE)
        return

    if options["chkReport"] or any(not s.endswith("panel(s)")
                                   for _, s in report):
        print_report(rows, report, options)
    ResultsWindow(rows, options,
                  uidoc if options["source"] == "current" else None
                  ).show_dialog()


try:
    main()
except Exception as main_error:
    print(traceback.format_exc())
    forms.alert("{} stopped with an error:\n\n{}\n\nThe full details are in "
                "the output window - please send a screenshot of its TOP "
                "part.".format(TITLE, main_error), title=TITLE, warn_icon=True)

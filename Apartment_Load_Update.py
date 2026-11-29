# -*- coding: utf-8 -*-
__title__ = "Apartment Load Update"
__doc__ = (
    "Finds the apartment each dummy load family sits in, writes the "
    "apartment type into the dummy's Comments and sets load values per "
    "apartment type from one dialog that lists every type in the model."
)

# =============================================================================
# APARTMENT LOAD UPDATE
# -----------------------------------------------------------------------------
# What it does
#   1. Collects the apartments: Rooms or MEP Spaces of this model, or Rooms
#      of a linked architectural model. The apartment type is read from the
#      room/space parameter you pick - by default "Short Name" (e.g. SK-B),
#      else "Apartment Type", "Department", "Name" ... Every distinct value
#      is one apartment type. Re-run after room changes: each dummy's
#      Comments is brought up to date with the room it sits in now (the
#      dialog shows how many dummies per type will change).
#   2. Collects the dummy load family instances (the family you pick) that
#      are already placed in the model.
#   3. Finds the apartment each dummy sits in (by its insertion point) and
#      reads that apartment's type. Alternatively the type can be taken from
#      the Comments already written on the dummy.
#   4. The dialog lists ALL apartment types with the number of apartments,
#      the number of dummy loads, the current load value(s) and an input box
#      for the new value(s). Up to two parameters can be updated at once
#      (e.g. Apparent Load + Power Factor). Empty box = leave unchanged.
#   5. "Update" writes, in ONE transaction (a single Ctrl+Z undoes it):
#        - the apartment type into Comments of each matched dummy (optional)
#        - the entered load value(s) into every dummy of that type.
#   Values are entered in the project's display units (shown next to the
#   parameter); a unit may also be typed (e.g. "5 kVA"). The values are
#   remembered per type for the next run.
#
# Revit versions: 2023 - 2027 (pyRevit, IronPython or CPython engine).
# =============================================================================

import json

from Autodesk.Revit import DB
from pyrevit import forms, revit, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
from System.Windows import (
    FontWeights, GridLength, GridUnitType, SystemParameters, TextTrimming,
    Thickness, VerticalAlignment, Visibility
)
from System.Windows.Controls import (
    Border, ColumnDefinition, Grid, TextBlock, TextBox
)
from System.Windows.Media import BrushConverter

TITLE = "Apartment Load Update"
NONE_LABEL = "<none>"
NO_TYPE = "<no apartment type>"
doc = revit.doc

BRUSHES = BrushConverter()


def brush(hex_code):
    return BRUSHES.ConvertFromString(hex_code)


# =============================================================================
# Helpers
# =============================================================================
def element_id_value(element_id):
    """ElementId -> int on Revit 2023 - 2027 (IntegerValue removed in 2026)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def element_name(element):
    try:
        return DB.Element.Name.GetValue(element)
    except Exception:
        try:
            return element.Name
        except Exception:
            return "?"


def parameter_text(param):
    """Readable value of any parameter, '' when empty."""
    if param is None or not param.HasValue:
        return ""
    try:
        if param.StorageType == DB.StorageType.String:
            return (param.AsString() or "").strip()
        text = param.AsValueString()
        if text:
            return text.strip()
        if param.StorageType == DB.StorageType.Integer:
            return str(param.AsInteger())
        if param.StorageType == DB.StorageType.Double:
            return str(round(param.AsDouble(), 4))
    except Exception:
        pass
    return ""


def comments_param(element):
    return element.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)


def natural_key(text):
    """Sort '2BHK' before '10BHK'."""
    parts, number = [], ""
    for char in text:
        if char.isdigit():
            number += char
        else:
            if number:
                parts.append((0, int(number), ""))
                number = ""
            parts.append((1, 0, char.lower()))
    if number:
        parts.append((0, int(number), ""))
    return parts


def element_point(element):
    location = element.Location
    if isinstance(location, DB.LocationPoint):
        return location.Point
    if isinstance(location, DB.LocationCurve):
        return location.Curve.Evaluate(0.5, True)
    box = element.get_BoundingBox(None)
    if box is not None:
        return (box.Min + box.Max) * 0.5
    return None


def element_level_elevation(element):
    level_id = getattr(element, "LevelId", None)
    if level_id is None or level_id == DB.ElementId.InvalidElementId:
        param = element.get_Parameter(DB.BuiltInParameter.FAMILY_LEVEL_PARAM)
        level_id = param.AsElementId() if param else None
    if level_id is None or level_id == DB.ElementId.InvalidElementId:
        return None
    level = doc.GetElement(level_id)
    return level.Elevation if isinstance(level, DB.Level) else None


# =============================================================================
# Units for load parameters
# =============================================================================
def parameter_spec(param):
    try:
        return param.Definition.GetDataType()
    except Exception:
        return None


def display_unit(param):
    """Project display unit (ForgeTypeId) of a measurable double parameter."""
    if param.StorageType != DB.StorageType.Double:
        return None
    spec = parameter_spec(param)
    try:
        if spec is None or not DB.UnitUtils.IsMeasurableSpec(spec):
            return None
        return doc.GetUnits().GetFormatOptions(spec).GetUnitTypeId()
    except Exception:
        return None


def unit_label(param):
    if param is None:
        return ""
    unit = display_unit(param)
    if unit is not None:
        try:
            return DB.LabelUtils.GetLabelForUnit(unit)
        except Exception:
            return ""
    return {
        DB.StorageType.String: "text",
        DB.StorageType.Integer: "integer",
        DB.StorageType.Double: "number",
    }.get(param.StorageType, "")


def parse_number(text):
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


def check_value(sample_param, text):
    """Return an error message, or None if the text can be written."""
    storage = sample_param.StorageType
    if storage == DB.StorageType.String:
        return None
    if storage == DB.StorageType.Integer:
        try:
            int(text)
            return None
        except ValueError:
            return "'{}' is not a whole number".format(text)
    if storage == DB.StorageType.Double:
        if parse_number(text) is None and not any(c.isalpha() for c in text):
            return "'{}' is not a number".format(text)
        return None
    return "parameter type cannot be written"


def write_value(param, text):
    """Write text to the parameter in project display units."""
    storage = param.StorageType
    if storage == DB.StorageType.String:
        return param.Set(text)
    if storage == DB.StorageType.Integer:
        return param.Set(int(text))
    if storage == DB.StorageType.Double:
        number = parse_number(text)
        if number is not None:
            unit = display_unit(param)
            if unit is not None:
                number = DB.UnitUtils.ConvertToInternalUnits(number, unit)
            return param.Set(number)
        # Text with a unit, e.g. "5 kVA" - let Revit parse it.
        return param.SetValueString(text)
    return False


# =============================================================================
# Model data
# =============================================================================
class ApartmentSource(object):
    """Rooms / Spaces of this model or Rooms of one linked model."""

    def __init__(self, label, kind, link=None):
        self.label = label
        self.kind = kind            # "room" / "space" / "link"
        self.link = link
        self.source_doc = link.GetLinkDocument() if link else doc
        self.transform = link.GetTotalTransform().Inverse if link else None
        self._elements = None

    def elements(self):
        if self._elements is None:
            category = (DB.BuiltInCategory.OST_MEPSpaces if self.kind == "space"
                        else DB.BuiltInCategory.OST_Rooms)
            found = []
            for element in (DB.FilteredElementCollector(self.source_doc)
                            .OfCategory(category).WhereElementIsNotElementType()):
                try:
                    if element.Area > 0:        # placed and enclosed
                        found.append(element)
                except Exception:
                    pass
            self._elements = found
        return self._elements

    def text_parameters(self):
        """Parameter name -> number of apartments with a value."""
        counts = {}
        for element in self.elements():
            for param in element.Parameters:
                if param.StorageType == DB.StorageType.ElementId:
                    continue
                if parameter_text(param):
                    name = param.Definition.Name
                    counts[name] = counts.get(name, 0) + 1
        return counts

    def container_at(self, point, level_elevation):
        """Room/space that contains the point, trying a few heights so a
        dummy placed high on a wall or exactly on the floor is still found."""
        heights = [point.Z]
        if level_elevation is not None:
            heights.append(level_elevation + 1.0)     # 1 ft above the level
        heights.extend([point.Z - 1.0, point.Z + 1.0, point.Z - 3.0])
        for z in heights:
            test = DB.XYZ(point.X, point.Y, z)
            if self.transform is not None:
                test = self.transform.OfPoint(test)
            try:
                if self.kind == "space":
                    found = self.source_doc.GetSpaceAtPoint(test)
                else:
                    found = self.source_doc.GetRoomAtPoint(test)
            except Exception:
                found = None
            if found is not None:
                return found
        return None


def collect_sources():
    sources = [ApartmentSource("Rooms - this model", "room"),
               ApartmentSource("MEP Spaces - this model", "space")]
    for link in DB.FilteredElementCollector(doc).OfClass(DB.RevitLinkInstance):
        try:
            if link.GetLinkDocument() is not None:
                sources.append(ApartmentSource(
                    "Rooms - link: " + element_name(link), "link", link))
        except Exception:
            pass
    return sources


def collect_families():
    """Family name -> list of placed family instances (this model)."""
    families = {}
    for inst in (DB.FilteredElementCollector(doc)
                 .OfClass(DB.FamilyInstance).WhereElementIsNotElementType()):
        try:
            name = inst.Symbol.Family.Name
        except Exception:
            continue
        families.setdefault(name, []).append(inst)
    return families


def writable_instance_params(instances):
    """Names of instance parameters (not Comments) that can be written."""
    names = {}
    for inst in instances[:50]:
        for param in inst.Parameters:
            if param.IsReadOnly or param.StorageType == DB.StorageType.ElementId:
                continue
            definition = param.Definition
            if isinstance(definition, DB.InternalDefinition) and \
                    definition.BuiltInParameter == \
                    DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS:
                continue
            names[param.Definition.Name] = True
    return sorted(names.keys(), key=natural_key)


# =============================================================================
# Remembered settings
# =============================================================================
DEFAULTS = {"source": "", "type_param": "", "family": "", "param1": "",
            "param2": "", "mode": "room", "write_comments": "1",
            "values": "{}"}


def load_settings():
    settings = dict(DEFAULTS)
    try:
        config = script.get_config()
    except Exception:
        return settings, None
    for key in DEFAULTS:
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
            setattr(config, key, value)
        script.save_config()
    except Exception:
        pass


def pick_default(names, stored, keywords):
    if stored in names:
        return names.index(stored)
    for keyword in keywords:
        for index, name in enumerate(names):
            if keyword in name.lower():
                return index
    return 0


# =============================================================================
# Dialog
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Apartment Load Update" Width="940" SizeToContent="Height"
        ResizeMode="CanResizeWithGrip" WindowStartupLocation="CenterScreen"
        ShowInTaskbar="False" Background="#F1F4F9"
        FontFamily="Segoe UI" FontSize="12" Foreground="#1E293B"
        UseLayoutRounding="True">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="18,14"/>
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
      <Setter Property="Margin" Value="0,0,0,5"/>
    </Style>
    <Style x:Key="Hint" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
      <Setter Property="Margin" Value="0,5,0,0"/>
    </Style>
    <Style x:Key="ColumnHead" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Height" Value="30"/>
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
      <Setter Property="Height" Value="30"/>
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
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Background" Value="#94A3B8"/>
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
      <Setter Property="Padding" Value="18,0"/>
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
  </Window.Resources>

  <Grid Margin="18">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <!-- Header -->
    <Border Grid.Row="0" CornerRadius="10" Padding="18,14" Margin="0,0,0,12">
      <Border.Background>
        <LinearGradientBrush StartPoint="0,0" EndPoint="1,0">
          <GradientStop Color="#1E3A8A" Offset="0"/>
          <GradientStop Color="#2563EB" Offset="1"/>
        </LinearGradientBrush>
      </Border.Background>
      <StackPanel>
        <TextBlock Text="Apartment Load Update" Foreground="White"
                   FontSize="18" FontWeight="SemiBold"/>
        <TextBlock Foreground="#DBEAFE" Margin="0,3,0,0" TextWrapping="Wrap"
                   Text="Tag every dummy load with the apartment type it sits in and set the load values for each apartment type."/>
      </StackPanel>
    </Border>

    <ScrollViewer Grid.Row="1" VerticalScrollBarVisibility="Auto">
      <StackPanel>

        <!-- 1. Apartments -->
        <Border Style="{StaticResource Card}">
          <StackPanel>
            <StackPanel Orientation="Horizontal" Margin="0,0,0,12">
              <Border Style="{StaticResource Badge}">
                <TextBlock Text="1" Style="{StaticResource BadgeText}"/>
              </Border>
              <TextBlock Text="Apartments" Style="{StaticResource CardTitle}"/>
            </StackPanel>
            <Grid>
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="16"/>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="16"/>
                <ColumnDefinition Width="*"/>
              </Grid.ColumnDefinitions>
              <StackPanel Grid.Column="0">
                <TextBlock Text="Apartment boundaries from" Style="{StaticResource Label}"/>
                <ComboBox x:Name="cbSource"/>
              </StackPanel>
              <StackPanel Grid.Column="2">
                <TextBlock Text="Apartment type parameter" Style="{StaticResource Label}"/>
                <ComboBox x:Name="cbTypeParam"/>
              </StackPanel>
              <StackPanel Grid.Column="4">
                <TextBlock Text="Take dummy's apartment type from" Style="{StaticResource Label}"/>
                <ComboBox x:Name="cbMode">
                  <ComboBoxItem Content="Apartment it sits in (location)" Tag="room"/>
                  <ComboBoxItem Content="Comments already on the dummy" Tag="comments"/>
                </ComboBox>
              </StackPanel>
            </Grid>
            <TextBlock x:Name="tbSourceHint" Style="{StaticResource Hint}"/>
          </StackPanel>
        </Border>

        <!-- 2. Dummy load family -->
        <Border Style="{StaticResource Card}">
          <StackPanel>
            <StackPanel Orientation="Horizontal" Margin="0,0,0,12">
              <Border Style="{StaticResource Badge}">
                <TextBlock Text="2" Style="{StaticResource BadgeText}"/>
              </Border>
              <TextBlock Text="Dummy load family" Style="{StaticResource CardTitle}"/>
            </StackPanel>
            <Grid>
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="16"/>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="16"/>
                <ColumnDefinition Width="*"/>
              </Grid.ColumnDefinitions>
              <StackPanel Grid.Column="0">
                <TextBlock Text="Family (placed instances)" Style="{StaticResource Label}"/>
                <ComboBox x:Name="cbFamily"/>
              </StackPanel>
              <StackPanel Grid.Column="2">
                <TextBlock Text="Load parameter 1" Style="{StaticResource Label}"/>
                <ComboBox x:Name="cbParam1"/>
                <TextBlock x:Name="tbUnit1" Style="{StaticResource Hint}"/>
              </StackPanel>
              <StackPanel Grid.Column="4">
                <TextBlock Text="Load parameter 2 (optional)" Style="{StaticResource Label}"/>
                <ComboBox x:Name="cbParam2"/>
                <TextBlock x:Name="tbUnit2" Style="{StaticResource Hint}"/>
              </StackPanel>
            </Grid>
            <CheckBox x:Name="cbWriteComments" Margin="0,10,0,0" IsChecked="True"
                      Content="Write the apartment type into Comments of each dummy load"/>
          </StackPanel>
        </Border>

        <!-- 3. Types -->
        <Border Style="{StaticResource Card}">
          <StackPanel>
            <Grid Margin="0,0,0,10">
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="Auto"/>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="220"/>
                <ColumnDefinition Width="Auto"/>
              </Grid.ColumnDefinitions>
              <Border Grid.Column="0" Style="{StaticResource Badge}">
                <TextBlock Text="3" Style="{StaticResource BadgeText}"/>
              </Border>
              <TextBlock Grid.Column="1" Text="Apartment types and load values"
                         Style="{StaticResource CardTitle}"/>
              <TextBox Grid.Column="2" x:Name="tbFilter" Margin="0,0,8,0"
                       ToolTip="Filter apartment types"/>
              <Button Grid.Column="3" x:Name="btnRefresh" Content="Refresh"
                      Style="{StaticResource SecondaryButton}" Height="30"/>
            </Grid>
            <Border Background="#F8FAFC" CornerRadius="6" Padding="10,6">
              <Grid x:Name="gridHead"/>
            </Border>
            <ScrollViewer MaxHeight="340" VerticalScrollBarVisibility="Auto">
              <StackPanel x:Name="spRows"/>
            </ScrollViewer>
            <TextBlock x:Name="tbEmpty" Style="{StaticResource Hint}" Margin="0,10,0,0"
                       Text="No apartment types found - check the source and parameter above."/>
            <Border x:Name="bdWarn" Background="#FEF3C7" CornerRadius="6"
                    Padding="10,6" Margin="0,10,0,0">
              <TextBlock x:Name="tbWarn" Foreground="#92400E" TextWrapping="Wrap"/>
            </Border>
            <TextBlock Style="{StaticResource Hint}"
                       Text="Leave a box empty to keep the current value. Numbers are in the project units shown above; a unit can also be typed, e.g. 5 kVA."/>
          </StackPanel>
        </Border>
      </StackPanel>
    </ScrollViewer>

    <!-- Footer -->
    <Grid Grid.Row="2" Margin="0,4,0,0">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <TextBlock x:Name="tbSummary" Grid.Column="0" VerticalAlignment="Center"
                 Foreground="#475569" TextWrapping="Wrap"/>
      <Button x:Name="btnCancel" Grid.Column="1" Content="Cancel" Margin="0,0,10,0"
              Style="{StaticResource SecondaryButton}"/>
      <Button x:Name="btnApply" Grid.Column="2" Content="Update dummy loads"
              Style="{StaticResource PrimaryButton}"/>
    </Grid>
  </Grid>
</Window>
"""

COLUMN_WIDTHS = [("*", "Apartment type"), (80, "Apartments"),
                 (90, "Dummy loads"), (130, "Current"), (130, "New value"),
                 (130, "Current"), (130, "New value")]


class TypeRow(object):
    def __init__(self, name):
        self.name = name
        self.apartments = 0
        self.dummies = []
        self.changed = 0        # dummies whose Comments differ from the room
        self.root = None
        self.new_boxes = [None, None]
        self.current_blocks = [None, None]


class LoadForm(forms.WPFWindow):
    def __init__(self, sources, families, settings):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True)
        self.sources = sources
        self.families = families
        self.family_names = sorted(families.keys(), key=natural_key)
        self.settings = settings
        try:
            self.remembered = json.loads(settings.get("values") or "{}")
        except Exception:
            self.remembered = {}
        self.rows = []
        self.row_params = [None, None]   # parameters shown in the grid
        self.unmatched = []
        self.result = None
        self.ready = False
        try:
            self.MaxHeight = SystemParameters.WorkArea.Height - 20
        except Exception:
            pass

        for source in sources:
            self.cbSource.Items.Add(source.label)
        labels = [s.label for s in sources]
        if settings["source"] in labels:
            self.cbSource.SelectedIndex = labels.index(settings["source"])
        else:
            # First run: the first source that really has rooms/spaces
            # (host rooms, host spaces, then linked architectural models).
            self.cbSource.SelectedIndex = 0
            for index, source in enumerate(sources):
                if source.elements():
                    self.cbSource.SelectedIndex = index
                    break

        for name in self.family_names:
            self.cbFamily.Items.Add(
                "{}  ({})".format(name, len(families[name])))
        self.cbFamily.SelectedIndex = pick_default(
            self.family_names, settings["family"], ["dummy", "load"])

        self.cbMode.SelectedIndex = 1 if settings["mode"] == "comments" else 0
        self.cbWriteComments.IsChecked = settings["write_comments"] == "1"

        self.fill_type_params()
        self.fill_load_params()

        self.cbSource.SelectionChanged += self.on_source_changed
        self.cbTypeParam.SelectionChanged += self.on_rescan
        self.cbMode.SelectionChanged += self.on_mode_changed
        self.cbFamily.SelectionChanged += self.on_family_changed
        self.cbParam1.SelectionChanged += self.on_rescan
        self.cbParam2.SelectionChanged += self.on_rescan
        self.tbFilter.TextChanged += self.on_filter
        self.cbWriteComments.Checked += self.on_comments_toggled
        self.cbWriteComments.Unchecked += self.on_comments_toggled
        self.btnRefresh.Click += self.on_rescan
        self.btnCancel.Click += self.on_cancel
        self.btnApply.Click += self.on_apply

        self.update_mode_state()
        self.ready = True
        self.scan()

    # ---- current selections ------------------------------------------------
    def source(self):
        index = self.cbSource.SelectedIndex
        return self.sources[index] if index >= 0 else None

    def mode(self):
        item = self.cbMode.SelectedItem
        return str(item.Tag) if item is not None else "room"

    def family_name(self):
        index = self.cbFamily.SelectedIndex
        return self.family_names[index] if index >= 0 else None

    def type_param(self):
        item = self.cbTypeParam.SelectedItem
        return str(item) if item is not None else None

    def load_params(self):
        names = []
        for combo in (self.cbParam1, self.cbParam2):
            item = combo.SelectedItem
            name = str(item) if item is not None else NONE_LABEL
            names.append(None if name == NONE_LABEL else name)
        return names

    # ---- combo filling -----------------------------------------------------
    def fill_type_params(self):
        self.cbTypeParam.Items.Clear()
        source = self.source()
        counts = source.text_parameters() if source else {}
        names = sorted(counts.keys(), key=natural_key)
        for name in names:
            self.cbTypeParam.Items.Add(name)
        if names:
            self.cbTypeParam.SelectedIndex = pick_default(
                names, self.settings["type_param"],
                ["short name", "apartment", "flat", "unit type", "unit",
                 "department", "occupancy", "name"])
        count = len(source.elements()) if source else 0
        self.tbSourceHint.Text = (
            "{} placed {} found.".format(
                count, "spaces" if source and source.kind == "space"
                else "rooms"))

    def fill_load_params(self):
        family = self.family_name()
        instances = self.families.get(family, []) if family else []
        names = writable_instance_params(instances)
        for combo, key, keywords in (
                (self.cbParam1, "param1",
                 ["apparent load", "load", "power", "kva", "kw"]),
                (self.cbParam2, "param2", [])):
            combo.Items.Clear()
            combo.Items.Add(NONE_LABEL)
            for name in names:
                combo.Items.Add(name)
            options = [NONE_LABEL] + names
            stored = self.settings[key]
            if stored in options:
                combo.SelectedIndex = options.index(stored)
            elif keywords:
                index = pick_default(names, "", keywords) if names else -1
                combo.SelectedIndex = index + 1 if names else 0
            else:
                combo.SelectedIndex = 0

    def sample_param(self, name):
        family = self.family_name()
        for inst in self.families.get(family, []):
            param = inst.LookupParameter(name)
            if param is not None:
                return param
        return None

    # ---- scanning ----------------------------------------------------------
    def scan(self):
        if not self.ready:
            return
        source = self.source()
        type_param = self.type_param()
        family = self.family_name()
        mode = self.mode()
        rows = {}

        def row_for(name):
            if name not in rows:
                rows[name] = TypeRow(name)
            return rows[name]

        # Every apartment type found on the rooms / spaces.
        if source and type_param:
            for element in source.elements():
                value = parameter_text(element.LookupParameter(type_param))
                if value:
                    row_for(value).apartments += 1

        # Dummy loads -> type.
        self.unmatched = []
        cache = {}
        for inst in self.families.get(family, []) if family else []:
            value = ""
            if mode == "comments":
                value = parameter_text(comments_param(inst))
            elif source and type_param:
                point = element_point(inst)
                if point is not None:
                    container = source.container_at(
                        point, element_level_elevation(inst))
                    if container is not None:
                        key = element_id_value(container.Id)
                        if key not in cache:
                            cache[key] = parameter_text(
                                container.LookupParameter(type_param))
                        value = cache[key]
            if value:
                row = row_for(value)
                row.dummies.append(inst)
                if parameter_text(comments_param(inst)) != value:
                    row.changed += 1
            else:
                self.unmatched.append(inst)

        self.rows = sorted(rows.values(), key=lambda r: natural_key(r.name))
        self.build_rows()

    def build_rows(self):
        params = self.load_params()
        self.row_params = params
        samples = [self.sample_param(n) if n else None for n in params]
        for index, label in enumerate((self.tbUnit1, self.tbUnit2)):
            unit = unit_label(samples[index]) if samples[index] else ""
            label.Text = "Unit: " + unit if unit else ""

        # Header
        self.gridHead.Children.Clear()
        self.gridHead.ColumnDefinitions.Clear()
        heads = [h for _, h in COLUMN_WIDTHS]
        heads[3] = heads[4] = heads[5] = heads[6] = ""
        for col, name in ((3, params[0]), (5, params[1])):
            if name:
                heads[col] = "Current " + name
                heads[col + 1] = "New " + name
        self.add_columns(self.gridHead)
        for col, text in enumerate(heads):
            block = TextBlock()
            block.Text = text
            block.Style = self.FindResource("ColumnHead")
            block.TextTrimming = TextTrimming.CharacterEllipsis
            block.ToolTip = text
            Grid.SetColumn(block, col)
            self.gridHead.Children.Add(block)

        # Rows
        self.spRows.Children.Clear()
        remembered = self.remembered
        for row in self.rows:
            border = Border()
            border.Padding = Thickness(10, 5, 10, 5)
            border.BorderBrush = brush("#EEF2F7")
            border.BorderThickness = Thickness(0, 0, 0, 1)
            grid = Grid()
            self.add_columns(grid)
            self.add_text(grid, 0, row.name, bold=True)
            self.add_text(grid, 1, str(row.apartments))
            dummy_text = TextBlock()
            dummy_text.Text = str(len(row.dummies))
            dummy_text.VerticalAlignment = VerticalAlignment.Center
            if row.changed and self.mode() == "room":
                dummy_text.Text += "  ({} new)".format(row.changed)
                dummy_text.Foreground = brush("#D97706")
                dummy_text.ToolTip = (
                    "{} dummy load(s) have Comments that do not match the "
                    "room yet - they are updated to '{}'".format(
                        row.changed, row.name))
            if not row.dummies:
                dummy_text.Foreground = brush("#DC2626")
                dummy_text.ToolTip = "No dummy load found in this apartment type"
            Grid.SetColumn(dummy_text, 2)
            grid.Children.Add(dummy_text)

            for slot, name in enumerate(params):
                col = 3 + slot * 2
                row.new_boxes[slot] = None
                if not name:
                    continue
                current = self.current_summary(row.dummies, name)
                row.current_blocks[slot] = self.add_text(
                    grid, col, current, muted=True)
                box = TextBox()
                box.Margin = Thickness(0, 0, 8, 0)
                stored = remembered.get(name, {}).get(row.name, "")
                box.Text = stored
                box.ToolTip = "New {} for {}".format(name, row.name)
                Grid.SetColumn(box, col + 1)
                grid.Children.Add(box)
                row.new_boxes[slot] = box
                box.TextChanged += self.on_value_changed

            border.Child = grid
            row.root = border
            self.spRows.Children.Add(border)

        self.tbEmpty.Visibility = (Visibility.Collapsed if self.rows
                                   else Visibility.Visible)
        self.apply_filter()
        self.update_summary()

    def add_columns(self, grid):
        for width, _ in COLUMN_WIDTHS:
            column = ColumnDefinition()
            if width == "*":
                column.Width = GridLength(1, GridUnitType.Star)
            else:
                column.Width = GridLength(width)
            grid.ColumnDefinitions.Add(column)

    def add_text(self, grid, col, text, bold=False, muted=False):
        block = TextBlock()
        block.Text = text
        block.VerticalAlignment = VerticalAlignment.Center
        block.TextTrimming = TextTrimming.CharacterEllipsis
        block.ToolTip = text
        block.Margin = Thickness(0, 0, 8, 0)
        if bold:
            block.FontWeight = FontWeights.SemiBold
        if muted:
            block.Foreground = brush("#64748B")
        Grid.SetColumn(block, col)
        grid.Children.Add(block)
        return block

    @staticmethod
    def current_summary(instances, name):
        values = {}
        for inst in instances:
            param = inst.LookupParameter(name)
            text = parameter_text(param) or "-"
            values[text] = values.get(text, 0) + 1
        if not values:
            return "-"
        if len(values) == 1:
            return list(values.keys())[0]
        return "mixed ({} values)".format(len(values))

    def apply_filter(self):
        text = (self.tbFilter.Text or "").strip().lower()
        for row in self.rows:
            visible = not text or text in row.name.lower()
            row.root.Visibility = (Visibility.Visible if visible
                                   else Visibility.Collapsed)

    def update_summary(self):
        matched = sum(len(r.dummies) for r in self.rows)
        to_update = 0
        for row in self.rows:
            if any(b is not None and (b.Text or "").strip()
                   for b in row.new_boxes):
                to_update += len(row.dummies)
        family = self.family_name() or "-"
        changed = sum(r.changed for r in self.rows)
        comments_text = ""
        if self.mode() == "room" and self.cbWriteComments.IsChecked:
            comments_text = "  |  {} Comments to update".format(changed)
        self.tbSummary.Text = (
            "{} apartment types  |  {} dummy loads matched{}  |  "
            "{} will get new load values".format(
                len(self.rows), matched, comments_text, to_update))
        if self.unmatched:
            reason = ("have no Comments" if self.mode() == "comments"
                      else "are not inside any apartment with a type")
            self.tbWarn.Text = (
                "{} instance(s) of '{}' {}. They are left unchanged and "
                "can be selected after the update.".format(
                    len(self.unmatched), family, reason))
            self.bdWarn.Visibility = Visibility.Visible
        else:
            self.bdWarn.Visibility = Visibility.Collapsed

    def update_mode_state(self):
        by_location = self.mode() == "room"
        if by_location and not self.cbWriteComments.IsEnabled:
            self.cbWriteComments.IsChecked = True
        self.cbWriteComments.IsEnabled = by_location
        if not by_location:
            # The type already comes from Comments - nothing to write.
            self.cbWriteComments.IsChecked = False

    # ---- events ------------------------------------------------------------
    def on_source_changed(self, sender, args):
        if not self.ready:
            return
        self.store_typed_values()
        self.ready = False
        self.fill_type_params()
        self.ready = True
        self.scan()

    def on_family_changed(self, sender, args):
        if not self.ready:
            return
        self.store_typed_values()
        self.ready = False
        self.fill_load_params()
        self.ready = True
        self.scan()

    def on_mode_changed(self, sender, args):
        self.update_mode_state()
        self.store_typed_values()
        self.scan()

    def on_rescan(self, sender, args):
        self.store_typed_values()
        self.scan()

    def on_comments_toggled(self, sender, args):
        if self.ready:
            self.update_summary()

    def on_filter(self, sender, args):
        self.apply_filter()

    def on_value_changed(self, sender, args):
        sender.BorderBrush = brush("#CBD5E1")
        self.update_summary()

    def on_cancel(self, sender, args):
        self.Close()

    def store_typed_values(self):
        """Keep what was typed when the grid is rebuilt."""
        params = self.row_params
        for row in self.rows:
            for slot, box in enumerate(row.new_boxes):
                if box is None or not params[slot]:
                    continue
                self.remembered.setdefault(params[slot], {})[row.name] = \
                    (box.Text or "").strip()

    def on_apply(self, sender, args):
        params = self.load_params()
        write_comments = bool(self.cbWriteComments.IsChecked)
        samples = [self.sample_param(n) if n else None for n in params]
        jobs = []          # (row, [(param_name, text), ...])
        errors = []
        for row in self.rows:
            values = []
            for slot, box in enumerate(row.new_boxes):
                if box is None:
                    continue
                text = (box.Text or "").strip()
                if not text:
                    continue
                error = check_value(samples[slot], text)
                if error:
                    box.BorderBrush = brush("#DC2626")
                    errors.append("{} / {}: {}".format(
                        row.name, params[slot], error))
                else:
                    values.append((params[slot], text))
            jobs.append((row, values))
        if errors:
            forms.alert("Please correct these values:\n\n" +
                        "\n".join(errors[:15]), title=TITLE, warn_icon=True)
            return
        if not write_comments and not any(v for _, v in jobs):
            forms.alert("Nothing to update: enter at least one load value "
                        "or tick 'Write the apartment type into Comments'.",
                        title=TITLE)
            return

        self.store_typed_values()
        self.result = {
            "jobs": jobs,
            "write_comments": write_comments,
            "unmatched": list(self.unmatched),
            "settings": {
                "source": self.source().label if self.source() else "",
                "type_param": self.type_param() or "",
                "family": self.family_name() or "",
                "param1": str(self.cbParam1.SelectedItem or NONE_LABEL),
                "param2": str(self.cbParam2.SelectedItem or NONE_LABEL),
                "mode": self.mode(),
                "write_comments": "1" if write_comments else "0",
                "values": json.dumps(self.remembered),
            },
        }
        self.Close()


# =============================================================================
# Update
# =============================================================================
def run_update(result):
    stats = {"comments": 0, "values": 0, "failed": []}
    transaction = DB.Transaction(doc, TITLE)
    transaction.Start()
    try:
        for row, values in result["jobs"]:
            for inst in row.dummies:
                ok = True
                if result["write_comments"]:
                    param = comments_param(inst)
                    if param is not None and not param.IsReadOnly:
                        if param.AsString() != row.name:
                            param.Set(row.name)
                        stats["comments"] += 1
                    else:
                        ok = False
                for name, text in values:
                    param = inst.LookupParameter(name)
                    try:
                        if param is None or param.IsReadOnly or \
                                not write_value(param, text):
                            ok = False
                        else:
                            stats["values"] += 1
                    except Exception:
                        ok = False
                if not ok:
                    stats["failed"].append(inst)
        transaction.Commit()
    except Exception:
        if transaction.HasStarted():
            transaction.RollBack()
        raise
    return stats


def main():
    if doc.IsFamilyDocument:
        forms.alert("Run this tool in a project, not a family.", title=TITLE)
        return
    families = collect_families()
    if not families:
        forms.alert("No family instances are placed in this model. Place "
                    "the dummy load family in the apartments first.",
                    title=TITLE)
        return
    settings, config = load_settings()
    form = LoadForm(collect_sources(), families, settings)
    form.ShowDialog()
    result = form.result
    if not result:
        return

    save_settings(config, result["settings"])
    try:
        stats = run_update(result)
    except Exception as error:
        forms.alert("Update failed, nothing was changed:\n\n{}".format(error),
                    title=TITLE, warn_icon=True)
        return

    output = script.get_output()
    output.print_md("## {}".format(TITLE))
    output.print_md("**Comments written:** {}  |  **Load values written:** {}"
                    .format(stats["comments"], stats["values"]))
    table = []
    for row, values in result["jobs"]:
        table.append([row.name, str(row.apartments), str(len(row.dummies)),
                      ", ".join("{} = {}".format(n, t) for n, t in values)
                      or "(unchanged)"])
    output.print_table(table, columns=["Apartment type", "Apartments",
                                       "Dummy loads", "Values set"])
    if stats["failed"]:
        output.print_md("**Could not be fully updated** (read-only, in a "
                        "group, or value rejected):")
        for inst in stats["failed"][:200]:
            print(output.linkify(inst.Id))

    lines = ["Comments written: {}".format(stats["comments"]),
             "Load values written: {}".format(stats["values"])]
    if stats["failed"]:
        lines.append("Not fully updated: {} (see output window)".format(
            len(stats["failed"])))
    unmatched = result["unmatched"]
    if unmatched:
        lines.append("")
        lines.append("{} dummy load(s) had no apartment type.".format(
            len(unmatched)))
        if forms.alert("\n".join(lines) + "\n\nSelect them in the model now?",
                       title=TITLE, yes=True, no=True):
            revit.get_selection().set_to([i.Id for i in unmatched])
        return
    forms.alert("\n".join(lines), title=TITLE)


main()

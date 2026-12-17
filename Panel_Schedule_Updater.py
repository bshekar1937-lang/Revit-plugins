# -*- coding: utf-8 -*-
__title__ = "Panel Schedule\nUpdater"
__doc__ = (
    "One-shot update of every panel in the project: "
    "(1) Cable Type by panel name - e.g. panels starting with 'E' get "
    "Cu/XLPE/LSZH/Fire Rated, panels starting with 'S' or 'M' get "
    "Cu/XLPE/LSZH - written on the panel (incoming) and on its circuits "
    "(outgoing). (2) Demand Factor and Overall Diversity Factor set per "
    "panel schedule template, with optional Total Diversified Load."
)

# =============================================================================
# PANEL SCHEDULE UPDATER
# -----------------------------------------------------------------------------
# PART 1 - CABLE TYPE BY PANEL NAME
#   Each panel's name (Panel Name parameter, e.g. ESMDB-A1-L11-02) is matched
#   against a prefix table. The LONGEST matching prefix wins, so "ESMDB" can
#   have its own rule and still beat "E", and "E" always beats "S".
#       E  -> Cu/XLPE/LSZH/Fire Rated
#       S  -> Cu/XLPE/LSZH
#       M  -> Cu/XLPE/LSZH
#   The value is written to:
#     - the panel's own parameter  (the INCOMING row of the schedule), and
#     - every power circuit of the panel (the OUTGOING rows) - the outgoing
#       cable follows the rule of the panel it leaves from.
#   Space circuits are never written; spare circuits only if asked.
#
# PART 2 - FACTORS BY PANEL SCHEDULE TEMPLATE
#   Panels are grouped by the template of their panel schedule view
#   (SMDB template, MDB template, ...). Enter a Demand Factor and / or an
#   Overall Diversity Factor once per template and every panel using that
#   template is updated. A blank cell leaves that value unchanged.
#   Optional: Total Diversified Load = MDL x factor (or MDL / factor),
#   written to a parameter of your choice after the factors are set.
#
# Project parameters (pre-selected, can be changed in the dialog):
#   JAC_EL_LS_CableType  cable type - panel (incoming) and circuits (outgoing)
#   JAC_EL_DF            overall diversity factor (panel)
#   MDL                  maximum demand load, kVA (read)
#   MDIFL                total diversified load, kVA (written, unless it is
#                        a family formula - then it updates by itself)
#   <Total Demand Factor> is Revit's own calculated value and is read-only;
#   it comes from the Demand Factor definitions of the load classifications.
#
# The parameters are chosen in the dialog (they are shared / project
# parameters in your template, so their names differ between offices).
# Only writable parameters are offered as targets. Choices are remembered.
#
# A preview table is shown before anything changes. Everything is done in
# ONE transaction - a single Undo (Ctrl+Z) reverts it.
#
# Revit 2023 - 2027, pyRevit (IronPython or CPython engine).
# =============================================================================

import json

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import (
    CircuitType, ElectricalSystem, ElectricalSystemType, PanelScheduleView
)
from pyrevit import forms, revit, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
from System.Windows import (
    GridLength, GridUnitType, TextTrimming, Thickness, VerticalAlignment
)
from System.Windows.Controls import ColumnDefinition, Grid, TextBlock, TextBox

doc = revit.doc
output = script.get_output()

NOT_USED = "(do not write)"
NO_TEMPLATE = "(panels without a panel schedule)"
RULE_ROWS = 8

DEFAULT_RULES = [
    ("E", "Cu/XLPE/LSZH/Fire Rated"),
    ("S", "Cu/XLPE/LSZH"),
    ("M", "Cu/XLPE/LSZH"),
]

DEFAULT_SETTINGS = {
    "cable_on": "1",
    "cable_panel_param": "JAC_EL_LS_CableType",
    "cable_circuit_param": "JAC_EL_LS_CableType",
    "cable_rules": json.dumps(DEFAULT_RULES),
    "cable_spares": "0",
    "cable_only_empty": "0",
    "factor_on": "1",
    # <Total Demand Factor> in the template is Revit's own read-only value
    # (set through Demand Factor definitions), so it is not written here.
    "demand_param": NOT_USED,
    "diversity_param": "JAC_EL_DF",       # Overall Diversity Factor
    "tdl_param": "MDIFL",                 # Total Diversified Load (kVA)
    "tdl_source": "MDL",                  # Maximum Demand Load (kVA)
    "tdl_mode": "multiply",
    "factor_values": "{}",   # {template name: [demand, diversity]}
    "settings_version": "2",  # older remembered settings are ignored
}


# -----------------------------------------------------------------------------
# helpers
# -----------------------------------------------------------------------------
def element_id_value(element_id):
    """ElementId -> int on Revit 2023 - 2027 (IntegerValue removed in 2026)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def load_settings():
    settings = dict(DEFAULT_SETTINGS)
    try:
        config = script.get_config()
    except Exception:
        return settings, None
    try:
        version = config.get_option("settings_version", None)
    except Exception:
        version = None
    if str(version) != DEFAULT_SETTINGS["settings_version"]:
        return settings, config     # first run of this version: defaults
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


def parse_number(text):
    """'0.5', '0,5', ' 0.50 ' -> 0.5 ; blank -> None ; bad -> ValueError."""
    text = (text or "").strip().replace(",", ".")
    if text == "":
        return None
    return float(text)


def first_number_in(text):
    """Leading number of a display string such as '37.82 kVA'."""
    if not text:
        return None
    number = ""
    for ch in text.strip():
        if ch.isdigit() or ch in ".-" or (ch == "," and "." not in number):
            number += "." if ch == "," else ch
        elif number:
            break
    try:
        return float(number)
    except ValueError:
        return None


def data_type(param):
    try:
        return param.Definition.GetDataType()
    except Exception:
        return None


def is_spec(param, spec):
    dtype = data_type(param)
    try:
        return dtype is not None and dtype == spec
    except Exception:
        return False


def param_display(param):
    if param is None:
        return "<missing>"
    if param.StorageType == DB.StorageType.String:
        return param.AsString() or ""
    return param.AsValueString() or ""


def read_number(param):
    """Numeric value of a parameter; apparent power is returned in kVA."""
    if param is None or not param.HasValue:
        return None
    st = param.StorageType
    if st == DB.StorageType.Double:
        if is_spec(param, DB.SpecTypeId.ApparentPower):
            return DB.UnitUtils.ConvertFromInternalUnits(
                param.AsDouble(), DB.UnitTypeId.KilovoltAmperes)
        if is_spec(param, DB.SpecTypeId.Number):
            return param.AsDouble()
        value = first_number_in(param.AsValueString())
        return value if value is not None else param.AsDouble()
    if st == DB.StorageType.Integer:
        return float(param.AsInteger())
    if st == DB.StorageType.String:
        return first_number_in(param.AsString())
    return None


def write_number(param, value, decimals=2):
    """Writes a number to Double / Integer / String parameters.
    Apparent power parameters take the value as kVA."""
    st = param.StorageType
    if st == DB.StorageType.Double:
        if is_spec(param, DB.SpecTypeId.ApparentPower):
            param.Set(DB.UnitUtils.ConvertToInternalUnits(
                value, DB.UnitTypeId.KilovoltAmperes))
        elif is_spec(param, DB.SpecTypeId.Number) or data_type(param) is None:
            param.Set(float(value))
        elif not param.SetValueString(str(value)):
            param.Set(float(value))
    elif st == DB.StorageType.Integer:
        param.Set(int(round(value)))
    elif st == DB.StorageType.String:
        param.Set("{0:.{1}f}".format(value, decimals))
    else:
        raise Exception("unsupported parameter storage")


def values_equal(a, b):
    if a is None or b is None:
        return False
    return abs(a - b) < 1e-6


def panel_name(panel):
    p = panel.get_Parameter(DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
    name = p.AsString() if p is not None else None
    return (name or "").strip()


def collect_param_names(elements, storage_types, writable_only):
    names = set()
    for element in elements:
        for param in element.Parameters:
            try:
                if param.StorageType not in storage_types:
                    continue
                if writable_only and param.IsReadOnly:
                    continue
                names.add(param.Definition.Name)
            except Exception:
                continue
    return sorted(names, key=lambda n: n.lower())


# -----------------------------------------------------------------------------
# model data
# -----------------------------------------------------------------------------
def collect_panels():
    panels = []
    collector = (DB.FilteredElementCollector(doc)
                 .OfCategory(DB.BuiltInCategory.OST_ElectricalEquipment)
                 .WhereElementIsNotElementType())
    for element in collector:
        if not isinstance(element, DB.FamilyInstance):
            continue
        if panel_name(element):
            panels.append(element)
    panels.sort(key=lambda p: panel_name(p).lower())
    return panels


def collect_circuits_by_panel():
    """{panel id int: [ElectricalSystem, ...]} power circuits only."""
    result = {}
    for system in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        try:
            if system.SystemType != ElectricalSystemType.PowerCircuit:
                continue
            base = system.BaseEquipment
        except Exception:
            continue
        if base is None:
            continue
        result.setdefault(element_id_value(base.Id), []).append(system)
    return result


def collect_template_of_panel():
    """{panel id int: template name} from the panel schedule views."""
    result = {}
    for view in DB.FilteredElementCollector(doc).OfClass(PanelScheduleView):
        try:
            if view.IsTemplate:
                continue
            panel_id = element_id_value(view.GetPanel())
            template = doc.GetElement(view.GetTemplate())
        except Exception:
            continue
        if panel_id in result:
            continue
        result[panel_id] = template.Name if template is not None else NO_TEMPLATE
    return result


def rule_for(name, rules):
    """Longest matching prefix (case-insensitive) -> (prefix, value)."""
    upper = name.upper()
    best = None
    for prefix, value in rules:
        if upper.startswith(prefix.upper()):
            if best is None or len(prefix) > len(best[0]):
                best = (prefix, value)
    return best


# -----------------------------------------------------------------------------
# dialog
# -----------------------------------------------------------------------------
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Panel Schedule Updater" Width="760" Height="820"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="8"/>
      <Setter Property="Padding" Value="16,12"/>
      <Setter Property="Margin" Value="0,0,0,12"/>
    </Style>
    <Style x:Key="Hint" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
      <Setter Property="Margin" Value="0,4,0,8"/>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="26"/>
      <Setter Property="IsEditable" Value="True"/>
      <Setter Property="Margin" Value="0,0,0,6"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Height" Value="26"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
  </Window.Resources>
  <DockPanel Margin="16">
    <StackPanel DockPanel.Dock="Bottom" Orientation="Horizontal"
                HorizontalAlignment="Right" Margin="0,8,0,0">
      <Button x:Name="ok_button" Content="Preview and Apply" Width="150"
              Height="30" Margin="0,0,8,0" IsDefault="True"/>
      <Button x:Name="cancel_button" Content="Cancel" Width="90" Height="30"
              IsCancel="True"/>
    </StackPanel>
    <ScrollViewer VerticalScrollBarVisibility="Auto">
      <StackPanel>

        <Border Style="{StaticResource Card}">
          <StackPanel>
            <CheckBox x:Name="cable_on" FontSize="14" FontWeight="SemiBold"
                      Content="1. Cable type by panel name"/>
            <TextBlock Style="{StaticResource Hint}"
              Text="The longest matching prefix of the Panel Name wins (ESMDB... matches 'E' before 'S'). The panel parameter feeds the INCOMING row; the circuit parameter feeds the OUTGOING rows and follows the rule of the panel the circuit leaves from. Leave a row blank to ignore it."/>
            <Grid>
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="230"/>
                <ColumnDefinition Width="*"/>
              </Grid.ColumnDefinitions>
              <Grid.RowDefinitions>
                <RowDefinition/><RowDefinition/>
              </Grid.RowDefinitions>
              <TextBlock Text="Panel parameter (incoming):"
                         VerticalAlignment="Center"/>
              <ComboBox x:Name="cable_panel_param" Grid.Column="1"/>
              <TextBlock Grid.Row="1" Text="Circuit parameter (outgoing):"
                         VerticalAlignment="Center"/>
              <ComboBox x:Name="cable_circuit_param" Grid.Row="1"
                        Grid.Column="1"/>
            </Grid>
            <Grid Margin="0,8,0,4">
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="130"/>
                <ColumnDefinition Width="*"/>
              </Grid.ColumnDefinitions>
              <TextBlock Text="Name starts with" FontWeight="SemiBold"/>
              <TextBlock Grid.Column="1" Text="Cable type"
                         FontWeight="SemiBold" Margin="8,0,0,0"/>
            </Grid>
            <StackPanel x:Name="rules_panel"/>
            <CheckBox x:Name="cable_spares" Margin="0,8,0,0"
                      Content="Also write spare circuits (space circuits are never written)"/>
            <CheckBox x:Name="cable_only_empty" Margin="0,4,0,0"
                      Content="Only fill empty values (keep values already typed in)"/>
          </StackPanel>
        </Border>

        <Border Style="{StaticResource Card}">
          <StackPanel>
            <CheckBox x:Name="factor_on" FontSize="14" FontWeight="SemiBold"
                      Content="2. Demand / diversity factor by panel schedule template"/>
            <TextBlock Style="{StaticResource Hint}"
              Text="Every panel whose schedule uses a template gets that template's values. A blank cell leaves the value unchanged. Only writable parameters can be targets - Revit's own calculated 'Total Demand Factor' is read-only and is not offered."/>
            <Grid>
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="230"/>
                <ColumnDefinition Width="*"/>
              </Grid.ColumnDefinitions>
              <Grid.RowDefinitions>
                <RowDefinition/><RowDefinition/>
              </Grid.RowDefinitions>
              <TextBlock Text="Demand factor parameter:"
                         VerticalAlignment="Center"/>
              <ComboBox x:Name="demand_param" Grid.Column="1"/>
              <TextBlock Grid.Row="1" Text="Diversity factor parameter:"
                         VerticalAlignment="Center"/>
              <ComboBox x:Name="diversity_param" Grid.Row="1" Grid.Column="1"/>
            </Grid>
            <Grid Margin="0,8,0,4">
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="70"/>
                <ColumnDefinition Width="110"/>
                <ColumnDefinition Width="110"/>
              </Grid.ColumnDefinitions>
              <TextBlock Text="Panel schedule template" FontWeight="SemiBold"/>
              <TextBlock Grid.Column="1" Text="Panels" FontWeight="SemiBold"/>
              <TextBlock Grid.Column="2" Text="Demand factor"
                         FontWeight="SemiBold" Margin="8,0,0,0"/>
              <TextBlock Grid.Column="3" Text="Diversity factor"
                         FontWeight="SemiBold" Margin="8,0,0,0"/>
            </Grid>
            <StackPanel x:Name="templates_panel"/>
            <TextBlock FontWeight="SemiBold" Margin="0,12,0,4"
                       Text="Optional: Total Diversified Load (kVA)"/>
            <Grid>
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="230"/>
                <ColumnDefinition Width="*"/>
              </Grid.ColumnDefinitions>
              <Grid.RowDefinitions>
                <RowDefinition/><RowDefinition/><RowDefinition/>
              </Grid.RowDefinitions>
              <TextBlock Text="Write result to parameter:"
                         VerticalAlignment="Center"/>
              <ComboBox x:Name="tdl_param" Grid.Column="1"/>
              <TextBlock Grid.Row="1" Text="Maximum demand load (source):"
                         VerticalAlignment="Center"/>
              <ComboBox x:Name="tdl_source" Grid.Row="1" Grid.Column="1"/>
              <TextBlock Grid.Row="2" Text="Formula:"
                         VerticalAlignment="Center"/>
              <ComboBox x:Name="tdl_mode" Grid.Row="2" Grid.Column="1"
                        IsEditable="False"/>
            </Grid>
          </StackPanel>
        </Border>

      </StackPanel>
    </ScrollViewer>
  </DockPanel>
</Window>
"""

TDL_MODES = [
    ("multiply", "Total diversified load = MDL x diversity factor"),
    ("divide", "Total diversified load = MDL / diversity factor"),
]


def make_row(widths, controls):
    grid = Grid()
    grid.Margin = Thickness(0, 0, 0, 4)
    for width in widths:
        col = ColumnDefinition()
        if width == "*":
            col.Width = GridLength(1, GridUnitType.Star)
        else:
            col.Width = GridLength(width)
        grid.ColumnDefinitions.Add(col)
    for index, control in enumerate(controls):
        Grid.SetColumn(control, index)
        grid.Children.Add(control)
    return grid


def text_cell(text, margin_left=0):
    block = TextBlock()
    block.Text = text
    block.VerticalAlignment = VerticalAlignment.Center
    block.Margin = Thickness(margin_left, 0, 0, 0)
    block.TextTrimming = TextTrimming.CharacterEllipsis
    block.ToolTip = text
    return block


def input_cell(text, margin_left=0):
    box = TextBox()
    box.Text = text or ""
    box.Margin = Thickness(margin_left, 0, 0, 0)
    return box


class UpdaterForm(forms.WPFWindow):
    def __init__(self, settings, names, template_groups, prefill):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True)
        self.result = None
        self.settings = settings
        self.template_groups = template_groups

        self.cable_on.IsChecked = settings["cable_on"] == "1"
        self.cable_spares.IsChecked = settings["cable_spares"] == "1"
        self.cable_only_empty.IsChecked = settings["cable_only_empty"] == "1"
        self.factor_on.IsChecked = settings["factor_on"] == "1"

        self.fill_combo(self.cable_panel_param, names["panel_text"],
                        self.pick(settings, "cable_panel_param", names["panel_text"]))
        self.fill_combo(self.cable_circuit_param, names["circuit_text"],
                        self.pick(settings, "cable_circuit_param", names["circuit_text"]))
        self.fill_combo(self.demand_param, names["panel_writable"],
                        self.pick(settings, "demand_param", names["panel_writable"]))
        self.fill_combo(self.diversity_param, names["panel_writable"],
                        self.pick(settings, "diversity_param", names["panel_writable"]))
        self.fill_combo(self.tdl_param, names["panel_writable"],
                        self.pick(settings, "tdl_param", names["panel_writable"]))
        self.fill_combo(self.tdl_source, names["panel_all"],
                        self.pick(settings, "tdl_source", names["panel_all"]), allow_none=False)
        for key, label in TDL_MODES:
            self.tdl_mode.Items.Add(label)
        self.tdl_mode.SelectedIndex = 1 if settings["tdl_mode"] == "divide" else 0

        try:
            rules = json.loads(settings["cable_rules"])
        except Exception:
            rules = DEFAULT_RULES
        self.rule_boxes = []
        for index in range(RULE_ROWS):
            prefix, value = rules[index] if index < len(rules) else ("", "")
            prefix_box = input_cell(prefix)
            value_box = input_cell(value, 8)
            self.rules_panel.Children.Add(
                make_row([130, "*"], [prefix_box, value_box]))
            self.rule_boxes.append((prefix_box, value_box))

        self.template_boxes = []
        for template_name in sorted(template_groups, key=lambda t: t.lower()):
            count = len(template_groups[template_name])
            demand, diversity = prefill.get(template_name, ("", ""))
            demand_box = input_cell(demand, 8)
            diversity_box = input_cell(diversity, 8)
            self.templates_panel.Children.Add(make_row(
                ["*", 70, 110, 110],
                [text_cell(template_name), text_cell(str(count)),
                 demand_box, diversity_box]))
            self.template_boxes.append(
                (template_name, demand_box, diversity_box))

        self.ok_button.Click += self.on_ok

    @staticmethod
    def pick(settings, key, names):
        """Remembered choice if it exists in this model, else the default
        (JAC_EL_... names), else the remembered text as typed."""
        stored, default = settings[key], DEFAULT_SETTINGS[key]
        if stored == NOT_USED or stored in names:
            return stored
        if default in names:
            return default
        return stored

    @staticmethod
    def fill_combo(combo, names, current, allow_none=True):
        if allow_none:
            combo.Items.Add(NOT_USED)
        for name in names:
            combo.Items.Add(name)
        combo.Text = current if current else (NOT_USED if allow_none else "")

    @staticmethod
    def combo_value(combo):
        text = (combo.Text or "").strip()
        return None if text in ("", NOT_USED) else text

    def on_ok(self, sender, args):
        try:
            self.result = self.collect()
        except ValueError as err:
            forms.alert(str(err), title="Panel Schedule Updater")
            return
        self.Close()

    def collect(self):
        result = {
            "cable_on": bool(self.cable_on.IsChecked),
            "cable_panel_param": self.combo_value(self.cable_panel_param),
            "cable_circuit_param": self.combo_value(self.cable_circuit_param),
            "cable_spares": bool(self.cable_spares.IsChecked),
            "cable_only_empty": bool(self.cable_only_empty.IsChecked),
            "factor_on": bool(self.factor_on.IsChecked),
            "demand_param": self.combo_value(self.demand_param),
            "diversity_param": self.combo_value(self.diversity_param),
            "tdl_param": self.combo_value(self.tdl_param),
            "tdl_source": self.combo_value(self.tdl_source),
            "tdl_mode": TDL_MODES[max(0, self.tdl_mode.SelectedIndex)][0],
        }

        rules = []
        for prefix_box, value_box in self.rule_boxes:
            prefix = (prefix_box.Text or "").strip()
            value = (value_box.Text or "").strip()
            if prefix and value:
                rules.append((prefix, value))
            elif prefix or value:
                raise ValueError(
                    "Cable rule '{}' / '{}' needs both a prefix and a cable "
                    "type.".format(prefix, value))
        result["rules"] = rules

        factors, raw = {}, {}
        for name, demand_box, diversity_box in self.template_boxes:
            try:
                demand = parse_number(demand_box.Text)
                diversity = parse_number(diversity_box.Text)
            except ValueError:
                raise ValueError(
                    "Template '{}': factors must be numbers such as 0.5."
                    .format(name))
            for value in (demand, diversity):
                if value is not None and value < 0:
                    raise ValueError(
                        "Template '{}': factors cannot be negative."
                        .format(name))
            factors[name] = (demand, diversity)
            raw[name] = [(demand_box.Text or "").strip(),
                         (diversity_box.Text or "").strip()]
        result["factors"] = factors
        result["factor_raw"] = raw

        if not result["cable_on"] and not result["factor_on"]:
            raise ValueError("Tick at least one of the two parts.")
        if result["cable_on"]:
            if not rules:
                raise ValueError("Enter at least one cable type rule.")
            if not (result["cable_panel_param"]
                    or result["cable_circuit_param"]):
                raise ValueError(
                    "Choose the panel and/or circuit Cable Type parameter.")
        if result["factor_on"]:
            if not (result["demand_param"] or result["diversity_param"]
                    or result["tdl_param"]):
                raise ValueError(
                    "Choose the demand and/or diversity factor parameter.")
            if result["tdl_param"] and not result["tdl_source"]:
                raise ValueError(
                    "Choose the maximum demand load (source) parameter.")
            if result["tdl_param"] and not result["diversity_param"]:
                raise ValueError(
                    "Total diversified load needs the diversity factor "
                    "parameter.")
        return result


def result_to_settings(result, previous_raw):
    raw = dict(previous_raw)
    raw.update(result["factor_raw"])
    return {
        "cable_on": "1" if result["cable_on"] else "0",
        "cable_panel_param": result["cable_panel_param"] or NOT_USED,
        "cable_circuit_param": result["cable_circuit_param"] or NOT_USED,
        "cable_rules": json.dumps(result["rules"]),
        "cable_spares": "1" if result["cable_spares"] else "0",
        "cable_only_empty": "1" if result["cable_only_empty"] else "0",
        "factor_on": "1" if result["factor_on"] else "0",
        "demand_param": result["demand_param"] or NOT_USED,
        "diversity_param": result["diversity_param"] or NOT_USED,
        "tdl_param": result["tdl_param"] or NOT_USED,
        "tdl_source": result["tdl_source"] or "",
        "tdl_mode": result["tdl_mode"],
        "factor_values": json.dumps(raw),
        "settings_version": DEFAULT_SETTINGS["settings_version"],
    }


# -----------------------------------------------------------------------------
# planning (nothing is changed here)
# -----------------------------------------------------------------------------
class Change(object):
    def __init__(self, element, param_name, old_text, new_value, label,
                 kind="text"):
        self.element = element
        self.param_name = param_name
        self.old_text = old_text
        self.new_value = new_value
        self.label = label
        self.kind = kind          # text / number


def circuit_label(system, panel_label):
    number = ""
    try:
        number = system.CircuitNumber or ""
    except Exception:
        pass
    load = ""
    try:
        load = system.LoadName or ""
    except Exception:
        pass
    return "{} / cct {} {}".format(panel_label, number, load).strip()


def plan_cable(result, panels, circuits_by_panel, problems):
    changes = []
    unmatched = []
    rules = result["rules"]
    panel_param = result["cable_panel_param"]
    circuit_param = result["cable_circuit_param"]
    only_empty = result["cable_only_empty"]

    def consider(element, param_name, value, label):
        param = element.LookupParameter(param_name)
        if param is None:
            problems.append((label, "no parameter '{}'".format(param_name)))
            return
        if param.IsReadOnly or param.StorageType != DB.StorageType.String:
            problems.append(
                (label, "'{}' is read-only or not text".format(param_name)))
            return
        old = param.AsString() or ""
        if old == value:
            return
        if only_empty and old.strip() and old.strip() not in ("-", "--"):
            return
        changes.append(Change(element, param_name, old, value, label))

    for panel in panels:
        name = panel_name(panel)
        rule = rule_for(name, rules)
        if rule is None:
            unmatched.append(name)
            continue
        value = rule[1]
        if panel_param:
            consider(panel, panel_param, value, name + " (incoming)")
        if not circuit_param:
            continue
        for system in circuits_by_panel.get(element_id_value(panel.Id), []):
            ctype = system.CircuitType
            if ctype == CircuitType.Space:
                continue
            if ctype == CircuitType.Spare and not result["cable_spares"]:
                continue
            consider(system, circuit_param, value, circuit_label(system, name))
    return changes, unmatched


def plan_factors(result, template_groups, problems):
    changes = []
    targets = [(result["demand_param"], 0, "demand factor"),
               (result["diversity_param"], 1, "diversity factor")]
    for template_name, panels in template_groups.items():
        values = result["factors"].get(template_name, (None, None))
        for param_name, index, what in targets:
            value = values[index]
            if not param_name or value is None:
                continue
            for panel in panels:
                label = panel_name(panel)
                param = panel.LookupParameter(param_name)
                if param is None:
                    problems.append(
                        (label, "no parameter '{}'".format(param_name)))
                    continue
                if param.IsReadOnly:
                    problems.append(
                        (label, "'{}' is read-only".format(param_name)))
                    continue
                if values_equal(read_number(param), value):
                    continue
                changes.append(Change(panel, param_name, param_display(param),
                                      value, "{} ({})".format(label, what),
                                      "number"))
    return changes


# -----------------------------------------------------------------------------
# main
# -----------------------------------------------------------------------------
def main():
    panels = collect_panels()
    if not panels:
        forms.alert("No electrical panels with a Panel Name were found.",
                    exitscript=True)
    circuits_by_panel = collect_circuits_by_panel()
    template_of_panel = collect_template_of_panel()

    template_groups = {}
    for panel in panels:
        template = template_of_panel.get(element_id_value(panel.Id),
                                         NO_TEMPLATE)
        template_groups.setdefault(template, []).append(panel)

    circuits = [c for group in circuits_by_panel.values() for c in group]
    names = {
        "panel_text": collect_param_names(
            panels, [DB.StorageType.String], True),
        "circuit_text": collect_param_names(
            circuits, [DB.StorageType.String], True),
        "panel_writable": collect_param_names(
            panels, [DB.StorageType.Double, DB.StorageType.Integer,
                     DB.StorageType.String], True),
        "panel_all": collect_param_names(
            panels, [DB.StorageType.Double, DB.StorageType.Integer,
                     DB.StorageType.String], False),
    }

    settings, config = load_settings()
    try:
        stored_values = json.loads(settings["factor_values"])
    except Exception:
        stored_values = {}

    # Prefill: remembered values, else the value all panels already share.
    prefill = {}
    for template_name, group in template_groups.items():
        stored = stored_values.get(template_name)
        if stored:
            prefill[template_name] = (stored[0], stored[1])
            continue
        shown = []
        for key in ("demand_param", "diversity_param"):
            pname = settings[key]
            values = set()
            for panel in group:
                p = panel.LookupParameter(pname) if pname != NOT_USED else None
                v = read_number(p) if p is not None else None
                values.add(None if v is None else round(v, 4))
            only = values.pop() if len(values) == 1 else None
            shown.append("" if only is None else "{:g}".format(only))
        prefill[template_name] = tuple(shown)

    form = UpdaterForm(settings, names, template_groups, prefill)
    form.ShowDialog()
    result = form.result
    if result is None:
        return
    save_settings(config, result_to_settings(result, stored_values))

    problems = []
    cable_changes, unmatched = [], []
    factor_changes = []
    if result["cable_on"]:
        cable_changes, unmatched = plan_cable(
            result, panels, circuits_by_panel, problems)
    if result["factor_on"]:
        factor_changes = plan_factors(result, template_groups, problems)
    do_tdl = result["factor_on"] and result["tdl_param"]

    # ---- preview --------------------------------------------------------
    output.print_md("# Panel Schedule Updater - preview")
    if result["cable_on"]:
        output.print_md("**Cable type rules:** " + ", ".join(
            "`{}*` -> {}".format(p, v) for p, v in result["rules"]))
        if cable_changes:
            output.print_table(
                [[c.label, c.param_name, c.old_text or "-", c.new_value]
                 for c in cable_changes],
                columns=["Panel / circuit", "Parameter", "Now", "New"],
                title="Cable type: {} change(s)".format(len(cable_changes)))
        else:
            output.print_md("Cable type: nothing to change.")
        if unmatched:
            output.print_md("Panels matching no rule (left alone): " +
                            ", ".join(unmatched))
    if result["factor_on"]:
        if factor_changes:
            output.print_table(
                [[c.label, c.param_name, c.old_text or "-",
                  "{:g}".format(c.new_value)] for c in factor_changes],
                columns=["Panel", "Parameter", "Now", "New"],
                title="Factors: {} change(s)".format(len(factor_changes)))
        else:
            output.print_md("Factors: nothing to change.")
        if do_tdl:
            output.print_md(
                "Total diversified load will be recalculated into "
                "'{}' for every panel ({}).".format(
                    result["tdl_param"],
                    dict(TDL_MODES)[result["tdl_mode"]]))
    if problems:
        output.print_table([list(p) for p in problems],
                           columns=["Element", "Problem"],
                           title="Skipped ({})".format(len(problems)))

    total = len(cable_changes) + len(factor_changes)
    if total == 0 and not do_tdl:
        forms.alert("Nothing to change - see the output window.")
        return
    message = "Apply {} change(s){}?\n\nDetails are in the output window. " \
              "One Undo reverts everything.".format(
                  total, " and recalculate total diversified load"
                  if do_tdl else "")
    if not forms.alert(message, yes=True, no=True,
                       title="Panel Schedule Updater"):
        return

    # ---- apply ----------------------------------------------------------
    failed = []
    written = 0
    tdl_written = 0
    tdl_formula = 0
    transaction = DB.Transaction(doc, "Panel Schedule Updater")
    transaction.Start()
    try:
        for change in cable_changes + factor_changes:
            try:
                param = change.element.LookupParameter(change.param_name)
                if change.kind == "number":
                    write_number(param, change.new_value)
                else:
                    param.Set(change.new_value)
                written += 1
            except Exception as err:
                failed.append((change.label, str(err)))

        if do_tdl:
            doc.Regenerate()   # formulas that use the factors update first
            for panel in panels:
                label = panel_name(panel)
                try:
                    source = panel.LookupParameter(result["tdl_source"])
                    factor_p = panel.LookupParameter(result["diversity_param"])
                    target = panel.LookupParameter(result["tdl_param"])
                    if source is None or factor_p is None or target is None:
                        failed.append((label, "TDL: parameter missing"))
                        continue
                    if target.IsReadOnly:
                        tdl_formula += 1   # family formula - updates itself
                        continue
                    mdl = read_number(source)
                    factor = read_number(factor_p)
                    if mdl is None or factor is None:
                        failed.append((label, "TDL: MDL or factor is empty"))
                        continue
                    if result["tdl_mode"] == "divide":
                        if factor == 0:
                            failed.append((label, "TDL: factor is 0"))
                            continue
                        value = mdl / factor
                    else:
                        value = mdl * factor
                    if not values_equal(read_number(target), value):
                        write_number(target, round(value, 2))
                        tdl_written += 1
                except Exception as err:
                    failed.append((label, "TDL: " + str(err)))
        transaction.Commit()
    except Exception:
        if transaction.HasStarted() and not transaction.HasEnded():
            transaction.RollBack()
        raise

    output.print_md("## Done")
    output.print_md("{} value(s) written, {} total diversified load(s) "
                    "updated.".format(written, tdl_written))
    if tdl_formula:
        output.print_md(
            "'{}' is calculated by a formula in {} panel(s) - it was not "
            "written and updates from the new diversity factor by itself."
            .format(result["tdl_param"], tdl_formula))
    if failed:
        output.print_table([list(f) for f in failed],
                           columns=["Element", "Error"],
                           title="Not written ({})".format(len(failed)))
    forms.alert("{} value(s) written{}.{}".format(
        written,
        ", {} total diversified load(s) updated".format(tdl_written)
        if do_tdl else "",
        "\n{} could not be written - see the output window.".format(
            len(failed)) if failed else ""),
        title="Panel Schedule Updater")


main()

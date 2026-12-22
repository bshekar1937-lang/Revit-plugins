# -*- coding: utf-8 -*-
__title__ = "Suspicious\nLoad Checker"
__doc__ = (
    "Find electrical loads that look wrong, by load classification - above "
    "all W typed as kW (500 W entered as 500 kW) - and correct them. Shows "
    "the exact family parameter behind each load. Also traces where a "
    "'spare' value on a panel comes from."
)

# =============================================================================
# SUSPICIOUS LOAD CHECKER
# -----------------------------------------------------------------------------
#   Reads the load of every electrical connector in the model (not only the
#   circuited ones) and the family parameter that drives it. Equal loads of one
#   family type are shown as one row.
#
#   A load is SUSPICIOUS when:
#     - it is above the limit of its load classification. If it is 1000 times a
#       sensible value it is reported as "W typed as kW" and value / 1000 is
#       suggested;
#     - it is below 1 VA: "kW typed as W", value x 1000 is suggested;
#     - it is 10 times (or more) the typical load of its classification.
#   The limits are only STARTING VALUES guessed from the classification name.
#   Set your own in the left column; they are remembered.
#
#   All values in the window are in VA (= W for a resistive load), whatever the
#   project units are, so a unit mix-up cannot happen here. "0.5k", "0.5 kW"
#   and "0.5 kVA" are also accepted.
#
#   "Where is SPARE from?" opens a second, READ-ONLY window that lists every
#   place a spare value can come from: panel schedule header / summary / footer
#   cells, spare circuits with load, panel, type and project parameters, load
#   classifications and their demand factors. "Fed through" shows the main
#   panels in which each one adds up.
#
# MODIFIES THE MODEL only after you press Fix and confirm, in one transaction:
# a single Undo restores everything. A TYPE parameter changes every instance of
# that type, in all rooms and on all levels.
# Revit 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import (
    CircuitType, ElectricalLoadClassification, ElectricalSystem,
    ElectricalSystemType, PanelScheduleView
)
from pyrevit import forms, revit, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
clr.AddReference("System.Data")
from System.Collections.Generic import List
from System import Boolean, Double, Int32, String
from System.Data import DataTable
from System.Windows import (
    GridLength, SystemParameters, Thickness, VerticalAlignment
)
from System.Windows.Controls import (
    CheckBox, ColumnDefinition, Grid, TextBox
)

doc = revit.doc
uidoc = revit.uidoc
output = script.get_output()

TITLE = "Suspicious Load Checker"
NO_CLASS = "(no classification)"
ALL_LEVELS = "All levels"

# Starting limits in VA per item: (words in the classification name, limit).
DEFAULT_LIMITS = (
    (("light", "ltg", "lamp"), 1000.0),
    (("socket", "recept", "outlet", "spur", "13a"), 3500.0),
)
OTHER_LIMIT = 25000.0

UNIT_ERROR = 1000.0         # W <-> kW
FAR_ABOVE_LIMIT = 10.0      # this many times the limit = surely a unit error
OUTLIER = 10.0              # this many times the typical load = suspicious
NEAR_TYPICAL = 5.0          # value / 1000 within this factor of typical
MIN_PEERS = 3               # loads needed before a "typical" value means much

POWER_CONNECTORS = (
    ElectricalSystemType.PowerCircuit, ElectricalSystemType.PowerBalanced,
    ElectricalSystemType.PowerUnBalanced
)
# DB.PartType: PanelBoard, Transformer, SwitchBoard. Their connectors carry
# the loads of other elements.
DISTRIBUTION_PART_TYPES = (14, 15, 16)


# =============================================================================
# CHECKING RULES (plain numbers, VA)
# =============================================================================
def default_limit(classification):
    name = classification.lower()
    for words, limit in DEFAULT_LIMITS:
        if any(word in name for word in words):
            return limit
    return OTHER_LIMIT


def typical_load(values, limit):
    """Median of the believable loads, or None when there are too few."""
    normal = sorted(v for v in values if 1.0 <= v <= limit)
    if len(normal) < MIN_PEERS:
        return None
    middle = len(normal) // 2
    if len(normal) % 2:
        return normal[middle]
    return (normal[middle - 1] + normal[middle]) / 2.0


def judge(va, limit, typical):
    """Returns (suspicious, reason, suggested VA or None)."""
    if va <= 0:
        return False, "Zero load", None
    if va < 1.0:
        larger = va * UNIT_ERROR
        return (True, "Below 1 VA - kW typed as W?",
                larger if larger <= limit else None)
    if va > limit:
        smaller = va / UNIT_ERROR
        near_typical = bool(
            typical and typical / NEAR_TYPICAL <= smaller
            <= typical * NEAR_TYPICAL
        )
        if smaller <= limit and (va >= limit * FAR_ABOVE_LIMIT
                                 or near_typical):
            return True, "1000x too high - W typed as kW?", smaller
        return True, "Above the limit of {}".format(va_text(limit)), None
    if typical and va >= typical * OUTLIER:
        return (True, "{:.0f}x the typical {}".format(
            va / typical, va_text(typical)), None)
    return False, "OK", None


def va_text(va):
    if va is None:
        return "?"
    if va >= 1000.0:
        return "{:,.2f} kVA".format(va / 1000.0)
    return "{:g} VA".format(round(va, 3))


def parse_va(text):
    """'500', '500 W', '0.5k', '0.5 kW', '0.5 kVA' -> VA; None if invalid."""
    value = (text or "").strip().lower().replace(" ", "").replace(",", "")
    for unit in ("va", "w"):
        if value.endswith(unit):
            value = value[:-len(unit)]
            break
    factor = 1.0
    if value.endswith("k"):
        value, factor = value[:-1], 1000.0
    try:
        number = float(value) * factor
    except ValueError:
        return None
    # The comparison also rejects "nan" and "inf".
    return number if 0.0 <= number < 1e9 else None


def plain_number(va):
    return "" if va is None else "{:g}".format(round(va, 3))


# =============================================================================
# READING THE MODEL
# =============================================================================
def id_value(element_id):
    """ElementId.IntegerValue was removed in Revit 2026."""
    if hasattr(element_id, "Value"):
        return element_id.Value
    return element_id.IntegerValue


def is_valid(element_id):
    return (element_id is not None
            and element_id != DB.ElementId.InvalidElementId)


def to_va(value):
    return DB.UnitUtils.ConvertFromInternalUnits(
        value, DB.UnitTypeId.VoltAmperes)


def from_va(value):
    return DB.UnitUtils.ConvertToInternalUnits(
        value, DB.UnitTypeId.VoltAmperes)


def find_parameter(element, parameter_id):
    """(parameter, is it a type parameter) from the instance or its type."""
    for holder, is_type in ((element, False), (element.Symbol, True)):
        for parameter in holder.Parameters:
            if parameter.Id == parameter_id:
                return parameter, is_type
    return None, False


def is_power(parameter):
    data_type = parameter.Definition.GetDataType()
    return data_type in (DB.SpecTypeId.ApparentPower,
                         DB.SpecTypeId.ElectricalPower,
                         DB.SpecTypeId.Wattage)


def is_distribution(element):
    parameter = element.Symbol.Family.get_Parameter(
        DB.BuiltInParameter.FAMILY_CONTENT_PART_TYPE)
    if (parameter is not None
            and parameter.AsInteger() in DISTRIBUTION_PART_TYPES):
        return True
    return bool(element.MEPModel.GetAssignedElectricalSystems())


def connector_value(info, built_in):
    """Value stored in the family connector itself, or None."""
    try:
        return getattr(
            info.GetConnectorParameterValue(DB.ElementId(built_in)),
            "Value", None)
    except Exception:
        return None


def associated_id(info, built_in):
    try:
        result = info.GetAssociateFamilyParameterId(DB.ElementId(built_in))
    except Exception:
        return None
    return result if is_valid(result) else None


class ConnectorLoad(object):
    """Where one load of a family comes from; the same for all instances."""

    def __init__(self, info, built_in):
        self.parameter_id = associated_id(info, built_in)
        self.fixed_value = connector_value(info, built_in)
        classification = DB.BuiltInParameter.RBS_ELEC_LOAD_CLASSIFICATION
        self.class_parameter_id = associated_id(info, classification)
        self.fixed_class_id = connector_value(info, classification)

    def classification(self, element):
        class_id = self.fixed_class_id
        if self.class_parameter_id is not None:
            parameter = find_parameter(element, self.class_parameter_id)[0]
            if parameter is not None:
                class_id = parameter.AsElementId()
        found = doc.GetElement(class_id) if is_valid(class_id) else None
        return DB.Element.Name.GetValue(found) if found else NO_CLASS


def connector_loads(element):
    """One ConnectorLoad per load that the family's connectors carry."""
    manager = getattr(element.MEPModel, "ConnectorManager", None)
    if manager is None:
        return []
    names = DB.BuiltInParameter
    loads, seen = [], set()
    for connector in manager.Connectors:
        if connector.Domain != DB.Domain.DomainElectrical:
            continue
        system_type = connector.ElectricalSystemType
        if system_type not in POWER_CONNECTORS:
            continue
        info = connector.GetMEPConnectorInfo()
        if not hasattr(info, "GetAssociateFamilyParameterId"):
            continue
        built_ins = [names.RBS_ELEC_APPARENT_LOAD]
        if system_type == ElectricalSystemType.PowerUnBalanced:
            built_ins = [names.RBS_ELEC_APPARENT_LOAD_PHASE1,
                         names.RBS_ELEC_APPARENT_LOAD_PHASE2,
                         names.RBS_ELEC_APPARENT_LOAD_PHASE3]
        for built_in in built_ins:
            load = ConnectorLoad(info, built_in)
            if load.parameter_id is not None:
                key = id_value(load.parameter_id)
                if key in seen:     # one parameter on several phases
                    continue
                seen.add(key)
            elif not load.fixed_value:
                continue
            loads.append(load)
    return loads


def level_name(element):
    level = doc.GetElement(element.LevelId)
    if level is None:
        parameter = element.get_Parameter(
            DB.BuiltInParameter.INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM)
        if parameter is not None:
            level = doc.GetElement(parameter.AsElementId())
    if level is None:
        return None
    return (level.Elevation, level.Name)


def editable_power_names(element):
    """Power parameters a formula-driven load may be calculated from."""
    names = []
    for holder in (element, element.Symbol):
        for parameter in holder.Parameters:
            if not parameter.IsReadOnly and is_power(parameter):
                names.append(parameter.Definition.Name)
    return sorted(set(names))


class LoadRow(object):
    """Equal loads of one family type that come from the same parameter."""

    def __init__(self, element, load, parameter, is_type, va):
        self.family = "{} : {}".format(
            element.Symbol.FamilyName,
            DB.Element.Name.GetValue(element.Symbol))
        self.classification = load.classification(element)
        self.va = va
        self.is_type = is_type
        self.symbol_id = element.Symbol.Id
        self.parameter_id = load.parameter_id
        self.element_ids = []
        self.panels = {}
        self.levels = set()
        self.lock = ""
        self.scope = "Type" if is_type else "Instance"
        if parameter is None:
            self.parameter_name = "-"
            self.scope = "Family"
            self.lock = "Fixed inside the family - edit the family"
        else:
            self.parameter_name = parameter.Definition.Name
            if not is_power(parameter):
                self.lock = "Not a power parameter - edit by hand"
            elif parameter.IsReadOnly:
                sources = editable_power_names(element)
                self.lock = "Calculated by a formula"
                if sources:
                    self.lock += " - check: " + ", ".join(sources)

    def add(self, element):
        self.element_ids.append(element.Id)
        level = level_name(element)
        if level is not None:
            self.levels.add(level)
        for system in element.MEPModel.GetElectricalSystems() or []:
            panel = system.BaseEquipment
            if panel is not None:
                self.panels[id_value(panel.Id)] = (panel.Id, system.PanelName)

    @property
    def panel_text(self):
        names = sorted(set(name or "?" for _, name in self.panels.values()))
        return ", ".join(names) or "(not circuited)"

    @property
    def level_text(self):
        return ", ".join(name for _, name in sorted(self.levels))

    def holders(self):
        if self.is_type:
            return [self.symbol_id]
        return self.element_ids


def read_loads():
    rows, by_symbol = {}, {}
    for element in DB.FilteredElementCollector(doc).OfClass(
            DB.FamilyInstance):
        if getattr(element, "MEPModel", None) is None:
            continue
        symbol = id_value(element.Symbol.Id)
        if symbol not in by_symbol:
            by_symbol[symbol] = connector_loads(element)
        loads = by_symbol[symbol]
        if not loads or is_distribution(element):
            continue
        for index, load in enumerate(loads):
            parameter, is_type = None, False
            value = load.fixed_value
            if load.parameter_id is not None:
                parameter, is_type = find_parameter(element,
                                                    load.parameter_id)
                if parameter is not None:
                    value = parameter.AsDouble()
            va = to_va(value or 0.0)
            key = (symbol, index, round(va, 3))
            if key not in rows:
                rows[key] = LoadRow(element, load, parameter, is_type, va)
            rows[key].add(element)
    return list(rows.values())


def project_unit_note():
    """What 500 W looks like in this project - the usual cause of the error."""
    unit = doc.GetUnits().GetFormatOptions(
        DB.SpecTypeId.ApparentPower).GetUnitTypeId()
    shown = DB.UnitUtils.ConvertFromInternalUnits(from_va(500.0), unit)
    label = DB.LabelUtils.GetLabelForUnit(unit)
    return ("Project unit for apparent power: {}. In Revit a load of 500 VA "
            "must be typed as {:g}. In THIS window always type VA: 500, or "
            "0.5k.".format(label, round(shown, 6)))


# =============================================================================
# WHERE DOES THE "SPARE" VALUE COME FROM?  (read only, changes nothing)
# =============================================================================
class Finding(object):
    """One place where a spare value is stored or calculated."""

    def __init__(self, source, name, value, advice, panel_text="(project)",
                 path="(project)", element_id=None):
        self.source = source
        self.name = name
        self.value = value or ""
        self.advice = advice
        self.panel_text = panel_text
        self.path = path
        self.element_id = element_id


def first_number(text):
    """First number in a text such as '100.00 kVA' or '1,200 VA'."""
    number = ""
    for character in (text or "").replace(",", ""):
        if character.isdigit() or (character == "." and "." not in number):
            number += character
        elif number:
            break
    try:
        return float(number)
    except ValueError:
        return None


def panel_name(panel):
    parameter = panel.get_Parameter(DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
    name = parameter.AsString() if parameter is not None else ""
    return name or DB.Element.Name.GetValue(panel) or "?"


def supply_path(panel):
    """'MDB > SMDB-1 > DB-5': every panel a load on this one adds up in."""
    names, seen = [], set()
    while panel is not None and id_value(panel.Id) not in seen:
        seen.add(id_value(panel.Id))
        names.insert(0, panel_name(panel))
        model = getattr(panel, "MEPModel", None)
        supply = None
        if model is not None:
            for system in model.GetElectricalSystems() or []:
                source = system.BaseEquipment
                if source is not None and source.Id != panel.Id:
                    supply = source
                    break
        panel = supply
    return " > ".join(names)


def parameter_text(parameter):
    if parameter.StorageType == DB.StorageType.String:
        return parameter.AsString() or ""
    return parameter.AsValueString() or ""


def parameter_advice(parameter, holder):
    """Where to change this parameter."""
    global_id = None
    try:
        global_id = parameter.GetAssociatedGlobalParameter()
    except Exception:
        pass
    if is_valid(global_id):
        found = doc.GetElement(global_id)
        return "Driven by global parameter '{}' (Manage > Global Parameters)" \
            .format(DB.Element.Name.GetValue(found) if found else "?")
    if parameter.IsReadOnly:
        return ("Read-only: calculated by Revit or by a family formula ({})"
                .format(holder))
    return "Typed by hand in {}".format(holder)


def panel_holders(panel):
    return ((panel, "the DB's Properties"),
            (panel.Symbol, "Edit Type of the DB (affects all DBs of this "
                           "type)"),
            (doc.ProjectInformation, "Manage > Project Information"))


def circuit_loads_va(circuit):
    """Largest load figure held by a circuit; spares may only fill one."""
    names = DB.BuiltInParameter
    figures = []
    try:
        figures.append(to_va(circuit.ApparentLoad))
    except Exception:
        pass
    phases = 0.0
    for built_in in (names.RBS_ELEC_APPARENT_LOAD_PHASEA,
                     names.RBS_ELEC_APPARENT_LOAD_PHASEB,
                     names.RBS_ELEC_APPARENT_LOAD_PHASEC):
        parameter = circuit.get_Parameter(built_in)
        if parameter is not None and parameter.HasValue:
            phases += to_va(parameter.AsDouble())
    figures.append(phases)
    return max(figures)


def trace_circuits(keyword, paths):
    found = []
    for circuit in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        panel = circuit.BaseEquipment
        if panel is None:
            continue
        spare = circuit.CircuitType == CircuitType.Spare
        if not spare and keyword not in (circuit.LoadName or "").lower():
            continue
        va = circuit_loads_va(circuit)
        if spare and va <= 0:
            continue
        name, path = paths(panel)
        found.append(Finding(
            "Spare circuit with load" if spare else "Circuit named spare",
            "Circuit {} - {}".format(circuit.CircuitNumber,
                                     circuit.LoadName or "Spare"),
            va_text(va),
            "Load typed on the spare in the panel schedule: set it to 0"
            if spare else "Load of the elements connected to this circuit",
            name, path, panel.Id))
    return found


def trace_parameters(keyword, paths, panels):
    found = []
    for panel in panels:
        name, path = paths(panel)
        for holder, label in panel_holders(panel)[:2]:
            for parameter in holder.Parameters:
                title = parameter.Definition.Name
                if keyword not in title.lower():
                    continue
                value = parameter_text(parameter)
                if value:
                    found.append(Finding(
                        "DB parameter", title, value,
                        parameter_advice(parameter, label), name, path,
                        panel.Id))
    for parameter in doc.ProjectInformation.Parameters:
        title = parameter.Definition.Name
        if keyword in title.lower() and parameter_text(parameter):
            found.append(Finding(
                "Project parameter", title, parameter_text(parameter),
                parameter_advice(parameter, "Manage > Project Information")))
    return found


def cell_source(view, template, section_type, section, row, column, panel):
    """(name, advice) of what fills one panel schedule cell, or None."""
    cell_type = section.GetCellType(row, column)
    if cell_type == DB.CellType.CalculatedValue:
        name = ""
        try:
            name = section.GetCellCalculatedValue(row, column).GetName()
        except Exception:
            pass
        if not name and template is not None:
            try:
                name = template.GetCalculatedValueName(section_type, row,
                                                       column)
            except Exception:
                pass
        return ("Calculated value '{}'".format(name or "?"),
                "Formula in the template - Manage > Panel Schedule Templates "
                "> Edit a Template > click this cell > Calculated Value")
    if cell_type == DB.CellType.CombinedParameter:
        return ("Combined parameters",
                "See this cell in the panel schedule template")
    if cell_type in (DB.CellType.Parameter, DB.CellType.ParameterText):
        parameter_id = section.GetCellParamId(row, column)
        if is_valid(parameter_id):
            for holder, label in panel_holders(panel):
                for parameter in holder.Parameters:
                    if parameter.Id == parameter_id:
                        return ("Parameter '{}'".format(
                            parameter.Definition.Name),
                            parameter_advice(parameter, label))
            element = doc.GetElement(parameter_id)
            name = DB.Element.Name.GetValue(element) if element else "built-in"
            return ("Parameter '{}'".format(name),
                    "Not on the DB itself - see this cell in the template")
    return None


def trace_schedules(keyword, paths):
    """Header, summary and footer cells in a row labelled 'spare'."""
    found = []
    for view in DB.FilteredElementCollector(doc).OfClass(PanelScheduleView):
        if view.IsPanelScheduleTemplate():
            continue
        panel = doc.GetElement(view.GetPanel())
        if panel is None:
            continue
        template = doc.GetElement(view.GetTemplate())
        template_name = (DB.Element.Name.GetValue(template)
                         if template is not None else "?")
        name, path = paths(panel)
        for section_type in (DB.SectionType.Header, DB.SectionType.Summary,
                             DB.SectionType.Footer):
            section = view.GetSectionData(section_type)
            if section is None or section.NumberOfRows < 1:
                continue
            for row in range(section.FirstRowNumber,
                             section.LastRowNumber + 1):
                cells = []
                for column in range(section.FirstColumnNumber,
                                    section.LastColumnNumber + 1):
                    merged = section.GetMergedCell(row, column)
                    if merged.Top == row and merged.Left == column:
                        cells.append((column, view.GetCellText(
                            section_type, row, column) or ""))
                labels = [c for c, text in cells if keyword in text.lower()]
                if not labels:
                    continue
                for column, text in cells:
                    if column < labels[0] or not text.strip():
                        continue
                    source = cell_source(view, template, section_type,
                                         section, row, column, panel)
                    if source is None:
                        if column in labels and first_number(text) is None:
                            continue    # just the label
                        source = ("Fixed text",
                                  "Typed as plain text in the template")
                    found.append(Finding(
                        "Panel schedule {}".format(section_type).lower()
                        .capitalize(),
                        "{}  [{}]".format(source[0], template_name), text,
                        source[1], name, path, panel.Id))
    return found


def trace_classifications(keyword, loads):
    found = []
    for item in DB.FilteredElementCollector(doc).OfClass(
            ElectricalLoadClassification):
        name = DB.Element.Name.GetValue(item) or ""
        if not (item.Spare or keyword in name.lower()):
            continue
        factor = doc.GetElement(item.DemandFactorId)
        values = []
        if factor is not None:
            values = ["{:g}%".format(round(v.Factor * 100.0, 3))
                      for v in factor.GetValues()]
        found.append(Finding(
            "Load classification used for spares" if item.Spare
            else "Load classification", name, ", ".join(values),
            "Demand factor '{}' (Manage > MEP Settings > Demand Factors). "
            "This is a percentage, not a load".format(
                DB.Element.Name.GetValue(factor) if factor else "-")))
    for load in loads:
        if keyword in load.classification.lower() and load.va > 0:
            found.append(Finding(
                "Element classified as spare",
                "{} x {}".format(len(load.element_ids), load.family),
                va_text(load.va), "Parameter '{}' ({})".format(
                    load.parameter_name, load.scope),
                load.panel_text, load.panel_text, load.element_ids[0]))
    return found


def trace_spares(keyword, loads):
    keyword = keyword.lower()
    cache = {}

    def paths(panel):
        key = id_value(panel.Id)
        if key not in cache:
            cache[key] = (panel_name(panel), supply_path(panel))
        return cache[key]

    panels = [
        element for element in DB.FilteredElementCollector(doc).OfCategory(
            DB.BuiltInCategory.OST_ElectricalEquipment
        ).WhereElementIsNotElementType()
        if isinstance(element, DB.FamilyInstance)
    ]
    return (trace_schedules(keyword, paths) + trace_circuits(keyword, paths)
            + trace_parameters(keyword, paths, panels)
            + trace_classifications(keyword, loads))


SPARE_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Where is SPARE coming from?" Width="1250" Height="620"
        MinWidth="900" MinHeight="400" ResizeMode="CanResize"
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
  <Border Style="{StaticResource Card}" Margin="16">
    <DockPanel>
      <Grid DockPanel.Dock="Top" Margin="0,0,0,10">
        <Grid.ColumnDefinitions>
          <ColumnDefinition Width="150"/>
          <ColumnDefinition Width="Auto"/>
          <ColumnDefinition Width="110"/>
          <ColumnDefinition Width="*"/>
        </Grid.ColumnDefinitions>
        <StackPanel Grid.Column="0">
          <TextBlock Style="{StaticResource Label}" Text="Word to look for"/>
          <TextBox x:Name="tbKeyword"/>
        </StackPanel>
        <Button x:Name="btnTrace" Grid.Column="1" Content="Find" Margin="8,0,20,0"
                VerticalAlignment="Bottom" Style="{StaticResource PrimaryButton}"/>
        <StackPanel Grid.Column="2">
          <TextBlock Style="{StaticResource Label}" Text="Highlight value"/>
          <TextBox x:Name="tbValue"/>
        </StackPanel>
        <StackPanel Grid.Column="3" Margin="20,0,0,0">
          <TextBlock Style="{StaticResource Label}"
                     Text="Panel (type the main panel to see everything that adds up in it)"/>
          <TextBox x:Name="tbPanel"/>
        </StackPanel>
      </Grid>
      <DockPanel DockPanel.Dock="Bottom" Margin="0,12,0,0">
        <Button x:Name="btnBack" DockPanel.Dock="Right" Content="Back" IsCancel="True"
                Margin="8,0,0,0" Style="{StaticResource SecondaryButton}"/>
        <Button x:Name="btnGo" DockPanel.Dock="Right" Content="Select highlighted row in Revit"
                Style="{StaticResource PrimaryButton}"/>
        <TextBlock x:Name="tbFound" VerticalAlignment="Center" FontWeight="SemiBold"/>
      </DockPanel>
      <DataGrid x:Name="dgFound" AutoGenerateColumns="False" IsReadOnly="True"
                CanUserAddRows="False" CanUserDeleteRows="False"
                HeadersVisibility="Column" GridLinesVisibility="Horizontal"
                HorizontalGridLinesBrush="#E2E8F0" BorderBrush="#E2E8F0"
                Background="White" RowBackground="White" MinRowHeight="28"
                SelectionMode="Single">
        <DataGrid.RowStyle>
          <Style TargetType="DataGridRow">
            <Style.Triggers>
              <DataTrigger Binding="{Binding Match}" Value="True">
                <Setter Property="Background" Value="#FEF3C7"/>
              </DataTrigger>
            </Style.Triggers>
          </Style>
        </DataGrid.RowStyle>
        <DataGrid.Resources>
          <Style x:Key="WrapCell" TargetType="TextBlock">
            <Setter Property="TextWrapping" Value="Wrap"/>
            <Setter Property="Margin" Value="2,4"/>
          </Style>
        </DataGrid.Resources>
        <DataGrid.Columns>
          <DataGridTextColumn Header="Panel" Binding="{Binding Panel}" Width="110"/>
          <DataGridTextColumn Header="Fed through" Binding="{Binding Path}" Width="*" ElementStyle="{StaticResource WrapCell}"/>
          <DataGridTextColumn Header="Found in" Binding="{Binding Source}" Width="170" ElementStyle="{StaticResource WrapCell}"/>
          <DataGridTextColumn Header="Name" Binding="{Binding Name}" Width="1.3*" ElementStyle="{StaticResource WrapCell}"/>
          <DataGridTextColumn Header="Value" Binding="{Binding Value}" Width="110"/>
          <DataGridTextColumn Header="Where to change it" Binding="{Binding Advice}" Width="1.8*" ElementStyle="{StaticResource WrapCell}"/>
        </DataGrid.Columns>
      </DataGrid>
    </DockPanel>
  </Border>
</Window>
"""


class SpareForm(forms.WPFWindow):
    def __init__(self, loads):
        forms.WPFWindow.__init__(self, SPARE_XAML, literal_string=True)
        self.loads = loads
        self.findings = []
        self.to_select = None
        self.table = DataTable()
        for name, column_type in (
                ("Index", Int32), ("Match", Boolean), ("Show", Boolean),
                ("Panel", String), ("Path", String), ("Source", String),
                ("Name", String), ("Value", String), ("Advice", String)):
            self.table.Columns.Add(name, clr.GetClrType(column_type))
        view = self.table.DefaultView
        view.RowFilter = "Show = true"
        view.Sort = "Match DESC, Index ASC"
        self.dgFound.ItemsSource = view
        self.tbKeyword.Text = "spare"
        self.tbValue.Text = "100"
        self.btnTrace.Click += self.on_trace
        self.tbValue.TextChanged += self.on_filter
        self.tbPanel.TextChanged += self.on_filter
        self.btnGo.Click += self.on_go
        self.btnBack.Click += self.on_back
        self.trace()

    def trace(self):
        keyword = (self.tbKeyword.Text or "").strip()
        self.table.Rows.Clear()
        self.findings = trace_spares(keyword, self.loads) if keyword else []
        for index, item in enumerate(self.findings):
            row = self.table.NewRow()
            row["Index"] = index
            row["Match"] = False
            row["Show"] = True
            row["Panel"] = item.panel_text
            row["Path"] = item.path
            row["Source"] = item.source
            row["Name"] = item.name
            row["Value"] = item.value
            row["Advice"] = item.advice
            self.table.Rows.Add(row)
        self.refresh()

    def refresh(self):
        target = first_number(self.tbValue.Text)
        search = (self.tbPanel.Text or "").strip().lower()
        shown = matched = 0
        for row in list(self.table.Rows):
            item = self.findings[row["Index"]]
            number = first_number(item.value)
            match = (target is not None and number is not None
                     and abs(number - target) < 0.005)
            # Project-wide settings act on every panel: always shown.
            show = (search in item.path.lower() or item.path == "(project)")
            row["Match"] = match
            row["Show"] = show
            row.EndEdit()
            shown += show
            matched += match and show
        self.tbFound.Text = "{} source(s) found, {} with this value".format(
            shown, matched)

    def on_trace(self, sender, args):
        self.trace()

    def on_filter(self, sender, args):
        self.refresh()

    def on_go(self, sender, args):
        view = self.dgFound.SelectedItem
        element_id = None
        if view is not None:
            element_id = self.findings[view["Index"]].element_id
        if element_id is None:
            forms.alert("Click a row that belongs to a panel first.",
                        title=TITLE)
            return
        self.to_select = [element_id]
        self.Close()

    def on_back(self, sender, args):
        self.Close()


# =============================================================================
# DIALOG (WPF)
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Suspicious Load Checker" Width="1400" Height="760"
        MinWidth="1000" MinHeight="500" ResizeMode="CanResize"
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

    <Border Grid.Row="0" Margin="0,0,0,12" Padding="14,10" CornerRadius="10"
            Background="#FEF3C7" BorderBrush="#FCD34D" BorderThickness="1">
      <TextBlock x:Name="tbUnits" TextWrapping="Wrap" FontWeight="SemiBold"
                 Foreground="#92400E"/>
    </Border>

    <Grid Grid.Row="1">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="300"/>
        <ColumnDefinition Width="12"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <Border Grid.Column="0" Style="{StaticResource Card}">
        <DockPanel>
          <TextBlock DockPanel.Dock="Top" Style="{StaticResource CardTitle}"
                     Text="Load classifications"/>
          <TextBlock DockPanel.Dock="Top" Foreground="#64748B" FontSize="11"
                     TextWrapping="Wrap" Margin="0,4,0,0"
                     Text="Box = highest normal load of ONE item, in VA. Set your own limits; they are remembered."/>
          <Grid DockPanel.Dock="Top" Margin="0,10">
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="*"/>
              <ColumnDefinition Width="8"/>
              <ColumnDefinition Width="*"/>
            </Grid.ColumnDefinitions>
            <Button x:Name="btnClassAll" Grid.Column="0" Content="All"
                    Style="{StaticResource SecondaryButton}"/>
            <Button x:Name="btnClassNone" Grid.Column="2" Content="None"
                    Style="{StaticResource SecondaryButton}"/>
          </Grid>
          <ScrollViewer VerticalScrollBarVisibility="Auto">
            <StackPanel x:Name="spClasses"/>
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
              <ColumnDefinition Width="Auto"/>
            </Grid.ColumnDefinitions>
            <TextBlock Style="{StaticResource CardTitle}" Text="Search" Margin="0,0,10,0"/>
            <TextBox x:Name="tbSearch" Grid.Column="1"
                     ToolTip="Part of the family, type, DB or parameter name"/>
            <ComboBox x:Name="cbLevel" Grid.Column="2" Width="150" Height="30"
                      Margin="8,0,0,0" VerticalContentAlignment="Center"/>
            <ComboBox x:Name="cbStatus" Grid.Column="3" Width="130" Height="30"
                      Margin="8,0" VerticalContentAlignment="Center" SelectedIndex="0">
              <ComboBoxItem Content="Suspicious"/>
              <ComboBoxItem Content="All loads"/>
            </ComboBox>
            <Button x:Name="btnTick" Grid.Column="4" Content="Tick all with new value"
                    Style="{StaticResource SecondaryButton}" Margin="0,0,8,0"/>
            <Button x:Name="btnUntick" Grid.Column="5" Content="Untick all shown"
                    Style="{StaticResource SecondaryButton}"/>
          </Grid>
          <DataGrid x:Name="dgRows" AutoGenerateColumns="False" IsReadOnly="True"
                    CanUserAddRows="False" CanUserDeleteRows="False"
                    HeadersVisibility="Column" GridLinesVisibility="Horizontal"
                    HorizontalGridLinesBrush="#E2E8F0" BorderBrush="#E2E8F0"
                    Background="White" RowBackground="White"
                    AlternatingRowBackground="#F8FAFC" RowHeight="30"
                    SelectionMode="Extended">
            <DataGrid.RowStyle>
              <Style TargetType="DataGridRow">
                <Style.Triggers>
                  <DataTrigger Binding="{Binding Suspicious}" Value="True">
                    <Setter Property="Background" Value="#FEF3C7"/>
                  </DataTrigger>
                  <DataTrigger Binding="{Binding Pick}" Value="True">
                    <Setter Property="Background" Value="#DCFCE7"/>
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
              <DataGridTemplateColumn Header="Fix" Width="40" SortMemberPath="Pick">
                <DataGridTemplateColumn.CellTemplate>
                  <DataTemplate>
                    <CheckBox HorizontalAlignment="Center" VerticalAlignment="Center"
                              IsEnabled="{Binding CanFix}"
                              IsChecked="{Binding Pick, Mode=TwoWay, UpdateSourceTrigger=PropertyChanged}"/>
                  </DataTemplate>
                </DataGridTemplateColumn.CellTemplate>
              </DataGridTemplateColumn>
              <DataGridTextColumn Header="Classification" Binding="{Binding Class}" Width="*"/>
              <DataGridTextColumn Header="Family : Type" Binding="{Binding Family}" Width="1.5*"/>
              <DataGridTextColumn Header="Qty" Binding="{Binding Qty}" Width="45" ElementStyle="{StaticResource NumberCell}"/>
              <DataGridTextColumn Header="Load now" Binding="{Binding NowText}" SortMemberPath="Now" Width="95" ElementStyle="{StaticResource NumberCell}"/>
              <DataGridTemplateColumn Header="NEW load (VA)" Width="100">
                <DataGridTemplateColumn.CellTemplate>
                  <DataTemplate>
                    <TextBox Height="24" IsEnabled="{Binding CanFix}"
                             Text="{Binding New, Mode=TwoWay, UpdateSourceTrigger=PropertyChanged}"/>
                  </DataTemplate>
                </DataGridTemplateColumn.CellTemplate>
              </DataGridTemplateColumn>
              <DataGridTextColumn Header="Total kVA" Binding="{Binding Total, StringFormat=N2}" Width="75" ElementStyle="{StaticResource NumberCell}"/>
              <DataGridTextColumn Header="DBs" Binding="{Binding Panels}" Width="*"/>
              <DataGridTextColumn Header="Levels" Binding="{Binding Levels}" Width="0.7*"/>
              <DataGridTextColumn Header="Parameter" Binding="{Binding Parameter}" Width="*"/>
              <DataGridTextColumn Header="Applies to" Binding="{Binding Scope}" Width="70"/>
              <DataGridTextColumn Header="Check" Binding="{Binding Status}" Width="1.7*"/>
            </DataGrid.Columns>
          </DataGrid>
        </DockPanel>
      </Border>
    </Grid>

    <DockPanel Grid.Row="2" Margin="0,12,0,0" LastChildFill="True">
      <Button x:Name="btnFix" DockPanel.Dock="Right" Content="Fix"
              Style="{StaticResource DangerButton}"/>
      <Button x:Name="btnCancel" DockPanel.Dock="Right" Content="Close"
              Height="36" IsCancel="True" Margin="8,0"
              Style="{StaticResource SecondaryButton}"/>
      <Button x:Name="btnSelect" DockPanel.Dock="Right" Height="36"
              Content="Select highlighted rows in Revit" Margin="12,0,0,0"
              Style="{StaticResource SecondaryButton}"/>
      <Button x:Name="btnSpare" DockPanel.Dock="Right" Height="36"
              Content="Where is SPARE from?" Margin="12,0,-4,0"
              Style="{StaticResource PrimaryButton}"/>
      <TextBlock x:Name="tbSummary" VerticalAlignment="Center"
                 FontWeight="SemiBold" TextWrapping="Wrap"/>
    </DockPanel>
  </Grid>
</Window>
"""

TABLE_COLUMNS = (
    ("Index", Int32), ("Pick", Boolean), ("CanFix", Boolean),
    ("Suspicious", Boolean), ("Show", Boolean), ("Class", String),
    ("Family", String), ("Qty", Int32), ("Now", Double), ("NowText", String),
    ("New", String), ("Suggested", String), ("Total", Double),
    ("Panels", String), ("Levels", String), ("Parameter", String),
    ("Scope", String), ("Status", String)
)


class LoadCheckForm(forms.WPFWindow):
    def __init__(self, loads, saved_limits):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True)
        try:
            self.MaxHeight = SystemParameters.WorkArea.Height
        except Exception:
            pass
        self.loads = loads
        self.changes = None         # [(LoadRow, new VA)] once confirmed
        self.to_select = None
        self.busy = True
        self.tbUnits.Text = project_unit_note()

        self.table = DataTable()
        for name, column_type in TABLE_COLUMNS:
            self.table.Columns.Add(name, clr.GetClrType(column_type))
        for index, load in enumerate(loads):
            row = self.table.NewRow()
            row["Index"] = index
            row["Pick"] = False
            row["CanFix"] = not load.lock
            row["Suspicious"] = False
            row["Show"] = False
            row["Class"] = load.classification
            row["Family"] = load.family
            row["Qty"] = len(load.element_ids)
            row["Now"] = load.va
            row["NowText"] = va_text(load.va)
            row["New"] = ""
            row["Suggested"] = ""
            row["Total"] = load.va * len(load.element_ids) / 1000.0
            row["Panels"] = load.panel_text
            row["Levels"] = load.level_text
            row["Parameter"] = load.parameter_name
            row["Scope"] = load.scope
            row["Status"] = ""
            self.table.Rows.Add(row)
        view = self.table.DefaultView
        view.RowFilter = "Show = true"
        view.Sort = "Total DESC"    # biggest effect on the DBs first
        self.dgRows.ItemsSource = view

        self.levels = sorted(set(
            level for load in loads for level in load.levels))
        self.cbLevel.Items.Add(ALL_LEVELS)
        for _, name in self.levels:
            self.cbLevel.Items.Add(name)
        self.cbLevel.SelectedIndex = 0

        self.class_boxes = {}       # name -> (CheckBox, limit TextBox)
        for name in sorted(set(load.classification for load in loads)):
            limit = saved_limits.get(name)
            if not isinstance(limit, (int, float)) or limit <= 0:
                limit = default_limit(name)
            self.add_class_row(name, limit)

        self.table.ColumnChanged += self.on_cell_changed
        self.btnClassAll.Click += self.on_class_all
        self.btnClassNone.Click += self.on_class_none
        self.tbSearch.TextChanged += self.on_filter_changed
        self.cbLevel.SelectionChanged += self.on_filter_changed
        self.cbStatus.SelectionChanged += self.on_filter_changed
        self.btnTick.Click += self.on_tick
        self.btnUntick.Click += self.on_untick
        self.btnSelect.Click += self.on_select
        self.btnSpare.Click += self.on_spare
        self.btnFix.Click += self.on_fix
        self.btnCancel.Click += self.on_cancel
        self.busy = False
        self.check_loads()

    def add_class_row(self, name, limit):
        grid = Grid()
        grid.Margin = Thickness(0, 3, 0, 3)
        left, right = ColumnDefinition(), ColumnDefinition()
        right.Width = GridLength(80)
        grid.ColumnDefinitions.Add(left)
        grid.ColumnDefinitions.Add(right)
        box = CheckBox()
        # "__": a single underscore would become a WPF access key.
        box.Content = name.replace("_", "__")
        box.ToolTip = name
        box.IsChecked = True
        box.VerticalAlignment = VerticalAlignment.Center
        limit_box = TextBox()
        limit_box.Text = plain_number(limit)
        limit_box.ToolTip = "Highest normal load of one item, in VA"
        Grid.SetColumn(limit_box, 1)
        grid.Children.Add(box)
        grid.Children.Add(limit_box)
        self.spClasses.Children.Add(grid)
        self.class_boxes[name] = (box, limit_box)
        box.Checked += self.on_filter_changed
        box.Unchecked += self.on_filter_changed
        limit_box.TextChanged += self.on_limit_changed

    # ----- checking and filtering -------------------------------------------
    def rows(self):
        return list(self.table.Rows)

    def limits(self):
        """Valid limits only; an empty or wrong box falls back to default."""
        result = {}
        for name, (_, limit_box) in self.class_boxes.items():
            result[name] = parse_va(limit_box.Text) or default_limit(name)
        return result

    def check_loads(self):
        limits = self.limits()
        values = {}
        for load in self.loads:
            values.setdefault(load.classification, []).extend(
                [load.va] * len(load.element_ids))
        typical = dict((name, typical_load(values[name], limits[name]))
                       for name in values)
        self.busy = True
        for row in self.rows():
            load = self.loads[row["Index"]]
            suspicious, reason, suggestion = judge(
                load.va, limits[load.classification],
                typical[load.classification])
            text = "" if load.lock else plain_number(suggestion)
            # Never overwrite a value the user typed.
            if row["New"] == row["Suggested"]:
                row["New"] = text
                if not text:
                    row["Pick"] = False
            row["Suggested"] = text
            row["Suspicious"] = suspicious
            row["Status"] = "; ".join(t for t in (reason, load.lock) if t)
            row.EndEdit()
        self.busy = False
        self.apply_filter()

    def apply_filter(self):
        if self.busy:
            return
        self.busy = True
        search = (self.tbSearch.Text or "").strip().lower()
        suspicious_only = self.cbStatus.SelectedIndex == 0
        level_index = self.cbLevel.SelectedIndex - 1
        for row in self.rows():
            load = self.loads[row["Index"]]
            text = " ".join([load.family, load.panel_text,
                             load.parameter_name]).lower()
            row["Show"] = bool(
                self.class_boxes[load.classification][0].IsChecked
                and search in text
                and (not suspicious_only or row["Suspicious"])
                and (level_index < 0
                     or self.levels[level_index] in load.levels)
            )
            row.EndEdit()
        self.busy = False
        self.update_summary()

    def update_summary(self):
        rows = self.rows()
        picked = [r for r in rows if r["Pick"]]
        hidden = len([r for r in picked if not r["Show"]])
        text = "{} suspicious load(s)   |   {} shown   |   {} ticked".format(
            len([r for r in rows if r["Suspicious"]]),
            len([r for r in rows if r["Show"]]), len(picked))
        if hidden:
            text += "   |   {} ticked row(s) HIDDEN by the filter".format(
                hidden)
        self.tbSummary.Text = text
        self.btnFix.Content = "Fix {} load(s)".format(len(picked))
        self.btnFix.IsEnabled = bool(picked)

    # ----- events -----------------------------------------------------------
    def on_cell_changed(self, sender, args):
        if not self.busy and args.Column.ColumnName == "Pick":
            self.update_summary()

    def on_limit_changed(self, sender, args):
        self.check_loads()

    def on_filter_changed(self, sender, args):
        self.apply_filter()

    def set_classes(self, value):
        self.busy = True
        for box, _ in self.class_boxes.values():
            box.IsChecked = value
        self.busy = False
        self.apply_filter()

    def on_class_all(self, sender, args):
        self.set_classes(True)

    def on_class_none(self, sender, args):
        self.set_classes(False)

    def tick_shown(self, value):
        self.busy = True
        for row in self.rows():
            if row["Show"] and row["CanFix"]:
                row["Pick"] = value and parse_va(row["New"]) is not None
                row.EndEdit()
        self.busy = False
        self.update_summary()

    def on_tick(self, sender, args):
        self.tick_shown(True)

    def on_untick(self, sender, args):
        self.tick_shown(False)

    def on_select(self, sender, args):
        chosen = [self.loads[view["Index"]]
                  for view in self.dgRows.SelectedItems]
        if not chosen:
            forms.alert("Highlight one or more rows first (click, Ctrl+click).",
                        title=TITLE)
            return
        self.to_select = [i for load in chosen for i in load.element_ids]
        self.Close()

    def on_spare(self, sender, args):
        spare_form = SpareForm(self.loads)
        spare_form.show_dialog()
        if spare_form.to_select:
            self.to_select = spare_form.to_select
            self.Close()

    def on_fix(self, sender, args):
        changes, wrong = [], []
        for row in self.rows():
            if not (row["Pick"] and row["CanFix"]):
                continue
            load = self.loads[row["Index"]]
            new_va = parse_va(row["New"])
            if new_va is None:
                wrong.append(load.family)
            else:
                changes.append((load, new_va))
        if wrong:
            forms.alert("Type a valid new load in VA (500 or 0.5k) for:\n\n"
                        + "\n".join(wrong[:15]), title=TITLE)
            return
        # Two rows can never set one type parameter to different values.
        targets = {}
        for load, new_va in changes:
            if load.is_type:
                key = (id_value(load.symbol_id), id_value(load.parameter_id))
                if abs(targets.setdefault(key, new_va) - new_va) > 1e-6:
                    forms.alert("Different new values for the same type:\n\n"
                                + load.family, title=TITLE)
                    return
        if not changes:
            return
        lines = [
            "{} [{}, {} item(s)]: {} -> {}".format(
                load.family, load.scope, len(load.element_ids),
                va_text(load.va), va_text(new_va))
            for load, new_va in changes[:15]
        ]
        if len(changes) > 15:
            lines.append("... and {} more".format(len(changes) - 15))
        if forms.alert(
                "Change {} load(s)?\n\n{}\n\n'Type' changes every item of "
                "that type in the whole project. One Undo restores "
                "all.".format(len(changes), "\n".join(lines)),
                title=TITLE, yes=True, no=True):
            self.changes = changes
            self.Close()

    def on_cancel(self, sender, args):
        self.Close()


# =============================================================================
# MODEL CHANGE
# =============================================================================
def set_load(load, new_va):
    """Write and read back one row. Raises if any item does not take it."""
    target = from_va(new_va)
    for holder_id in load.holders():
        holder = doc.GetElement(holder_id)
        parameter = next(
            (p for p in holder.Parameters if p.Id == load.parameter_id), None)
        if parameter is None or parameter.IsReadOnly:
            raise ValueError("the parameter is read-only")
        if not parameter.Set(target):
            raise ValueError("Revit refused the value")
        if abs(to_va(parameter.AsDouble()) - new_va) > 0.01:
            raise ValueError("the value did not stay as set")


def panel_total_va(panel_id):
    panel = doc.GetElement(panel_id)
    parameter = panel.get_Parameter(
        DB.BuiltInParameter.RBS_ELEC_PANEL_TOTALLOAD_PARAM)
    if parameter is None or not parameter.HasValue:
        return None
    return to_va(parameter.AsDouble())


def fix_loads(changes):
    panels = {}
    for load, _ in changes:
        for key, (panel_id, name) in load.panels.items():
            if key not in panels:
                panels[key] = (panel_id, name, panel_total_va(panel_id))

    done, failures = [], []
    transaction = DB.Transaction(doc, "Correct suspicious loads")
    transaction.Start()
    try:
        for load, new_va in changes:
            step = DB.SubTransaction(doc)
            step.Start()
            try:
                set_load(load, new_va)
                step.Commit()
                done.append((load, new_va))
            except Exception as error:
                step.RollBack()
                failures.append("{}: {}".format(load.family, error))
        status = transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    if status != DB.TransactionStatus.Committed:
        forms.alert("Revit cancelled the change. Nothing was changed.",
                    title=TITLE, exitscript=True)

    if done:
        output.print_table(
            [[load.classification, load.family, load.scope,
              len(load.element_ids), va_text(load.va), va_text(new_va)]
             for load, new_va in done],
            title="Loads corrected",
            columns=["Classification", "Family : Type", "Applies to", "Qty",
                     "Before", "After"])
    if done and panels:
        output.print_table(
            [[name or "?", va_text(before), va_text(panel_total_va(panel_id)),
              output.linkify(panel_id)]
             for panel_id, name, before in sorted(
                 panels.values(), key=lambda p: p[1] or "")],
            title="DB total connected load",
            columns=["DB", "Before", "After", "Select"])
    for failure in failures:
        print("FAILED, left unchanged - " + failure)
    forms.alert(
        "{} load(s) corrected, {} failed.\n\nCheck the DB totals in the "
        "output window.".format(len(done), len(failures)), title=TITLE)


def main():
    loads = read_loads()
    if not loads:
        forms.alert("No electrical loads were found in this model.",
                    title=TITLE, exitscript=True)
    config = script.get_config()
    saved = config.get_option("limits", {})
    form = LoadCheckForm(loads, saved if isinstance(saved, dict) else {})
    form.show_dialog()

    limits = dict(saved) if isinstance(saved, dict) else {}
    limits.update(form.limits())
    config.limits = limits
    script.save_config()

    if form.to_select:
        uidoc.Selection.SetElementIds(List[DB.ElementId](form.to_select))
    elif form.changes:
        fix_loads(form.changes)


main()

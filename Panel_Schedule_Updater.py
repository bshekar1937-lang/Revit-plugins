# -*- coding: utf-8 -*-
__title__ = "Panel Schedule Updater"
__doc__ = (
    "Fill in panel schedules in one go, with a live preview: DB Description, "
    "AFDD and ELS Rating by board type (SMDB, PDB, LDB ...), Cable Type by "
    "panel name prefix, and Demand / Diversity Factor by panel schedule "
    "template with Total Diversified Load (MDIFL = MDL x DF)."
)

# =============================================================================
# PANEL SCHEDULE UPDATER  -  one window, three parts, live preview
# -----------------------------------------------------------------------------
# LEFT: options in three tabs (each can be switched on / off)
#
#   1. BOARD TYPES - by the board code in the Panel Name
#         [x] Code  DB Description               AFDD       ELS
#         [x] SMDB  SUB MAIN DISTRIBUTION BOARD  Unchanged
#         [x] PDB   SMALL POWER                  Yes        30mA
#         [x] LDB   LIGHTING                     No         30mA
#         [x] EDB   (blank = not written)        Unchanged  30mA
#      The Panel Name is split into letter groups ("GF-ESMDB-01" -> GF,
#      ESMDB); a group ENDING with a code matches it and the longest code
#      wins, so ESMDB -> SMDB (never MDB), EPDB -> PDB, PDB1 -> PDB,
#      EDB-A1-B02-01 -> EDB.
#      Names holding two different codes are skipped, never guessed.
#         Board         JAC_EL_LS_DBDescription  <- DB Description
#         Each circuit  JAC_EL_LS_AFDD (Yes/No)  <- AFDD
#                       ELS Rating               <- ELS (text, or number
#                                                   in mA / A)
#
#   2. CABLE TYPE - by how the Panel Name STARTS (longest prefix wins)
#         E -> Cu/XLPE/LSZH/Fire Rated     S -> Cu/XLPE/LSZH
#         M -> Cu/XLPE/LSZH
#      Written to JAC_EL_LS_CableType on the board (INCOMING row) and on
#      its circuits (OUTGOING rows). Spares only if ticked; spaces never.
#
#   3. DIVERSITY - by panel schedule template
#      Enter a Demand Factor and / or Diversity Factor (JAC_EL_DF) per
#      template; every board whose schedule uses that template gets it.
#      Total Diversified Load: MDIFL = MDL x DF (or MDL / DF) is written
#      after the factors. If MDIFL is a family formula it updates itself.
#
#   A blank cell / "Unchanged" / "(do not write)" leaves that value alone.
#   Parameter names are chosen per tab (editable lists of the model's
#   parameters). Everything is remembered for next time.
#
# RIGHT: live preview of every value - current, new and status:
#   Change (blue) / OK (green) / Keep (amber, filled and overwrite off) /
#   Skip (grey, with the reason). Search, "Changes only", "Hide skipped".
#
# Apply: ONE transaction - a single Undo (Ctrl+Z) reverts everything - and
# a report with clickable element links.
#
# Revit 2023 - 2027, pyRevit (IronPython or CPython engine).
#   - ElementId.IntegerValue was removed in Revit 2026: element_id_value().
#   - Units use UnitTypeId / SpecTypeId (available from Revit 2021).
# =============================================================================

import json
import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import (
    CircuitType, ElectricalSystemType, PanelScheduleView
)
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
NOT_USED = "(do not write)"
NO_TEMPLATE = "(no panel schedule)"
AFDD_OPTIONS = ["Yes", "No", "Unchanged"]
TDL_MODES = [("multiply", "MDIFL = MDL x DF"), ("divide", "MDIFL = MDL / DF")]
SETTINGS_KEY = "panel_schedule_updater_v3"

# =============================================================================
# DEFAULTS
# =============================================================================
DEFAULTS = {
    "types_on": True,
    "board_types": [
        # include, code, DB description, AFDD, ELS
        [True, "SMDB", "SUB MAIN DISTRIBUTION BOARD", "Unchanged", ""],
        [True, "PDB", "SMALL POWER", "Yes", "30mA"],
        [True, "LDB", "LIGHTING", "No", "30mA"],
        [True, "EDB", "", "Unchanged", "30mA"],
    ],
    "cable_on": True,
    "cable_rules": [
        ["E", "Cu/XLPE/LSZH/Fire Rated"],
        ["S", "Cu/XLPE/LSZH"],
        ["M", "Cu/XLPE/LSZH"],
    ],
    "cable_spares": False,
    "factor_on": True,
    "factor_values": {},          # {template: [demand, diversity]}
    "tdl_mode": "multiply",
    "overwrite": True,
    "names": {
        "description": "JAC_EL_LS_DBDescription",
        "afdd": "JAC_EL_LS_AFDD",
        "els": "ELS Rating",
        "cable_panel": "JAC_EL_LS_CableType",
        "cable_circuit": "JAC_EL_LS_CableType",
        "demand": NOT_USED,
        "diversity": "JAC_EL_DF",
        "tdl_target": "MDIFL",
        "tdl_source": "MDL",
    },
}

doc = revit.doc
uidoc = revit.uidoc
output = script.get_output()
config = script.get_config()

try:
    to_text = unicode          # IronPython 2.7
except NameError:
    to_text = str              # CPython 3


# =============================================================================
# Settings
# =============================================================================
def load_settings():
    settings = json.loads(json.dumps(DEFAULTS))
    try:
        stored = json.loads(config.get_option(SETTINGS_KEY, "") or "{}")
    except Exception:
        stored = {}
    for key, value in stored.items():
        if key == "names" and isinstance(value, dict):
            settings["names"].update(value)
        elif key in settings:
            settings[key] = value
    add_new_board_types(settings)
    return settings


# Board types added to DEFAULTS after a version people already use: put
# into their remembered list once (if they remove one later, it stays
# removed).
NEW_BOARD_TYPES = ("EDB",)
NEW_TYPES_KEY = SETTINGS_KEY + "_new_types"


def add_new_board_types(settings):
    try:
        done = set((config.get_option(NEW_TYPES_KEY, "") or "").split(","))
    except Exception:
        done = set()
    codes = set(str(row[1]).upper() for row in settings["board_types"]
                if len(row) > 1)
    added = False
    for default in DEFAULTS["board_types"]:
        code = default[1]
        if code in NEW_BOARD_TYPES and code not in done:
            if code not in codes:
                settings["board_types"].append(list(default))
            done.add(code)
            added = True
    if added:
        try:
            setattr(config, NEW_TYPES_KEY,
                    ",".join(sorted(c for c in done if c)))
            script.save_config()
        except Exception:
            pass


def save_settings(settings):
    try:
        setattr(config, SETTINGS_KEY, json.dumps(settings))
        script.save_config()
    except Exception:
        pass    # remembering settings is only a convenience


# =============================================================================
# Revit helpers
# =============================================================================
def element_id_value(element_id):
    """ElementId -> integer on every Revit version (2023 - 2027)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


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
    boards = [b for b in boards if isinstance(b, DB.FamilyInstance)]
    return sorted(boards, key=lambda b: panel_name(b).lower())


def selected_boards():
    elements = [doc.GetElement(element_id)
                for element_id in uidoc.Selection.GetElementIds()]
    return [element for element in elements if is_board(element)]


_circuit_cache = {}


def board_circuits(board):
    """Power circuits fed FROM this board (its panel schedule rows), in
    slot order. Spaces are skipped; spares are kept."""
    key = element_id_value(board.Id)
    if key in _circuit_cache:
        return _circuit_cache[key]
    circuits = []
    mep = board.MEPModel
    if mep is not None:
        try:
            systems = list(mep.GetAssignedElectricalSystems())
        except AttributeError:
            systems = list(mep.ElectricalSystems or [])
        for system in systems:
            base = system.BaseEquipment
            if base is None or base.Id != board.Id:
                continue
            try:
                if system.SystemType != ElectricalSystemType.PowerCircuit:
                    continue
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
    circuits.sort(key=order)
    _circuit_cache[key] = circuits
    return circuits


def is_spare(circuit):
    try:
        return circuit.CircuitType == CircuitType.Spare
    except AttributeError:
        return False


def circuit_label(circuit):
    try:
        number = circuit.CircuitNumber
    except Exception:
        number = ""
    return "Circuit {}".format(number or element_id_value(circuit.Id))


def template_of_boards():
    """{board id int: panel schedule template name}."""
    result = {}
    for view in DB.FilteredElementCollector(doc).OfClass(PanelScheduleView):
        try:
            if view.IsTemplate:
                continue
            board_id = element_id_value(view.GetPanel())
            template = doc.GetElement(view.GetTemplate())
        except Exception:
            continue
        if board_id not in result:
            result[board_id] = (template.Name if template is not None
                                else NO_TEMPLATE)
    return result


def collect_param_names(elements, storage_types, writable_only):
    names = set()
    for element in elements:
        for parameter in element.Parameters:
            try:
                if parameter.StorageType not in storage_types:
                    continue
                if writable_only and parameter.IsReadOnly:
                    continue
                names.add(parameter.Definition.Name)
            except Exception:
                continue
    return sorted(names, key=lambda n: n.lower())


def find_parameter(element, name, writable=True):
    """-> (parameter, None) or (None, reason)."""
    parameter = element.LookupParameter(name)
    if parameter is None:
        element_type = doc.GetElement(element.GetTypeId())
        if (element_type is not None
                and element_type.LookupParameter(name) is not None):
            return None, "'{}' is a TYPE parameter".format(name)
        return None, "no '{}' parameter".format(name)
    if writable and parameter.IsReadOnly:
        return None, "'{}' is read-only".format(name)
    return parameter, None


def data_type(parameter):
    try:
        return parameter.Definition.GetDataType()
    except Exception:
        return None


def is_spec(parameter, spec_name):
    try:
        spec = getattr(DB.SpecTypeId, spec_name)
        return data_type(parameter) == spec
    except Exception:
        return False


def is_yes_no(parameter):
    try:
        return data_type(parameter) == DB.SpecTypeId.Boolean.YesNo
    except Exception:
        return False


def current_display(parameter):
    if parameter is None or not parameter.HasValue:
        return ""
    if parameter.StorageType == DB.StorageType.String:
        return (parameter.AsString() or "").strip()
    if parameter.StorageType == DB.StorageType.Integer and is_yes_no(parameter):
        return "Yes" if parameter.AsInteger() == 1 else "No"
    return (parameter.AsValueString() or "").strip()


def same_raw(parameter, value):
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


# --- numbers (factors, loads) ------------------------------------------------
def parse_number(text):
    """'0.5', '0,5' -> 0.5 ; blank -> None ; bad -> ValueError."""
    text = (text or "").strip().replace(",", ".")
    if text == "":
        return None
    return float(text)


def first_number_in(text):
    """Leading number of a display string such as '37.82 kVA'."""
    match = re.search(r"-?[0-9]+(?:[.,][0-9]+)?", text or "")
    return float(match.group(0).replace(",", ".")) if match else None


def read_number(parameter):
    """Numeric value; apparent power is returned in kVA."""
    if parameter is None or not parameter.HasValue:
        return None
    storage = parameter.StorageType
    if storage == DB.StorageType.Double:
        if is_spec(parameter, "ApparentPower"):
            return DB.UnitUtils.ConvertFromInternalUnits(
                parameter.AsDouble(), DB.UnitTypeId.KilovoltAmperes)
        if is_spec(parameter, "Number") or data_type(parameter) is None:
            return parameter.AsDouble()
        value = first_number_in(parameter.AsValueString())
        return value if value is not None else parameter.AsDouble()
    if storage == DB.StorageType.Integer:
        return float(parameter.AsInteger())
    if storage == DB.StorageType.String:
        return first_number_in(parameter.AsString())
    return None


def write_number(parameter, value, decimals=2):
    storage = parameter.StorageType
    if storage == DB.StorageType.Double:
        if is_spec(parameter, "ApparentPower"):
            return parameter.Set(DB.UnitUtils.ConvertToInternalUnits(
                value, DB.UnitTypeId.KilovoltAmperes))
        if is_spec(parameter, "Number") or data_type(parameter) is None:
            return parameter.Set(float(value))
        if parameter.SetValueString(str(value)):
            return True
        return parameter.Set(float(value))
    if storage == DB.StorageType.Integer:
        return parameter.Set(int(round(value)))
    if storage == DB.StorageType.String:
        return parameter.Set("{0:.{1}f}".format(value, decimals))
    raise Exception("unsupported parameter storage")


def close(a, b):
    return a is not None and b is not None and abs(a - b) < 1e-6


def fmt(value):
    return "{:g}".format(round(value, 4)) if value is not None else ""


# --- value conversion for text-ish parameters: (value, error) ---------------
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
        return None, "'{}' is not a number".format(text)
    number = float(match.group(1))
    unit = (match.group(2) or "mA").lower()
    if storage == DB.StorageType.Double:
        if is_spec(parameter, "Current"):
            unit_id = (DB.UnitTypeId.Milliamperes if unit == "ma"
                       else DB.UnitTypeId.Amperes)
            return DB.UnitUtils.ConvertToInternalUnits(number, unit_id), None
        return number, None
    if storage == DB.StorageType.Integer and not is_yes_no(parameter):
        return int(round(number)), None
    return None, "cannot hold '{}'".format(text)


# =============================================================================
# Matching
# =============================================================================
def board_codes(name, codes):
    """Codes found in the Panel Name. Each letter group matches the LONGEST
    code it ends with: ESMDB -> SMDB, EPDB -> PDB, PDB1 -> PDB."""
    found = []
    longest_first = sorted(codes, key=len, reverse=True)
    for group in re.findall(r"[A-Z]+", name.upper()):
        for code in longest_first:
            if group.endswith(code):
                if code not in found:
                    found.append(code)
                break
    return found


def cable_rule_for(name, rules):
    """Longest matching prefix (case-insensitive) -> (prefix, cable type)."""
    upper = name.upper()
    best = None
    for prefix, value in rules:
        if upper.startswith(prefix.upper()):
            if best is None or len(prefix) > len(best[0]):
                best = (prefix, value)
    return best


# =============================================================================
# Plan - one row per value (and per skipped item)
# =============================================================================
class Row(object):
    def __init__(self, element, board, rule, item, label, parameter=None,
                 old="", new=None, new_display="", status="Skip", note="",
                 kind="set"):
        self.element = element
        self.board = board
        self.rule = rule
        self.item = item
        self.label = label
        self.parameter = parameter
        self.old = old
        self.new = new
        self.new_display = new_display
        self.status = status
        self.note = note
        self.kind = kind          # set / number / tdl


def build_plan(boards, plan, templates):
    """plan: options read from the window. -> (rows, circuits counted)."""
    rows = []
    names = plan["names"]
    overwrite = plan["overwrite"]
    circuits_seen = set()

    def add(element, board, rule, item, label, parameter, new, display,
            same, can_keep, kind="set", note=""):
        old = current_display(parameter)
        if same:
            status, note = "OK", note or "already set"
        elif can_keep and old and old not in ("-", "--") and not overwrite:
            status, note = "Keep", "already filled - overwrite is off"
        else:
            status = "Change"
        rows.append(Row(element, board, rule, item, label, parameter, old,
                        new, display, status, note, kind))

    def skip(element, board, rule, item, label, note):
        rows.append(Row(element, board, rule, item, label, note=note))

    def set_value(element, board, rule, item, label, name, convert,
                  display, can_keep):
        parameter, error = find_parameter(element, name)
        if parameter is not None:
            value, error = convert(parameter)
        if error:
            skip(element, board, rule, item, label, error)
            return
        add(element, board, rule, item, label, parameter, value, display,
            same_raw(parameter, value), can_keep)

    types = plan["types"]
    codes = [t["code"] for t in types]
    type_by_code = dict((t["code"], t) for t in types)

    for board in boards:
        name = panel_name(board)
        if not name:
            skip(board, "", "", "Board", "", "no panel name")
            continue
        circuits = board_circuits(board)

        # ---- 1. board types ---------------------------------------------
        if plan["types_on"]:
            found = board_codes(name, codes)
            if not found:
                skip(board, name, "", "Board", "Board type",
                     "no board code in panel name")
            elif len(found) > 1:
                skip(board, name, "/".join(found), "Board", "Board type",
                     "panel name holds more than one code")
            elif not type_by_code[found[0]]["include"]:
                skip(board, name, found[0], "Board", "Board type",
                     found[0] + " is not ticked")
            else:
                board_type = type_by_code[found[0]]
                code = board_type["code"]
                description = board_type["description"]
                if description:
                    set_value(board, name, code, "Board", "DB Description",
                              names["description"],
                              lambda p, d=description: text_value(p, d),
                              description, True)
                afdd, els = board_type["afdd"], board_type["els"]
                for circuit in circuits:
                    circuits_seen.add(element_id_value(circuit.Id))
                    item = circuit_label(circuit)
                    if afdd in ("Yes", "No"):
                        set_value(circuit, name, code, item, "AFDD",
                                  names["afdd"],
                                  lambda p, y=(afdd == "Yes"):
                                  afdd_value(p, y),
                                  afdd, False)
                    if els:
                        set_value(circuit, name, code, item, "ELS Rating",
                                  names["els"],
                                  lambda p, e=els: els_value(p, e),
                                  els, True)

        # ---- 2. cable type ----------------------------------------------
        if plan["cable_on"]:
            rule = cable_rule_for(name, plan["cable_rules"])
            if rule is None:
                skip(board, name, "", "Board", "Cable Type",
                     "no cable rule for this name")
            else:
                prefix, cable = rule
                tag = prefix + "*"
                if names["cable_panel"]:
                    set_value(board, name, tag, "Board (incoming)",
                              "Cable Type", names["cable_panel"],
                              lambda p, c=cable: text_value(p, c),
                              cable, True)
                if names["cable_circuit"]:
                    for circuit in circuits:
                        if is_spare(circuit) and not plan["cable_spares"]:
                            continue
                        circuits_seen.add(element_id_value(circuit.Id))
                        set_value(circuit, name, tag, circuit_label(circuit),
                                  "Cable Type", names["cable_circuit"],
                                  lambda p, c=cable: text_value(p, c),
                                  cable, True)

        # ---- 3. factors by template + total diversified load -----------
        if plan["factor_on"]:
            template = templates.get(element_id_value(board.Id), NO_TEMPLATE)
            demand, diversity = plan["factors"].get(template, (None, None))
            new_diversity = None
            for key, value, label in (("demand", demand, "Demand Factor"),
                                      ("diversity", diversity,
                                       "Diversity Factor")):
                if not names[key] or value is None:
                    continue
                parameter, error = find_parameter(board, names[key])
                if error:
                    skip(board, name, template, "Board", label, error)
                    continue
                add(board, name, template, "Board", label, parameter, value,
                    fmt(value), close(read_number(parameter), value), False,
                    kind="number")
                if key == "diversity":
                    new_diversity = value

            if names["tdl_target"]:
                tdl_row(board, name, template, names, plan["tdl_mode"],
                        new_diversity, add, skip)

    return rows, len(circuits_seen)


def tdl_inputs(board, names, diversity_override=None):
    """-> (mdl, df, target parameter, error)."""
    target, error = find_parameter(board, names["tdl_target"], writable=False)
    if error:
        return None, None, None, error
    source, error = find_parameter(board, names["tdl_source"], writable=False)
    if error:
        return None, None, target, error
    if not names["diversity"]:
        return None, None, target, "choose the diversity factor parameter"
    df = diversity_override
    if df is None:
        df_parameter, error = find_parameter(board, names["diversity"],
                                             writable=False)
        if error:
            return None, None, target, error
        df = read_number(df_parameter)
    mdl = read_number(source)
    if mdl is None:
        return None, None, target, "{} is empty".format(names["tdl_source"])
    if df is None:
        return None, None, target, "{} is empty".format(names["diversity"])
    return mdl, df, target, None


def tdl_value(mdl, df, mode):
    if mode == "divide":
        if df == 0:
            raise ValueError("diversity factor is 0")
        return mdl / df
    return mdl * df


def tdl_row(board, name, template, names, mode, new_diversity, add, skip):
    label = "Total Div. Load"
    mdl, df, target, error = tdl_inputs(board, names, new_diversity)
    if error:
        skip(board, name, template, "Board", label, error)
        return
    try:
        value = round(tdl_value(mdl, df, mode), 2)
    except ValueError as problem:
        skip(board, name, template, "Board", label, str(problem))
        return
    formula = "MDL {} x DF {}".format(fmt(mdl), fmt(df))
    if mode == "divide":
        formula = "MDL {} / DF {}".format(fmt(mdl), fmt(df))
    if target.IsReadOnly:
        add(board, name, template, "Board", label, target, value, fmt(value),
            True, False, kind="tdl",
            note="family formula - updates by itself")
        return
    add(board, name, template, "Board", label, target, value, fmt(value),
        close(read_number(target), value), False, kind="tdl", note=formula)


# =============================================================================
# Window
# =============================================================================
XAML = r"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        xmlns:sys="clr-namespace:System;assembly=mscorlib"
        Title="Panel Schedule Updater" Width="1360" Height="800"
        MinWidth="1040" MinHeight="600"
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
    <Style x:Key="Label" TargetType="TextBlock">
      <Setter Property="VerticalAlignment" Value="Center"/>
      <Setter Property="Margin" Value="0,0,8,0"/>
    </Style>
    <Style x:Key="PartSwitch" TargetType="CheckBox">
      <Setter Property="FontSize" Value="13"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Margin" Value="0,0,0,4"/>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="25"/>
      <Setter Property="IsEditable" Value="True"/>
      <Setter Property="Margin" Value="0,2"/>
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
      <Setter Property="Padding" Value="12,6"/>
      <Setter Property="Margin" Value="0,0,8,0"/>
      <Setter Property="MinWidth" Value="96"/>
    </Style>
    <Style x:Key="StatNumber" TargetType="TextBlock">
      <Setter Property="FontSize" Value="20"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
    </Style>
    <Style TargetType="DataGrid">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#DDE2EA"/>
      <Setter Property="GridLinesVisibility" Value="Horizontal"/>
      <Setter Property="HorizontalGridLinesBrush" Value="#EEF1F5"/>
      <Setter Property="HeadersVisibility" Value="Column"/>
      <Setter Property="RowHeight" Value="25"/>
      <Setter Property="AutoGenerateColumns" Value="False"/>
      <Setter Property="CanUserAddRows" Value="False"/>
      <Setter Property="CanUserDeleteRows" Value="False"/>
      <Setter Property="CanUserResizeRows" Value="False"/>
    </Style>
    <Style TargetType="DataGridColumnHeader">
      <Setter Property="Background" Value="#EEF2F7"/>
      <Setter Property="Foreground" Value="#3A4656"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Padding" Value="8,5"/>
      <Setter Property="BorderBrush" Value="#DDE2EA"/>
      <Setter Property="BorderThickness" Value="0,0,1,1"/>
    </Style>
    <Style TargetType="TabItem">
      <Setter Property="Padding" Value="14,6"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
    </Style>
  </Window.Resources>

  <DockPanel Margin="16">
    <StackPanel DockPanel.Dock="Top" Margin="0,0,0,12">
      <TextBlock Text="Panel Schedule Updater" FontSize="20"
                 FontWeight="SemiBold" Foreground="#1F2A3A"/>
      <TextBlock Style="{StaticResource Hint}"
                 Text="Set what each part writes on the left - the preview on the right updates as you go. Nothing changes in the model until you press Apply."/>
    </StackPanel>

    <Grid DockPanel.Dock="Bottom" Margin="0,12,0,0">
      <TextBlock x:Name="FooterText" VerticalAlignment="Center"
                 Style="{StaticResource Hint}"
                 Text="One transaction - a single Undo (Ctrl+Z) reverts everything."/>
      <StackPanel Orientation="Horizontal" HorizontalAlignment="Right">
        <Button x:Name="CancelButton" Content="Cancel" IsCancel="True"/>
        <Button x:Name="ApplyButton" Content="Apply" Margin="0"
                Style="{StaticResource Primary}"/>
      </StackPanel>
    </Grid>

    <Grid>
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="520"/>
        <ColumnDefinition Width="14"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>

      <!-- ======================= LEFT ======================= -->
      <DockPanel Grid.Column="0">
        <Border DockPanel.Dock="Top" Style="{StaticResource Card}" Margin="0,0,0,12">
          <Grid>
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="*"/>
              <ColumnDefinition Width="*"/>
            </Grid.ColumnDefinitions>
            <StackPanel>
              <TextBlock Text="Boards" Style="{StaticResource Heading}"/>
              <RadioButton x:Name="ScopeSelected" GroupName="Scope" Margin="0,2"/>
              <RadioButton x:Name="ScopeAll" GroupName="Scope" Margin="0,2"/>
            </StackPanel>
            <StackPanel Grid.Column="1">
              <TextBlock Text="Existing values" Style="{StaticResource Heading}"/>
              <CheckBox x:Name="OverwriteCheck" Margin="0,2"
                        Content="Overwrite filled text values"/>
              <TextBlock Style="{StaticResource Hint}" Margin="20,0,0,0" FontSize="11"
                         Text="Description, ELS, cable type. Off = only fill empty ones. AFDD and factors are always set."/>
            </StackPanel>
          </Grid>
        </Border>

        <TabControl x:Name="Tabs" Background="White" BorderBrush="#DDE2EA">
          <!-- 1. board types -->
          <TabItem Header="1. Board types">
            <ScrollViewer VerticalScrollBarVisibility="Auto">
              <StackPanel Margin="12">
                <CheckBox x:Name="TypesOn" Style="{StaticResource PartSwitch}"
                          Content="Update DB Description, AFDD and ELS Rating"/>
                <TextBlock Style="{StaticResource Hint}" Margin="0,0,0,8"
                           Text="The code is read from the Panel Name: GF-PDB-01, ESMDB-A1 (= SMDB), EPDB2 (= PDB). Blank cell / Unchanged = leave alone."/>
                <DataGrid x:Name="TypesGrid" Height="200"
                          SelectionMode="Single" SelectionUnit="FullRow">
                  <DataGrid.Columns>
                    <DataGridCheckBoxColumn Header="Use" Width="38"
                        Binding="{Binding Include, UpdateSourceTrigger=PropertyChanged}"/>
                    <DataGridTextColumn Header="Code" Width="56"
                        Binding="{Binding Code, UpdateSourceTrigger=PropertyChanged}"/>
                    <DataGridTextColumn Header="DB Description" Width="*"
                        Binding="{Binding Description, UpdateSourceTrigger=PropertyChanged}"/>
                    <DataGridComboBoxColumn Header="AFDD" Width="84"
                        ItemsSource="{StaticResource AfddOptions}"
                        SelectedItemBinding="{Binding AFDD, UpdateSourceTrigger=PropertyChanged}"/>
                    <DataGridTextColumn Header="ELS" Width="56"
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
                <TextBlock Text="Parameters" Style="{StaticResource Heading}" Margin="0,12,0,4"/>
                <Grid>
                  <Grid.ColumnDefinitions>
                    <ColumnDefinition Width="170"/>
                    <ColumnDefinition Width="*"/>
                  </Grid.ColumnDefinitions>
                  <Grid.RowDefinitions>
                    <RowDefinition/><RowDefinition/><RowDefinition/>
                  </Grid.RowDefinitions>
                  <TextBlock Text="DB Description (board)" Style="{StaticResource Label}"/>
                  <ComboBox x:Name="NameDescription" Grid.Column="1"/>
                  <TextBlock Grid.Row="1" Text="AFDD (circuit, Yes/No)" Style="{StaticResource Label}"/>
                  <ComboBox x:Name="NameAfdd" Grid.Row="1" Grid.Column="1"/>
                  <TextBlock Grid.Row="2" Text="ELS Rating (circuit)" Style="{StaticResource Label}"/>
                  <ComboBox x:Name="NameEls" Grid.Row="2" Grid.Column="1"/>
                </Grid>
              </StackPanel>
            </ScrollViewer>
          </TabItem>

          <!-- 2. cable type -->
          <TabItem Header="2. Cable type">
            <ScrollViewer VerticalScrollBarVisibility="Auto">
              <StackPanel Margin="12">
                <CheckBox x:Name="CableOn" Style="{StaticResource PartSwitch}"
                          Content="Update Cable Type by panel name"/>
                <TextBlock Style="{StaticResource Hint}" Margin="0,0,0,8"
                           Text="The longest prefix the Panel Name starts with wins (ESMDB... uses 'E' before 'S'). The board parameter feeds the INCOMING row; circuits (OUTGOING rows) follow the rule of the board they leave from."/>
                <DataGrid x:Name="CableGrid" Height="190"
                          SelectionMode="Single" SelectionUnit="FullRow">
                  <DataGrid.Columns>
                    <DataGridTextColumn Header="Name starts with" Width="120"
                        Binding="{Binding Prefix, UpdateSourceTrigger=PropertyChanged}"/>
                    <DataGridTextColumn Header="Cable type" Width="*"
                        Binding="{Binding Cable, UpdateSourceTrigger=PropertyChanged}"/>
                  </DataGrid.Columns>
                </DataGrid>
                <StackPanel Orientation="Horizontal" Margin="0,8,0,0">
                  <Button x:Name="AddRuleButton" Content="+ Add rule"/>
                  <Button x:Name="RemoveRuleButton" Content="Remove"/>
                  <Button x:Name="ResetRulesButton" Content="Reset defaults"/>
                </StackPanel>
                <TextBlock x:Name="CableWarning" Foreground="#B54708"
                           TextWrapping="Wrap" Margin="0,6,0,0"/>
                <CheckBox x:Name="CableSpares" Margin="0,8,0,0"
                          Content="Also write spare circuits (spaces are never written)"/>
                <TextBlock Text="Parameters" Style="{StaticResource Heading}" Margin="0,12,0,4"/>
                <Grid>
                  <Grid.ColumnDefinitions>
                    <ColumnDefinition Width="170"/>
                    <ColumnDefinition Width="*"/>
                  </Grid.ColumnDefinitions>
                  <Grid.RowDefinitions>
                    <RowDefinition/><RowDefinition/>
                  </Grid.RowDefinitions>
                  <TextBlock Text="Board (incoming)" Style="{StaticResource Label}"/>
                  <ComboBox x:Name="NameCablePanel" Grid.Column="1"/>
                  <TextBlock Grid.Row="1" Text="Circuits (outgoing)" Style="{StaticResource Label}"/>
                  <ComboBox x:Name="NameCableCircuit" Grid.Row="1" Grid.Column="1"/>
                </Grid>
              </StackPanel>
            </ScrollViewer>
          </TabItem>

          <!-- 3. diversity -->
          <TabItem Header="3. Diversity factor">
            <ScrollViewer VerticalScrollBarVisibility="Auto">
              <StackPanel Margin="12">
                <CheckBox x:Name="FactorOn" Style="{StaticResource PartSwitch}"
                          Content="Update factors by panel schedule template"/>
                <TextBlock Style="{StaticResource Hint}" Margin="0,0,0,8"
                           Text="Every board whose panel schedule uses a template gets that template's factors. Blank = leave alone. Revit's own Total Demand Factor is read-only and is not written."/>
                <DataGrid x:Name="FactorGrid" Height="190"
                          SelectionMode="Single" SelectionUnit="Cell">
                  <DataGrid.Columns>
                    <DataGridTextColumn Header="Panel schedule template" Width="*"
                        Binding="{Binding Template}" IsReadOnly="True"/>
                    <DataGridTextColumn Header="Boards" Width="54"
                        Binding="{Binding Boards}" IsReadOnly="True"/>
                    <DataGridTextColumn Header="Demand" Width="66"
                        Binding="{Binding Demand, UpdateSourceTrigger=PropertyChanged}"/>
                    <DataGridTextColumn Header="Diversity" Width="70"
                        Binding="{Binding Diversity, UpdateSourceTrigger=PropertyChanged}"/>
                  </DataGrid.Columns>
                </DataGrid>
                <TextBlock x:Name="FactorWarning" Foreground="#B54708"
                           TextWrapping="Wrap" Margin="0,6,0,0"/>
                <TextBlock Text="Parameters" Style="{StaticResource Heading}" Margin="0,12,0,4"/>
                <Grid>
                  <Grid.ColumnDefinitions>
                    <ColumnDefinition Width="170"/>
                    <ColumnDefinition Width="*"/>
                  </Grid.ColumnDefinitions>
                  <Grid.RowDefinitions>
                    <RowDefinition/><RowDefinition/><RowDefinition/>
                    <RowDefinition/><RowDefinition/>
                  </Grid.RowDefinitions>
                  <TextBlock Text="Demand factor" Style="{StaticResource Label}"/>
                  <ComboBox x:Name="NameDemand" Grid.Column="1"/>
                  <TextBlock Grid.Row="1" Text="Diversity factor" Style="{StaticResource Label}"/>
                  <ComboBox x:Name="NameDiversity" Grid.Row="1" Grid.Column="1"/>
                  <TextBlock Grid.Row="2" Text="Total diversified load" Style="{StaticResource Label}"/>
                  <ComboBox x:Name="NameTdlTarget" Grid.Row="2" Grid.Column="1"/>
                  <TextBlock Grid.Row="3" Text="Maximum demand load" Style="{StaticResource Label}"/>
                  <ComboBox x:Name="NameTdlSource" Grid.Row="3" Grid.Column="1"/>
                  <TextBlock Grid.Row="4" Text="Formula" Style="{StaticResource Label}"/>
                  <ComboBox x:Name="TdlMode" Grid.Row="4" Grid.Column="1" IsEditable="False"/>
                </Grid>
              </StackPanel>
            </ScrollViewer>
          </TabItem>
        </TabControl>
      </DockPanel>

      <!-- ======================= RIGHT: preview ======================= -->
      <Border Grid.Column="2" Style="{StaticResource Card}">
        <DockPanel>
          <TextBlock DockPanel.Dock="Top" Text="Preview" Style="{StaticResource Heading}"/>
          <WrapPanel DockPanel.Dock="Top" Margin="0,0,0,10">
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
          </WrapPanel>

          <Grid DockPanel.Dock="Top" Margin="0,0,0,8">
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="Auto"/>
              <ColumnDefinition Width="200"/>
              <ColumnDefinition Width="Auto"/>
              <ColumnDefinition Width="150"/>
              <ColumnDefinition Width="*"/>
              <ColumnDefinition Width="Auto"/>
            </Grid.ColumnDefinitions>
            <TextBlock Text="Search panel:" Style="{StaticResource Label}"/>
            <TextBox x:Name="SearchBox" Grid.Column="1" Padding="4,3"/>
            <TextBlock Grid.Column="2" Text="Parameter:" Style="{StaticResource Label}" Margin="14,0,8,0"/>
            <ComboBox x:Name="ParameterFilter" Grid.Column="3" IsEditable="False"/>
            <StackPanel Grid.Column="4" Orientation="Horizontal" Margin="14,0,0,0"
                        VerticalAlignment="Center">
              <CheckBox x:Name="ChangesOnly" Content="Changes only" Margin="0,0,14,0"/>
              <CheckBox x:Name="HideSkipped" Content="Hide skipped" IsChecked="True"/>
            </StackPanel>
            <Button x:Name="RefreshButton" Grid.Column="5" Content="Refresh" Margin="0"/>
          </Grid>

          <DataGrid x:Name="PreviewGrid" IsReadOnly="True" SelectionMode="Extended">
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
              <DataGridTextColumn Header="Panel Name" Binding="{Binding PanelName}" Width="120"/>
              <DataGridTextColumn Header="Rule" Binding="{Binding Rule}" Width="80"/>
              <DataGridTextColumn Header="Item" Binding="{Binding Item}" Width="100"/>
              <DataGridTextColumn Header="Parameter" Binding="{Binding Parameter}" Width="110"/>
              <DataGridTextColumn Header="Current" Binding="{Binding Current}" Width="*"/>
              <DataGridTextColumn Header="New" Binding="{Binding New}" Width="*" FontWeight="SemiBold"/>
              <DataGridTextColumn Header="Status" Binding="{Binding Status}" Width="58"/>
              <DataGridTextColumn Header="Note" Binding="{Binding Note}" Width="1.2*"/>
            </DataGrid.Columns>
          </DataGrid>
        </DockPanel>
      </Border>
    </Grid>
  </DockPanel>
</Window>
"""

ALL_PARAMETERS = "(all)"


def clr_type(name):
    return System.Type.GetType(name)


def is_null(value):
    return value is None or isinstance(value, System.DBNull)


def cell_text(row, column):
    value = row[column]
    return "" if is_null(value) else to_text(value).strip()


def live_rows(table):
    return [row for row in table.Rows
            if row.RowState != System.Data.DataRowState.Deleted]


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


def make_table(name, columns):
    table = DataTable(name)
    for column, type_name in columns:
        table.Columns.Add(column, clr_type(type_name))
    return table


class UpdaterWindow(forms.WPFWindow):
    def __init__(self, selected, everything, templates, settings, names):
        forms.WPFWindow.__init__(self, XAML, literal_string=True)
        self.selected = selected
        self.everything = everything
        self.templates = templates
        self.settings = settings
        self.rows = []
        self.plan = None
        self.circuit_count = 0
        self.board_count = 0
        self.apply = False
        self._refresh_pending = False
        self._ready = False
        self.preview_table = None

        # --- 1. board types ----------------------------------------------
        self.types_table = make_table("Types", [
            ("Include", "System.Boolean"), ("Code", "System.String"),
            ("Description", "System.String"), ("AFDD", "System.String"),
            ("ELS", "System.String")])
        self.fill_types(settings["board_types"])
        self.TypesGrid.ItemsSource = self.types_table.DefaultView
        self.TypesOn.IsChecked = bool(settings["types_on"])

        # --- 2. cable rules ----------------------------------------------
        self.cable_table = make_table("Cable", [
            ("Prefix", "System.String"), ("Cable", "System.String")])
        self.fill_rules(settings["cable_rules"])
        self.CableGrid.ItemsSource = self.cable_table.DefaultView
        self.CableOn.IsChecked = bool(settings["cable_on"])
        self.CableSpares.IsChecked = bool(settings["cable_spares"])

        # --- 3. factors by template -------------------------------------
        self.factor_table = make_table("Factors", [
            ("Template", "System.String"), ("Boards", "System.Int32"),
            ("Demand", "System.String"), ("Diversity", "System.String")])
        self.fill_factors(settings["factor_values"], names)
        self.FactorGrid.ItemsSource = self.factor_table.DefaultView
        self.FactorOn.IsChecked = bool(settings["factor_on"])
        for key, label in TDL_MODES:
            self.TdlMode.Items.Add(label)
        self.TdlMode.SelectedIndex = (1 if settings["tdl_mode"] == "divide"
                                      else 0)

        # --- parameter lists ---------------------------------------------
        chosen = settings["names"]
        self.combos = [
            ("description", self.NameDescription, names["board_text"], False),
            ("afdd", self.NameAfdd, names["circuit_all"], False),
            ("els", self.NameEls, names["circuit_all"], False),
            ("cable_panel", self.NameCablePanel, names["board_text"], True),
            ("cable_circuit", self.NameCableCircuit, names["circuit_text"],
             True),
            ("demand", self.NameDemand, names["board_writable"], True),
            ("diversity", self.NameDiversity, names["board_writable"], True),
            ("tdl_target", self.NameTdlTarget, names["board_all"], True),
            ("tdl_source", self.NameTdlSource, names["board_all"], False),
        ]
        for key, combo, items, optional in self.combos:
            if optional:
                combo.Items.Add(NOT_USED)
            for item in items:
                combo.Items.Add(item)
            combo.Text = chosen.get(key) or (NOT_USED if optional else "")

        # --- scope / options ---------------------------------------------
        self.ScopeSelected.Content = "Selected boards ({})".format(
            len(selected) if selected else "none selected")
        self.ScopeAll.Content = "Whole project ({})".format(len(everything))
        self.ScopeSelected.IsEnabled = bool(selected)
        if selected:
            self.ScopeSelected.IsChecked = True
        else:
            self.ScopeAll.IsChecked = True
        self.OverwriteCheck.IsChecked = bool(settings["overwrite"])

        self.ParameterFilter.Items.Add(ALL_PARAMETERS)
        self.ParameterFilter.SelectedIndex = 0

        # --- events ------------------------------------------------------
        for table in (self.types_table, self.cable_table, self.factor_table):
            table.ColumnChanged += self.on_changed
            table.RowDeleted += self.on_changed
        for box in (self.TypesOn, self.CableOn, self.FactorOn,
                    self.CableSpares, self.OverwriteCheck):
            box.Checked += self.on_changed
            box.Unchecked += self.on_changed
        for radio in (self.ScopeSelected, self.ScopeAll):
            radio.Checked += self.on_changed
        for key, combo, items, optional in self.combos:
            combo.SelectionChanged += self.on_changed
            combo.LostFocus += self.on_changed
        self.TdlMode.SelectionChanged += self.on_changed
        for box in (self.ChangesOnly, self.HideSkipped):
            box.Checked += self.on_filter
            box.Unchecked += self.on_filter
        self.SearchBox.TextChanged += self.on_filter
        self.ParameterFilter.SelectionChanged += self.on_filter
        self.AddTypeButton.Click += self.on_add_type
        self.RemoveTypeButton.Click += self.on_remove_type
        self.ResetTypesButton.Click += self.on_reset_types
        self.AddRuleButton.Click += self.on_add_rule
        self.RemoveRuleButton.Click += self.on_remove_rule
        self.ResetRulesButton.Click += self.on_reset_rules
        self.RefreshButton.Click += self.on_changed
        self.ApplyButton.Click += self.on_apply
        self.CancelButton.Click += self.on_cancel

        self._ready = True
        self.refresh()

    # ---- tables --------------------------------------------------------
    def fill_types(self, types):
        self.types_table.Rows.Clear()
        for include, code, description, afdd, els in types:
            row = self.types_table.NewRow()
            row["Include"] = bool(include)
            row["Code"] = code
            row["Description"] = description
            row["AFDD"] = afdd if afdd in AFDD_OPTIONS else "Unchanged"
            row["ELS"] = els
            self.types_table.Rows.Add(row)

    def fill_rules(self, rules):
        self.cable_table.Rows.Clear()
        for prefix, cable in rules:
            self.cable_table.Rows.Add(prefix, cable)

    def fill_factors(self, stored, names):
        """One row per template; remembered values, else the value all its
        boards already share."""
        groups = {}
        for board in self.everything:
            template = self.templates.get(element_id_value(board.Id),
                                          NO_TEMPLATE)
            groups.setdefault(template, []).append(board)
        for template in sorted(groups, key=lambda t: t.lower()):
            values = stored.get(template)
            if not values:
                values = []
                for key in ("demand", "diversity"):
                    name = self.settings["names"].get(key)
                    found = set()
                    for board in groups[template]:
                        parameter = (board.LookupParameter(name)
                                     if name and name != NOT_USED else None)
                        number = read_number(parameter)
                        found.add(None if number is None
                                  else round(number, 4))
                    only = found.pop() if len(found) == 1 else None
                    values.append(fmt(only))
            self.factor_table.Rows.Add(template, len(groups[template]),
                                       values[0], values[1])

    # ---- read options ------------------------------------------------------
    def combo_value(self, combo):
        text = (combo.Text or "").strip()
        return None if text in ("", NOT_USED) else text

    def read_plan(self):
        warnings = {"types": [], "cable": [], "factor": []}

        types, seen = [], set()
        for row in live_rows(self.types_table):
            code = cell_text(row, "Code").upper()
            if not code:
                if cell_text(row, "Description") or cell_text(row, "ELS"):
                    warnings["types"].append("A row has no code - ignored.")
                continue
            if not re.match(r"^[A-Z0-9]+$", code):
                warnings["types"].append(
                    "'{}': letters and digits only.".format(code))
                continue
            if code in seen:
                warnings["types"].append(
                    "'{}' is listed twice - first row used.".format(code))
                continue
            seen.add(code)
            include = row["Include"]
            afdd = cell_text(row, "AFDD") or "Unchanged"
            types.append(dict(
                include=False if is_null(include) else bool(include),
                code=code, description=cell_text(row, "Description"),
                afdd=afdd if afdd in AFDD_OPTIONS else "Unchanged",
                els=cell_text(row, "ELS")))

        rules = []
        for row in live_rows(self.cable_table):
            prefix, cable = cell_text(row, "Prefix"), cell_text(row, "Cable")
            if prefix and cable:
                rules.append((prefix, cable))
            elif prefix or cable:
                warnings["cable"].append(
                    "Rule '{}' / '{}' needs both a prefix and a cable type - "
                    "ignored.".format(prefix, cable))

        factors, factor_raw = {}, {}
        for row in live_rows(self.factor_table):
            template = cell_text(row, "Template")
            raw = [cell_text(row, "Demand"), cell_text(row, "Diversity")]
            values = []
            for text in raw:
                try:
                    number = parse_number(text)
                    if number is not None and number < 0:
                        raise ValueError
                except ValueError:
                    warnings["factor"].append(
                        "'{}': '{}' is not a valid factor - ignored."
                        .format(template, text))
                    number = None
                values.append(number)
            factors[template] = tuple(values)
            factor_raw[template] = raw

        names = dict((key, self.combo_value(combo))
                     for key, combo, items, optional in self.combos)
        plan = dict(
            types_on=bool(self.TypesOn.IsChecked), types=types,
            cable_on=bool(self.CableOn.IsChecked), cable_rules=rules,
            cable_spares=bool(self.CableSpares.IsChecked),
            factor_on=bool(self.FactorOn.IsChecked), factors=factors,
            tdl_mode=TDL_MODES[max(0, self.TdlMode.SelectedIndex)][0],
            overwrite=bool(self.OverwriteCheck.IsChecked), names=names)

        if plan["types_on"]:
            for key in ("description", "afdd", "els"):
                if not names[key]:
                    warnings["types"].append(
                        "Choose the {} parameter.".format(key))
                    names[key] = ""
        if plan["cable_on"] and not rules:
            warnings["cable"].append("Enter at least one cable rule.")
        if plan["factor_on"] and names["tdl_target"] and not names["tdl_source"]:
            warnings["factor"].append(
                "Choose the maximum demand load parameter for the total "
                "diversified load.")
            names["tdl_target"] = None
        return plan, warnings, factor_raw

    def boards(self):
        if self.ScopeSelected.IsChecked and self.selected:
            return self.selected
        return self.everything

    # ---- preview -----------------------------------------------------------
    def schedule_refresh(self):
        if self._refresh_pending or not self._ready:
            return
        self._refresh_pending = True
        self.Dispatcher.BeginInvoke(DispatcherPriority.Background,
                                    Action(self.refresh))

    def refresh(self):
        self._refresh_pending = False
        plan, warnings, factor_raw = self.read_plan()
        self.TypesWarning.Text = " ".join(warnings["types"])
        self.CableWarning.Text = " ".join(warnings["cable"])
        self.FactorWarning.Text = " ".join(warnings["factor"])
        self.plan, self.factor_raw = plan, factor_raw

        boards = self.boards()
        self.board_count = len(boards)
        self.rows, self.circuit_count = build_plan(boards, plan,
                                                   self.templates)
        table = make_table("Preview", [
            ("PanelName", "System.String"), ("Rule", "System.String"),
            ("Item", "System.String"), ("Parameter", "System.String"),
            ("Current", "System.String"), ("New", "System.String"),
            ("Status", "System.String"), ("Note", "System.String")])
        table.BeginLoadData()
        for row in self.rows:
            skipped = row.status == "Skip"
            table.Rows.Add(
                row.board or "-", row.rule or "-", row.item, row.label or "-",
                "" if skipped else (row.old or "(empty)"),
                "" if skipped else row.new_display, row.status, row.note)
        table.EndLoadData()
        self.preview_table = table
        self.PreviewGrid.ItemsSource = table.DefaultView

        labels = sorted(set(row.label for row in self.rows if row.label))
        current = self.ParameterFilter.SelectedItem
        self.ParameterFilter.SelectionChanged -= self.on_filter
        self.ParameterFilter.Items.Clear()
        self.ParameterFilter.Items.Add(ALL_PARAMETERS)
        for label in labels:
            self.ParameterFilter.Items.Add(label)
        self.ParameterFilter.SelectedItem = (current if current in labels
                                             else ALL_PARAMETERS)
        self.ParameterFilter.SelectionChanged += self.on_filter
        self.apply_filter()

        count = dict((s, 0) for s in ("Change", "OK", "Keep", "Skip"))
        for row in self.rows:
            count[row.status] += 1
        self.StatBoards.Text = str(self.board_count)
        self.StatCircuits.Text = str(self.circuit_count)
        self.StatChanges.Text = str(count["Change"])
        self.StatOk.Text = str(count["OK"])
        self.StatKeep.Text = str(count["Keep"])
        self.StatSkipped.Text = str(count["Skip"])
        changes = count["Change"]
        self.ApplyButton.Content = ("Apply {} change{}".format(
            changes, "" if changes == 1 else "s") if changes
            else "Nothing to apply")
        self.ApplyButton.IsEnabled = changes > 0

    def apply_filter(self):
        filters = []
        search = self.SearchBox.Text.strip()
        if search:
            filters.append("PanelName LIKE '%{}%'".format(escape_like(search)))
        parameter = self.ParameterFilter.SelectedItem
        if parameter and parameter != ALL_PARAMETERS:
            filters.append("Parameter = '{}'".format(
                to_text(parameter).replace("'", "''")))
        if self.ChangesOnly.IsChecked:
            filters.append("Status = 'Change'")
        elif self.HideSkipped.IsChecked:
            filters.append("Status <> 'Skip'")
        self.preview_table.DefaultView.RowFilter = " AND ".join(filters)

    # ---- events ----------------------------------------------------------
    def on_changed(self, sender, args):
        self.schedule_refresh()

    def on_filter(self, sender, args):
        if self._ready and self.preview_table is not None:
            self.apply_filter()

    def on_add_type(self, sender, args):
        self.types_table.Rows.Add(True, "", "", "Unchanged", "")

    def on_remove_type(self, sender, args):
        self.remove_selected(self.TypesGrid, self.types_table)

    def on_reset_types(self, sender, args):
        self.fill_types(DEFAULTS["board_types"])
        self.schedule_refresh()

    def on_add_rule(self, sender, args):
        self.cable_table.Rows.Add("", "")

    def on_remove_rule(self, sender, args):
        self.remove_selected(self.CableGrid, self.cable_table)

    def on_reset_rules(self, sender, args):
        self.fill_rules(DEFAULTS["cable_rules"])
        self.schedule_refresh()

    def remove_selected(self, grid, table):
        view = grid.SelectedItem
        if view is None:
            return
        grid.CommitEdit()
        view.Row.Delete()
        table.AcceptChanges()

    def on_apply(self, sender, args):
        for grid in (self.TypesGrid, self.CableGrid, self.FactorGrid):
            grid.CommitEdit()
        self.refresh()
        if not any(row.status == "Change" for row in self.rows):
            return
        plan = self.plan
        stored = dict(self.settings.get("factor_values") or {})
        stored.update(self.factor_raw)
        names = {}
        for key, combo, items, optional in self.combos:
            names[key] = plan["names"].get(key) or NOT_USED
        save_settings(dict(
            types_on=plan["types_on"],
            board_types=[[t["include"], t["code"], t["description"],
                          t["afdd"], t["els"]] for t in plan["types"]],
            cable_on=plan["cable_on"],
            cable_rules=[list(rule) for rule in plan["cable_rules"]],
            cable_spares=plan["cable_spares"],
            factor_on=plan["factor_on"], factor_values=stored,
            tdl_mode=plan["tdl_mode"], overwrite=plan["overwrite"],
            names=names))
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

all_circuits = [c for board in everything for c in board_circuits(board)]
parameter_names = {
    "board_text": collect_param_names(everything, [DB.StorageType.String],
                                      True),
    "board_writable": collect_param_names(
        everything, [DB.StorageType.Double, DB.StorageType.Integer,
                     DB.StorageType.String], True),
    "board_all": collect_param_names(
        everything, [DB.StorageType.Double, DB.StorageType.Integer,
                     DB.StorageType.String], False),
    "circuit_text": collect_param_names(all_circuits,
                                        [DB.StorageType.String], True),
    "circuit_all": collect_param_names(
        all_circuits, [DB.StorageType.Double, DB.StorageType.Integer,
                       DB.StorageType.String], True),
}

window = UpdaterWindow(selected_boards(), everything, template_of_boards(),
                       load_settings(), parameter_names)
window.ShowDialog()
if not window.apply:
    script.exit()

changes = [row for row in window.rows if row.status == "Change"]
updated, failed = [], []
transaction = DB.Transaction(doc, "Panel Schedule Updater")
transaction.Start()
try:
    for row in changes:
        if row.kind == "tdl":
            continue
        try:
            if row.kind == "number":
                ok = write_number(row.parameter, row.new)
            else:
                ok = row.parameter.Set(row.new)
            if ok is False:
                row.note = "Revit refused the value"
                failed.append(row)
            else:
                updated.append(row)
        except Exception as error:
            row.note = str(error)
            failed.append(row)

    # Total diversified load: recalculated from the real values once the
    # factors are in (formulas that use them update on Regenerate).
    tdl_rows = [row for row in changes if row.kind == "tdl"]
    if tdl_rows:
        doc.Regenerate()
        names = window.plan["names"]
        for row in tdl_rows:
            try:
                mdl, df, target, error = tdl_inputs(row.element, names)
                if error:
                    raise Exception(error)
                value = round(tdl_value(mdl, df, window.plan["tdl_mode"]), 2)
                row.new, row.new_display = value, fmt(value)
                write_number(target, value)
                updated.append(row)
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
    "**{}** value(s) updated - {} board(s), {} circuit(s) checked."
    .format(len(updated), window.board_count, window.circuit_count))
if updated:
    output.print_table(
        [[output.linkify(r.element.Id), r.board, r.rule, r.item, r.label,
          r.old or "-", r.new_display] for r in updated],
        columns=["Element", "Panel Name", "Rule", "Item", "Parameter",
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
           if row.status == "Skip" and row.rule]
if skipped:
    output.print_table(
        [[output.linkify(r.element.Id), r.board, r.rule, r.item,
          r.label or "-", r.note] for r in skipped],
        columns=["Element", "Panel Name", "Rule", "Item", "Parameter",
                 "Skipped because"],
        title="Skipped ({})".format(len(skipped)))

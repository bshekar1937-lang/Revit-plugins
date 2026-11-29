# -*- coding: utf-8 -*-
__title__ = "Panel Schedule\nto AutoCAD"
__doc__ = (
    "Export the circuits of the selected panel schedules to a CSV file. "
    "In AutoCAD, the routine PanelSchematic.lsp (command PSCHEM) reads the "
    "file and draws a schematic diagram of every panel using the breaker "
    "and title blocks that are already in your DWG."
)

# =============================================================================
# PANEL SCHEDULE TO AUTOCAD  -  step 1 of 2 (Revit side)
# -----------------------------------------------------------------------------
# What it does
#   1. You pick one or more panel schedules (all panel schedule views of the
#      project are listed; the active one is ticked).
#   2. Every slot of each schedule is read in the order the schedule shows
#      it: circuits, spares and spaces. Multi-pole circuits are listed once,
#      at their first slot.
#   3. One CSV row is written per circuit. Each row carries:
#        - panel values   : Panel Name, Panel Mains, Panel Voltage, Supply
#                           From, total loads, the feeder (circuit that
#                           supplies the panel), and every panel parameter
#                           as "Panel: <parameter name>";
#        - circuit values : Circuit Number, Load Name, Phase, Poles, Rating,
#                           Frame, Wire Size, loads (with and without
#                           units), and every other circuit parameter -
#                           shared parameters included - under its own name.
#      The file is UTF-8 and opens in Excel, so values can be checked or
#      corrected before the schematic is drawn.
#   4. In AutoCAD: APPLOAD  PanelSchematic.lsp  ->  PSCHEM  ->  pick the
#      CSV. Column names are used as {tokens} in the routine's settings
#      (e.g. "{Rating (A)}A {Poles}P"), so any column can feed a block
#      attribute or a line of the schematic table.
#
# Phase labels (L1/L2/L3, R/Y/B or A/B/C) are worked out from the slot
# numbers and the panel's configuration (one column / two columns across /
# two columns down), the same way Revit's panel schedule balances phases.
#
# Optional: give circuits a text parameter called "Schematic Block" to force
# the AutoCAD block used for that circuit (e.g. RCBO-1P). It is written to
# the "Block" column, which overrides the block rules in PanelSchematic.lsp.
#
# READ-ONLY - the Revit model is never changed.
#
# Revit versions: 2023, 2024, 2025, 2026, 2027 (pyRevit, IronPython engine).
#   - Element ids are read through element_id_value(): ElementId.IntegerValue
#     was removed in Revit 2026 (ElementId.Value exists from 2024).
#   - Units use UnitTypeId (available from Revit 2021).
# =============================================================================

import os
from collections import OrderedDict

from Autodesk.Revit import DB
from Autodesk.Revit.DB import Electrical as DBE
from pyrevit import forms, revit, script

import System


TITLE = "Panel Schedule to AutoCAD"
CSV_NEWLINE = u"\r\n"
SCHEMATIC_BLOCK_PARAMETER = "Schematic Block"

PHASE_STYLES = OrderedDict([
    ("L1 / L2 / L3", ("L1", "L2", "L3")),
    ("R / Y / B", ("R", "Y", "B")),
    ("A / B / C", ("A", "B", "C")),
])

# Panel configuration (RBS_ELEC_PANEL_CONFIGURATION_PARAM / PanelConfiguration)
ONE_COLUMN = 0
TWO_COLUMNS_ACROSS = 1
TWO_COLUMNS_DOWN = 2

DEFAULT_SETTINGS = {
    "phase_style": "L1 / L2 / L3",
    "folder": "",
}

try:
    TEXT_TYPE = unicode         # IronPython 2.7
except NameError:
    TEXT_TYPE = str             # IronPython 3


# =============================================================================
# Small helpers (no Revit document needed - tested outside Revit)
# =============================================================================
def to_text(value):
    """Any value -> single-line text (CSV rows are read line by line)."""
    if value is None:
        return u""
    if not isinstance(value, TEXT_TYPE):
        try:
            value = TEXT_TYPE(value)
        except Exception:
            value = u"{}".format(value)
    return u" ".join(value.replace(u"\r", u"\n").split(u"\n")).strip()


def number_text(value, digits=2):
    """20.0 -> '20', 1.2345 -> '1.23', '' when not a number."""
    try:
        number = round(float(value), digits)
    except (TypeError, ValueError):
        return u""
    text = u"{:.{}f}".format(number, digits)
    if u"." in text:
        text = text.rstrip(u"0").rstrip(u".")
    if text in (u"-0", u""):
        text = u"0"
    return text


def csv_field(value):
    text = to_text(value)
    if any(char in text for char in u',";\t') or text != text.strip():
        return u'"' + text.replace(u'"', u'""') + u'"'
    return text


def csv_text(columns, rows):
    """Header + one line per row (dicts keyed by column name)."""
    lines = [u",".join(csv_field(column) for column in columns)]
    for row in rows:
        lines.append(u",".join(
            csv_field(row.get(column, u"")) for column in columns
        ))
    return CSV_NEWLINE.join(lines) + CSV_NEWLINE


def slot_row(slot, configuration, max_slots):
    """Physical row (0 based) of a breaker slot in the panel."""
    if slot < 1:
        return 0
    if configuration == ONE_COLUMN:
        return slot - 1
    if configuration == TWO_COLUMNS_DOWN and max_slots > 1:
        half = (max_slots + 1) // 2
        return (slot - 1) % half
    return (slot - 1) // 2          # two columns, circuits across (default)


def phase_text(slot, poles, phase_count, configuration, max_slots, labels):
    """'L1', 'L2-L3', 'L1-L2-L3' ... for a circuit starting at slot."""
    if phase_count <= 1 or slot < 1:
        return labels[0] if slot >= 1 else u""
    phase_count = min(phase_count, len(labels))
    first = slot_row(slot, configuration, max_slots)
    used = set((first + index) % phase_count
               for index in range(max(1, min(poles or 1, phase_count))))
    return u"-".join(labels[index] for index in sorted(used))


def merge_columns(fixed, extra_names, prefix=u""):
    """Fixed columns first, then extra names (sorted) that are new."""
    columns = list(fixed)
    seen = set(column.upper() for column in columns)
    for name in sorted(set(extra_names), key=lambda text: text.upper()):
        column = prefix + name
        if column.upper() not in seen:
            seen.add(column.upper())
            columns.append(column)
    return columns


# =============================================================================
# Revit parameter access
# =============================================================================
def element_id_value(element_id):
    """ElementId -> integer on every Revit version (2023 - 2027)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def element_name(element):
    if element is None:
        return u""
    try:
        name = element.Name
        if name:
            return to_text(name)
    except Exception:
        pass
    parameter = element.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
    if parameter is not None and parameter.AsString():
        return to_text(parameter.AsString())
    return u""


def element_type(element):
    try:
        type_id = element.GetTypeId()
    except Exception:
        return None
    if type_id is None or type_id == DB.ElementId.InvalidElementId:
        return None
    return element.Document.GetElement(type_id)


def find_parameter(element, builtins=(), names=(), with_type=True):
    """First parameter found by BuiltInParameter name, then by its English
    name; the element's type is searched too. Missing enum members (older
    Revit versions) are skipped."""
    owners = [element]
    if with_type:
        owner_type = element_type(element)
        if owner_type is not None:
            owners.append(owner_type)
    for owner in owners:
        for builtin_name in builtins:
            builtin = getattr(DB.BuiltInParameter, builtin_name, None)
            if builtin is None:
                continue
            try:
                parameter = owner.get_Parameter(builtin)
            except Exception:
                parameter = None
            if parameter is not None:
                return parameter
        for name in names:
            try:
                parameter = owner.LookupParameter(name)
            except Exception:
                parameter = None
            if parameter is not None:
                return parameter
    return None


def has_value(parameter):
    if parameter is None:
        return False
    try:
        return parameter.HasValue
    except Exception:
        return True


def parameter_text(parameter):
    """The value as Revit displays it (with project units)."""
    if not has_value(parameter):
        return u""
    storage = parameter.StorageType
    if storage == DB.StorageType.String:
        return to_text(parameter.AsString())
    if storage == DB.StorageType.ElementId:
        element_id = parameter.AsElementId()
        if element_id is not None and element_id != DB.ElementId.InvalidElementId:
            element = parameter.Element.Document.GetElement(element_id)
            if element is not None:
                return element_name(element)
    try:
        text = parameter.AsValueString()
    except Exception:
        text = None
    if text:
        return to_text(text)
    if storage == DB.StorageType.Integer:
        return u"{}".format(parameter.AsInteger())
    if storage == DB.StorageType.Double:
        return number_text(parameter.AsDouble())
    return u""


def parameter_number(parameter, unit_name, digits=2):
    """A Double parameter converted to unit_name ('Amperes', 'Volts',
    'KilovoltAmperes', 'Kilowatts'...) without the unit symbol."""
    if not has_value(parameter):
        return u""
    if parameter.StorageType == DB.StorageType.Integer:
        return u"{}".format(parameter.AsInteger())
    if parameter.StorageType != DB.StorageType.Double:
        return u""
    value = parameter.AsDouble()
    unit = getattr(DB.UnitTypeId, unit_name, None)
    if unit is not None:
        try:
            value = DB.UnitUtils.ConvertFromInternalUnits(value, unit)
        except Exception:
            pass
    return number_text(value, digits)


def parameter_integer(parameter, default=0):
    if not has_value(parameter):
        return default
    try:
        if parameter.StorageType == DB.StorageType.Integer:
            return parameter.AsInteger()
        if parameter.StorageType == DB.StorageType.Double:
            return int(round(parameter.AsDouble()))
        return int(float(parameter.AsString() or parameter.AsValueString()))
    except Exception:
        return default


def all_parameter_values(element, prefix=u""):
    """{name: displayed value} for every parameter of the element and its
    type (instance values win). Used so shared / project parameters are
    available as columns without any configuration."""
    values = {}
    owners = [element]
    owner_type = element_type(element)
    if owner_type is not None:
        owners.append(owner_type)
    for owner in owners:
        try:
            parameters = list(owner.Parameters)
        except Exception:
            continue
        for parameter in parameters:
            try:
                name = to_text(parameter.Definition.Name)
            except Exception:
                continue
            key = prefix + name
            if not name or key in values:
                continue
            try:
                values[key] = parameter_text(parameter)
            except Exception:
                values[key] = u""
    return values


# =============================================================================
# Panel values
# =============================================================================
PANEL_COLUMNS = [
    "Panel Name", "Panel Schedule", "Panel Mains", "Panel Mains (A)",
    "Panel MCB Rating", "Panel MCB Rating (A)", "Panel Voltage",
    "Panel Distribution System", "Panel Phases", "Panel Wires",
    "Panel Supply From", "Panel Feed", "Panel Location",
    "Panel Short Circuit Rating", "Panel Total Connected Load",
    "Panel Total Connected Load (kVA)", "Panel Total Demand Load",
    "Panel Total Demand Load (kVA)", "Panel Total Connected Current (A)",
    "Panel Total Demand Current (A)", "Panel Circuits", "Panel Spares",
    "Panel Spaces", "Feeder Circuit", "Feeder Panel", "Feeder Rating",
    "Feeder Rating (A)", "Feeder Poles", "Feeder Wire Size",
    "Feeder Wire Type", "Feeder Length",
]


def distribution_system(panel):
    parameter = find_parameter(
        panel, ["RBS_FAMILY_CONTENT_DISTRIBUTION_SYSTEM"],
        ["Distribution System"]
    )
    if not has_value(parameter):
        return None
    if parameter.StorageType != DB.StorageType.ElementId:
        return None
    return panel.Document.GetElement(parameter.AsElementId())


def panel_phase_count(panel, system_type):
    count = parameter_integer(find_parameter(
        panel, ["RBS_ELEC_PANEL_NUMPHASES_PARAM"], ["Number of Phases"]
    ))
    if count:
        return count
    try:
        return 3 if "Three" in str(system_type.ElectricalPhase) else 1
    except Exception:
        return 3


def panel_wire_count(panel, system_type):
    count = parameter_integer(find_parameter(
        panel, ["RBS_ELEC_PANEL_NUMWIRES_PARAM"], ["Number of Wires"]
    ))
    if count:
        return count
    try:
        return int(system_type.NumWires)
    except Exception:
        return 0


def panel_voltage(panel, system_type):
    text = parameter_text(find_parameter(
        panel, ["RBS_ELEC_VOLTAGE"], ["Voltage"]
    ))
    if text:
        return text
    try:
        voltage = panel.Document.GetElement(system_type.VoltageLineToLine)
        return element_name(voltage)
    except Exception:
        return u""


def electrical_systems(panel):
    """(all systems connected to the panel, systems fed by the panel)."""
    model = panel.MEPModel
    if model is None:
        return [], []
    connected, assigned = [], []
    try:
        connected = list(model.GetElectricalSystems())
    except Exception:
        try:
            connected = list(model.ElectricalSystems or [])
        except Exception:
            connected = []
    try:
        assigned = list(model.GetAssignedElectricalSystems())
    except Exception:
        try:
            assigned = list(model.AssignedElectricalSystems or [])
        except Exception:
            assigned = [
                system for system in connected
                if system.BaseEquipment is not None
                and system.BaseEquipment.Id == panel.Id
            ]
    return connected, assigned


def feeder_of(panel, connected, assigned):
    assigned_ids = set(element_id_value(system.Id) for system in assigned)
    for system in connected:
        if element_id_value(system.Id) in assigned_ids:
            continue
        base = system.BaseEquipment
        if base is not None and base.Id == panel.Id:
            continue
        return system
    return None


def panel_values(panel, view, connected, assigned):
    system_type = distribution_system(panel)
    values = OrderedDict()

    def put(column, builtins, names=(), unit=None):
        parameter = find_parameter(panel, builtins, names)
        if unit:
            values[column] = parameter_number(parameter, unit)
        else:
            values[column] = parameter_text(parameter)

    put("Panel Name", ["RBS_ELEC_PANEL_NAME"], ["Panel Name"])
    if not values["Panel Name"]:
        values["Panel Name"] = element_name(panel)
    values["Panel Schedule"] = to_text(view.Name)
    put("Panel Mains", ["RBS_ELEC_MAINS"], ["Mains"])
    put("Panel Mains (A)", ["RBS_ELEC_MAINS"], ["Mains"], "Amperes")
    put("Panel MCB Rating", ["RBS_ELEC_PANEL_MCB_RATING_PARAM"],
        ["MCB Rating"])
    put("Panel MCB Rating (A)", ["RBS_ELEC_PANEL_MCB_RATING_PARAM"],
        ["MCB Rating"], "Amperes")
    values["Panel Voltage"] = panel_voltage(panel, system_type)
    values["Panel Distribution System"] = element_name(system_type)
    values["Panel Phases"] = u"{}".format(panel_phase_count(panel, system_type))
    wires = panel_wire_count(panel, system_type)
    values["Panel Wires"] = u"{}".format(wires) if wires else u""
    put("Panel Supply From", ["RBS_ELEC_PANEL_SUPPLY_FROM_PARAM"],
        ["Supply From"])
    put("Panel Feed", ["RBS_ELEC_PANEL_FEED_PARAM"], ["Feed"])
    put("Panel Location", ["RBS_ELEC_PANEL_LOCATION_PARAM"], ["Location"])
    put("Panel Short Circuit Rating", ["RBS_ELEC_SHORT_CIRCUIT_RATING"],
        ["Short Circuit Rating"])
    put("Panel Total Connected Load", ["RBS_ELEC_PANEL_TOTALLOAD_PARAM"],
        ["Total Connected"])
    put("Panel Total Connected Load (kVA)",
        ["RBS_ELEC_PANEL_TOTALLOAD_PARAM"], ["Total Connected"],
        "KilovoltAmperes")
    put("Panel Total Demand Load", ["RBS_ELEC_PANEL_TOTALESTLOAD_PARAM"],
        ["Total Estimated Demand", "Total Demand"])
    put("Panel Total Demand Load (kVA)",
        ["RBS_ELEC_PANEL_TOTALESTLOAD_PARAM"],
        ["Total Estimated Demand", "Total Demand"], "KilovoltAmperes")
    put("Panel Total Connected Current (A)",
        ["RBS_ELEC_PANEL_TOTAL_CONNECTED_CURRENT_PARAM"],
        ["Total Connected Current"], "Amperes")
    put("Panel Total Demand Current (A)",
        ["RBS_ELEC_PANEL_TOTAL_DEMAND_CURRENT_PARAM"],
        ["Total Estimated Demand Current", "Total Demand Current"],
        "Amperes")

    feeder = feeder_of(panel, connected, assigned)
    if feeder is not None:
        feeder_values = circuit_values(feeder)
        values["Feeder Circuit"] = feeder_values["Circuit Number"]
        values["Feeder Panel"] = to_text(_safe(lambda: feeder.PanelName))
        for column in ("Rating", "Rating (A)", "Poles", "Wire Size",
                       "Wire Type", "Length"):
            values["Feeder " + column] = feeder_values[column]
    return values


def _safe(getter, default=u""):
    try:
        value = getter()
    except Exception:
        return default
    return default if value is None else value


# =============================================================================
# Circuit values
# =============================================================================
CIRCUIT_COLUMNS = [
    "Seq", "Kind", "Slot", "Circuit Number", "Load Name", "Phase", "Poles",
    "Rating", "Rating (A)", "Frame", "Frame (A)", "Voltage", "Voltage (V)",
    "Apparent Load", "Apparent Load (kVA)", "True Load", "True Load (kW)",
    "Power Factor", "Apparent Current", "Apparent Current (A)", "Wire Size",
    "Wire Type", "Hot Conductors", "Neutral Conductors", "Ground Conductors",
    "Length", "Voltage Drop", "Number of Elements", "Load Classification",
    "Circuit Notes", "Comments", "Block", "Element Id",
]

# column -> (BuiltInParameter names, English parameter names, unit or None)
CIRCUIT_PARAMETERS = OrderedDict([
    ("Circuit Number", (["RBS_ELEC_CIRCUIT_NUMBER"], ["Circuit Number"], None)),
    ("Load Name", (["RBS_ELEC_CIRCUIT_NAME"], ["Load Name"], None)),
    ("Rating", (["RBS_ELEC_CIRCUIT_RATING_PARAM"], ["Rating"], None)),
    ("Rating (A)", (["RBS_ELEC_CIRCUIT_RATING_PARAM"], ["Rating"], "Amperes")),
    ("Frame", (["RBS_ELEC_CIRCUIT_FRAME_PARAM"], ["Frame"], None)),
    ("Frame (A)", (["RBS_ELEC_CIRCUIT_FRAME_PARAM"], ["Frame"], "Amperes")),
    ("Voltage", (["RBS_ELEC_VOLTAGE"], ["Voltage"], None)),
    ("Voltage (V)", (["RBS_ELEC_VOLTAGE"], ["Voltage"], "Volts")),
    ("Apparent Load", (["RBS_ELEC_APPARENT_LOAD"], ["Apparent Load"], None)),
    ("Apparent Load (kVA)", (["RBS_ELEC_APPARENT_LOAD"], ["Apparent Load"],
                             "KilovoltAmperes")),
    ("True Load", (["RBS_ELEC_TRUE_LOAD"], ["True Load"], None)),
    ("True Load (kW)", (["RBS_ELEC_TRUE_LOAD"], ["True Load"], "Kilowatts")),
    ("Power Factor", (["RBS_ELEC_POWER_FACTOR"], ["Power Factor"], None)),
    ("Apparent Current", (["RBS_ELEC_APPARENT_CURRENT_PARAM"],
                          ["Apparent Current"], None)),
    ("Apparent Current (A)", (["RBS_ELEC_APPARENT_CURRENT_PARAM"],
                              ["Apparent Current"], "Amperes")),
    ("Wire Size", (["RBS_ELEC_CIRCUIT_WIRE_SIZE_PARAM"], ["Wire Size"], None)),
    ("Wire Type", (["RBS_ELEC_CIRCUIT_WIRE_TYPE_PARAM"], ["Wire Type"], None)),
    ("Length", (["RBS_ELEC_CIRCUIT_LENGTH_PARAM"], ["Length"], None)),
    ("Voltage Drop", (["RBS_ELEC_VOLTAGE_DROP_PARAM"], ["Voltage Drop"], None)),
    ("Number of Elements", (["RBS_ELEC_CIRCUIT_NUMBER_OF_ELEMENTS_PARAM"],
                            ["Number of Elements"], None)),
    ("Load Classification", (["RBS_ELEC_LOAD_CLASSIFICATION",
                              "RBS_ELEC_CIRCUIT_LOAD_CLASSIFICATION_PARAM"],
                             ["Load Classification"], None)),
    ("Circuit Notes", (["RBS_ELEC_CIRCUIT_NOTES_PARAM"], ["Circuit Notes"],
                       None)),
    ("Comments", (["ALL_MODEL_INSTANCE_COMMENTS"], ["Comments"], None)),
    ("Block", ([], [SCHEMATIC_BLOCK_PARAMETER], None)),
])


def circuit_values(system):
    values = OrderedDict()
    for column, (builtins, names, unit) in CIRCUIT_PARAMETERS.items():
        parameter = find_parameter(system, builtins, names, with_type=False)
        if unit:
            values[column] = parameter_number(parameter, unit)
        else:
            values[column] = parameter_text(parameter)
    if not values["Circuit Number"]:
        values["Circuit Number"] = to_text(_safe(lambda: system.CircuitNumber))
    if not values["Load Name"]:
        values["Load Name"] = to_text(_safe(lambda: system.LoadName))
    poles = parameter_integer(find_parameter(
        system, ["RBS_ELEC_NUMBER_OF_POLES"], ["Number of Poles"], False
    )) or _safe(lambda: system.PolesNumber, 0)
    values["Poles"] = u"{}".format(poles) if poles else u""
    for column, attribute in (("Hot Conductors", "HotConductorsNumber"),
                              ("Neutral Conductors", "NeutralConductorsNumber"),
                              ("Ground Conductors", "GroundConductorsNumber")):
        values[column] = to_text(_safe(lambda: getattr(system, attribute)))
    values["Element Id"] = u"{}".format(element_id_value(system.Id))
    return values


def circuit_kind(system, spare=False, space=False):
    kind = u""
    if system is not None:
        kind = to_text(_safe(lambda: system.CircuitType)).upper()
    if kind in (u"SPARE", u"SPACE"):
        return kind
    if space:
        return u"SPACE"
    if spare:
        return u"SPARE"
    return u"CIRCUIT"


def scan_schedule(view):
    """{slot: {'circuit', 'spare', 'space'}} for every slot shown in the
    schedule body, read cell by cell."""
    slots = {}
    try:
        body = view.GetTableData().GetSectionData(DB.SectionType.Body)
        rows, columns = body.NumberOfRows, body.NumberOfColumns
    except Exception:
        return slots
    for row in range(rows):
        for column in range(columns):
            try:
                slot = view.GetSlotNumberByCell(row, column)
            except Exception:
                continue
            if slot is None or slot < 1:
                continue
            entry = slots.setdefault(
                slot, {"circuit": None, "spare": False, "space": False}
            )
            if entry["circuit"] is None:
                circuit = _safe(lambda: view.GetCircuitByCell(row, column),
                                None)
                if circuit is not None:
                    entry["circuit"] = circuit
            if entry["circuit"] is None:
                if _safe(lambda: view.IsSpare(row, column), False):
                    entry["spare"] = True
                if _safe(lambda: view.IsSpace(row, column), False):
                    entry["space"] = True
    return slots


def schedule_entries(view, assigned):
    """[(slot, circuit or None, kind)] in schedule order. Circuits fed by
    the panel that the schedule scan missed are added at their start slot."""
    entries = []
    seen = set()
    slots = scan_schedule(view)
    for slot in sorted(slots):
        entry = slots[slot]
        circuit = entry["circuit"]
        if circuit is not None:
            key = element_id_value(circuit.Id)
            if key in seen:
                continue            # next pole of a multi-pole circuit
            seen.add(key)
            start = _safe(lambda: circuit.StartSlot, slot) or slot
            entries.append((min(slot, start), circuit,
                            circuit_kind(circuit, entry["spare"],
                                         entry["space"])))
        elif entry["spare"] or entry["space"]:
            entries.append((slot, None,
                            circuit_kind(None, entry["spare"],
                                         entry["space"])))
    for circuit in assigned:
        key = element_id_value(circuit.Id)
        if key in seen:
            continue
        seen.add(key)
        entries.append((_safe(lambda: circuit.StartSlot, 0) or 0, circuit,
                        circuit_kind(circuit)))
    entries.sort(key=lambda item: item[0])
    return entries


def panel_rows(view, phase_labels):
    """(panel name, [row dict]) for one panel schedule view."""
    panel = view.Document.GetElement(view.GetPanel())
    if panel is None:
        return None, []
    connected, assigned = electrical_systems(panel)
    panel_info = panel_values(panel, view, connected, assigned)
    panel_extra = all_parameter_values(panel, prefix=u"Panel: ")

    phase_count = int(panel_info["Panel Phases"] or 3)
    configuration = parameter_integer(find_parameter(
        panel, ["RBS_ELEC_PANEL_CONFIGURATION_PARAM"], ["Panel Configuration"]
    ), TWO_COLUMNS_ACROSS)
    max_slots = parameter_integer(find_parameter(
        panel, ["RBS_ELEC_MAX_POLE_BREAKERS"], ["Max #1 Pole Breakers"]
    ), 0)

    rows = []
    counts = {u"CIRCUIT": 0, u"SPARE": 0, u"SPACE": 0}
    for slot, circuit, kind in schedule_entries(view, assigned):
        row = OrderedDict()
        if circuit is not None:
            row.update(all_parameter_values(circuit))
            row.update(circuit_values(circuit))
        poles = int(row.get("Poles") or 1)      # empty slot: one pole wide
        row["Kind"] = kind
        row["Slot"] = u"{}".format(slot) if slot else u""
        row["Phase"] = phase_text(slot, poles, phase_count, configuration,
                                  max_slots, phase_labels)
        if not row.get("Load Name") and kind != u"CIRCUIT":
            row["Load Name"] = kind
        counts[kind] = counts.get(kind, 0) + 1
        rows.append(row)

    panel_info["Panel Circuits"] = u"{}".format(counts[u"CIRCUIT"])
    panel_info["Panel Spares"] = u"{}".format(counts[u"SPARE"])
    panel_info["Panel Spaces"] = u"{}".format(counts[u"SPACE"])
    for index, row in enumerate(rows):
        row["Seq"] = u"{}".format(index + 1)
        row.update(panel_extra)
        row.update(panel_info)
    return panel_info["Panel Name"], rows


def export_rows(views, phase_labels):
    """(columns, rows, [(panel name, circuit count)], [problems])."""
    all_rows, panels, problems = [], [], []
    circuit_names, panel_names = set(), set()
    for view in views:
        try:
            name, rows = panel_rows(view, phase_labels)
        except Exception as error:
            problems.append(u"{}: {}".format(to_text(view.Name), error))
            continue
        if name is None:
            problems.append(u"{}: the panel was not found.".format(
                to_text(view.Name)))
            continue
        if not rows:
            problems.append(u"{}: no circuits, spares or spaces.".format(name))
            continue
        panels.append((name, len(rows)))
        for row in rows:
            for key in row:
                if key.startswith(u"Panel: "):
                    panel_names.add(key[len(u"Panel: "):])
                else:
                    circuit_names.add(key)
        all_rows.extend(rows)
    columns = list(PANEL_COLUMNS)
    columns = merge_columns(columns + CIRCUIT_COLUMNS, circuit_names)
    columns = merge_columns(columns, panel_names, prefix=u"Panel: ")
    return columns, all_rows, panels, problems


# =============================================================================
# User interface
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


def panel_schedule_views(document):
    views = []
    for view in DB.FilteredElementCollector(document).OfClass(
            DBE.PanelScheduleView):
        try:
            if view.IsPanelScheduleTemplate():
                continue
        except Exception:
            pass
        views.append(view)
    return sorted(views, key=lambda item: to_text(item.Name).upper())


class ScheduleItem(forms.TemplateListItem):
    @property
    def name(self):
        return to_text(self.item.Name)


def write_csv(path, text):
    System.IO.File.WriteAllText(path, text, System.Text.UTF8Encoding(True))


def main():
    doc = revit.doc
    settings, config = load_settings()

    views = panel_schedule_views(doc)
    if not views:
        forms.alert("This project has no panel schedules.\n\n"
                    "Create them first (Analyze > Panel Schedules).",
                    title=TITLE, warn_icon=True)
        return

    active_id = element_id_value(doc.ActiveView.Id)
    items = [ScheduleItem(view, checked=(element_id_value(view.Id) == active_id))
             for view in views]
    chosen = forms.SelectFromList.show(
        items, title=TITLE + " - panel schedules", multiselect=True,
        button_name="Next", width=520, height=600
    )
    if not chosen:
        return

    styles = list(PHASE_STYLES.keys())
    if settings["phase_style"] in styles:
        styles.remove(settings["phase_style"])
        styles.insert(0, settings["phase_style"])
    style = forms.CommandSwitchWindow.show(
        styles, message="Phase labels to use on the schematic:"
    )
    if not style:
        return

    folder = settings["folder"]
    if not folder or not os.path.isdir(folder):
        folder = os.path.dirname(doc.PathName or "") or ""
    path = forms.save_file(file_ext="csv", default_name="Panel_Schedules.csv",
                           init_dir=folder)
    if not path:
        return

    columns, rows, panels, problems = export_rows(chosen, PHASE_STYLES[style])
    if not rows:
        forms.alert("Nothing was exported.\n\n" + "\n".join(problems),
                    title=TITLE, warn_icon=True)
        return
    try:
        write_csv(path, csv_text(columns, rows))
    except Exception as error:
        forms.alert("Could not write the file - is it open in Excel?\n\n"
                    "{}\n\n{}".format(path, error),
                    title=TITLE, warn_icon=True)
        return

    settings["phase_style"] = style
    settings["folder"] = os.path.dirname(path)
    save_settings(config, settings)

    summary = [u"{} panel(s), {} row(s) written to:".format(
        len(panels), len(rows)), path, u""]
    summary.extend(u"  {}  -  {} circuit row(s)".format(name, count)
                   for name, count in panels)
    if problems:
        summary.append(u"")
        summary.append(u"Skipped:")
        summary.extend(u"  - " + problem for problem in problems)
    summary.extend([
        u"",
        u"Next, in AutoCAD (the DWG that holds your blocks):",
        u"  1. APPLOAD  ->  PanelSchematic.lsp",
        u"  2. PSBLOCKS  lists your block names and attribute tags",
        u"     (set them once in the SETTINGS part of the .lsp file)",
        u"  3. PSCHEM  ->  pick this CSV  ->  pick a point",
    ])
    choice = forms.alert(u"\n".join(summary), title=TITLE,
                         options=["Open folder", "Close"])
    if choice == "Open folder":
        try:
            System.Diagnostics.Process.Start(
                "explorer.exe", u'/select,"{}"'.format(path))
        except Exception:
            pass


if __name__ == "__main__":
    main()

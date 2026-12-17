# -*- coding: utf-8 -*-
__title__ = "Panel Schedule Updater"
__doc__ = (
    "Fill in the panel schedule from the Panel Name of each board: "
    "DB Description (PDB = 'SMALL POWER', LDB = 'LIGHTING'), plus the "
    "AFDD (Yes/No, picked when you run it) and ELS Rating (30mA) of every "
    "circuit on the board. Works on the selected boards, or on every board "
    "in the project when nothing is selected."
)

# =============================================================================
# PANEL SCHEDULE UPDATER  -  DB description, AFDD and ELS rating
# -----------------------------------------------------------------------------
# What it does
#   1. Collects electrical equipment (distribution boards): the current
#      selection, or every board in the project if nothing is selected.
#   2. Reads each board's Panel Name (the <Panel Name> field of the panel
#      schedule header) and looks for a board-type code in it:
#         PDB  -> SMALL POWER
#         LDB  -> LIGHTING
#      The code must stand on its own in the name, separated by anything that
#      is not a letter, e.g. "PDB-01", "GF-LDB-2", "L01 PDB A", "PDB1".
#      "SLDB" or "PDBX" are NOT matched. Names holding both codes are skipped
#      and reported, never guessed.
#   3. BOARD (panel schedule header):
#         JAC_EL_LS_DBDescription  <- SMALL POWER / LIGHTING
#   4. EVERY CIRCUIT on that board (panel schedule rows; spares included,
#      spaces skipped):
#         JAC_EL_LS_AFDD  (Yes/No) <- picked in a dialog when you run it:
#                                     PDB Yes + LDB No, Yes on all, No on
#                                     all, PDB No + LDB Yes, or unchanged
#         ELS Rating               <- 30mA
#      ELS Rating is written to suit the parameter: as text "30mA", or as a
#      number (30 mA for a Current parameter, otherwise 30).
#   5. If any description / ELS Rating already holds a different value, you
#      choose to overwrite it or only fill empty ones.
#   6. A report lists everything: updated, kept, skipped and why.
#
# MODIFIES THE MODEL - one transaction; a single Undo (Ctrl+Z) reverts it.
# Only the three parameters above are ever written.
#
# To change board codes, texts, parameter names or the ELS value, edit the
# SETTINGS block below.
#
# Revit versions: 2023, 2024, 2025, 2026, 2027 (pyRevit, IronPython engine).
#   - Element ids are read through element_id_value(): ElementId.IntegerValue
#     was removed in Revit 2026 (ElementId.Value exists from 2024).
#   - Units use UnitTypeId / SpecTypeId (available from Revit 2021).
# =============================================================================

import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import CircuitType
from pyrevit import forms, revit, script

TITLE = __title__

# =============================================================================
# SETTINGS
# =============================================================================
# Board-type code found in the Panel Name -> DB description to write.
DESCRIPTIONS = [
    ("PDB", "SMALL POWER"),
    ("LDB", "LIGHTING"),
]

DESCRIPTION_PARAMETER = "JAC_EL_LS_DBDescription"   # on the board
AFDD_PARAMETER = "JAC_EL_LS_AFDD"                    # on each circuit, Yes/No
ELS_PARAMETER = "ELS Rating"                         # on each circuit
ELS_VALUE_MA = 30                                    # 30mA
ELS_TEXT = "30mA"                                    # used if it is text

# AFDD choices shown in the dialog -> {board code: True/False}.
# A code missing from the dict is left unchanged.
AFDD_CHOICES = [
    ("PDB Yes, LDB No", {"PDB": True, "LDB": False}),
    ("Yes on all circuits", {"PDB": True, "LDB": True}),
    ("No on all circuits", {"PDB": False, "LDB": False}),
    ("PDB No, LDB Yes", {"PDB": False, "LDB": True}),
    ("Leave AFDD unchanged", {}),
]

doc = revit.doc
uidoc = revit.uidoc
output = script.get_output()


# =============================================================================
# Helpers
# =============================================================================
def element_id_value(element_id):
    """ElementId -> integer on every Revit version (2023 - 2027)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def code_pattern(code):
    """Match the code as its own word: not preceded or followed by a letter.
    Digits may follow directly ("PDB1"), letters may not ("PDBX")."""
    return re.compile(r"(?<![A-Z]){}(?![A-Z])".format(re.escape(code)),
                      re.IGNORECASE)


PATTERNS = [(code, code_pattern(code), text) for code, text in DESCRIPTIONS]


def panel_name(board):
    parameter = board.get_Parameter(DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
    if parameter is None or not parameter.HasValue:
        return ""
    return (parameter.AsString() or "").strip()


def description_for(name):
    """-> (description, code) or (None, reason)."""
    found = [(code, text) for code, pattern, text in PATTERNS
             if pattern.search(name)]
    if not found:
        return None, "no {} in panel name".format(
            " / ".join(code for code, _ in DESCRIPTIONS))
    texts = set(text for _, text in found)
    if len(texts) > 1:
        return None, "panel name holds more than one code ({})".format(
            ", ".join(code for code, _ in found))
    return found[0][1], found[0][0]


def is_board(element):
    category = element.Category
    return (isinstance(element, DB.FamilyInstance)
            and category is not None
            and element_id_value(category.Id)
            == int(DB.BuiltInCategory.OST_ElectricalEquipment))


def collect_boards():
    selected = [doc.GetElement(element_id)
                for element_id in uidoc.Selection.GetElementIds()]
    selected = [element for element in selected if is_board(element)]
    if selected:
        return selected, "selected"
    boards = (DB.FilteredElementCollector(doc)
              .OfCategory(DB.BuiltInCategory.OST_ElectricalEquipment)
              .WhereElementIsNotElementType()
              .ToElements())
    return [board for board in boards
            if isinstance(board, DB.FamilyInstance)], "all"


def board_circuits(board):
    """Circuits fed FROM this board (its panel schedule rows), in circuit
    order. Spaces are skipped; spares are kept."""
    mep = board.MEPModel
    if mep is None:
        return []
    try:
        systems = list(mep.GetAssignedElectricalSystems())
    except AttributeError:
        systems = list(mep.ElectricalSystems or [])
    circuits = []
    for system in systems:
        base = system.BaseEquipment
        if base is None or base.Id != board.Id:
            continue
        try:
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
    return sorted(circuits, key=order)


def circuit_label(circuit):
    try:
        number = circuit.CircuitNumber
    except Exception:
        number = ""
    return "Circuit {}".format(number or element_id_value(circuit.Id))


def find_parameter(element, name):
    """-> (parameter, None) or (None, reason)."""
    parameter = element.LookupParameter(name)
    if parameter is None:
        element_type = doc.GetElement(element.GetTypeId())
        if (element_type is not None
                and element_type.LookupParameter(name) is not None):
            return None, ("{} is a TYPE parameter - make it an instance "
                          "parameter".format(name))
        return None, "no {} parameter".format(name)
    if parameter.IsReadOnly:
        return None, "{} is read-only".format(name)
    return parameter, None


def is_yes_no(parameter):
    try:
        return parameter.Definition.GetDataType() == DB.SpecTypeId.Boolean.YesNo
    except AttributeError:
        return parameter.Definition.ParameterType == DB.ParameterType.YesNo


def is_current(parameter):
    try:
        return parameter.Definition.GetDataType() == DB.SpecTypeId.Current
    except AttributeError:
        return False


def current_display(parameter):
    """Value as the user sees it, '' when empty."""
    if not parameter.HasValue:
        return ""
    if parameter.StorageType == DB.StorageType.String:
        return (parameter.AsString() or "").strip()
    if parameter.StorageType == DB.StorageType.Integer and is_yes_no(parameter):
        return "Yes" if parameter.AsInteger() == 1 else "No"
    return (parameter.AsValueString() or "").strip()


# Each change: dict(element, board, item, label, parameter, old, new,
#                   new_display, ask) - 'ask' = an existing different value
# that the user may choose to keep.
def plan_text(parameter, text):
    if parameter.StorageType != DB.StorageType.String:
        return None, "not a text parameter"
    return text, None


def plan_els(parameter):
    storage = parameter.StorageType
    if storage == DB.StorageType.String:
        return ELS_TEXT, ELS_TEXT, None
    if storage == DB.StorageType.Double:
        if is_current(parameter):
            value = DB.UnitUtils.ConvertToInternalUnits(
                float(ELS_VALUE_MA), DB.UnitTypeId.Milliamperes)
        else:
            value = float(ELS_VALUE_MA)
        return value, ELS_TEXT, None
    if storage == DB.StorageType.Integer and not is_yes_no(parameter):
        return int(ELS_VALUE_MA), ELS_TEXT, None
    return None, None, "{} cannot hold {}".format(ELS_PARAMETER, ELS_TEXT)


def plan_afdd(parameter, value):
    if parameter.StorageType == DB.StorageType.Integer:
        return (1 if value else 0), None
    if parameter.StorageType == DB.StorageType.String:
        return ("Yes" if value else "No"), None
    return None, "{} is not a Yes/No parameter".format(AFDD_PARAMETER)


def same_value(parameter, new_value, new_display):
    storage = parameter.StorageType
    if not parameter.HasValue:
        return False
    if storage == DB.StorageType.String:
        return (parameter.AsString() or "").strip() == new_value
    if storage == DB.StorageType.Integer:
        return parameter.AsInteger() == new_value
    if storage == DB.StorageType.Double:
        return abs(parameter.AsDouble() - new_value) < 1e-9
    return False


# =============================================================================
# Pick AFDD option
# =============================================================================
boards, scope = collect_boards()
if not boards:
    forms.alert("No electrical equipment (distribution boards) found.",
                title=TITLE, exitscript=True)

afdd_label = forms.CommandSwitchWindow.show(
    [label for label, _ in AFDD_CHOICES],
    message="AFDD ({}) for the circuits of PDB / LDB boards:".format(
        AFDD_PARAMETER),
)
if not afdd_label:
    script.exit()
afdd_map = dict(AFDD_CHOICES)[afdd_label]

# =============================================================================
# Plan
# =============================================================================
changes = []
skipped = []        # (element, board name, item, reason)
correct = 0
circuit_count = 0


def add_change(element, board, item, label, parameter, new_value,
               new_display, can_keep):
    global correct
    if same_value(parameter, new_value, new_display):
        correct += 1
        return
    old = current_display(parameter)
    changes.append(dict(
        element=element, board=board, item=item, label=label,
        parameter=parameter, old=old, new=new_value,
        new_display=new_display, ask=bool(can_keep and old),
    ))


for board in boards:
    name = panel_name(board)
    if not name:
        skipped.append((board, name, "Board", "no panel name"))
        continue
    description, code = description_for(name)
    if description is None:
        skipped.append((board, name, "Board", code))
        continue

    # --- board: DB description -------------------------------------------
    parameter, reason = find_parameter(board, DESCRIPTION_PARAMETER)
    if parameter is not None:
        value, reason = plan_text(parameter, description)
    if reason:
        skipped.append((board, name, "Board", reason))
    else:
        add_change(board, name, "Board", "DB Description", parameter,
                   value, value, True)

    # --- circuits: AFDD + ELS rating --------------------------------------
    circuits = board_circuits(board)
    if not circuits:
        skipped.append((board, name, "Circuits", "no circuits on this board"))
    for circuit in circuits:
        circuit_count += 1
        item = circuit_label(circuit)

        if code in afdd_map:
            parameter, reason = find_parameter(circuit, AFDD_PARAMETER)
            if parameter is not None:
                value, reason = plan_afdd(parameter, afdd_map[code])
            if reason:
                skipped.append((circuit, name, item, reason))
            else:
                add_change(circuit, name, item, "AFDD", parameter, value,
                           "Yes" if afdd_map[code] else "No", False)

        parameter, reason = find_parameter(circuit, ELS_PARAMETER)
        if parameter is not None:
            value, display, reason = plan_els(parameter)
        if reason:
            skipped.append((circuit, name, item, reason))
        else:
            add_change(circuit, name, item, "ELS Rating", parameter, value,
                       display, True)

if not changes:
    forms.alert(
        "Nothing to update: every value on the PDB / LDB boards is already "
        "right.\n{} item(s) skipped (see report).".format(len(skipped)),
        title=TITLE)
    if not skipped:
        script.exit()

overwrite = True
filled = [change for change in changes if change["ask"]]
if filled:
    example = filled[0]
    choice = forms.alert(
        "{} value(s) already hold something different, e.g.\n"
        "  {} / {} {}: '{}' -> '{}'\n\nOverwrite them?".format(
            len(filled), example["board"], example["item"], example["label"],
            example["old"], example["new_display"]),
        title=TITLE,
        options=["Overwrite all", "Only fill empty ones", "Cancel"])
    if not choice or choice == "Cancel":
        script.exit()
    overwrite = choice == "Overwrite all"

# =============================================================================
# Write
# =============================================================================
updated = []
kept = []
if changes:
    transaction = DB.Transaction(doc, "Panel Schedule Updater")
    transaction.Start()
    try:
        for change in changes:
            if change["ask"] and not overwrite:
                kept.append(change)
                continue
            change["parameter"].Set(change["new"])
            updated.append(change)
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
    "Scope: **{}** - {} board(s), {} circuit(s) checked. AFDD: **{}**. "
    "ELS Rating: **{}**.".format(
        "selected boards" if scope == "selected" else "whole project",
        len(boards), circuit_count, afdd_label, ELS_TEXT))

if updated:
    output.print_table(
        [[output.linkify(c["element"].Id), c["board"], c["item"], c["label"],
          c["old"] or "-", c["new_display"]] for c in updated],
        columns=["Element", "Panel Name", "Item", "Parameter", "Old", "New"],
        title="Updated ({})".format(len(updated)))
if kept:
    output.print_table(
        [[output.linkify(c["element"].Id), c["board"], c["item"], c["label"],
          c["old"], c["new_display"]] for c in kept],
        columns=["Element", "Panel Name", "Item", "Parameter", "Kept",
                 "Would be"],
        title="Kept - already filled ({})".format(len(kept)))
if correct:
    output.print_md("Already correct: {} value(s).".format(correct))
if skipped:
    output.print_table(
        [[output.linkify(element.Id), name or "-", item, reason]
         for element, name, item, reason in skipped],
        columns=["Element", "Panel Name", "Item", "Skipped because"],
        title="Skipped ({})".format(len(skipped)))

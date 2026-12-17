# -*- coding: utf-8 -*-
__title__ = "Panel Schedule Updater"
__doc__ = (
    "Fill in the DB Description shown in the panel schedule header from the "
    "Panel Name: a PDB board gets 'SMALL POWER', an LDB board gets "
    "'LIGHTING'. Works on the selected boards, or on every board in the "
    "project when nothing is selected."
)

# =============================================================================
# PANEL SCHEDULE UPDATER  -  DB description from the panel name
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
#   3. Writes the description into the instance parameter
#      JAC_EL_LS_DBDescription (the <JAC_EL_LS_DBDescription> field of the
#      panel schedule header). The panel schedule shows the new text at once.
#   4. You choose whether boards that already have a description are
#      overwritten or left alone.
#   5. A report lists every board: updated, unchanged, skipped and why.
#
# MODIFIES THE MODEL - one transaction; a single Undo (Ctrl+Z) reverts it.
# Only JAC_EL_LS_DBDescription on electrical equipment is ever written.
#
# To add or change board types, edit DESCRIPTIONS below.
#
# Revit versions: 2023, 2024, 2025, 2026, 2027 (pyRevit, IronPython engine).
#   - Element ids are read through element_id_value(): ElementId.IntegerValue
#     was removed in Revit 2026 (ElementId.Value exists from 2024).
# =============================================================================

import re

from Autodesk.Revit import DB
from pyrevit import forms, revit, script

TITLE = __title__

# Board-type code found in the Panel Name -> DB description to write.
DESCRIPTIONS = [
    ("PDB", "SMALL POWER"),
    ("LDB", "LIGHTING"),
]

DESCRIPTION_PARAMETER = "JAC_EL_LS_DBDescription"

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
    return [board for board in boards if isinstance(board, DB.FamilyInstance)], \
        "all"


# =============================================================================
# Plan
# =============================================================================
boards, scope = collect_boards()
if not boards:
    forms.alert("No electrical equipment (distribution boards) found.",
                title=TITLE, exitscript=True)

plan = []           # (board, name, parameter, old, new)
skipped = []        # (board, name, reason)
for board in boards:
    name = panel_name(board)
    if not name:
        skipped.append((board, name, "no panel name"))
        continue
    new_text, info = description_for(name)
    if new_text is None:
        skipped.append((board, name, info))
        continue
    parameter = board.LookupParameter(DESCRIPTION_PARAMETER)
    if parameter is None:
        type_parameter = doc.GetElement(board.GetTypeId()).LookupParameter(
            DESCRIPTION_PARAMETER)
        reason = ("{} is a TYPE parameter - make it an instance parameter"
                  .format(DESCRIPTION_PARAMETER)
                  if type_parameter is not None
                  else "board has no {} parameter".format(
                      DESCRIPTION_PARAMETER))
        skipped.append((board, name, reason))
        continue
    if parameter.IsReadOnly:
        skipped.append((board, name, "{} is read-only".format(
            DESCRIPTION_PARAMETER)))
        continue
    if parameter.StorageType != DB.StorageType.String:
        skipped.append((board, name, "{} is not a text parameter".format(
            DESCRIPTION_PARAMETER)))
        continue
    old_text = (parameter.AsString() or "").strip()
    plan.append((board, name, parameter, old_text, new_text))

to_change = [item for item in plan if item[3] != item[4]]
if not to_change:
    forms.alert(
        "Nothing to update: {} board(s) checked, every PDB / LDB board "
        "already has the right description.\n{} board(s) skipped (see "
        "report).".format(len(boards), len(skipped)),
        title=TITLE)
    if not skipped:
        script.exit()

overwrite = True
filled = [item for item in to_change if item[3]]
if filled:
    choice = forms.alert(
        "{} board(s) already have a different DB description, e.g.\n"
        "  {}: '{}' -> '{}'\n\nOverwrite them?".format(
            len(filled), filled[0][1], filled[0][3], filled[0][4]),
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
if to_change:
    transaction = DB.Transaction(doc, "Panel Schedule Updater")
    transaction.Start()
    try:
        for board, name, parameter, old_text, new_text in to_change:
            if old_text and not overwrite:
                kept.append((board, name, old_text, new_text))
                continue
            parameter.Set(new_text)
            updated.append((board, name, old_text, new_text))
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
output.print_md("Scope: **{}** - {} board(s) checked.".format(
    "selected boards" if scope == "selected" else "whole project",
    len(boards)))

if updated:
    output.print_table(
        [[output.linkify(board.Id), name, old or "-", new]
         for board, name, old, new in updated],
        columns=["Board", "Panel Name", "Old description", "New description"],
        title="Updated ({})".format(len(updated)))
if kept:
    output.print_table(
        [[output.linkify(board.Id), name, old, new]
         for board, name, old, new in kept],
        columns=["Board", "Panel Name", "Kept description", "Would be"],
        title="Kept - already filled ({})".format(len(kept)))
unchanged = len(plan) - len(to_change)
if unchanged:
    output.print_md("Already correct: {} board(s).".format(unchanged))
if skipped:
    output.print_table(
        [[output.linkify(board.Id), name or "-", reason]
         for board, name, reason in skipped],
        columns=["Board", "Panel Name", "Skipped because"],
        title="Skipped ({})".format(len(skipped)))

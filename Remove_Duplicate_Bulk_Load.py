# -*- coding: utf-8 -*-
__title__ = "Remove Duplicate\nBulk Load"
__doc__ = (
    "Find panels (DBs) that carry both an old bulk-load circuit (e.g. 'Total "
    "guest room load') and its replacement circuit (e.g. 'JAC_EL_Lighting'), "
    "so the load is counted twice, and remove the bulk circuits you select."
)

# =============================================================================
# REMOVE DUPLICATE BULK LOAD
# -----------------------------------------------------------------------------
#   1. Type the text that identifies the bulk load and the replacement. Each is
#      searched (any case, part of the name is enough) in the circuit Load Name
#      and in the family / type names of the connected elements.
#   2. Every panel with a bulk circuit is listed in the output window.
#      A bulk circuit can only be removed when:
#        - its panel ALSO has a replacement circuit with a load above zero;
#        - it does not feed a panel that has circuits of its own;
#        - nobody else has it checked out.
#      Anything else is reported and left alone.
#   3. Tick the circuits to remove, and choose whether the bulk-load families
#      are deleted too. Nothing changes in the model before this.
#   4. Panel totals are reported before and after.
#
# MODIFIES THE MODEL in one transaction: a single Undo restores everything.
# Revit 2023 - 2027 (pyRevit, IronPython engine).
# =============================================================================

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import ElectricalSystem, ElectricalSystemType
from pyrevit import forms, revit, script

doc = revit.doc
output = script.get_output()

TITLE = "Remove Duplicate Bulk Load"
DEFAULT_BULK = "Total guest room load"
DEFAULT_REPLACEMENT = "JAC_EL"
MIN_LOAD_VA = 0.5

CIRCUIT_ONLY = "Remove circuits only (keep the families)"
CIRCUIT_AND_FAMILY = "Remove circuits and bulk-load families"


def id_value(element_id):
    """ElementId.IntegerValue was removed in Revit 2026."""
    if hasattr(element_id, "Value"):
        return element_id.Value
    return element_id.IntegerValue


def to_va(value):
    return DB.UnitUtils.ConvertFromInternalUnits(
        value, DB.UnitTypeId.VoltAmperes
    )


def kva_text(va):
    return "?" if va is None else "{:.2f}".format(va / 1000.0)


def circuit_load_va(circuit):
    """Connected apparent load, or None when Revit cannot give one."""
    try:
        return to_va(circuit.ApparentLoad)
    except Exception:
        return None


def panel_total_va(panel):
    parameter = panel.get_Parameter(
        DB.BuiltInParameter.RBS_ELEC_PANEL_TOTALLOAD_PARAM
    )
    if parameter is None or not parameter.HasValue:
        return None
    return to_va(parameter.AsDouble())


def level_of(panel):
    level = doc.GetElement(panel.LevelId)
    if level is None:
        parameter = panel.get_Parameter(
            DB.BuiltInParameter.INSTANCE_SCHEDULE_ONLY_LEVEL_PARAM
        )
        if parameter is not None:
            level = doc.GetElement(parameter.AsElementId())
    if level is None:
        return "-", 0.0
    return level.Name, level.Elevation


def connected_elements(circuit):
    try:
        return list(circuit.Elements or [])
    except Exception:
        return []


def search_text(circuit):
    """Everything a circuit can be recognised by, in lower case."""
    names = [circuit.LoadName or ""]
    for element in connected_elements(circuit):
        if isinstance(element, DB.FamilyInstance):
            names.append(element.Symbol.FamilyName or "")
            names.append(DB.Element.Name.GetValue(element.Symbol) or "")
    return "\n".join(names).lower()


def feeds_live_panel(circuit):
    """True when the circuit supplies equipment that has its own circuits."""
    for element in connected_elements(circuit):
        model = getattr(element, "MEPModel", None)
        if model is not None and model.GetAssignedElectricalSystems():
            return True
    return False


def owned_by_other(element_id):
    if not doc.IsWorkshared:
        return False
    status = DB.WorksharingUtils.GetCheckoutStatus(doc, element_id)
    return status == DB.CheckoutStatus.OwnedByOtherUser


def removable_family_ids(circuit):
    """Families used by this circuit alone and not inside a model group."""
    result = []
    for element in connected_elements(circuit):
        model = getattr(element, "MEPModel", None)
        if model is None:
            continue
        others = [
            system for system in (model.GetElectricalSystems() or [])
            if system.Id != circuit.Id
        ]
        grouped = element.GroupId != DB.ElementId.InvalidElementId
        if not others and not grouped and not owned_by_other(element.Id):
            result.append(element.Id)
    return result


class BulkCircuit(object):
    """One bulk-load circuit and the check that says if it can go."""

    def __init__(self, circuit, panel, replacements):
        self.circuit_id = circuit.Id
        self.panel_id = panel.Id
        self.panel_name = DB.Element.Name.GetValue(panel)
        if circuit.PanelName:
            self.panel_name = circuit.PanelName
        self.level, self.elevation = level_of(panel)
        self.number = circuit.CircuitNumber
        self.load_name = circuit.LoadName
        self.load_va = circuit_load_va(circuit)
        self.new_va = sum(circuit_load_va(c) or 0.0 for c in replacements)
        self.problem = ""
        if not replacements:
            self.problem = "No replacement circuit on this panel"
        elif self.new_va < MIN_LOAD_VA:
            self.problem = "Replacement circuit has ZERO load"
        elif feeds_live_panel(circuit):
            self.problem = "Feeds a panel that has its own circuits"
        elif owned_by_other(circuit.Id):
            self.problem = "Checked out by another user"

    @property
    def label(self):
        return "{} | {} | Cct {} | {} | bulk {} kVA -> new {} kVA".format(
            self.level, self.panel_name, self.number, self.load_name,
            kva_text(self.load_va), kva_text(self.new_va)
        )


def find_bulk_circuits(bulk_text, new_text):
    panels = {}
    for circuit in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        if circuit.SystemType != ElectricalSystemType.PowerCircuit:
            continue
        panel = circuit.BaseEquipment
        if panel is None:
            continue
        entry = panels.setdefault(id_value(panel.Id), (panel, [], []))
        text = search_text(circuit)
        if bulk_text in text:
            entry[1].append(circuit)
        elif new_text in text:
            entry[2].append(circuit)

    found = []
    for panel, bulk, replacements in panels.values():
        for circuit in bulk:
            found.append(BulkCircuit(circuit, panel, replacements))
    return sorted(
        found, key=lambda b: (b.elevation, b.panel_name, b.number or "")
    )


def ask_text(prompt, default):
    value = forms.ask_for_string(default=default, prompt=prompt, title=TITLE)
    value = (value or "").strip()
    if not value:
        script.exit()
    return value.lower()


def main():
    bulk_text = ask_text("Name of the OLD bulk load to remove:", DEFAULT_BULK)
    new_text = ask_text(
        "Name of the NEW load that replaces it:", DEFAULT_REPLACEMENT
    )

    found = find_bulk_circuits(bulk_text, new_text)
    if not found:
        forms.alert(
            "No circuit matches '{}'.\n\nCheck the Load Name of the bulk "
            "circuit in Revit and try again.".format(bulk_text),
            title=TITLE, exitscript=True
        )

    output.print_table(
        [[b.level, b.panel_name, b.number, b.load_name, kva_text(b.load_va),
          kva_text(b.new_va), b.problem or "Can be removed",
          output.linkify(b.circuit_id)] for b in found],
        title="Bulk-load circuits found",
        columns=["Level", "Panel", "Circuit", "Load name", "Bulk kVA",
                 "New kVA", "Status", "Select"]
    )

    ready = [b for b in found if not b.problem]
    if not ready:
        forms.alert(
            "{} bulk circuit(s) found, but none is safe to remove. See the "
            "Status column in the output window.".format(len(found)),
            title=TITLE, exitscript=True
        )

    chosen = forms.SelectFromList.show(
        ready, name_attr="label", multiselect=True, width=900,
        title="Select bulk circuits to REMOVE ({} skipped, see output)".format(
            len(found) - len(ready)
        ),
        button_name="Remove selected"
    )
    if not chosen:
        script.exit()

    action = forms.alert(
        "Remove {} bulk circuit(s)?\n\nOne Undo restores them.".format(
            len(chosen)
        ),
        title=TITLE, options=[CIRCUIT_ONLY, CIRCUIT_AND_FAMILY]
    )
    if action not in (CIRCUIT_ONLY, CIRCUIT_AND_FAMILY):
        script.exit()

    before = {}
    for item in chosen:
        before[id_value(item.panel_id)] = panel_total_va(
            doc.GetElement(item.panel_id)
        )

    removed, failures = [], []
    transaction = DB.Transaction(doc, TITLE)
    transaction.Start()
    try:
        for item in chosen:
            step = DB.SubTransaction(doc)
            step.Start()
            try:
                family_ids = []
                if action == CIRCUIT_AND_FAMILY:
                    family_ids = removable_family_ids(
                        doc.GetElement(item.circuit_id)
                    )
                doc.Delete(item.circuit_id)
                for family_id in family_ids:
                    if doc.GetElement(family_id) is not None:
                        doc.Delete(family_id)
                step.Commit()
                removed.append(item)
            except Exception as error:
                step.RollBack()
                failures.append("{}: {}".format(item.label, error))
        status = transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise

    if status != DB.TransactionStatus.Committed:
        forms.alert("Revit cancelled the change. Nothing was removed.",
                    title=TITLE, exitscript=True)

    rows, seen = [], set()
    for item in removed:
        key = id_value(item.panel_id)
        if key in seen:
            continue
        seen.add(key)
        rows.append([
            item.level, item.panel_name, kva_text(before[key]),
            kva_text(panel_total_va(doc.GetElement(item.panel_id)))
        ])
    if rows:
        output.print_table(
            rows, title="Panel total connected load",
            columns=["Level", "Panel", "Before kVA", "After kVA"]
        )
    for failure in failures:
        print("FAILED - " + failure)

    forms.alert(
        "{} bulk circuit(s) removed, {} failed.\n\nCompare the panel totals "
        "in the output window.".format(len(removed), len(failures)),
        title=TITLE
    )


main()

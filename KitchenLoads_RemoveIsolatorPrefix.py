# -*- coding: utf-8 -*-
__title__ = "Kitchen Loads\nRemove Isolator"
__doc__ = (
    "Remove the leading 'ISOLATOR - ' from the Load Name of kitchen circuits. "
    "Kitchen circuits are found by the workset of the equipment they feed. "
    "You review old and new names before anything is changed."
)

# MODIFIES THE MODEL - writes only the Load Name of the circuits you tick, in
# one transaction (a single Ctrl+Z restores them). Families are not touched.
# pyRevit, IronPython engine.

import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import ElectricalSystem
from pyrevit import forms, revit, script

TITLE = "Kitchen Loads - Remove Isolator"

# Circuits count as kitchen circuits when the equipment they feed is on a
# workset whose name contains this text. If the model does not have exactly
# one such workset, you are asked to pick.
KITCHEN_WORKSET_TEXT = "KITCHEN"

NO_PANEL = "<no panel>"

# "ISOLATOR - " at the start of the name, or of any item in a comma-separated
# name (Revit joins names that way when one circuit feeds several loads).
# The hyphen is required, so a plain "ISOLATOR" or "ISOLATOR FOR AHU" is kept.
PREFIX = re.compile(
    u"(^|[,;])(\\s*)ISOLATORS?\\s*[-\u2013\u2014]\\s*(?=[^\\s,;])",
    re.IGNORECASE
)

doc = revit.doc


def clean_name(name):
    return PREFIX.sub(r"\1\2", name).strip()


def pick_kitchen_worksets():
    """Integer ids of the kitchen worksets, or None if cancelled."""
    worksets = sorted(
        DB.FilteredWorksetCollector(doc).OfKind(DB.WorksetKind.UserWorkset),
        key=lambda w: w.Name.upper()
    )
    matches = [w for w in worksets
               if KITCHEN_WORKSET_TEXT in w.Name.upper()]
    if len(matches) != 1:
        matches = forms.SelectFromList.show(
            worksets,
            name_attr="Name",
            title="Which workset holds the kitchen loads?",
            button_name="Next",
            multiselect=True
        )
    if not matches:
        return None
    return set(w.Id.IntegerValue for w in matches)


def kitchen_share(circuit, workset_ids):
    """(loads on a kitchen workset, all loads) for one circuit."""
    # WorksetId.IntegerValue still exists in 2026+; only ElementId lost it.
    on_workset = [e.WorksetId.IntegerValue in workset_ids
                  for e in circuit.Elements]
    return sum(on_workset), len(on_workset)


class CircuitChange(object):
    def __init__(self, circuit, parameter, old_name, all_kitchen):
        self.circuit = circuit
        self.parameter = parameter
        self.old_name = old_name
        self.all_kitchen = all_kitchen
        self.new_name = clean_name(old_name)
        self.panel = circuit.PanelName or NO_PANEL
        self.number = circuit.CircuitNumber or "-"

    @property
    def label(self):
        return u"{} | {} | {}  ->  {}{}".format(
            self.panel, self.number, self.old_name, self.new_name,
            "" if self.all_kitchen else "   (MIXED: also feeds other worksets)"
        )


def natural_key(text):
    return [int(part) if part.isdigit() else part.upper()
            for part in re.split(r"(\d+)", text)]


def find_changes(workset_ids):
    changes = []
    for circuit in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        parameter = circuit.get_Parameter(
            DB.BuiltInParameter.RBS_ELEC_CIRCUIT_NAME
        )
        if parameter is None:
            continue
        name = parameter.AsString() or ""
        if clean_name(name) == name.strip():
            continue
        kitchen, total = kitchen_share(circuit, workset_ids)
        if kitchen:
            changes.append(
                CircuitChange(circuit, parameter, name, kitchen == total)
            )
    changes.sort(key=lambda c: (natural_key(c.panel), natural_key(c.number)))
    return changes


class CircuitItem(forms.TemplateListItem):
    @property
    def name(self):
        return self.item.label


def blocked_reason(change):
    """Why this circuit cannot be edited now, or None."""
    if change.parameter.IsReadOnly:
        return "Load Name is read-only"
    element_id = change.circuit.Id
    status = DB.WorksharingUtils.GetCheckoutStatus(doc, element_id)
    if status == DB.CheckoutStatus.OwnedByOtherUser:
        info = DB.WorksharingUtils.GetWorksharingTooltipInfo(
            doc, element_id
        )
        return u"owned by {}".format(info.Owner or "another user")
    updates = DB.WorksharingUtils.GetModelUpdatesStatus(doc, element_id)
    if updates in (DB.ModelUpdatesStatus.UpdatedInCentral,
                   DB.ModelUpdatesStatus.DeletedInCentral):
        return "changed in central - Synchronize / Reload Latest first"
    return None


def main():
    if not doc.IsWorkshared:
        forms.alert("This model has no worksets, so kitchen loads cannot be "
                    "identified.", title=TITLE)
        return
    workset_ids = pick_kitchen_worksets()
    if not workset_ids:
        return

    changes = find_changes(workset_ids)
    if not changes:
        forms.alert("No kitchen circuit has a Load Name starting with "
                    "'ISOLATOR - '.", title=TITLE)
        return

    picked = forms.SelectFromList.show(
        [CircuitItem(c, checked=c.all_kitchen) for c in changes],
        title="Kitchen circuits to rename",
        button_name="Remove 'ISOLATOR - '",
        multiselect=True,
        width=1000
    )
    if not picked:
        return

    ready, skipped = [], []
    for change in picked:
        reason = blocked_reason(change)
        if reason:
            skipped.append((change, reason))
        else:
            ready.append(change)

    renamed = []
    if ready:
        transaction = DB.Transaction(doc, "Remove ISOLATOR from kitchen loads")
        transaction.Start()
        try:
            for change in ready:
                if change.parameter.Set(change.new_name):
                    renamed.append(change)
                else:
                    skipped.append((change, "Revit refused the new name"))
            status = transaction.Commit()
        except Exception:
            if transaction.GetStatus() == DB.TransactionStatus.Started:
                transaction.RollBack()
            raise
        if status != DB.TransactionStatus.Committed:
            forms.alert("Revit cancelled the change. No names were changed.",
                        title=TITLE)
            return

    if skipped:
        output = script.get_output()
        output.print_table(
            [[c.panel, c.number, c.old_name, reason]
             for c, reason in skipped],
            columns=["Panel", "Circuit", "Load Name", "Not changed because"]
        )
    forms.alert(
        "Renamed: {}\nNot changed: {}".format(len(renamed), len(skipped)),
        title=TITLE
    )


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
__title__ = "Kitchen Sockets\nRemove Isolator"
__doc__ = (
    "Remove the leading 'ISOLATOR - ' from the Load Name of kitchen SOCKET "
    "circuits. Circuits that feed isolators keep it. Kitchen loads are found "
    "by workset, sockets by family / type name. You review old and new names "
    "before anything is changed."
)

# MODIFIES THE MODEL - writes only the Load Name of the circuits you tick, in
# one transaction (a single Ctrl+Z restores them). Families are not touched.
# pyRevit, IronPython engine.

import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import ElectricalSystem
from pyrevit import forms, revit, script

TITLE = "Kitchen Sockets - Remove Isolator"

# Circuits count as kitchen circuits when the equipment they feed is on a
# workset whose name contains this text. If the model does not have exactly
# one such workset, you are asked to pick.
KITCHEN_WORKSET_TEXT = "KITCHEN"

# Whole words looked for in the "Family: Type" name of each connected element.
# Add the words your own families use. An element that matches neither list,
# or both, is shown as "not recognised" and starts unticked.
SOCKET_WORDS = ["SOCKET", "SOCKETS", "RECEPTACLE", "RECEPTACLES", "OUTLET",
                "OUTLETS", "SSO"]
ISOLATOR_WORDS = ["ISOLATOR", "ISOLATORS", "DISCONNECT"]

SOCKET = "socket"
ISOLATOR = "isolator"
UNKNOWN = "not recognised"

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


def device_name(element):
    """"Family: Type" of a connected element."""
    parameter = element.get_Parameter(
        DB.BuiltInParameter.ELEM_FAMILY_AND_TYPE_PARAM
    )
    name = parameter.AsValueString() if parameter is not None else None
    return name or element.Name or ""


def device_kind(name):
    # Split on anything but letters, so "Socket_13A" and "ISOLATOR-20A" match.
    words = set(re.split(r"[^A-Z]+", name.upper()))
    is_socket = bool(words.intersection(SOCKET_WORDS))
    is_isolator = bool(words.intersection(ISOLATOR_WORDS))
    if is_socket == is_isolator:
        return UNKNOWN
    return SOCKET if is_socket else ISOLATOR


def check_note(kinds, on_kitchen):
    """Why a circuit needs a manual decision; "" for a clear socket circuit.
    None means leave it out: not kitchen, or it feeds isolators only."""
    if not any(on_kitchen) or all(kind == ISOLATOR for kind in kinds):
        return None
    if not all(on_kitchen):
        return "CHECK: also feeds other worksets"
    if ISOLATOR in kinds:
        return "CHECK: also feeds an isolator"
    if UNKNOWN in kinds:
        return "CHECK: device not recognised"
    return ""


class CircuitChange(object):
    def __init__(self, circuit, parameter, old_name, devices, note):
        self.circuit = circuit
        self.parameter = parameter
        self.old_name = old_name
        self.devices = devices
        self.note = note
        self.new_name = clean_name(old_name)
        self.panel = circuit.PanelName or NO_PANEL
        self.number = circuit.CircuitNumber or "-"

    @property
    def label(self):
        text = u"{} | {} | {}  ->  {}   [{}]".format(
            self.panel, self.number, self.old_name, self.new_name,
            u", ".join(self.devices)
        )
        return u"{}   {}".format(text, self.note) if self.note else text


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
        elements = list(circuit.Elements)
        names = [device_name(e) for e in elements]
        # WorksetId.IntegerValue still exists in 2026+; only ElementId lost it.
        note = check_note(
            [device_kind(n) for n in names],
            [e.WorksetId.IntegerValue in workset_ids for e in elements]
        )
        if note is not None:
            changes.append(CircuitChange(
                circuit, parameter, name, sorted(set(names)), note
            ))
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
        forms.alert("No kitchen socket circuit has a Load Name starting with "
                    "'ISOLATOR - '.", title=TITLE)
        return

    picked = forms.SelectFromList.show(
        [CircuitItem(c, checked=not c.note) for c in changes],
        title="Kitchen socket circuits to rename (isolators are kept)",
        button_name="Remove 'ISOLATOR - '",
        multiselect=True,
        width=1200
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
        transaction = DB.Transaction(doc, "Remove ISOLATOR from kitchen sockets")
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

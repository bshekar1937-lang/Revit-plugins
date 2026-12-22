# -*- coding: utf-8 -*-
__title__ = "Kitchen Loads\nRemove Isolator"
__doc__ = (
    "Remove the leading 'ISOLATOR - ' from the Load Name of kitchen circuits. "
    "Pick the panels, review old and new names, and untick any circuit that "
    "feeds a real electrical isolator. Nothing else is changed."
)

# MODIFIES THE MODEL - writes only the Load Name of the circuits you tick, in
# one transaction (a single Ctrl+Z restores them). Families are not touched.
# pyRevit, IronPython engine.

import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import ElectricalSystem, PanelScheduleView
from pyrevit import forms, revit, script

TITLE = "Kitchen Loads - Remove Isolator"

# A panel whose name contains this text is treated as a kitchen panel, so it
# and its circuits start ticked. Other panels can still be ticked by hand.
KITCHEN_PANEL_TEXT = "KIT"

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


def is_kitchen(panel_name):
    return KITCHEN_PANEL_TEXT.upper() in panel_name.upper()


class CircuitChange(object):
    def __init__(self, circuit, parameter, old_name):
        self.circuit = circuit
        self.parameter = parameter
        self.old_name = old_name
        self.new_name = clean_name(old_name)
        self.panel = circuit.PanelName or NO_PANEL
        self.number = circuit.CircuitNumber or "-"

    @property
    def label(self):
        return u"{} | {} | {}  ->  {}".format(
            self.panel, self.number, self.old_name, self.new_name
        )


def natural_key(text):
    return [int(part) if part.isdigit() else part.upper()
            for part in re.split(r"(\d+)", text)]


def find_changes():
    changes = []
    for circuit in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        parameter = circuit.get_Parameter(
            DB.BuiltInParameter.RBS_ELEC_CIRCUIT_NAME
        )
        if parameter is None:
            continue
        name = parameter.AsString() or ""
        if clean_name(name) != name.strip():
            changes.append(CircuitChange(circuit, parameter, name))
    changes.sort(key=lambda c: (natural_key(c.panel), natural_key(c.number)))
    return changes


def active_schedule_panel():
    """Name of the panel whose schedule is open in front, if any."""
    view = doc.ActiveView
    if isinstance(view, PanelScheduleView):
        panel = doc.GetElement(view.GetPanel())
        if panel is not None:
            parameter = panel.get_Parameter(
                DB.BuiltInParameter.RBS_ELEC_PANEL_NAME
            )
            if parameter is not None:
                return parameter.AsString()
    return None


class PanelItem(forms.TemplateListItem):
    @property
    def name(self):
        return self.item


class CircuitItem(forms.TemplateListItem):
    @property
    def name(self):
        return self.item.label


def blocked_reason(change):
    """Why this circuit cannot be edited now, or None."""
    if change.parameter.IsReadOnly:
        return "Load Name is read-only"
    if doc.IsWorkshared:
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
    changes = find_changes()
    if not changes:
        forms.alert("No circuit Load Name starts with 'ISOLATOR - '.",
                    title=TITLE)
        return

    panels = []
    for change in changes:
        if change.panel not in panels:
            panels.append(change.panel)
    active = active_schedule_panel()
    picked_panels = forms.SelectFromList.show(
        [PanelItem(p, checked=(is_kitchen(p) or p == active))
         for p in panels],
        title="1 of 2 - Panels that feed kitchen loads",
        button_name="Next",
        multiselect=True
    )
    if not picked_panels:
        return

    picked = forms.SelectFromList.show(
        [CircuitItem(c, checked=is_kitchen(c.panel))
         for c in changes if c.panel in picked_panels],
        title="2 of 2 - Tick kitchen loads, untick real isolators",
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

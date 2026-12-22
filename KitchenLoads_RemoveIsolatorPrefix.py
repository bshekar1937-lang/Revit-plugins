# -*- coding: utf-8 -*-
__title__ = "Kitchen\nCircuits"
__doc__ = (
    "1) Sockets: remove the leading 'ISOLATOR - ' from the Load Name of "
    "kitchen socket circuits; isolator circuits keep it. "
    "2) Isolators: copy each isolator's Comments to the Comments of its "
    "circuit, for use in panel schedules. You review old and new values "
    "before anything is changed."
)

# MODIFIES THE MODEL - writes only the Load Name (sockets) or the Comments
# (isolators) of the circuits you tick, in one transaction (a single Ctrl+Z
# restores them). Families are not touched.
#
# The circuit's own "Load Classification Abbreviation" is not written: Revit
# stores it on the load classification, shared by every circuit using it.
# pyRevit, IronPython engine.

import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import ElectricalSystem
from pyrevit import forms, revit, script

TITLE = "Kitchen Circuits"

MODE_SOCKETS = "Sockets: remove 'ISOLATOR - ' from Load Name"
MODE_ISOLATORS = "Isolators: copy Comments to circuit Comments"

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
    def __init__(self, circuit, parameter, old, new, devices, note):
        self.circuit = circuit
        self.parameter = parameter
        self.old = old
        self.new = new
        self.devices = devices
        self.note = note
        self.panel = circuit.PanelName or NO_PANEL
        self.number = circuit.CircuitNumber or "-"

    @property
    def label(self):
        text = u"{} | {} | {}  ->  {}   [{}]".format(
            self.panel, self.number, self.old or "<empty>", self.new,
            u", ".join(self.devices)
        )
        return u"{}   {}".format(text, self.note) if self.note else text


def natural_key(text):
    return [int(part) if part.isdigit() else part.upper()
            for part in re.split(r"(\d+)", text)]


def sort_key(change):
    return natural_key(change.panel), natural_key(change.number)


def find_socket_changes(workset_ids):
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
                circuit, parameter, name, clean_name(name),
                sorted(set(names)), note
            ))
    return sorted(changes, key=sort_key)


def comments_parameter(element):
    return element.get_Parameter(
        DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS
    )


def comments_text(element):
    parameter = comments_parameter(element)
    text = parameter.AsString() if parameter is not None else None
    return (text or "").strip()


def isolator_note(kinds, on_kitchen, comments, old):
    """Why an isolator circuit starts unticked; "" for a clear one."""
    if not all(on_kitchen):
        return "NOT KITCHEN workset"
    if any(kind != ISOLATOR for kind in kinds):
        return "CHECK: also feeds other devices"
    if len(comments) > 1:
        return "CHECK: isolators have different Comments"
    if old:
        return "CHECK: replaces existing Comments"
    return ""


def find_isolator_changes(workset_ids):
    """(changes, problems) for circuits that feed at least one isolator."""
    changes, problems = [], []
    for circuit in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        elements = list(circuit.Elements)
        names = [device_name(e) for e in elements]
        kinds = [device_kind(n) for n in names]
        if ISOLATOR not in kinds:
            continue
        comments = sorted(set(
            comments_text(e) for e, kind in zip(elements, kinds)
            if kind == ISOLATOR and comments_text(e)
        ))
        old = comments_text(circuit)
        new = u", ".join(comments)
        parameter = comments_parameter(circuit)
        on_kitchen = [e.WorksetId.IntegerValue in workset_ids
                      for e in elements]
        change = CircuitChange(
            circuit, parameter, old, new, sorted(set(names)),
            isolator_note(kinds, on_kitchen, comments, old)
        )
        if not comments:
            # Only kitchen gaps are reported, to keep the list useful.
            if any(on_kitchen):
                problems.append((change, "isolator Comments are empty"))
        elif parameter is None:
            problems.append((change, "circuit has no Comments parameter"))
        elif old != new:
            changes.append(change)
    return (sorted(changes, key=sort_key),
            sorted(problems, key=lambda item: sort_key(item[0])))


class CircuitItem(forms.TemplateListItem):
    @property
    def name(self):
        return self.item.label


def blocked_reason(change):
    """Why this circuit cannot be edited now, or None."""
    if change.parameter.IsReadOnly:
        return "the value is read-only"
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


def apply_changes(picked, transaction_name):
    """Write the ticked changes. Returns (done, skipped), or None if Revit
    cancelled the transaction."""
    ready, skipped = [], []
    for change in picked:
        reason = blocked_reason(change)
        if reason:
            skipped.append((change, reason))
        else:
            ready.append(change)

    done = []
    if ready:
        transaction = DB.Transaction(doc, transaction_name)
        transaction.Start()
        try:
            for change in ready:
                if change.parameter.Set(change.new):
                    done.append(change)
                else:
                    skipped.append((change, "Revit refused the new value"))
            status = transaction.Commit()
        except Exception:
            if transaction.GetStatus() == DB.TransactionStatus.Started:
                transaction.RollBack()
            raise
        if status != DB.TransactionStatus.Committed:
            return None
    return done, skipped


def print_problems(problems):
    if problems:
        script.get_output().print_table(
            [[c.panel, c.number, c.circuit.LoadName or "", reason]
             for c, reason in problems],
            columns=["Panel", "Circuit", "Load Name", "Not changed because"]
        )


def main():
    if not doc.IsWorkshared:
        forms.alert("This model has no worksets, so kitchen loads cannot be "
                    "identified.", title=TITLE)
        return
    mode = forms.CommandSwitchWindow.show(
        [MODE_SOCKETS, MODE_ISOLATORS], message="What do you want to do?"
    )
    if not mode:
        return
    workset_ids = pick_kitchen_worksets()
    if not workset_ids:
        return

    problems = []
    if mode == MODE_SOCKETS:
        changes = find_socket_changes(workset_ids)
        nothing = ("No kitchen socket circuit has a Load Name starting with "
                   "'ISOLATOR - '.")
        title = "Kitchen socket circuits to rename (isolators are kept)"
        button = "Remove 'ISOLATOR - '"
        transaction_name = "Remove ISOLATOR from kitchen sockets"
    else:
        changes, problems = find_isolator_changes(workset_ids)
        nothing = "No isolator Comments need copying to a circuit."
        title = "Isolator circuits - circuit Comments: old -> new"
        button = "Copy Comments to circuits"
        transaction_name = "Copy isolator Comments to circuits"

    if not changes:
        print_problems(problems)
        forms.alert(nothing, title=TITLE)
        return

    picked = forms.SelectFromList.show(
        [CircuitItem(c, checked=not c.note) for c in changes],
        title=title,
        button_name=button,
        multiselect=True,
        width=1200
    )
    if not picked:
        return

    result = apply_changes(picked, transaction_name)
    if result is None:
        forms.alert("Revit cancelled the change. Nothing was changed.",
                    title=TITLE)
        return
    done, skipped = result
    problems = problems + skipped
    print_problems(problems)
    forms.alert(
        "Changed: {}\nNot changed: {}".format(len(done), len(problems)),
        title=TITLE
    )


if __name__ == "__main__":
    main()

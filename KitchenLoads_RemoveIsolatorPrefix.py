# -*- coding: utf-8 -*-
__title__ = "Kitchen\nCircuits"
__doc__ = (
    "1) Sockets: remove the leading 'ISOLATOR - ' from the Load Name of "
    "kitchen socket circuits; isolator circuits keep it. "
    "2) Isolators: copy each isolator's Comments to the Comments of its "
    "circuit, for use in panel schedules. "
    "3) Schedule: make the open panel schedule show each circuit's Load Name "
    "where it now shows Load Classification Abbreviation. "
    "4) Load Name: for the panel of the open schedule, copy Load "
    "Classification Abbreviation to Load Name; isolators start unticked. "
    "You review old and new values "
    "before anything is changed."
)

# MODIFIES THE MODEL - writes only the Load Name or the Comments of the circuits you tick, in one transaction (a single Ctrl+Z
# restores them). Families are not touched. The schedule option changes one
# column of the open schedule's template and reapplies that template.
#
# The circuit's own "Load Classification Abbreviation" is not written: Revit
# stores it on the load classification, shared by every circuit using it.
# pyRevit, IronPython engine.

import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import ElectricalSystem, PanelScheduleView
from pyrevit import forms, revit, script

TITLE = "Kitchen Circuits"

MODE_SOCKETS = "Sockets: remove 'ISOLATOR - ' from Load Name"
MODE_ISOLATORS = "Isolators: copy Comments to circuit Comments"
MODE_ABBREVIATION = "Load Name: copy from Load Classification Abbreviation"
MODE_SCHEDULE = "Schedule: show Load Name instead of abbreviation"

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


def abbreviation_note(kinds):
    """Why a circuit starts unticked; "" for a circuit feeding sockets only."""
    if ISOLATOR in kinds:
        return "ISOLATOR: tick only to lose its name"
    if not kinds or UNKNOWN in kinds:
        return "CHECK: device not recognised"
    return ""


def find_abbreviation_changes(panel_id):
    """(changes, problems) for Load Classification Abbreviation -> Load Name
    on the circuits of one panel."""
    changes, problems = [], []
    for circuit in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        panel = circuit.BaseEquipment
        if panel is None or panel.Id != panel_id:
            continue
        parameter = circuit.get_Parameter(
            DB.BuiltInParameter.RBS_ELEC_CIRCUIT_NAME
        )
        if parameter is None:
            continue
        old = parameter.AsString() or ""
        new = (circuit.LoadClassificationAbbreviations or "").strip()
        names = [device_name(e) for e in circuit.Elements]
        change = CircuitChange(
            circuit, parameter, old, new, sorted(set(names)),
            abbreviation_note([device_kind(n) for n in names])
        )
        if not new:
            problems.append((change, "abbreviation is empty"))
        elif new != old:
            changes.append(change)
    return (sorted(changes, key=sort_key),
            sorted(problems, key=lambda item: sort_key(item[0])))


def blocked_reason(change):
    """Why this circuit cannot be edited now, or None."""
    if change.parameter.IsReadOnly:
        return "the value is read-only"
    return ownership_problem(change.circuit.Id)


def ownership_problem(element_id):
    """Worksharing reason why an element cannot be edited now, or None."""
    if not doc.IsWorkshared:
        return None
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


def cells_showing(section, parameter_id):
    """(row, column) of every cell of a table section bound to a parameter."""
    return [
        (row, column)
        for row in range(section.FirstRowNumber, section.LastRowNumber + 1)
        for column in range(section.FirstColumnNumber,
                            section.LastColumnNumber + 1)
        if section.GetCellParamId(row, column) == parameter_id
    ]


def show_load_name_in_schedule():
    """Rebind the abbreviation column of the open schedule's template to
    Load Name. No circuit or load classification is changed."""
    view = doc.ActiveView
    if not isinstance(view, PanelScheduleView):
        forms.alert("Open the panel schedule first, click inside it, then "
                    "run this again.", title=TITLE)
        return
    abbreviation_id = DB.ElementId(
        DB.BuiltInParameter.CIRCUIT_LOAD_CLASSIFICATION_ABBREVIATION_PARAM
    )
    load_name_id = DB.ElementId(DB.BuiltInParameter.RBS_ELEC_CIRCUIT_NAME)
    body = DB.SectionType.Body

    template_id = view.GetTemplate()
    template = doc.GetElement(template_id)
    if template is None:
        forms.alert("This schedule has no template to change.", title=TITLE)
        return
    same_template = [
        v for v in DB.FilteredElementCollector(doc).OfClass(PanelScheduleView)
        if not v.IsPanelScheduleTemplate() and v.GetTemplate() == template_id
    ]

    # Preview: what every circuit of this panel shows now and will show.
    panel_id = view.GetPanel()
    rows = []
    for circuit in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        panel = circuit.BaseEquipment
        if panel is not None and panel.Id == panel_id:
            rows.append([circuit.CircuitNumber or "-",
                         circuit.LoadClassificationAbbreviations or "",
                         circuit.LoadName or ""])
    rows.sort(key=lambda row: natural_key(row[0]))
    if rows:
        script.get_output().print_table(
            rows, title=view.Name,
            columns=["Circuit", "Shows now", "Will show (Load Name)"]
        )

    only_this = "Only this schedule"
    every_one = "All {} schedules using this template".format(
        len(same_template)
    )
    choice = forms.alert(
        u"The template '{}' will show Load Name instead of Load "
        u"Classification Abbreviation. Check the preview table first.\n\n"
        u"The template is then reapplied, so text typed by hand into a "
        u"schedule may be reset.\n\nReapply it to:".format(template.Name),
        title=TITLE,
        options=([only_this, every_one] if len(same_template) > 1
                 else [only_this]) + ["Cancel"]
    )
    if choice not in (only_this, every_one):
        return
    views = same_template if choice == every_one else [view]

    for element in [template] + views:
        problem = ownership_problem(element.Id)
        if problem:
            forms.alert(u"Nothing was changed. '{}': {}".format(
                element.Name, problem), title=TITLE)
            return

    failure = None
    transaction = DB.Transaction(doc, "Show Load Name in panel schedule")
    transaction.Start()
    try:
        # The template's section data can only be read in a transaction.
        section = template.GetSectionData(body)
        cells = cells_showing(section, abbreviation_id)
        columns = set(column for _, column in cells)
        if len(columns) != 1:
            failure = ("{} columns of the template show Load Classification "
                       "Abbreviation; expected exactly 1.".format(len(columns)))
        else:
            for row, column in cells:
                # Setting one cell can update the rest of its column.
                if section.GetCellParamId(row, column) == abbreviation_id:
                    section.SetCellParamIdAndCategoryId(
                        row, column, load_name_id,
                        section.GetCellCategoryId(row, column)
                    )
            for schedule in views:
                schedule.GenerateInstanceFromTemplate(template_id)
            doc.Regenerate()
            for schedule in views:
                table = schedule.GetSectionData(body)
                if (cells_showing(table, abbreviation_id)
                        or not cells_showing(table, load_name_id)):
                    failure = u"Revit did not keep the change in '{}'.".format(
                        schedule.Name)
                    break
        if failure:
            transaction.RollBack()
        elif transaction.Commit() != DB.TransactionStatus.Committed:
            failure = "Revit cancelled the change."
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise

    if failure:
        forms.alert(
            failure + "\n\nNothing was changed. Edit the template by hand: "
            "Manage > Panel Schedule Templates > Edit a Template, and set "
            "the column to Load Name.", title=TITLE
        )
    else:
        forms.alert("Schedules updated: {}".format(len(views)), title=TITLE)


def main():
    mode = forms.CommandSwitchWindow.show(
        [MODE_SOCKETS, MODE_ISOLATORS, MODE_ABBREVIATION, MODE_SCHEDULE],
        message="What do you want to do?"
    )
    if not mode:
        return
    if mode == MODE_SCHEDULE:
        show_load_name_in_schedule()
        return

    problems = []
    if mode == MODE_ABBREVIATION:
        view = doc.ActiveView
        if not isinstance(view, PanelScheduleView):
            forms.alert("Open the panel schedule first, click inside it, then "
                        "run this again.", title=TITLE)
            return
        changes, problems = find_abbreviation_changes(view.GetPanel())
        nothing = "No Load Name on this panel needs changing."
        title = "Load Name: old -> new (isolators start unticked)"
        button = "Copy abbreviation to Load Name"
        transaction_name = "Copy abbreviation to Load Name"
    else:
        if not doc.IsWorkshared:
            forms.alert("This model has no worksets, so kitchen loads cannot "
                        "be identified.", title=TITLE)
            return
        workset_ids = pick_kitchen_worksets()
        if not workset_ids:
            return
        if mode == MODE_SOCKETS:
            changes = find_socket_changes(workset_ids)
            nothing = ("No kitchen socket circuit has a Load Name starting "
                       "with 'ISOLATOR - '.")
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

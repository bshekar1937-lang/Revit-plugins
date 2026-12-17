# -*- coding: utf-8 -*-
__title__ = "Panel Schedule\nManager"
__doc__ = (
    "Work on many panel schedules at once in the open building project: "
    "switch schedules to another template, and create schedules for every "
    "panel that has none - with the template picked by hand or "
    "automatically from the panel name (e.g. MDB -> your MDB template)."
)

# =============================================================================
# PANEL SCHEDULE MANAGER
# -----------------------------------------------------------------------------
# One button, three tools (picked from a menu):
#
#   1. SWITCH SCHEDULES TO A TEMPLATE
#        Lists every panel schedule (panel name, current template), grouped
#        by current template. Pick any number, pick the new template, done.
#        Uses Revit's own PanelScheduleView.GenerateInstanceFromTemplate -
#        the same as the 'Change Template' button: the view, its name and
#        its sheet placements stay.
#
#   2. CREATE MISSING SCHEDULES
#        Lists every panel (electrical equipment) that has no panel
#        schedule yet. Pick panels and a template, and a schedule is created
#        for each (PanelScheduleView.CreateInstanceView). Repeat for other
#        groups of panels.
#
#   3. AUTO BY PANEL NAME (switch + create)
#        Name rules such as
#            SMDB = JAC_SMDB_V1
#            MDB  = JAC_MDB_V1
#            DB   = JAC_DB_V1
#        pick the template from the panel name (case-insensitive "contains",
#        the longest matching key wins, so SMDB-01 uses the SMDB rule, not
#        DB). In one go you can create missing schedules and/or switch
#        existing ones that use a different template. The rules are
#        remembered for the next building.
#
#   4. APPLY TEMPLATES IN ONE SHOT (also its own button: Apply Templates)
#        One window: the boards are grouped by the start of their name
#        (SMDB, MDB, DB, LDB, EMCC, ESMDB ...), each group gets a template
#        drop-down - guessed from the template names (SMDB -> JAC_SMDB_V1,
#        ESMDB -> the SMDB one, LDB -> the DB (LIGHTING) one) or from what
#        most of the group uses, and remembered. A preview lists every board
#        with what will happen; Apply creates the missing schedules, switches
#        the others and (optional) re-applies the template to schedules
#        already on it - all in one go, one undo.
#
# Switchboards (ElectricalEquipment.IsSwitchboard) only get Switchboard
# templates; other panels get Branch / Data templates. Anything Revit
# refuses is listed in the report and skipped - nothing else is affected.
#
# MODIFIES THE MODEL - one transaction per run; a single Undo (Ctrl+Z).
# Revit 2024 (also 2023 - 2027), pyRevit, IronPython or CPython engine.
# =============================================================================

import re
import traceback

import clr

for _assembly in ("System.Data", "PresentationFramework", "PresentationCore",
                  "WindowsBase"):
    try:
        clr.AddReference(_assembly)
    except Exception:
        pass

from System.Collections.Generic import List

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import (
    ElectricalEquipment, PanelScheduleTemplate, PanelScheduleView
)
from pyrevit import forms, revit, script

doc = revit.doc
output = script.get_output()
config = script.get_config()


def bind():
    """Point this module at the active document (call at every run)."""
    global doc, output, config
    doc = revit.doc
    output = script.get_output()
    config = script.get_config()

TITLE = "Panel Schedule Manager"

TYPE_LABELS = {
    "Branch": "Branch Panel",
    "Switchboard": "Switchboard",
    "Data": "Data Panel",
}

DEFAULT_RULES = "SMDB = \nMDB = \nDB = "


# =============================================================================
# Helpers
# =============================================================================
def element_id_value(element_id):
    """ElementId -> integer (Revit 2024+ .Value, 2023 .IntegerValue)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def is_valid_id(element_id):
    return (element_id is not None
            and element_id != DB.ElementId.InvalidElementId)


def element_name(element):
    try:
        return element.Name
    except Exception:
        return DB.Element.Name.GetValue(element)


def panel_name(panel):
    parameter = panel.get_Parameter(DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
    if parameter is not None and parameter.AsString():
        return parameter.AsString()
    return element_name(panel)


def is_switchboard(panel):
    try:
        mep = panel.MEPModel
        return bool(mep.IsSwitchboard)
    except Exception:
        return False


def template_type_key(template):
    try:
        return str(template.GetPanelScheduleType())
    except Exception:
        return "Unknown"


def template_fits(template, panel):
    """Switchboard templates for switchboards, Branch / Data for others."""
    key = template_type_key(template)
    if is_switchboard(panel):
        return key == "Switchboard"
    return key in ("Branch", "Data")


# =============================================================================
# Project data
# =============================================================================
class TemplateItem(object):
    def __init__(self, template):
        self.template = template
        self.name = element_name(template)
        self.type_key = template_type_key(template)

    @property
    def display(self):
        return u"[{}]  {}".format(TYPE_LABELS.get(self.type_key,
                                                   self.type_key), self.name)


class PanelItem(object):
    def __init__(self, panel, schedule=None, template_name=u"",
                 template_id=None):
        self.panel = panel
        self.schedule = schedule
        self.name = panel_name(panel)
        self.switchboard = is_switchboard(panel)
        self.template_name = template_name
        self.template_id = template_id      # integer, None = no template

    @property
    def display(self):
        kind = u"Switchboard" if self.switchboard else u"Panel"
        text = u"{}   ({}".format(self.name, kind)
        if self.schedule is not None:
            text += u", template: {}".format(self.template_name or u"-")
        return text + u")"


def collect():
    """Templates, panels with a schedule, panels without one."""
    templates = sorted(
        [TemplateItem(t) for t in
         DB.FilteredElementCollector(doc).OfClass(PanelScheduleTemplate)],
        key=lambda t: (t.type_key, t.name.lower()))
    template_names = dict((element_id_value(t.template.Id), t.name)
                          for t in templates)

    schedule_by_panel = {}
    for view in DB.FilteredElementCollector(doc).OfClass(PanelScheduleView):
        try:
            if view.IsPanelScheduleTemplate():
                continue
            panel_id = view.GetPanel()
        except Exception:
            continue
        if is_valid_id(panel_id):
            schedule_by_panel[element_id_value(panel_id)] = view

    with_schedule, without_schedule = [], []
    panels = DB.FilteredElementCollector(doc) \
        .OfCategory(DB.BuiltInCategory.OST_ElectricalEquipment) \
        .WhereElementIsNotElementType()
    for panel in panels:
        try:
            if not isinstance(panel.MEPModel, ElectricalEquipment):
                continue
        except Exception:
            continue
        view = schedule_by_panel.get(element_id_value(panel.Id))
        if view is None:
            without_schedule.append(PanelItem(panel))
        else:
            template_id = view.GetTemplate()
            valid = is_valid_id(template_id)
            with_schedule.append(PanelItem(
                panel, view,
                template_names.get(element_id_value(template_id), u"")
                if valid else u"",
                element_id_value(template_id) if valid else None))
    for items in (with_schedule, without_schedule):
        items.sort(key=lambda p: p.name.lower())
    return templates, with_schedule, without_schedule


def pick_template(templates, title, panels=None):
    """Pick one template; if panels are given, only fitting types show."""
    if panels:
        needs_switchboard = set(p.switchboard for p in panels)
        if len(needs_switchboard) > 1:
            forms.alert("The selection mixes switchboards and other panels. "
                        "They need different template types - select them "
                        "separately.", title=TITLE)
            return None
        switchboard = needs_switchboard.pop()
        templates = [t for t in templates
                     if (t.type_key == "Switchboard") == switchboard]
    if not templates:
        forms.alert("No template of the right type in this project.",
                    title=TITLE)
        return None
    return forms.SelectFromList.show(
        templates, title=title, name_attr="display", multiselect=False,
        button_name="Use this template", width=600, height=500)


# =============================================================================
# Actions (run inside an open transaction)
# =============================================================================
# Text typed into a schedule (e.g. the TOTAL CONNECTED LOAD ... labels or
# an OVERALL DIVERSITY FACTOR of 1 in the totals) belongs to that schedule,
# not to its template, so Change Template / GenerateInstanceFromTemplate
# wipes it. KEEP_SECTIONS are read before and written back after - only
# into cells that are text cells and came out empty, so nothing the
# template puts there is overwritten. The body (circuit rows) is left out.
KEEP_SECTIONS = (("header", DB.SectionType.Header),
                 ("totals", DB.SectionType.Summary),
                 ("footer", DB.SectionType.Footer))


def typed_texts(view):
    """[(section type, row, column, text)] of the non-empty text cells."""
    out = []
    try:
        data = view.GetTableData()
    except Exception:
        return out
    for _, section_type in KEEP_SECTIONS:
        try:
            section = data.GetSectionData(section_type)
        except Exception:
            continue
        if section is None:
            continue
        for r in range(section.NumberOfRows):
            for c in range(section.NumberOfColumns):
                try:
                    if section.GetCellType(r, c) != DB.CellType.Text:
                        continue
                    text = section.GetCellText(r, c) or u""
                except Exception:
                    continue
                if text.strip():
                    out.append((section_type, r, c, text))
    return out


def put_back_texts(view, texts):
    """Write typed_texts() back into empty text cells -> count written."""
    if not texts:
        return 0
    data = view.GetTableData()
    written = 0
    for section_type, r, c, text in texts:
        try:
            section = data.GetSectionData(section_type)
            if section is None or r >= section.NumberOfRows or \
                    c >= section.NumberOfColumns:
                continue
            if section.GetCellType(r, c) != DB.CellType.Text:
                continue
            if (section.GetCellText(r, c) or u"").strip():
                continue            # the template has its own text here
            section.SetCellText(r, c, text)
            written += 1
        except Exception:
            continue
    return written


def stand_in_template(template):
    """A template of the same kind (Branch / Switchboard / Data) as
    `template` but not it -> (template, made_here). Used to bounce a
    schedule off it: Revit ignores GenerateInstanceFromTemplate with the
    template a schedule already uses, so a plain re-apply changed nothing.
    If the project has no other template of that kind, a temporary copy is
    made (deleted again by the caller)."""
    key = template_type_key(template)
    for other in DB.FilteredElementCollector(doc) \
            .OfClass(PanelScheduleTemplate):
        if other.Id != template.Id and template_type_key(other) == key:
            return other, False
    copied = DB.ElementTransformUtils.CopyElements(
        doc, List[DB.ElementId]([template.Id]), doc, DB.Transform.Identity,
        DB.CopyPasteOptions())
    for element_id in copied:
        other = doc.GetElement(element_id)
        if isinstance(other, PanelScheduleTemplate):
            return other, True
    raise Exception("no other {} template to re-apply through - add one"
                    .format(key))


def regenerate_from(item, template, keep_text):
    """GenerateInstanceFromTemplate, keeping typed text -> note for the
    report ('' or ', 5 typed texts kept')."""
    texts = typed_texts(item.schedule) if keep_text else []
    if element_id_value(item.schedule.GetTemplate()) == \
            element_id_value(template.template.Id):
        # Re-apply: Revit skips a schedule that is already on this
        # template, so go through another template first and come back.
        other, temporary = stand_in_template(template.template)
        item.schedule.GenerateInstanceFromTemplate(other.Id)
        doc.Regenerate()
        item.schedule.GenerateInstanceFromTemplate(template.template.Id)
        if temporary:
            doc.Delete(other.Id)
    else:
        item.schedule.GenerateInstanceFromTemplate(template.template.Id)
    if element_id_value(item.schedule.GetTemplate()) != \
            element_id_value(template.template.Id):
        raise Exception("Revit did not switch the template")
    if not texts:
        return u""
    try:
        doc.Regenerate()
        kept = put_back_texts(item.schedule, texts)
    except Exception as error:
        return u" (typed text not put back: {})".format(error)
    note = u", {} typed text{} kept".format(kept, u"" if kept == 1 else u"s")
    if kept < len(texts):
        note += u" ({} not - the template has text or a value there)" \
            .format(len(texts) - kept)
    return note


def switch_schedule(item, template, done, failed, keep_text=True):
    sub = DB.SubTransaction(doc)
    sub.Start()
    try:
        note = regenerate_from(item, template, keep_text)
        sub.Commit()
        done.append(u"{}: {} -> {}{}".format(item.name,
                                             item.template_name or u"-",
                                             template.name, note))
    except Exception as error:
        if sub.GetStatus() == DB.TransactionStatus.Started:
            sub.RollBack()
        failed.append(u"{}: {}".format(item.name, error))


def create_schedule(item, template, done, failed):
    sub = DB.SubTransaction(doc)
    sub.Start()
    try:
        view = PanelScheduleView.CreateInstanceView(
            doc, template.template.Id, item.panel.Id)
        if view is None:
            raise Exception("Revit did not create a schedule")
        sub.Commit()
        done.append(u"{}: created with {}".format(item.name, template.name))
    except Exception as error:
        if sub.GetStatus() == DB.TransactionStatus.Started:
            sub.RollBack()
        failed.append(u"{}: {}".format(item.name, error))


def run_in_transaction(name, work):
    """work(done, failed) inside one transaction, then print a report."""
    done, failed = [], []
    transaction = DB.Transaction(doc, name)
    transaction.Start()
    try:
        work(done, failed)
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    output.print_md(u"## {} - {} done".format(name, len(done)))
    for line in done:
        output.print_md(u"- " + line)
    if failed:
        output.print_md(u"### {} skipped".format(len(failed)))
        for line in failed:
            output.print_md(u"- " + line)
    return done, failed


# =============================================================================
# 1. SWITCH
# =============================================================================
def run_switch():
    templates, with_schedule, _ = collect()
    if not with_schedule:
        forms.alert("No panel schedules in this project yet.", title=TITLE)
        return
    groups = {u"All schedules": with_schedule}
    for item in with_schedule:
        groups.setdefault(u"Template: {}".format(
            item.template_name or u"-"), []).append(item)
    chosen = forms.SelectFromList.show(
        groups, title="Schedules to switch", name_attr="display",
        group_selector_title="Show:", default_group=u"All schedules",
        multiselect=True, button_name="Next", width=700, height=600)
    if not chosen:
        return
    template = pick_template(templates, "New template for {} schedule(s)"
                             .format(len(chosen)), chosen)
    if not template:
        return
    if not forms.alert(
            u"Switch {} panel schedule(s) to '{}'?\nManual edits made inside "
            u"those schedules may be replaced by the template's layout."
            .format(len(chosen), template.name),
            title=TITLE, yes=True, no=True):
        return
    run_in_transaction(
        "Switch panel schedule templates",
        lambda done, failed: [switch_schedule(i, template, done, failed)
                              for i in chosen])


# =============================================================================
# 2. CREATE MISSING
# =============================================================================
def run_create():
    while True:
        templates, _, without_schedule = collect()
        if not without_schedule:
            forms.alert("Every panel already has a panel schedule.",
                        title=TITLE)
            return
        chosen = forms.SelectFromList.show(
            without_schedule,
            title="Panels without a schedule ({}) - pick a group with the "
                  "same template".format(len(without_schedule)),
            name_attr="display", multiselect=True,
            button_name="Next", width=700, height=600)
        if not chosen:
            return
        template = pick_template(templates, "Template for {} new schedule(s)"
                                 .format(len(chosen)), chosen)
        if not template:
            return
        run_in_transaction(
            "Create panel schedules",
            lambda done, failed: [create_schedule(i, template, done, failed)
                                  for i in chosen])
        if not forms.alert("Create schedules for another group of panels?",
                           title=TITLE, yes=True, no=True):
            return


# =============================================================================
# 3. AUTO BY PANEL NAME
# =============================================================================
def parse_rules(text, templates):
    """'MDB = JAC_MDB' lines -> [(key, TemplateItem)] longest key first."""
    by_name = dict((t.name.lower(), t) for t in templates)
    rules, errors = [], []
    for line in re.split(r"[\n;]+", text or u""):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            errors.append(u"'{}' has no '='".format(line))
            continue
        key, name = [part.strip() for part in line.split("=", 1)]
        if not key or not name:
            continue      # unfinished rule, e.g. 'DB = '
        template = by_name.get(name.lower())
        if template is None:
            errors.append(u"template '{}' not found".format(name))
            continue
        rules.append((key.lower(), template))
    rules.sort(key=lambda rule: -len(rule[0]))
    return rules, errors


def template_for(item, rules):
    name = item.name.lower()
    for key, template in rules:
        if key in name and template_fits(template.template, item.panel):
            return template
    return None


def get_saved_rules():
    return config.get_option("name_rules", DEFAULT_RULES)


def save_rules(text):
    config.name_rules = text
    script.save_config()


def plan_auto(rules_text, do_create, do_switch):
    """Work out what 'auto by panel name' would do, without changing
    anything. Returns (to_create, to_switch, no_rule, errors)."""
    templates, with_schedule, without_schedule = collect()
    rules, errors = parse_rules(rules_text, templates)
    if not rules and not errors:
        errors = [u"no complete rules (part of name = template name)"]
    to_create, to_switch, no_rule = [], [], []
    if errors:
        return to_create, to_switch, no_rule, errors
    if do_create:
        for item in without_schedule:
            template = template_for(item, rules)
            if template is None:
                no_rule.append(item.name)
            else:
                to_create.append((item, template))
    if do_switch:
        for item in with_schedule:
            template = template_for(item, rules)
            if template is not None and template.name != item.template_name:
                to_switch.append((item, template))
    return to_create, to_switch, no_rule, errors


def apply_auto(to_create, to_switch):
    def work(done, failed):
        for item, template in to_create:
            create_schedule(item, template, done, failed)
        for item, template in to_switch:
            switch_schedule(item, template, done, failed)
    return run_in_transaction("Panel schedules by panel name", work)


def run_auto():
    from pyrevit.forms import FlexForm, Label, TextBox, CheckBox, Button
    from System.Windows import TextWrapping
    templates, with_schedule, without_schedule = collect()
    names_hint = u", ".join(t.name for t in templates[:12])
    if len(templates) > 12:
        names_hint += u", ..."
    rules_text = config.get_option("name_rules", DEFAULT_RULES)
    form = FlexForm(TITLE + " - auto by panel name", [
        Label("Rules, one per line:  part of panel name = template name"),
        Label(u"Templates here: " + names_hint),
        TextBox("rules", Text=rules_text, Height=160,
                AcceptsReturn=True, TextWrapping=TextWrapping.Wrap),
        CheckBox("create", u"Create schedules for panels without one ({})"
                 .format(len(without_schedule)), default=True),
        CheckBox("switch", u"Switch existing schedules that use another "
                 u"template ({} schedules)".format(len(with_schedule)),
                 default=False),
        Button("Preview"),
    ])
    form.show()
    values = form.values
    if not values:
        return
    rules_text = values.get("rules") or u""
    config.name_rules = rules_text
    script.save_config()
    rules, errors = parse_rules(rules_text, templates)
    if errors:
        forms.alert(u"Fix these rules first:\n" + u"\n".join(errors),
                    title=TITLE)
        return
    if not rules:
        forms.alert("No complete rules (part of name = template name).",
                    title=TITLE)
        return

    to_create, to_switch, no_rule = [], [], []
    if values.get("create"):
        for item in without_schedule:
            template = template_for(item, rules)
            if template is None:
                no_rule.append(item.name)
            else:
                to_create.append((item, template))
    if values.get("switch"):
        for item in with_schedule:
            template = template_for(item, rules)
            if template is None:
                continue
            if template.name != item.template_name:
                to_switch.append((item, template))
    if not to_create and not to_switch:
        message = "Nothing to do with these rules."
        if no_rule:
            message += u"\n\nPanels no rule matches:\n" + \
                u", ".join(no_rule[:40])
        forms.alert(message, title=TITLE)
        return

    lines = []
    if to_create:
        lines.append(u"CREATE {} schedule(s):".format(len(to_create)))
        lines += [u"  {}  ->  {}".format(i.name, t.name)
                  for i, t in to_create[:15]]
        if len(to_create) > 15:
            lines.append(u"  ... and {} more".format(len(to_create) - 15))
    if to_switch:
        lines.append(u"SWITCH {} schedule(s):".format(len(to_switch)))
        lines += [u"  {}: {}  ->  {}".format(i.name, i.template_name or u"-",
                                            t.name)
                  for i, t in to_switch[:15]]
        if len(to_switch) > 15:
            lines.append(u"  ... and {} more".format(len(to_switch) - 15))
    if no_rule:
        lines.append(u"No rule matches {} panel(s) - left alone.".format(
            len(no_rule)))
    lines.append(u"\nGo ahead?")
    if not forms.alert(u"\n".join(lines), title=TITLE, yes=True, no=True):
        return

    def work(done, failed):
        for item, template in to_create:
            create_schedule(item, template, done, failed)
        for item, template in to_switch:
            switch_schedule(item, template, done, failed)

    run_in_transaction("Panel schedules by panel name", work)
    if no_rule:
        output.print_md(u"### No rule matched")
        output.print_md(u", ".join(no_rule))


# =============================================================================
# 4. APPLY TEMPLATES IN ONE SHOT
# =============================================================================
APPLY_TITLE = "Apply Templates"
APPLY_VERSION = u"2026-12-17 v11"
NO_CHANGE = u"(no change)"
REAPPLY_SAME = u"(re-apply the same template)"

# Names of boards end their kind in one of these (SMDB, LDB, EMCC ...).
KIND_RX = re.compile(r"(DB|MCC|MSB|MSWB|LVSB|SB|LP|PP|PNL|PANEL)$")

A_NONE = u"No change"
A_CREATE = u"Create schedule"
A_SWITCH = u"Switch template"
A_REAPPLY = u"Re-apply template"
A_NOTHING = u"No schedule - nothing to re-apply"
A_WRONG = u"Template does not fit this board"
CHANGES = (A_CREATE, A_SWITCH, A_REAPPLY)


def board_prefix(name):
    """The kind of board from its name: 'ESMDB-C1-B02-01' -> 'ESMDB',
    'GF-DB-01' -> 'DB', 'E-SMDB-01' -> 'ESMDB', 'MDB 1' -> 'MDB'."""
    runs = [r.upper() for r in re.findall(r"[A-Za-z]+", name or u"")]
    if not runs:
        return u"(no letters)"
    if len(runs) > 1 and runs[0] == u"E":
        runs = [u"E" + runs[1]] + runs[2:]
    for run in runs:
        if KIND_RX.search(run):
            return run
    return runs[0]


class BoardRow(object):
    """One board in the list: what it is on now and what it should get."""

    def __init__(self, item):
        self.item = item
        self.kind = u"{}{}".format(board_prefix(item.name),
                                   u" (switchboard)" if item.switchboard
                                   else u"")
        self.after = NO_CHANGE
        self.action = A_NONE
        self.template = None        # TemplateItem to apply

    @property
    def now(self):
        if self.item.schedule is None:
            return u"(no schedule)"
        return self.item.template_name or u"-"


def plan_board(row, by_name, by_id):
    """Set row.action / row.template from row.after."""
    item = row.item
    row.template = None
    if not row.after or row.after == NO_CHANGE:
        row.action = A_NONE
        return
    if row.after == REAPPLY_SAME:
        own = by_id.get(item.template_id)
        if item.schedule is None or own is None:
            row.action = A_NOTHING
        else:
            row.action, row.template = A_REAPPLY, own
        return
    template = by_name.get(row.after)
    if template is None:
        row.action = A_NONE
    elif not template_fits(template.template, item.panel):
        row.action = A_WRONG
    elif item.schedule is None:
        row.action, row.template = A_CREATE, template
    elif item.template_id == element_id_value(template.template.Id):
        row.action, row.template = A_REAPPLY, template
    else:
        row.action, row.template = A_SWITCH, template


def reapply_schedule(item, template, done, failed, keep_text=True):
    """Rebuild a schedule from the template it already uses (picks up
    template changes; other manual edits inside the schedule are
    replaced, typed text in header / totals / footer is kept)."""
    sub = DB.SubTransaction(doc)
    sub.Start()
    try:
        note = regenerate_from(item, template, keep_text)
        sub.Commit()
        done.append(u"{}: {} re-applied{}".format(item.name, template.name,
                                                 note))
    except Exception as error:
        if sub.GetStatus() == DB.TransactionStatus.Started:
            sub.RollBack()
        failed.append(u"{}: {}".format(item.name, error))


def apply_boards(rows, keep_text=True):
    """Create / switch / re-apply in one transaction (one undo)."""

    def work(done, failed):
        for row in rows:
            if row.action == A_CREATE:
                create_schedule(row.item, row.template, done, failed)
            elif row.action == A_SWITCH:
                switch_schedule(row.item, row.template, done, failed,
                                keep_text)
            elif row.action == A_REAPPLY:
                reapply_schedule(row.item, row.template, done, failed,
                                 keep_text)

    return run_in_transaction("Apply panel schedule templates", work)


def owner_note(element_id):
    """' - in use by NAME' when another user holds the element in a
    work-shared model (Revit then refuses to change it), else ''."""
    try:
        if not doc.IsWorkshared:
            return u""
        status = DB.WorksharingUtils.GetCheckoutStatus(doc, element_id)
        if status == DB.CheckoutStatus.OwnedByOtherUser:
            info = DB.WorksharingUtils.GetWorksharingTooltipInfo(
                doc, element_id)
            return u" - in use by {} (ask them to synchronise and " \
                   u"relinquish)".format(info.Owner or u"another user")
    except Exception:
        pass
    return u""


def report_check(rows):
    """After Apply: is every changed board now on its template?"""
    names = dict((element_id_value(t.Id), element_name(t)) for t in
                 DB.FilteredElementCollector(doc)
                 .OfClass(PanelScheduleTemplate))
    off = []
    for row in rows:
        view = row.item.schedule
        if view is None or row.template is None:
            continue
        try:
            now = element_id_value(view.GetTemplate())
        except Exception:
            continue
        if now != element_id_value(row.template.template.Id):
            off.append(u"{}: on {}, wanted {}{}".format(
                row.item.name, names.get(now, u"-"), row.template.name,
                owner_note(view.Id)))
    if off:
        output.print_md(u"### Not on the wanted template after Apply ({})"
                        .format(len(off)))
        for line in off:
            output.print_md(u"- " + line)
    else:
        output.print_md(u"### Check: every changed board is on its "
                        u"template")
    return off


APPLY_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="JR Tools - Apply Templates" Width="1180" Height="780"
        MinWidth="900" MinHeight="560" WindowStartupLocation="CenterScreen"
        ShowInTaskbar="False" ResizeMode="CanResizeWithGrip"
        Background="#F4F7FB" FontFamily="Segoe UI" FontSize="12.5"
        Foreground="#22324D">
  <Window.Resources>
    <Style TargetType="Button">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#C9D6E8"/>
      <Setter Property="Foreground" Value="#1F3864"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Padding" Value="10,4"/>
      <Setter Property="Margin" Value="6,0,0,0"/>
      <Setter Property="Cursor" Value="Hand"/>
    </Style>
    <Style x:Key="Primary" TargetType="Button">
      <Setter Property="Background" Value="#1F3864"/>
      <Setter Property="BorderBrush" Value="#1F3864"/>
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="Padding" Value="22,8"/>
      <Setter Property="Margin" Value="8,0,0,0"/>
      <Setter Property="Cursor" Value="Hand"/>
    </Style>
    <Style x:Key="Label" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#5B6B84"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
      <Setter Property="Margin" Value="0,0,6,0"/>
    </Style>
  </Window.Resources>
  <DockPanel Margin="14">
    <DockPanel DockPanel.Dock="Top" Margin="0,0,0,8">
      <TextBlock x:Name="version_text" DockPanel.Dock="Right"
                 Foreground="#5B6B84" VerticalAlignment="Center"/>
      <TextBlock Text="Apply Templates - every board, its template now and the template it gets"
                 FontSize="16" FontWeight="Bold" Foreground="#1F3864"/>
    </DockPanel>
    <TextBlock DockPanel.Dock="Top" Foreground="#5B6B84" TextWrapping="Wrap"
               Margin="0,0,0,10"
               Text="Pick 'Template after' for each board: (no change), (re-apply the same template) to pick up changes made to its template, or another template to switch to it. Nothing is changed until you click Apply; the window stays open and the list shows the result. Each Apply is one Ctrl+Z."/>
    <DockPanel DockPanel.Dock="Top" Margin="0,0,0,6">
      <TextBlock Text="Show boards with:" Style="{StaticResource Label}"/>
      <TextBox x:Name="filter_box" Width="140" VerticalAlignment="Center"
               TextChanged="filter_changed"
               ToolTip="e.g. SMDB - lists only the boards whose name or kind has this"/>
      <CheckBox x:Name="opt_changes_only" Margin="14,0,0,0"
                VerticalAlignment="Center" Click="filter_changed"
                Content="Only boards that change"/>
      <TextBlock x:Name="summary_text" Margin="14,0,0,0"
                 VerticalAlignment="Center" FontWeight="SemiBold"
                 Foreground="#1F3864" TextTrimming="CharacterEllipsis"/>
    </DockPanel>
    <StackPanel DockPanel.Dock="Top" Orientation="Horizontal"
                Margin="0,0,0,6">
      <TextBlock Text="Template applied:" Style="{StaticResource Label}"/>
      <ComboBox x:Name="status_pick" Width="230" VerticalAlignment="Center"
                SelectionChanged="filter_changed"/>
      <TextBlock Text="Template type:" Style="{StaticResource Label}"
                 Margin="14,0,6,0"/>
      <ComboBox x:Name="type_pick" Width="150" VerticalAlignment="Center"
                SelectionChanged="filter_changed"/>
      <TextBlock Text="Template now:" Style="{StaticResource Label}"
                 Margin="14,0,6,0"/>
      <ComboBox x:Name="template_pick" Width="360"
                VerticalAlignment="Center"
                SelectionChanged="filter_changed"/>
    </StackPanel>
    <DockPanel DockPanel.Dock="Top" Margin="0,0,0,8">
      <TextBlock Text="Set 'Template after' to:" Style="{StaticResource Label}"/>
      <Button DockPanel.Dock="Right" Content="for all listed boards"
              Click="set_listed_click"/>
      <Button DockPanel.Dock="Right" Content="for selected boards"
              Click="set_selected_click"/>
      <ComboBox x:Name="bulk_pick" VerticalAlignment="Center"/>
    </DockPanel>
    <DockPanel DockPanel.Dock="Bottom" Margin="0,10,0,0">
      <Button x:Name="apply_button" DockPanel.Dock="Right"
              Style="{StaticResource Primary}" Click="apply_click"
              Content="Apply"/>
      <Button DockPanel.Dock="Right" Content="Close" Click="close_click"
              Padding="16,8"/>
      <CheckBox x:Name="opt_keep_text" VerticalAlignment="Center"
                Content="Keep text typed in the schedules (header, totals, footer) where the template leaves the cell empty"/>
    </DockPanel>
    <DataGrid x:Name="preview_grid" IsReadOnly="False"
              AutoGenerateColumns="True"
              AutoGeneratingColumn="grid_autocol"
              CanUserAddRows="False" CanUserDeleteRows="False"
              HeadersVisibility="Column" GridLinesVisibility="Horizontal"
              HorizontalGridLinesBrush="#E3EAF4" BorderBrush="#C9D6E8"
              Background="White" RowBackground="White"
              SelectionMode="Extended" SelectionUnit="FullRow"
              EnableRowVirtualization="True">
      <DataGrid.RowStyle>
        <Style TargetType="DataGridRow">
          <Style.Triggers>
            <DataTrigger Binding="{Binding Action}" Value="Create schedule">
              <Setter Property="Background" Value="#E3F4EA"/>
            </DataTrigger>
            <DataTrigger Binding="{Binding Action}" Value="Switch template">
              <Setter Property="Background" Value="#FFF1D6"/>
            </DataTrigger>
            <DataTrigger Binding="{Binding Action}" Value="Re-apply template">
              <Setter Property="Background" Value="#E2ECFA"/>
            </DataTrigger>
            <DataTrigger Binding="{Binding Action}" Value="Template does not fit this board">
              <Setter Property="Background" Value="#FBE3E3"/>
            </DataTrigger>
          </Style.Triggers>
        </Style>
      </DataGrid.RowStyle>
    </DataGrid>
  </DockPanel>
</Window>
"""

COLUMN_HEADERS = {u"Board": u"Board", u"Kind": u"Kind",
                  u"Now": u"Template now", u"After": u"Template after",
                  u"Action": u"Action"}


class ApplyTemplatesWindow(forms.WPFWindow):
    def __init__(self, templates, items):
        self._ready = False
        self._filling = False
        forms.WPFWindow.__init__(self, APPLY_XAML, literal_string=True)
        from System.Collections.Generic import List
        self.version_text.Text = APPLY_VERSION
        self.by_name = dict((t.name, t) for t in templates)
        self.by_id = dict((element_id_value(t.template.Id), t)
                          for t in templates)
        names = [NO_CHANGE, REAPPLY_SAME] + sorted(self.by_name,
                                                   key=lambda n: n.lower())
        self.choices = List[str]()
        for name in names:
            self.choices.Add(name)
        self.preview_grid.Resources["after_choices"] = self.choices
        self.bulk_pick.ItemsSource = names
        self.bulk_pick.SelectedIndex = 1
        self.rows = sorted((BoardRow(i) for i in items),
                           key=lambda r: (r.kind, r.item.name.lower()))
        for row in self.rows:
            plan_board(row, self.by_name, self.by_id)
        self.fill_filters()
        self.shown = []
        self.table = None
        self.result = None
        self.keep_text = True
        self.opt_keep_text.IsChecked = bool(config.get_option(
            "apply_keep_text", True))
        self._ready = True
        self.fill_table()

    # ---- filters -----------------------------------------------------------
    STATUS = (u"All boards", u"With a template applied",
              u"Without a template (no schedule)")

    def own_template(self, row):
        """TemplateItem the board is on now, or None."""
        if row.item.schedule is None:
            return None
        return self.by_id.get(row.item.template_id)

    def fill_filters(self):
        """Drop-downs with the number of boards of each choice."""
        with_t = sum(1 for r in self.rows if self.own_template(r))
        self.status_pick.ItemsSource = [
            u"{}  ({})".format(self.STATUS[0], len(self.rows)),
            u"{}  ({})".format(self.STATUS[1], with_t),
            u"{}  ({})".format(self.STATUS[2], len(self.rows) - with_t)]
        self.status_pick.SelectedIndex = 0
        type_count, name_count = {}, {}
        for row in self.rows:
            template = self.own_template(row)
            if template is None:
                continue
            type_count[template.type_key] = \
                type_count.get(template.type_key, 0) + 1
            name_count[template.name] = name_count.get(template.name, 0) + 1
        self.type_keys = [None] + sorted(type_count)
        self.type_pick.ItemsSource = [u"All types"] + [
            u"{}  ({})".format(TYPE_LABELS.get(k, k), type_count[k])
            for k in self.type_keys[1:]]
        self.type_pick.SelectedIndex = 0
        self.template_names = [None] + sorted(name_count,
                                              key=lambda n: n.lower())
        self.template_pick.ItemsSource = [u"All templates"] + [
            u"{}  ({})".format(n, name_count[n])
            for n in self.template_names[1:]]
        self.template_pick.SelectedIndex = 0

    def passes_filters(self, row):
        template = self.own_template(row)
        status = self.status_pick.SelectedIndex
        if status == 1 and template is None:
            return False
        if status == 2 and template is not None:
            return False
        index = self.type_pick.SelectedIndex
        if index > 0 and (template is None or
                          template.type_key != self.type_keys[index]):
            return False
        index = self.template_pick.SelectedIndex
        if index > 0 and (template is None or
                          template.name != self.template_names[index]):
            return False
        return True

    # ---- list --------------------------------------------------------------
    def update_summary(self):
        counts = {}
        for row in self.rows:
            counts[row.action] = counts.get(row.action, 0) + 1
        parts = [u"{} boards".format(len(self.rows))]
        for action, text in ((A_CREATE, u"{} to create"),
                             (A_SWITCH, u"{} to switch"),
                             (A_REAPPLY, u"{} to re-apply"),
                             (A_WRONG, u"{} template does not fit"),
                             (A_NOTHING, u"{} without schedule")):
            if counts.get(action):
                parts.append(text.format(counts[action]))
        if self.table is not None and len(self.shown) != len(self.rows):
            parts.insert(1, u"{} listed".format(len(self.shown)))
        self.summary_text.Text = u"  |  ".join(parts)
        changes = sum(counts.get(a, 0) for a in CHANGES)
        self.apply_button.Content = u"Apply ({} change{})".format(
            changes, u"" if changes == 1 else u"s")
        self.apply_button.IsEnabled = changes > 0

    def fill_table(self):
        from System.Data import DataTable
        self._filling = True
        table = DataTable("boards")
        for column in (u"Board", u"Kind", u"Now", u"After", u"Action"):
            table.Columns.Add(column)
        text = (self.filter_box.Text or u"").strip().upper()
        only_changes = bool(self.opt_changes_only.IsChecked)
        self.shown = []
        for row in self.rows:
            if text and text not in row.item.name.upper() and \
                    text not in row.kind.upper():
                continue
            if only_changes and row.action not in CHANGES:
                continue
            if not self.passes_filters(row):
                continue
            data = table.NewRow()
            data[u"Board"] = row.item.name
            data[u"Kind"] = row.kind
            data[u"Now"] = row.now
            data[u"After"] = row.after
            data[u"Action"] = row.action
            table.Rows.Add(data)
            self.shown.append(row)
        table.ColumnChanged += self.cell_changed
        self.table = table
        self.preview_grid.ItemsSource = table.DefaultView
        self._filling = False
        self.update_summary()

    def grid_autocol(self, sender, args):
        """'Template after' = a drop-down in every row; the rest is read
        only."""
        name = args.PropertyName
        args.Column.Header = COLUMN_HEADERS.get(name, name)
        if name != u"After":
            args.Column.IsReadOnly = True
            return
        from System.Windows.Controls import (DataGridLength,
                                             DataGridLengthUnitType,
                                             DataGridTemplateColumn)
        from System.Windows.Markup import XamlReader
        column = DataGridTemplateColumn()
        column.Header = COLUMN_HEADERS[name]
        column.Width = DataGridLength(1.4, DataGridLengthUnitType.Star)
        column.CellTemplate = XamlReader.Parse(
            u'<DataTemplate xmlns="http://schemas.microsoft.com/winfx/2006/'
            u'xaml/presentation"><ComboBox BorderThickness="0" '
            u'ItemsSource="{DynamicResource after_choices}" '
            u'SelectedItem="{Binding After, Mode=TwoWay, '
            u'UpdateSourceTrigger=PropertyChanged}"/></DataTemplate>')
        args.Column = column

    def cell_changed(self, sender, args):
        """A row's 'Template after' drop-down changed."""
        if self._filling or args.Column.ColumnName != u"After":
            return
        index = self.table.Rows.IndexOf(args.Row)
        if not 0 <= index < len(self.shown):
            return
        row = self.shown[index]
        row.after = u"{}".format(args.ProposedValue or NO_CHANGE)
        plan_board(row, self.by_name, self.by_id)
        self._filling = True
        try:
            args.Row[u"Action"] = row.action
        finally:
            self._filling = False
        self.update_summary()

    def set_after(self, rows):
        value = self.bulk_pick.SelectedItem
        if not value:
            return
        for row in rows:
            row.after = u"{}".format(value)
            plan_board(row, self.by_name, self.by_id)
        self.fill_table()

    def selected_rows(self):
        out = []
        for selected in self.preview_grid.SelectedItems:
            try:
                index = self.table.Rows.IndexOf(selected.Row)
            except Exception:
                continue
            if 0 <= index < len(self.shown):
                out.append(self.shown[index])
        return out

    # ---- events ------------------------------------------------------------
    def filter_changed(self, sender, args):
        if self._ready:
            self.fill_table()

    def set_selected_click(self, sender, args):
        rows = self.selected_rows()
        if not rows:
            forms.alert(u"Select boards in the list first (click, Ctrl + "
                        u"click, Shift + click).", title=APPLY_TITLE)
            return
        self.set_after(rows)

    def set_listed_click(self, sender, args):
        self.set_after(list(self.shown))

    def apply_click(self, sender, args):
        """Apply in the open window (one transaction, one Ctrl+Z), then
        reload the list so 'Template now' shows the result. The window
        stays open."""
        self.keep_text = bool(self.opt_keep_text.IsChecked)
        config.apply_keep_text = self.keep_text
        script.save_config()
        todo = [r for r in self.rows if r.action in CHANGES]
        if not todo:
            return
        try:
            done, failed = apply_boards(todo, self.keep_text)
            off = report_check(todo)
        except Exception as error:
            output.print_code(traceback.format_exc())
            forms.alert(u"Nothing was changed - Revit stopped the apply:\n"
                        u"{}".format(error), title=APPLY_TITLE)
            return
        self.reload()
        lines = [u"{} board{} done.".format(len(done),
                                           u"" if len(done) == 1 else u"s")]
        if failed:
            lines.append(u"{} skipped by Revit:".format(len(failed)))
            lines.extend(u"  " + f for f in failed[:15])
        if off:
            lines.append(u"{} not on the wanted template afterwards:"
                         .format(len(off)))
            lines.extend(u"  " + f for f in off[:15])
        lines.append(u"\nDetails in the output window. Ctrl+Z in Revit "
                     u"undoes this apply.")
        forms.alert(u"\n".join(lines), title=APPLY_TITLE)

    def reload(self):
        """Read the boards again after Apply; filters stay as they were."""
        keep = (self.status_pick.SelectedIndex,
                self.type_keys[max(self.type_pick.SelectedIndex, 0)],
                self.template_names[max(self.template_pick.SelectedIndex,
                                        0)])
        templates, with_schedule, without_schedule = collect()
        self.by_name = dict((t.name, t) for t in templates)
        self.by_id = dict((element_id_value(t.template.Id), t)
                          for t in templates)
        self.rows = sorted(
            (BoardRow(i) for i in with_schedule + without_schedule),
            key=lambda r: (r.kind, r.item.name.lower()))
        for row in self.rows:
            plan_board(row, self.by_name, self.by_id)
        self._ready = False
        try:
            self.fill_filters()
            self.status_pick.SelectedIndex = keep[0]
            if keep[1] in self.type_keys:
                self.type_pick.SelectedIndex = self.type_keys.index(keep[1])
            if keep[2] in self.template_names:
                self.template_pick.SelectedIndex = \
                    self.template_names.index(keep[2])
        finally:
            self._ready = True
        self.fill_table()

    def close_click(self, sender, args):
        self.Close()


def run_one_shot():
    """One list of every board: template now -> template after (no change,
    re-apply the same one, or another one) - one window, one undo."""
    bind()
    if doc.IsFamilyDocument:
        forms.alert("Panel schedules exist only in project documents.",
                    title=APPLY_TITLE)
        return
    templates, with_schedule, without_schedule = collect()
    if not templates:
        forms.alert("No panel schedule templates in this project.",
                    title=APPLY_TITLE)
        return
    boards = with_schedule + without_schedule
    if not boards:
        forms.alert("No panels (electrical equipment) in this project.",
                    title=APPLY_TITLE)
        return
    window = ApplyTemplatesWindow(templates, boards)
    window.ShowDialog()     # Apply works inside the window


# =============================================================================
# Menu (used by the stand-alone Schedule Manager button)
# =============================================================================
TOOLS = [
    ("1. Switch schedules to a template", run_switch),
    ("2. Create missing schedules", run_create),
    ("3. Auto by panel name (create + switch)", run_auto),
    ("4. Apply templates in one shot (all boards)", run_one_shot),
]


def show_menu():
    bind()
    if doc.IsFamilyDocument:
        forms.alert("Panel schedules exist only in project documents.",
                    title=TITLE)
        return
    choice = forms.CommandSwitchWindow.show(
        [name for name, _ in TOOLS], message="Panel schedules:")
    if choice:
        dict(TOOLS)[choice]()

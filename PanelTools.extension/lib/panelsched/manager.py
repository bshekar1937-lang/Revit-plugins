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
# Switchboards (ElectricalEquipment.IsSwitchboard) only get Switchboard
# templates; other panels get Branch / Data templates. Anything Revit
# refuses is listed in the report and skipped - nothing else is affected.
#
# MODIFIES THE MODEL - one transaction per run; a single Undo (Ctrl+Z).
# Revit 2024 (also 2023 - 2027), pyRevit, IronPython or CPython engine.
# =============================================================================

import re

import clr

for _assembly in ("PresentationFramework", "PresentationCore",
                  "WindowsBase"):
    try:
        clr.AddReference(_assembly)
    except Exception:
        pass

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
    def __init__(self, panel, schedule=None, template_name=u""):
        self.panel = panel
        self.schedule = schedule
        self.name = panel_name(panel)
        self.switchboard = is_switchboard(panel)
        self.template_name = template_name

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
            with_schedule.append(PanelItem(
                panel, view,
                template_names.get(element_id_value(template_id), u"")
                if is_valid_id(template_id) else u""))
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
def switch_schedule(item, template, done, failed):
    sub = DB.SubTransaction(doc)
    sub.Start()
    try:
        item.schedule.GenerateInstanceFromTemplate(template.template.Id)
        if element_id_value(item.schedule.GetTemplate()) != \
                element_id_value(template.template.Id):
            raise Exception("Revit did not switch the template")
        sub.Commit()
        done.append(u"{}: {} -> {}".format(item.name,
                                           item.template_name or u"-",
                                           template.name))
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
# Menu (used by the stand-alone Schedule Manager button)
# =============================================================================
TOOLS = [
    ("1. Switch schedules to a template", run_switch),
    ("2. Create missing schedules", run_create),
    ("3. Auto by panel name (create + switch)", run_auto),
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

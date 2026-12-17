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
APPLY_VERSION = u"2026-12-17 v8"
LEAVE = u"(leave as is)"
KEEP = u"(keep its own template - re-apply it)"


class KeepOwn(object):
    """Drop-down choice: every board of the kind stays on the template it
    already uses, and that template is re-applied (picks up its changes).
    Boards of one kind on different templates each keep their own."""
    name = KEEP


KEEP_OWN = KeepOwn()

# words in a template name that say lighting / power
LIGHT_WORDS = (u"LIGHTING", u"LIGHT", u"LIGHTS", u"LTG")
POWER_WORDS = (u"POWER", u"PWR", u"SOCKET", u"SOCKETS")
# a name part ending like this is the kind of board (GF-DB-01 -> DB)
KIND_RX = re.compile(r"(DB|MCC|MSB|MSWB|LVSB|SB|LP|PP|PNL|PANEL)$")

# what happens to a board (the preview's Action column)
A_CREATE = u"Create schedule"
A_SWITCH = u"Switch template"
A_REAPPLY = u"Re-apply template"
A_SAME = u"Already on it"
A_LEAVE = u"Left as is (unticked or no template)"
A_NO_CREATE = u"No schedule (create is off)"
A_NO_SWITCH = u"Other template (switch is off)"
ACTION_ORDER = [A_CREATE, A_SWITCH, A_REAPPLY, A_SAME, A_NO_CREATE,
                A_NO_SWITCH, A_LEAVE]
CHANGES = (A_CREATE, A_SWITCH, A_REAPPLY)


def has_word(text, word):
    """WORD in TEXT, not inside a longer word: MDB is in JAC_MDB_V01 and
    MDB1, not in JAC_SMDB_V1. Both upper case."""
    return re.search(u"(?<![A-Z])" + re.escape(word) + u"(?![A-Z])",
                     text) is not None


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


def guess_score(prefix, template_name):
    """How well a template name fits a kind of board (0 = not at all).
    SMDB -> JAC_SMDB_V1 (100), ESMDB -> JAC_SMDB_V1 (90, emergency boards
    use the normal template when there is no own one), LDB -> JAC_DB-V01
    (LIGHTING) (65), DB -> JAC_DB-V01(POWER) before (LIGHTING)."""
    name = (template_name or u"").upper()
    prefix = (prefix or u"").upper()
    if not prefix or not name:
        return 0
    plain = prefix[1:] if prefix.startswith(u"E") and len(prefix) > 2 \
        else u""
    score = 0
    if has_word(name, prefix):
        score = 100
    elif plain and has_word(name, plain):
        score = 90
    else:
        for tail, points in ((u"SMDB", 70), (u"MDB", 60), (u"MCC", 60),
                             (u"DB", 50)):
            if prefix.endswith(tail):
                if has_word(name, tail):
                    score = points
                break
    if not score:
        return 0
    letter = (plain or prefix)[:1]
    if any(has_word(name, w) for w in LIGHT_WORDS):
        score += 15 if letter == u"L" else -15
    if any(has_word(name, w) for w in POWER_WORDS):
        if letter == u"P":
            score += 15
        elif letter == u"L":
            score -= 15
    return max(score, 1)


class BoardGroup(object):
    """Boards with the same name start and the same template type."""

    def __init__(self, prefix, switchboard):
        self.prefix = prefix
        self.switchboard = switchboard
        self.items = []

    @property
    def key(self):
        return u"{}|{}".format(self.prefix, u"switchboard" if self.switchboard
                               else u"panel")

    @property
    def info(self):
        count = len(self.items)
        text = u"{} {}{}".format(count, u"switchboard" if self.switchboard
                                 else u"panel", u"" if count == 1 else u"s")
        missing = sum(1 for i in self.items if i.schedule is None)
        if missing:
            text += u", {} without a schedule".format(missing)
        return text


def group_boards(items):
    groups = {}
    for item in items:
        prefix = board_prefix(item.name)
        key = (prefix, item.switchboard)
        if key not in groups:
            groups[key] = BoardGroup(prefix, item.switchboard)
        groups[key].items.append(item)
    out = sorted(groups.values(), key=lambda g: (g.prefix, g.switchboard))
    for group in out:
        group.items.sort(key=lambda i: i.name.lower())
    return out


def fitting_templates(templates, switchboard):
    """Switchboard templates for switchboards, Branch / Data for panels."""
    if switchboard:
        return [t for t in templates if t.type_key == "Switchboard"]
    return [t for t in templates if t.type_key in ("Branch", "Data")]


def guess_template(group, fitting):
    """-> (TemplateItem or None, why). By name first; else the template
    most of the group's schedules already use."""
    usage = {}
    for item in group.items:
        if item.template_id is not None:
            usage[item.template_id] = usage.get(item.template_id, 0) + 1
    best, best_key = None, None
    for template in fitting:
        score = guess_score(group.prefix, template.name)
        if score <= 0:
            continue
        key = (score, usage.get(element_id_value(template.template.Id), 0),
               template.name.lower())
        if best_key is None or key > best_key:
            best, best_key = template, key
    if best is not None:
        return best, u"picked from the template names"
    used = sum(usage.values())
    if used:
        template_id, count = max(usage.items(), key=lambda kv: kv[1])
        if count * 2 >= used:
            for template in fitting:
                if element_id_value(template.template.Id) == template_id:
                    return template, u"the template most of them use"
    return None, u"no template name fits - pick one"


def load_map():
    """Saved choices: 'SMDB|panel' -> template name (or LEAVE)."""
    out = {}
    for line in (config.get_option("apply_map", u"") or u"").split(u"\n"):
        if u"=" in line:
            key, name = line.split(u"=", 1)
            if key.strip():
                out[key.strip()] = name.strip()
    return out


def load_board_picks():
    """Saved per-board picks: panel UniqueId -> template name / KEEP /
    LEAVE."""
    out = {}
    for line in (config.get_option("apply_boards", u"") or u"").split(u"\n"):
        if u"=" in line:
            key, name = line.split(u"=", 1)
            if key.strip():
                out[key.strip()] = name.strip()
    return out


def save_board_picks(picks):
    """picks: panel UniqueId -> name ('' = none); boards of other projects
    are kept."""
    merged = load_board_picks()
    merged.update(picks)
    config.apply_boards = u"\n".join(
        u"{}={}".format(k, v) for k, v in sorted(merged.items()) if v)
    script.save_config()


def load_unticked():
    """Saved kinds of board that were unticked: set of 'SMDB|panel'."""
    text = config.get_option("apply_off", u"") or u""
    return set(k.strip() for k in text.split(u"\n") if k.strip())


def save_choices(choices, create, switch, reapply, ticked=None):
    """choices: group key -> TemplateItem or None (drop-down);
    ticked: group key -> bool (the kind's tick box)."""
    if ticked is not None:
        off = load_unticked()
        for key, on in ticked.items():
            if on:
                off.discard(key)
            else:
                off.add(key)
        config.apply_off = u"\n".join(sorted(off))
    lines = []
    for key in sorted(choices):
        template = choices[key]
        lines.append(u"{}={}".format(key, template.name if template
                                      else LEAVE))
    old = load_map()
    for key, name in old.items():      # keep boards of other projects
        if key not in choices:
            lines.append(u"{}={}".format(key, name))
    config.apply_map = u"\n".join(lines)
    config.apply_create = bool(create)
    config.apply_switch = bool(switch)
    config.apply_reapply = bool(reapply)
    script.save_config()


def first_choice(group, fitting, saved):
    """-> (TemplateItem or None, why) for the drop-down at the start."""
    name = saved.get(group.key)
    if name == LEAVE:
        return None, u"left as is last time"
    if name == KEEP:
        return KEEP_OWN, u"your choice last time"
    if name:
        for template in fitting:
            if template.name == name:
                return template, u"your choice last time"
    return guess_template(group, fitting)


def DataGridLengthAuto():
    from System.Windows.Controls import DataGridLength
    return DataGridLength.Auto


class GroupOf(object):
    """One board with its group's prefix / key (to re-plan a single row)."""

    def __init__(self, group, item):
        self.prefix = group.prefix
        self.switchboard = group.switchboard
        self.key = group.key
        self.items = [item]


class PlanRow(object):
    def __init__(self, item, group, template, action, picked=False):
        self.item = item
        self.group = group
        self.template = template
        self.action = action
        self.picked = picked        # chosen for this one board


def picked_row(item, group, pick, by_id):
    """PlanRow for a board with its own pick (create / switch / re-apply
    are done whatever the tick boxes say - it was picked on purpose)."""
    if pick == LEAVE:
        return PlanRow(item, group, None, A_LEAVE, True)
    if pick is KEEP_OWN:
        own = by_id.get(item.template_id)
        if item.schedule is None or own is None:
            return PlanRow(item, group, None, A_LEAVE, True)
        return PlanRow(item, group, own, A_REAPPLY, True)
    if item.schedule is None:
        return PlanRow(item, group, pick, A_CREATE, True)
    if item.template_id == element_id_value(pick.template.Id):
        return PlanRow(item, group, pick, A_REAPPLY, True)
    return PlanRow(item, group, pick, A_SWITCH, True)


def plan_rows(groups, choices, create, switch, reapply, only_ids=None,
              by_id=None, overrides=None):
    """What one shot would do to every board. choices: group key ->
    TemplateItem, KEEP_OWN or None. only_ids: panel ids (selected boards)
    or None. by_id: template id -> TemplateItem (for KEEP_OWN).
    overrides: panel id -> TemplateItem, KEEP_OWN or LEAVE picked for that
    one board; it wins over the kind's choice and the tick boxes."""
    by_id = by_id or {}
    overrides = overrides or {}
    rows = []
    for group in groups:
        template = choices.get(group.key)
        for item in group.items:
            panel_id = element_id_value(item.panel.Id)
            if only_ids is not None and panel_id not in only_ids:
                continue
            own_pick = overrides.get(panel_id)
            if own_pick is not None:
                rows.append(picked_row(item, group, own_pick, by_id))
                continue
            if template is KEEP_OWN:
                own = by_id.get(item.template_id)
                if item.schedule is None or own is None:
                    rows.append(PlanRow(item, group, None, A_LEAVE))
                else:
                    rows.append(PlanRow(item, group, own, A_REAPPLY))
                continue
            if template is None:
                action = A_LEAVE
            elif item.schedule is None:
                action = A_CREATE if create else A_NO_CREATE
            elif item.template_id == element_id_value(template.template.Id):
                action = A_REAPPLY if reapply else A_SAME
            else:
                action = A_SWITCH if switch else A_NO_SWITCH
            rows.append(PlanRow(item, group, template, action))
    rows.sort(key=lambda r: (ACTION_ORDER.index(r.action),
                             r.item.name.lower()))
    return rows


def count_actions(rows):
    counts = dict((a, 0) for a in ACTION_ORDER)
    for row in rows:
        counts[row.action] += 1
    return counts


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


def apply_rows(rows, keep_text=True):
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


def selected_board_ids():
    """Panel ids of the boards / panel schedules selected in Revit."""
    ids = set()
    try:
        selection = list(revit.uidoc.Selection.GetElementIds())
    except Exception:
        selection = []
    for element_id in selection:
        element = doc.GetElement(element_id)
        try:
            if isinstance(element, PanelScheduleView):
                if not element.IsPanelScheduleTemplate():
                    panel_id = element.GetPanel()
                    if is_valid_id(panel_id):
                        ids.add(element_id_value(panel_id))
            elif isinstance(element.MEPModel, ElectricalEquipment):
                ids.add(element_id_value(element.Id))
        except Exception:
            continue
    return ids


APPLY_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="JR Tools - Apply Templates" Width="1180" Height="780"
        MinWidth="900" MinHeight="560" WindowStartupLocation="CenterScreen"
        ShowInTaskbar="False" ResizeMode="CanResizeWithGrip"
        Background="#F4F7FB" FontFamily="Segoe UI" FontSize="12.5"
        Foreground="#22324D">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#C9D6E8"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="6"/>
      <Setter Property="Margin" Value="0,0,0,10"/>
    </Style>
    <Style x:Key="CardHead" TargetType="Border">
      <Setter Property="Background" Value="#DCE8F6"/>
      <Setter Property="CornerRadius" Value="6,6,0,0"/>
      <Setter Property="Padding" Value="10,7"/>
    </Style>
    <Style x:Key="HeadText" TargetType="TextBlock">
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="Foreground" Value="#1F3864"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
      <Setter Property="Margin" Value="8,0,0,0"/>
    </Style>
    <Style x:Key="Note" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#5B6B84"/>
      <Setter Property="FontSize" Value="11.5"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
    </Style>
    <Style x:Key="Num" TargetType="Border">
      <Setter Property="Background" Value="#1F3864"/>
      <Setter Property="Width" Value="20"/>
      <Setter Property="Height" Value="20"/>
      <Setter Property="CornerRadius" Value="10"/>
    </Style>
    <Style x:Key="NumText" TargetType="TextBlock">
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="HorizontalAlignment" Value="Center"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style TargetType="Button">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#C9D6E8"/>
      <Setter Property="Foreground" Value="#1F3864"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Padding" Value="10,4"/>
      <Setter Property="Margin" Value="0,0,6,0"/>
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
    <Style TargetType="CheckBox">
      <Setter Property="Margin" Value="0,3,0,3"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style TargetType="RadioButton">
      <Setter Property="Margin" Value="0,3,14,3"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
  </Window.Resources>
  <DockPanel>
    <Border DockPanel.Dock="Top" Background="#1F3864" Padding="16,10">
      <DockPanel>
        <TextBlock x:Name="version_text" DockPanel.Dock="Right"
                   Foreground="#C9D6E8" VerticalAlignment="Center"/>
        <TextBlock Text="JR Tools  |  Apply Templates" Foreground="White"
                   FontSize="17" FontWeight="Bold"/>
      </DockPanel>
    </Border>
    <Border DockPanel.Dock="Bottom" Background="White" BorderBrush="#C9D6E8"
            BorderThickness="0,1,0,0" Padding="14,10">
      <DockPanel>
        <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
          <Button Content="Close" Click="close_click" IsCancel="True"/>
          <Button x:Name="apply_button" Content="Apply"
                  Style="{StaticResource Primary}" Click="apply_click"/>
        </StackPanel>
        <TextBlock x:Name="status_text" VerticalAlignment="Center"
                   TextWrapping="Wrap" Foreground="#5B6B84"
                   Text="Nothing is changed until you click Apply. One undo step (Ctrl+Z)."/>
      </DockPanel>
    </Border>
    <Grid Margin="12">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="440"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>
      <DockPanel Grid.Column="0" Margin="0,0,12,0">
        <Border DockPanel.Dock="Bottom" Style="{StaticResource Card}"
                Margin="0">
          <StackPanel>
            <Border Style="{StaticResource CardHead}"><StackPanel Orientation="Horizontal">
              <Border Style="{StaticResource Num}"><TextBlock Text="2" Style="{StaticResource NumText}"/></Border>
              <TextBlock Text="What to do" Style="{StaticResource HeadText}"/>
            </StackPanel></Border>
            <StackPanel Margin="12,8">
              <CheckBox x:Name="opt_create" Click="option_changed"
                        Content="Create schedules for boards that have none"/>
              <CheckBox x:Name="opt_switch" Click="option_changed"
                        Content="Switch schedules that use another template"/>
              <CheckBox x:Name="opt_reapply" Click="option_changed"
                        Content="Re-apply the template to schedules already on it"/>
              <TextBlock Style="{StaticResource Note}" Margin="20,0,0,4"
                         Text="Picks up changes made to the template. Switch and re-apply replace manual edits made inside those schedules (as Revit's Change Template does); view names and sheet placements stay."/>
              <CheckBox x:Name="opt_keep_text"
                        Content="Keep text typed in the schedules (totals labels, diversity factor ...)"/>
              <TextBlock Style="{StaticResource Note}" Margin="20,0,0,4"
                         Text="Text typed into the header, totals or footer of a schedule is put back after switch / re-apply, into cells the template leaves empty."/>
              <StackPanel Orientation="Horizontal" Margin="0,4,0,0">
                <RadioButton x:Name="scope_all" GroupName="scope"
                             Checked="option_changed" Content="All boards"/>
                <RadioButton x:Name="scope_sel" GroupName="scope"
                             Checked="option_changed" Content="Selected boards only"/>
              </StackPanel>
            </StackPanel>
          </StackPanel>
        </Border>
        <Border Style="{StaticResource Card}">
          <DockPanel>
            <Border DockPanel.Dock="Top" Style="{StaticResource CardHead}"><StackPanel Orientation="Horizontal">
              <Border Style="{StaticResource Num}"><TextBlock Text="1" Style="{StaticResource NumText}"/></Border>
              <TextBlock Text="Template for each kind of board" Style="{StaticResource HeadText}"/>
            </StackPanel></Border>
            <TextBlock DockPanel.Dock="Top" Style="{StaticResource Note}" Margin="12,8,12,0"
                       Text="Boards are grouped by the start of their name. The templates were guessed from their names (or what most boards of the kind use) - change any. Untick a kind to leave its boards as they are. Your choices are remembered."/>
            <StackPanel DockPanel.Dock="Top" Orientation="Horizontal" Margin="12,8,12,0">
              <Button Content="Tick all" Click="tick_all_click"/>
              <Button Content="Untick all" Click="untick_all_click"/>
              <TextBlock x:Name="ticked_text" VerticalAlignment="Center"
                         Margin="6,0,0,0" Foreground="#5B6B84"/>
            </StackPanel>
            <ScrollViewer VerticalScrollBarVisibility="Auto" Margin="0,6,0,6">
              <StackPanel x:Name="groups_panel" Margin="12,0,12,0"/>
            </ScrollViewer>
          </DockPanel>
        </Border>
      </DockPanel>
      <Border Grid.Column="1" Style="{StaticResource Card}" Margin="0">
        <DockPanel>
          <Border DockPanel.Dock="Top" Style="{StaticResource CardHead}">
            <DockPanel>
              <CheckBox x:Name="opt_changes_only" DockPanel.Dock="Right"
                        Margin="0" Click="option_changed"
                        Content="Only boards that change"/>
              <StackPanel Orientation="Horizontal">
                <Border Style="{StaticResource Num}"><TextBlock Text="3" Style="{StaticResource NumText}"/></Border>
                <TextBlock Text="Preview - every board" Style="{StaticResource HeadText}"/>
              </StackPanel>
            </DockPanel>
          </Border>
          <TextBlock x:Name="summary_text" DockPanel.Dock="Top"
                     Margin="12,8,12,6" TextWrapping="Wrap"
                     FontWeight="SemiBold" Foreground="#1F3864"/>
          <TextBlock DockPanel.Dock="Top" Style="{StaticResource Note}"
                     Margin="12,0,12,4"
                     Text="Per board: select boards below (Ctrl / Shift + click), pick a template - or keep its own - and click Set. A board's own pick wins over its kind's drop-down and the tick boxes, and is remembered."/>
          <DockPanel DockPanel.Dock="Top" Margin="12,0,12,6">
            <TextBlock DockPanel.Dock="Left" Text="Show boards with:"
                       VerticalAlignment="Center" Foreground="#5B6B84"
                       Margin="0,0,6,0"/>
            <TextBox x:Name="filter_box" DockPanel.Dock="Left" Width="120"
                     VerticalAlignment="Center" TextChanged="filter_changed"
                     ToolTip="e.g. SMDB - only the boards whose name has this"/>
            <Button DockPanel.Dock="Right" Content="Untick all listed"
                    Click="untick_listed_click"/>
            <Button DockPanel.Dock="Right" Content="Re-apply all listed"
                    Click="tick_listed_click" Margin="6,0,6,0"/>
            <TextBlock Text="Re-apply? ticked = re-apply the template it is on now; unticked = leave it"
                       VerticalAlignment="Center" Foreground="#5B6B84"
                       Margin="10,0,0,0" TextTrimming="CharacterEllipsis"/>
          </DockPanel>
          <DockPanel DockPanel.Dock="Top" Margin="12,0,12,8">
            <Button DockPanel.Dock="Right" Content="Use the kind's choice"
                    Click="board_clear_click"/>
            <Button DockPanel.Dock="Right" Content="Set"
                    Click="board_set_click" Margin="6,0,6,0"/>
            <ComboBox x:Name="board_pick" VerticalAlignment="Center"/>
          </DockPanel>
          <DataGrid x:Name="preview_grid" Margin="12,0,12,12"
                    IsReadOnly="False" AutoGenerateColumns="True"
                    AutoGeneratingColumn="grid_autocol"
                    CanUserAddRows="False" CanUserDeleteRows="False"
                    HeadersVisibility="Column"
                    GridLinesVisibility="Horizontal"
                    HorizontalGridLinesBrush="#E3EAF4"
                    BorderBrush="#C9D6E8" Background="White"
                    RowBackground="White" ColumnWidth="*"
                    SelectionMode="Extended">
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
                </Style.Triggers>
              </Style>
            </DataGrid.RowStyle>
          </DataGrid>
        </DockPanel>
      </Border>
    </Grid>
  </DockPanel>
</Window>
"""


class ApplyTemplatesWindow(forms.WPFWindow):
    def __init__(self, templates, groups, selected_ids):
        self._ready = False
        forms.WPFWindow.__init__(self, APPLY_XAML, literal_string=True)
        from System.Windows import (FontWeights, GridLength, GridUnitType,
                                    TextWrapping, Thickness,
                                    VerticalAlignment)
        from System.Windows.Controls import (CheckBox, ColumnDefinition,
                                             ComboBox, Grid, StackPanel,
                                             TextBlock)
        from System.Windows.Media import BrushConverter
        brushes = BrushConverter()
        navy = brushes.ConvertFromString("#1F3864")
        grey = brushes.ConvertFromString("#5B6B84")
        self.version_text.Text = APPLY_VERSION
        self.groups = groups
        self.selected_ids = selected_ids
        self.rows = []
        self.result = None
        self.keep_text = True
        self.boxes = []     # (ComboBox, group, [None, KEEP_OWN, templates],
        #                     CheckBox)
        self.by_id = dict((element_id_value(t.template.Id), t)
                          for t in templates)
        self.templates = templates
        self.shown = []     # PlanRows in the order of the preview rows
        self.table = None
        self._filling = False
        self.overrides = {}     # panel id -> TemplateItem / KEEP_OWN / LEAVE
        by_name = dict((t.name, t) for t in templates)
        saved_picks = load_board_picks()
        for group in groups:
            for item in group.items:
                name = saved_picks.get(item.panel.UniqueId)
                if name == KEEP:
                    pick = KEEP_OWN
                elif name == LEAVE:
                    pick = LEAVE
                else:
                    pick = by_name.get(name) if name else None
                if pick is not None:
                    self.overrides[element_id_value(item.panel.Id)] = pick
        self.board_pick.ItemsSource = [KEEP, LEAVE] + \
            [t.display for t in templates]
        self.board_pick.SelectedIndex = 0
        saved = load_map()
        unticked = load_unticked()
        for group in groups:
            fitting = fitting_templates(templates, group.switchboard)
            choices = [None, KEEP_OWN] + fitting
            template, why = first_choice(group, fitting, saved)
            row = Grid()
            row.Margin = Thickness(0, 5, 0, 5)
            for width in (GridLength(1, GridUnitType.Auto), GridLength(150),
                          GridLength(1, GridUnitType.Star)):
                column = ColumnDefinition()
                column.Width = width
                row.ColumnDefinitions.Add(column)
            label = StackPanel()
            title = TextBlock()
            title.Text = group.prefix
            title.FontWeight = FontWeights.Bold
            title.Foreground = navy
            info = TextBlock()
            info.Text = group.info
            info.FontSize = 11
            info.Foreground = grey
            info.TextWrapping = TextWrapping.Wrap
            label.Children.Add(title)
            label.Children.Add(info)
            tick = CheckBox()
            tick.IsChecked = group.key not in unticked
            tick.VerticalAlignment = VerticalAlignment.Center
            tick.Margin = Thickness(0, 0, 8, 0)
            tick.ToolTip = u"Untick to leave the {} boards as they are" \
                .format(group.prefix)
            tick.Click += self.tick_changed
            Grid.SetColumn(tick, 0)
            Grid.SetColumn(label, 1)
            box = ComboBox()
            box.ItemsSource = [LEAVE, KEEP] + [t.name for t in fitting]
            box.SelectedIndex = choices.index(template) \
                if template in choices else 0
            box.ToolTip = why if fitting else \
                u"No {} template in this project".format(
                    u"Switchboard" if group.switchboard
                    else u"Branch / Data")
            box.VerticalAlignment = VerticalAlignment.Center
            box.SelectionChanged += self.option_changed
            Grid.SetColumn(box, 2)
            row.Children.Add(tick)
            row.Children.Add(label)
            row.Children.Add(box)
            self.groups_panel.Children.Add(row)
            self.boxes.append((box, group, choices, tick))
        self.sync_ticks()
        self.opt_create.IsChecked = bool(config.get_option("apply_create",
                                                           True))
        self.opt_switch.IsChecked = bool(config.get_option("apply_switch",
                                                           True))
        self.opt_reapply.IsChecked = bool(config.get_option("apply_reapply",
                                                            False))
        self.opt_keep_text.IsChecked = bool(config.get_option(
            "apply_keep_text", True))
        self.opt_changes_only.IsChecked = False
        if selected_ids:
            self.scope_sel.Content = u"Selected boards only ({})".format(
                len(selected_ids))
            self.scope_sel.IsChecked = True
        else:
            self.scope_sel.IsEnabled = False
            self.scope_all.IsChecked = True
        self._ready = True
        self.refresh()

    # ---- state -------------------------------------------------------------
    def ticked(self):
        return dict((group.key, bool(tick.IsChecked))
                    for _, group, _, tick in self.boxes)

    def choices(self, ignore_ticks=False):
        """group key -> TemplateItem or None. An unticked kind counts as
        left as is (its drop-down choice is kept for next time)."""
        out = {}
        for box, group, choices, tick in self.boxes:
            if not ignore_ticks and not tick.IsChecked:
                out[group.key] = None
                continue
            index = box.SelectedIndex
            out[group.key] = choices[index] \
                if 0 <= index < len(choices) else None
        return out

    def refresh(self):
        self.rows = plan_rows(
            self.groups, self.choices(), bool(self.opt_create.IsChecked),
            bool(self.opt_switch.IsChecked),
            bool(self.opt_reapply.IsChecked),
            self.selected_ids if self.scope_sel.IsChecked else None,
            self.by_id, self.overrides)
        self.update_summary()
        self.fill_table()

    def update_summary(self):
        counts = count_actions(self.rows)
        changes = sum(counts[a] for a in CHANGES)
        parts = []
        for action, text in ((A_CREATE, u"{} to create"),
                             (A_SWITCH, u"{} to switch"),
                             (A_REAPPLY, u"{} to re-apply"),
                             (A_SAME, u"{} already on their template"),
                             (A_NO_CREATE, u"{} without schedule (create "
                                           u"off)"),
                             (A_NO_SWITCH, u"{} on another template "
                                           u"(switch off)"),
                             (A_LEAVE, u"{} left as is")):
            if counts[action]:
                parts.append(text.format(counts[action]))
        self.summary_text.Text = u"{} boards:  ".format(len(self.rows)) + \
            (u"  |  ".join(parts) if parts else u"nothing")
        self.apply_button.Content = u"Apply ({} change{})".format(
            changes, u"" if changes == 1 else u"s")
        self.apply_button.IsEnabled = changes > 0

    @staticmethod
    def row_texts(plan):
        """(kind, template now, template after) shown for a plan row."""
        item = plan.item
        now = u"(no schedule)" if item.schedule is None else \
            (item.template_name or u"-")
        after = plan.template.name if plan.action in CHANGES else now
        kind = u"{} ({}){}".format(
            plan.group.prefix,
            u"switchboard" if item.switchboard else u"panel",
            u" - own pick" if plan.picked else u"")
        return kind, now, after

    def fill_table(self):
        from System import Boolean
        from System.Data import DataTable
        self._filling = True
        table = DataTable("plan")
        for column in (u"Board", u"Kind", u"Template now"):
            table.Columns.Add(column)
        table.Columns.Add(u"Reapply", Boolean)
        for column in (u"Template after", u"Action"):
            table.Columns.Add(column)
        only_changes = bool(self.opt_changes_only.IsChecked)
        text = (self.filter_box.Text or u"").strip().upper()
        self.shown = []
        for plan in self.rows:
            if only_changes and plan.action not in CHANGES:
                continue
            if text and text not in plan.item.name.upper() and \
                    text not in plan.group.prefix.upper():
                continue
            kind, now, after = self.row_texts(plan)
            row = table.NewRow()
            row[u"Board"] = plan.item.name
            row[u"Kind"] = kind
            row[u"Template now"] = now
            row[u"Reapply"] = plan.action == A_REAPPLY
            row[u"Template after"] = after
            row[u"Action"] = plan.action
            table.Rows.Add(row)
            self.shown.append(plan)
        table.ColumnChanged += self.cell_changed
        self.table = table
        self.preview_grid.ItemsSource = table.DefaultView
        self._filling = False

    def set_board_pick(self, index, pick, data_row=None):
        """Give the board of preview row `index` its own pick and update
        that row in place (no rebuild - the list keeps its scroll)."""
        old = self.shown[index]
        item = old.item
        if pick is None:
            self.overrides.pop(element_id_value(item.panel.Id), None)
            new = plan_rows([GroupOf(old.group, item)], self.choices(),
                            bool(self.opt_create.IsChecked),
                            bool(self.opt_switch.IsChecked),
                            bool(self.opt_reapply.IsChecked), None,
                            self.by_id, self.overrides)[0]
        else:
            self.overrides[element_id_value(item.panel.Id)] = pick
            new = picked_row(item, old.group, pick, self.by_id)
        new.group = old.group
        self.shown[index] = new
        self.rows = [new if r is old else r for r in self.rows]
        row = data_row if data_row is not None else self.table.Rows[index]
        kind, now, after = self.row_texts(new)
        self._filling = True
        try:
            row[u"Kind"] = kind
            row[u"Template after"] = after
            row[u"Action"] = new.action
            if data_row is None:
                row[u"Reapply"] = new.action == A_REAPPLY
        finally:
            self._filling = False
        self.update_summary()
        return new

    def cell_changed(self, sender, args):
        """The Re-apply tick box of a row: ticked = re-apply the template
        the board is on now; unticked = leave the board as it is."""
        if self._filling or args.Column.ColumnName != u"Reapply":
            return
        index = self.table.Rows.IndexOf(args.Row)
        if not 0 <= index < len(self.shown):
            return
        on = bool(args.ProposedValue)
        new = self.set_board_pick(index, KEEP_OWN if on else LEAVE, args.Row)
        if on and new.action != A_REAPPLY:
            forms.alert(u"{} has no schedule (or no template) - nothing to "
                        u"re-apply.".format(new.item.name), title=APPLY_TITLE)

    def grid_autocol(self, sender, args):
        """Re-apply column = a tick box that works with one click; the
        other columns are read only."""
        if args.PropertyName != u"Reapply":
            args.Column.IsReadOnly = True
            return
        from System.Windows.Controls import DataGridTemplateColumn
        from System.Windows.Markup import XamlReader
        column = DataGridTemplateColumn()
        column.Header = u"Re-apply?"
        column.CellTemplate = XamlReader.Parse(
            u'<DataTemplate xmlns="http://schemas.microsoft.com/winfx/2006/'
            u'xaml/presentation"><CheckBox HorizontalAlignment="Center" '
            u'VerticalAlignment="Center" IsChecked="{Binding Reapply, '
            u'Mode=TwoWay, UpdateSourceTrigger=PropertyChanged}"/>'
            u'</DataTemplate>')
        column.Width = DataGridLengthAuto()
        args.Column = column

    def tick_listed(self, value):
        for index in range(len(self.shown)):
            item = self.shown[index].item
            if value and item.schedule is None:
                continue
            self.set_board_pick(index, KEEP_OWN if value else LEAVE)

    def tick_listed_click(self, sender, args):
        self.tick_listed(True)

    def untick_listed_click(self, sender, args):
        self.tick_listed(False)

    def filter_changed(self, sender, args):
        if self._ready:
            self.fill_table()

    # ---- events ------------------------------------------------------------
    def sync_ticks(self):
        """Grey out the drop-downs of unticked kinds; show the count."""
        on = 0
        for box, _, _, tick in self.boxes:
            box.IsEnabled = bool(tick.IsChecked)
            if tick.IsChecked:
                on += 1
        self.ticked_text.Text = u"{} of {} kinds ticked".format(
            on, len(self.boxes))

    def set_all_ticks(self, value):
        for _, _, _, tick in self.boxes:
            tick.IsChecked = value
        self.sync_ticks()
        if self._ready:
            self.refresh()

    def tick_changed(self, sender, args):
        self.sync_ticks()
        if self._ready:
            self.refresh()

    def tick_all_click(self, sender, args):
        self.set_all_ticks(True)

    def untick_all_click(self, sender, args):
        self.set_all_ticks(False)

    def option_changed(self, sender, args):
        if self._ready:
            self.refresh()

    def apply_click(self, sender, args):
        save_choices(self.choices(ignore_ticks=True),
                     self.opt_create.IsChecked, self.opt_switch.IsChecked,
                     self.opt_reapply.IsChecked, self.ticked())
        config.apply_keep_text = bool(self.opt_keep_text.IsChecked)
        script.save_config()
        save_board_picks(self.board_pick_names())
        self.keep_text = bool(self.opt_keep_text.IsChecked)
        self.result = [r for r in self.rows if r.action in CHANGES]
        self.Close()

    def selected_plans(self):
        out = []
        view = self.preview_grid.ItemsSource
        for selected in self.preview_grid.SelectedItems:
            try:
                index = view.Table.Rows.IndexOf(selected.Row)
            except Exception:
                continue
            if 0 <= index < len(self.shown):
                out.append(self.shown[index])
        return out

    def board_set_click(self, sender, args):
        plans = self.selected_plans()
        if not plans:
            forms.alert(u"Select one or more boards in the preview list "
                        u"first (Ctrl / Shift + click).", title=APPLY_TITLE)
            return
        index = self.board_pick.SelectedIndex
        if index == 0:
            pick = KEEP_OWN
        elif index == 1:
            pick = LEAVE
        elif 2 <= index < len(self.templates) + 2:
            pick = self.templates[index - 2]
        else:
            return
        refused = []
        for plan in plans:
            item = plan.item
            if pick is not KEEP_OWN and pick != LEAVE and \
                    not template_fits(pick.template, item.panel):
                refused.append(item.name)
                continue
            self.overrides[element_id_value(item.panel.Id)] = pick
        if refused:
            forms.alert(u"{} is a {} template - not set for: {}".format(
                pick.name, TYPE_LABELS.get(pick.type_key, pick.type_key),
                u", ".join(refused)), title=APPLY_TITLE)
        self.refresh()

    def board_clear_click(self, sender, args):
        for plan in self.selected_plans():
            self.overrides.pop(element_id_value(plan.item.panel.Id), None)
        self.refresh()

    def board_pick_names(self):
        """panel UniqueId -> saved text for every board of this project
        ('' = no own pick)."""
        out = {}
        for group in self.groups:
            for item in group.items:
                pick = self.overrides.get(element_id_value(item.panel.Id))
                if pick is None:
                    out[item.panel.UniqueId] = u""
                elif pick is KEEP_OWN:
                    out[item.panel.UniqueId] = KEEP
                elif pick == LEAVE:
                    out[item.panel.UniqueId] = LEAVE
                else:
                    out[item.panel.UniqueId] = pick.name
        return out

    def close_click(self, sender, args):
        self.Close()


def report_left(rows):
    """After Apply: boards left alone, by kind."""
    left = {}
    for row in rows:
        if row.action in (A_LEAVE, A_NO_CREATE, A_NO_SWITCH):
            left.setdefault((row.group.prefix, row.action), []).append(
                row.item.name)
    if not left:
        return
    output.print_md(u"### Not changed")
    for (prefix, action), names in sorted(left.items()):
        output.print_md(u"- **{}** - {}: {}".format(
            prefix, action.lower(), u", ".join(names)))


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
    """After Apply: every board of a ticked kind is checked again - is its
    schedule now on the template chosen for its kind? Lists those that are
    not, with the reason, so nothing is missed silently."""
    names = dict((element_id_value(t.Id), element_name(t)) for t in
                 DB.FilteredElementCollector(doc)
                 .OfClass(PanelScheduleTemplate))
    off = []
    for row in rows:
        if row.template is None or row.item.schedule is None:
            continue
        try:
            now = element_id_value(row.item.schedule.GetTemplate())
        except Exception:
            continue
        if now == element_id_value(row.template.template.Id):
            continue
        why = {A_NO_SWITCH: u"'Switch schedules that use another "
                            u"template' was off"}.get(row.action,
                                                      u"Revit refused it")
        off.append(u"{} ({}): on {}, chosen {} - {}{}".format(
            row.item.name, row.group.prefix, names.get(now, u"-"),
            row.template.name, why, owner_note(row.item.schedule.Id)))
    if off:
        output.print_md(u"### Not on the chosen template after Apply ({})"
                        .format(len(off)))
        for line in off:
            output.print_md(u"- " + line)
    else:
        output.print_md(u"### Check: every schedule of the ticked kinds is "
                        u"on its chosen template")


def run_one_shot():
    """Every board gets the template of its kind: create the missing
    schedules, switch the others (and re-apply) - one window, one undo."""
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
    groups = group_boards(boards)
    try:
        window = ApplyTemplatesWindow(templates, groups,
                                      selected_board_ids())
    except Exception:
        output.print_md(u"Apply Templates window could not open - using "
                        u"the rules form instead.")
        output.print_code(traceback.format_exc())
        run_auto()
        return
    window.ShowDialog()
    if not window.result:
        return
    apply_rows(window.result, window.keep_text)
    report_left(window.rows)
    report_check(window.rows)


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

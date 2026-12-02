# -*- coding: utf-8 -*-
__title__ = "Bulk Delete\nPanel Templates"
__doc__ = (
    "Delete many panel schedule templates at once. Pick templates from a "
    "searchable list (filtered by Branch Panel / Switchboard / Data Panel); "
    "templates used by a panel schedule and the last template of each type "
    "are protected. One Undo restores everything."
)

# =============================================================================
# BULK DELETE PANEL SCHEDULE TEMPLATES
# -----------------------------------------------------------------------------
# What it does
#   1. Collects every PanelScheduleTemplate in the project (Manage > Panel
#      Schedule Templates) and every panel schedule view that uses one.
#   2. Shows a searchable multi-select list. Each row shows the template type
#      and how many panel schedules use it. A filter switch at the top lets
#      you show "Unused only" or "All".
#   3. PROTECTED - never deleted:
#        - templates used by at least one panel schedule (deleting them would
#          make Revit delete those schedules too);
#        - the LAST remaining template of a type (Branch Panel, Switchboard,
#          Data Panel) - Revit needs at least one to create new schedules.
#   4. Asks for confirmation, then deletes each template in its own
#      sub-transaction. If Revit would delete anything else along with a
#      template (e.g. a schedule view), that template is rolled back and
#      skipped, so only templates are ever removed.
#   5. Prints a report of deleted / skipped templates.
#
# MODIFIES THE MODEL - one transaction; a single Undo (Ctrl+Z) restores all.
# Revit versions: 2023 - 2027 (pyRevit, IronPython or CPython engine).
# =============================================================================

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import (
    PanelScheduleTemplate, PanelScheduleView
)
from pyrevit import forms, revit, script

doc = revit.doc
output = script.get_output()

TITLE = "Bulk Delete Panel Schedule Templates"

TYPE_LABELS = {
    "BranchPanel": "Branch Panel",
    "Switchboard": "Switchboard",
    "DataPanel": "Data Panel",
}


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
def element_id_value(element_id):
    """ElementId -> integer on every Revit version (2023 - 2027).
    Revit 2024+ has ElementId.Value; IntegerValue was REMOVED in 2026."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def template_type_label(template):
    """Readable name of the template's PanelScheduleType."""
    try:
        key = str(template.GetPanelScheduleType())
    except Exception:
        return "Unknown"
    return TYPE_LABELS.get(key, key)


def element_name(element):
    try:
        return element.Name
    except Exception:
        return DB.Element.Name.GetValue(element)


class TemplateItem(object):
    """Row in the selection list."""

    def __init__(self, template, users):
        self.template = template
        self.users = users
        self.type_label = template_type_label(template)
        self.name = element_name(template)

    @property
    def name_display(self):
        if self.users:
            status = "used by {} schedule(s) - protected".format(
                len(self.users))
        else:
            status = "unused"
        return "[{}]  {}   ({})".format(self.type_label, self.name, status)


# -----------------------------------------------------------------------------
# Checks
# -----------------------------------------------------------------------------
if doc.IsFamilyDocument:
    forms.alert("Panel schedule templates exist only in project documents.",
                title=TITLE, exitscript=True)

templates = list(
    DB.FilteredElementCollector(doc).OfClass(PanelScheduleTemplate)
)
if not templates:
    forms.alert("No panel schedule templates found in this project.",
                title=TITLE, exitscript=True)

# Which panel schedules use which template.
users_by_template = {}
for view in DB.FilteredElementCollector(doc).OfClass(PanelScheduleView):
    try:
        if view.IsPanelScheduleTemplate():
            continue
    except Exception:
        pass
    try:
        template_id = view.GetTemplate()
    except Exception:
        continue
    if template_id and template_id != DB.ElementId.InvalidElementId:
        users_by_template.setdefault(
            element_id_value(template_id), []).append(view)

items = []
for template in templates:
    users = users_by_template.get(element_id_value(template.Id), [])
    items.append(TemplateItem(template, users))
items.sort(key=lambda i: (i.type_label, i.name.lower()))

unused_items = [i for i in items if not i.users]

# -----------------------------------------------------------------------------
# Selection
# -----------------------------------------------------------------------------
context = {
    "Unused only": unused_items,
    "All (used ones are skipped)": items,
}
selected = forms.SelectFromList.show(
    context,
    title="{} - select templates to delete".format(TITLE),
    group_selector_title="Show:",
    default_group="Unused only",
    name_attr="name_display",
    multiselect=True,
    button_name="Delete Selected",
    width=700,
    height=600,
)
if not selected:
    script.exit()

# Drop protected (in-use) templates.
skipped = []   # (item, reason)
to_delete = []
for item in selected:
    if item.users:
        names = ", ".join(element_name(v) for v in item.users[:5])
        if len(item.users) > 5:
            names += ", ..."
        skipped.append((item, "used by: " + names))
    else:
        to_delete.append(item)

# Keep at least one template of every type.
total_by_type = {}
for item in items:
    total_by_type[item.type_label] = total_by_type.get(item.type_label, 0) + 1
delete_by_type = {}
for item in to_delete:
    delete_by_type.setdefault(item.type_label, []).append(item)
for type_label, type_items in delete_by_type.items():
    if len(type_items) >= total_by_type[type_label]:
        keep = type_items[0]
        to_delete.remove(keep)
        skipped.append((keep, "last {} template - kept".format(type_label)))

if not to_delete:
    lines = ["Nothing can be deleted:"]
    lines += ["  - {}: {}".format(i.name, r) for i, r in skipped]
    forms.alert("\n".join(lines), title=TITLE, exitscript=True)

message = "Delete {} panel schedule template(s)?".format(len(to_delete))
if skipped:
    message += "\n\n{} selected template(s) are protected and will be " \
               "skipped.".format(len(skipped))
message += "\n\nA single Undo (Ctrl+Z) restores them."
if not forms.alert(message, title=TITLE, yes=True, no=True):
    script.exit()

# -----------------------------------------------------------------------------
# Delete
# -----------------------------------------------------------------------------
deleted = []
transaction = DB.Transaction(doc, "Bulk delete panel schedule templates")
transaction.Start()
try:
    for item in to_delete:
        template_id = item.template.Id
        sub = DB.SubTransaction(doc)
        sub.Start()
        try:
            removed_ids = doc.Delete(template_id)
            extra = [eid for eid in removed_ids
                     if element_id_value(eid) != element_id_value(template_id)]
            if extra:
                sub.RollBack()
                skipped.append(
                    (item, "would also delete {} other element(s) - skipped"
                     .format(len(extra))))
                continue
            sub.Commit()
            deleted.append(item)
        except Exception as error:
            if sub.GetStatus() == DB.TransactionStatus.Started:
                sub.RollBack()
            skipped.append((item, "Revit refused: {}".format(error)))
    transaction.Commit()
except Exception as error:
    if transaction.GetStatus() == DB.TransactionStatus.Started:
        transaction.RollBack()
    forms.alert("Nothing was deleted.\n\n{}".format(error),
                title=TITLE, warn_icon=True, exitscript=True)

# -----------------------------------------------------------------------------
# Report
# -----------------------------------------------------------------------------
output.print_md("## {}".format(TITLE))
output.print_md("**Deleted: {}**".format(len(deleted)))
for item in deleted:
    output.print_md("- [{}] {}".format(item.type_label, item.name))
if skipped:
    output.print_md("**Skipped: {}**".format(len(skipped)))
    for item, reason in skipped:
        output.print_md("- [{}] {} - {}".format(
            item.type_label, item.name, reason))

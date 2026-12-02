# -*- coding: utf-8 -*-
__title__ = "Bulk Delete\nPanel Templates"
__doc__ = (
    "Delete many panel schedule templates at once. Pick templates from a "
    "searchable list (filtered by Branch Panel / Switchboard / Data Panel). "
    "Templates used by panel schedules can be skipped, or their schedules "
    "can be moved to another template of the same type first. The last "
    "template of each type is always kept. One Undo restores everything."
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
#   3. USED TEMPLATES - if any selected template is used by panel schedules
#      you choose to:
#        - Skip them (default, nothing touches the schedules), or
#        - Reassign: pick a replacement template of the same type for each
#          type involved. Each affected schedule is switched to the
#          replacement with Revit's own GenerateInstanceFromTemplate (like
#          the 'Change Template' button: same view, name and sheets). If that
#          fails it is recreated for the same panel, keeps its view name and
#          is put back on every sheet at the same position. Then the old
#          template is deleted.
#          NOTE: manual edits made inside the old schedule (cell overrides,
#          merged cells, text typed into cells) are NOT carried over - the
#          new schedule shows the replacement template's layout.
#   4. The LAST remaining template of each type (Branch Panel, Switchboard,
#      Data Panel) is always kept - Revit needs one to create new schedules.
#   5. Asks for confirmation, then handles each template in its own
#      sub-transaction. If anything fails for a template, or Revit would
#      delete more than that template, everything for that template is
#      rolled back and it is skipped.
#   6. Prints a report of deleted / reassigned / skipped items.
#
# MODIFIES THE MODEL - one transaction; a single Undo (Ctrl+Z) restores all.
# Revit versions: 2023 - 2027 (pyRevit, IronPython or CPython engine).
# =============================================================================

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import (
    PanelScheduleSheetInstance, PanelScheduleTemplate, PanelScheduleView
)
from pyrevit import forms, revit, script

doc = revit.doc
output = script.get_output()


def bind():
    """Point this module at the active document (call at every run)."""
    global doc, output
    doc = revit.doc
    output = script.get_output()

TITLE = "Bulk Delete Panel Schedule Templates"

TYPE_LABELS = {
    "BranchPanel": "Branch Panel",
    "Switchboard": "Switchboard",
    "DataPanel": "Data Panel",
}

OPTION_SKIP = "Skip used templates (leave their schedules alone)"
OPTION_REASSIGN = "Reassign their schedules to another template, then delete"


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
            status = "used by {} schedule(s)".format(len(self.users))
        else:
            status = "unused"
        return "[{}]  {}   ({})".format(self.type_label, self.name, status)


def user_names(item, limit=5):
    names = ", ".join(element_name(v) for v in item.users[:limit])
    if len(item.users) > limit:
        names += ", ..."
    return names


def reassign_schedule(view, new_template_id, placements):
    """Switch one panel schedule to new_template_id.
    First tries Revit's own in-place switch
    (PanelScheduleView.GenerateInstanceFromTemplate - the same as the
    'Change Template' button), which keeps the view, its name and its sheet
    placements. If that fails, the schedule is recreated for the same panel
    with PanelScheduleView.CreateInstanceView, renamed and put back on every
    sheet at the same position. Must run inside an open (sub)transaction."""
    try:
        view.GenerateInstanceFromTemplate(new_template_id)
        if element_id_value(view.GetTemplate()) == \
                element_id_value(new_template_id):
            return view
    except Exception:
        pass

    panel_id = view.GetPanel()
    if panel_id is None or panel_id == DB.ElementId.InvalidElementId:
        raise Exception("schedule '{}' has no panel".format(
            element_name(view)))
    name = element_name(view)
    # Only one panel schedule per panel is allowed, so the old one goes
    # first. Its sheet instances are removed with it.
    doc.Delete(view.Id)
    new_view = PanelScheduleView.CreateInstanceView(
        doc, new_template_id, panel_id)
    if new_view is None:
        raise Exception("Revit could not create a schedule for panel of "
                        "'{}'".format(name))
    try:
        new_view.Name = name
    except Exception:
        pass   # name stays Revit's default; not worth failing for
    for sheet_id, origin in placements:
        sheet = doc.GetElement(sheet_id)
        if sheet is None:
            continue
        instance = PanelScheduleSheetInstance.Create(doc, new_view.Id, sheet)
        instance.Origin = origin
    return new_view


# -----------------------------------------------------------------------------
# Run
# -----------------------------------------------------------------------------
def run_bulk_delete(preselected_ids=None):
    """preselected_ids: element id values of templates already chosen in
    the Panel Tools window - the selection list is then skipped."""
    bind()
    if doc.IsFamilyDocument:
        forms.alert("Panel schedule templates exist only in project documents.",
                    title=TITLE)
        return

    templates = list(
        DB.FilteredElementCollector(doc).OfClass(PanelScheduleTemplate)
    )
    if not templates:
        forms.alert("No panel schedule templates found in this project.",
                    title=TITLE)
        return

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

    # Where each panel schedule is placed on sheets: schedule id -> [(sheet, xyz)]
    placements_by_schedule = {}
    for instance in DB.FilteredElementCollector(doc).OfClass(
            PanelScheduleSheetInstance):
        try:
            placements_by_schedule.setdefault(
                element_id_value(instance.ScheduleId), []).append(
                (instance.OwnerViewId, instance.Origin))
        except Exception:
            pass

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
        "All": items,
    }
    preselected = set(preselected_ids or [])
    selected = [i for i in items
                if element_id_value(i.template.Id) in preselected] or \
        forms.SelectFromList.show(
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
        return

    skipped = []   # (item, reason)
    selected_used = [i for i in selected if i.users]
    reassign = False
    if selected_used:
        choice = forms.CommandSwitchWindow.show(
            [OPTION_SKIP, OPTION_REASSIGN],
            message="{} selected template(s) are used by panel schedules. "
                    "What should happen to them?".format(len(selected_used)),
        )
        if not choice:
            return
        reassign = (choice == OPTION_REASSIGN)

    to_delete = []
    for item in selected:
        if item.users and not reassign:
            skipped.append((item, "used by: " + user_names(item)))
        else:
            to_delete.append(item)

    # Keep at least one template of every type (prefer keeping a used one, so
    # its schedules are left untouched).
    total_by_type = {}
    for item in items:
        total_by_type[item.type_label] = total_by_type.get(item.type_label, 0) + 1
    delete_by_type = {}
    for item in to_delete:
        delete_by_type.setdefault(item.type_label, []).append(item)
    for type_label, type_items in delete_by_type.items():
        if len(type_items) >= total_by_type[type_label]:
            keep = sorted(type_items, key=lambda i: -len(i.users))[0]
            to_delete.remove(keep)
            skipped.append((keep, "last {} template - kept".format(type_label)))

    # Replacement template for every type that has used templates to delete.
    replacement_by_type = {}
    if reassign:
        delete_ids = set(element_id_value(i.template.Id) for i in to_delete)
        used_types = sorted(set(i.type_label for i in to_delete if i.users))
        for type_label in used_types:
            candidates = [i for i in items
                          if i.type_label == type_label
                          and element_id_value(i.template.Id) not in delete_ids]
            replacement = None
            if len(candidates) == 1:
                replacement = candidates[0]
            elif candidates:
                replacement = forms.SelectFromList.show(
                    candidates,
                    title="Replacement {} template for reassigned schedules"
                          .format(type_label),
                    name_attr="name_display",
                    multiselect=False,
                    button_name="Use This Template",
                    width=600,
                    height=450,
                )
            if replacement is None:
                # Cancelled: skip the used templates of this type.
                for item in list(to_delete):
                    if item.users and item.type_label == type_label:
                        to_delete.remove(item)
                        skipped.append(
                            (item, "no replacement chosen - used by: "
                             + user_names(item)))
            else:
                replacement_by_type[type_label] = replacement

    if not to_delete:
        lines = ["Nothing can be deleted:"]
        lines += ["  - {}: {}".format(i.name, r) for i, r in skipped]
        forms.alert("\n".join(lines), title=TITLE)
        return

    reassign_count = sum(len(i.users) for i in to_delete)
    message = "Delete {} panel schedule template(s)?".format(len(to_delete))
    if reassign_count:
        message += "\n\n{} panel schedule(s) will be switched to:".format(
            reassign_count)
        for type_label, replacement in sorted(replacement_by_type.items()):
            message += "\n  - {}: {}".format(type_label, replacement.name)
        message += ("\nView names and sheet positions are kept; manual edits "
                    "inside those schedules are not.")
    if skipped:
        message += "\n\n{} selected template(s) will be skipped.".format(
            len(skipped))
    message += "\n\nA single Undo (Ctrl+Z) restores everything."
    if not forms.alert(message, title=TITLE, yes=True, no=True):
        return

    # -----------------------------------------------------------------------------
    # Reassign + delete
    # -----------------------------------------------------------------------------
    deleted = []
    reassigned = []   # (schedule name, old template name, new template name)
    transaction = DB.Transaction(doc, "Bulk delete panel schedule templates")
    transaction.Start()
    try:
        for item in to_delete:
            template_id = item.template.Id
            sub = DB.SubTransaction(doc)
            sub.Start()
            try:
                moved = []
                if item.users:
                    replacement = replacement_by_type[item.type_label]
                    for view in item.users:
                        name = element_name(view)
                        reassign_schedule(
                            view, replacement.template.Id,
                            placements_by_schedule.get(
                                element_id_value(view.Id), []))
                        moved.append((name, item.name, replacement.name))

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
                reassigned.extend(moved)
            except Exception as error:
                if sub.GetStatus() == DB.TransactionStatus.Started:
                    sub.RollBack()
                skipped.append((item, "failed, nothing changed: {}".format(error)))
        transaction.Commit()
    except Exception as error:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        forms.alert("Nothing was changed.\n\n{}".format(error),
                    title=TITLE, warn_icon=True)
        return

    # -----------------------------------------------------------------------------
    # Report
    # -----------------------------------------------------------------------------
    output.print_md("## {}".format(TITLE))
    output.print_md("**Deleted templates: {}**".format(len(deleted)))
    for item in deleted:
        output.print_md("- [{}] {}".format(item.type_label, item.name))
    if reassigned:
        output.print_md("**Reassigned schedules: {}**".format(len(reassigned)))
        for schedule_name, old_name, new_name in reassigned:
            output.print_md("- {}: {} -> {}".format(
                schedule_name, old_name, new_name))
    if skipped:
        output.print_md("**Skipped: {}**".format(len(skipped)))
        for item, reason in skipped:
            output.print_md("- [{}] {} - {}".format(
                item.type_label, item.name, reason))

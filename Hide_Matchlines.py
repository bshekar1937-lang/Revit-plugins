# -*- coding: utf-8 -*-
__title__ = "Hide Matchlines"
__doc__ = (
    "Hide (or show again) the Matchline category in plan views and view "
    "templates, so matchlines coming from linked models disappear from every "
    "view in one go. Views run by a view template are changed through the "
    "template. Views that also show this model's own matchlines are listed "
    "and you choose whether to include them."
)

# =============================================================================
# HIDE MATCHLINES  -  remove linked-model matchlines from all plan views
# -----------------------------------------------------------------------------
# How it works
#   Linked models set to "By Host View" (Revit's default) follow the host
#   view's Visibility/Graphics. Turning the Matchline annotation category off
#   in a host view therefore hides the matchlines of EVERY link in that view.
#
#   1. Choose: Hide or Show matchlines; all plan views or only the views
#      selected in the Project Browser.
#   2. For each view:
#        - view has a template that controls V/G Annotation -> the TEMPLATE
#          is changed (once, however many views use it)
#        - otherwise the view itself is changed
#   3. Views that also contain this model's OWN matchlines are counted first
#      and you are asked whether to include them (hiding the category hides
#      those too).
#   4. Report in the output window: templates changed, views changed, views
#      skipped and why (e.g. element owned by another user).
#
# MODIFIES THE MODEL (view / template visibility only) in one transaction;
# a single Undo reverses it. Run again with "Show" to turn them back on.
#
# Note: a link whose Display Settings are "Custom" or "By linked view" does
# not follow the host category; those views are flagged in the report.
#
# Revit versions: 2023, 2024, 2025, 2026, 2027 (pyRevit, IronPython engine).
# =============================================================================

from Autodesk.Revit import DB
from pyrevit import forms, revit, script

doc = revit.doc
uidoc = revit.uidoc
TITLE = "Hide Matchlines"

PLAN_TYPES = set([DB.ViewType.FloorPlan, DB.ViewType.CeilingPlan,
                  DB.ViewType.EngineeringPlan, DB.ViewType.AreaPlan])


def element_id_value(element_id):
    """ElementId -> integer on every Revit version (2023 - 2027)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def template_controls_annotation(template):
    """True when the template's V/G Annotation setting is ticked (controlled)."""
    try:
        target = DB.ElementId(DB.BuiltInParameter.VIS_GRAPHICS_ANNOTATION)
        free = template.GetNonControlledTemplateParameterIds()
        return not any(element_id_value(i) == element_id_value(target) for i in free)
    except Exception:
        return True


def own_matchline_count(view):
    try:
        return (DB.FilteredElementCollector(doc, view.Id)
                .OfCategory(DB.BuiltInCategory.OST_Matchline)
                .WhereElementIsNotElementType()
                .GetElementCount())
    except Exception:
        return 0


def links_not_following_host(view):
    """Names of links in this view whose display is not 'By host view'
    (Revit 2024+ API; returns [] where not available)."""
    names = []
    try:
        links = DB.FilteredElementCollector(doc).OfClass(DB.RevitLinkInstance)
        for link in links:
            settings = view.GetLinkOverrides(link.Id)
            if settings is not None and \
                    settings.LinkVisibilityType != DB.LinkVisibility.ByHostView:
                names.append(link.Name.split(" : ")[0])
    except Exception:
        return []
    return sorted(set(names))


def is_plan(view):
    return view is not None and view.ViewType in PLAN_TYPES


def main():
    mode = forms.CommandSwitchWindow.show(
        ["Hide matchlines", "Show matchlines"],
        message="Linked-model matchlines follow the host view. What do you want to do?")
    if not mode:
        return
    hide = mode.startswith("Hide")

    scope = forms.CommandSwitchWindow.show(
        ["All plan views and templates", "Views selected in Project Browser"],
        message="Which views?")
    if not scope:
        return

    category = DB.Category.GetCategory(doc, DB.BuiltInCategory.OST_Matchline)
    if category is None:
        forms.alert("This model has no Matchline category.", title=TITLE)
        return
    cat_id = category.Id

    if scope.startswith("All"):
        all_views = [v for v in DB.FilteredElementCollector(doc).OfClass(DB.View)
                     if is_plan(v)]
    else:
        all_views = [doc.GetElement(i) for i in uidoc.Selection.GetElementIds()]
        all_views = [v for v in all_views if isinstance(v, DB.View) and is_plan(v)]
        if not all_views:
            forms.alert("Select plan views (or view templates) in the Project "
                        "Browser first.", title=TITLE)
            return

    # ---- work out what to change -------------------------------------------
    targets = {}            # element id value -> (element, label, [view names])
    skipped = []            # (view name, reason)
    own = []                # views that show this model's own matchlines
    for view in all_views:
        if view.IsTemplate:
            targets.setdefault(element_id_value(view.Id), (view, "Template", []))
            continue
        template = doc.GetElement(view.ViewTemplateId) \
            if view.ViewTemplateId != DB.ElementId.InvalidElementId else None
        if hide and own_matchline_count(view):
            own.append(view)
        if template is not None and template_controls_annotation(template):
            entry = targets.setdefault(element_id_value(template.Id),
                                       (template, "Template", []))
            entry[2].append(view.Name)
        else:
            targets.setdefault(element_id_value(view.Id), (view, "View", [view.Name]))

    if hide and own:
        names = sorted(v.Name for v in own)
        listing = "\n".join(names[:15]) + ("\n... and {} more".format(len(names) - 15)
                                           if len(names) > 15 else "")
        include = forms.alert(
            "{} view(s) also show matchlines from THIS model:\n\n{}\n\n"
            "Hiding the category hides those too.\n\n"
            "Yes = hide in these views as well\nNo = leave these views unchanged"
            .format(len(own), listing),
            title=TITLE, yes=True, no=True)
        if not include:
            own_ids = set(element_id_value(v.Id) for v in own)
            for key in list(targets):
                element, kind, views = targets[key]
                if kind == "View" and key in own_ids:
                    del targets[key]
                    skipped.append((element.Name, "shows this model's own matchlines"))
                elif kind == "Template":
                    keep = [n for n in views if n not in set(v.Name for v in own)]
                    if len(keep) != len(views):
                        # a template is shared: changing it would hit those views too
                        del targets[key]
                        skipped.append((element.Name, "template used by views that show "
                                                      "this model's own matchlines"))

    if not targets:
        forms.alert("Nothing to change.", title=TITLE)
        return

    n_templates = sum(1 for e in targets.values() if e[1] == "Template")
    n_views = len(targets) - n_templates
    if not forms.alert("{} matchlines in {} view template(s) and {} view(s)?\n\n"
                       "One Undo reverses it.".format("Hide" if hide else "Show",
                                                      n_templates, n_views),
                       title=TITLE, yes=True, no=True):
        return

    # ---- apply ---------------------------------------------------------------
    changed, already = [], 0
    transaction = DB.Transaction(doc, "{} matchlines".format("Hide" if hide else "Show"))
    transaction.Start()
    try:
        for key in sorted(targets):
            element, kind, views = targets[key]
            try:
                if not element.CanCategoryBeHidden(cat_id):
                    skipped.append((element.Name, "Matchline cannot be hidden in this view"))
                    continue
                if element.GetCategoryHidden(cat_id) == hide:
                    already += 1
                    continue
                element.SetCategoryHidden(cat_id, hide)
                changed.append((kind, element.Name, len(views)))
            except Exception as error:
                skipped.append((element.Name, str(error)))
        transaction.Commit()
    except Exception:
        transaction.RollBack()
        raise

    # ---- report ----------------------------------------------------------------
    output = script.get_output()
    output.set_title(TITLE)
    output.print_md("# Matchlines {}".format("hidden" if hide else "shown"))
    output.print_md("**Changed:** {}  |  **Already {}:** {}  |  **Skipped:** {}".format(
        len(changed), "hidden" if hide else "visible", already, len(skipped)))
    if changed:
        output.print_table([[k, n, str(c) if k == "Template" else "-"] for k, n, c in changed],
                           columns=["Type", "Name", "Views using template"],
                           title="Changed")
    if skipped:
        output.print_table([[n, r] for n, r in skipped], columns=["Name", "Reason"],
                           title="Skipped")

    if hide:
        custom = []
        for view in all_views:
            if not view.IsTemplate:
                names = links_not_following_host(view)
                if names:
                    custom.append([output.linkify(view.Id, view.Name), ", ".join(names)])
        if custom:
            output.print_table(custom, columns=["View", "Links not 'By host view'"],
                               title="Check these: link display is Custom / By linked view, "
                                     "so their matchlines may still show")


main()

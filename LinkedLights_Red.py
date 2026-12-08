# -*- coding: utf-8 -*-
__title__ = "Linked Lights Red"
__doc__ = (
    "Shows the lights of linked Revit models in red in the chosen views, "
    "even when a view template is applied. A view filter is created (or "
    "reused) and added to the view - or to its view template when the "
    "template controls V/G Filters - with red lines and a solid red fill."
)

# =============================================================================
# LINKED LIGHTS RED
# -----------------------------------------------------------------------------
# Why a view filter
#   The Revit API cannot override the graphics of a single element inside a
#   linked model (View.SetElementOverrides only takes host element ids).
#   A view filter added to the HOST view does apply to linked elements while
#   the link is displayed "By Host View" (the default), so the tool:
#     1. creates (or reuses) the filter "Linked Lights - Red" on the light
#        categories you pick (Lighting Fixtures / Lighting Devices),
#     2. sets red projection + cut lines and a solid red surface + cut fill,
#     3. adds it to every chosen view.
#
# View templates
#   When a view's template controls "V/G Overrides Filters", the view itself
#   cannot be changed (Revit refuses). You choose one of:
#     - Edit the view template (recommended): the filter is added to the
#       template, so EVERY view using that template shows the lights red.
#     - Detach the template: the template is removed from the chosen views
#       (they keep their current look) and the filter is added to the view.
#   Views whose template does NOT control filters are edited directly.
#
# Good to know
#   - The filter is category based, so lights modelled in the HOST model in
#     the same categories turn red too.
#   - A link set to "By Linked View" / "Custom" in V/G > Revit Links ignores
#     host filters: such views are listed in the summary (Revit 2024+).
#   - Filters higher in the V/G Filters list win. If another filter also
#     overrides lights, move "Linked Lights - Red" to the top by hand (the
#     API cannot reorder filters).
#
# MODIFIES THE MODEL in one transaction - a single Undo (Ctrl+Z) reverts it.
# Revit versions: 2023 - 2027 (pyRevit).
# =============================================================================

from Autodesk.Revit import DB
from pyrevit import forms, revit, script

TITLE = "Linked Lights Red"
FILTER_NAME = "Linked Lights - Red"
RED = DB.Color(255, 0, 0)

LIGHT_CATEGORIES = [
    ("Lighting Fixtures", DB.BuiltInCategory.OST_LightingFixtures),
    ("Lighting Devices", DB.BuiltInCategory.OST_LightingDevices),
]

doc = revit.doc
uidoc = revit.uidoc
output = script.get_output()

FILTERS_PARAM_ID = DB.ElementId(DB.BuiltInParameter.VIS_GRAPHICS_FILTERS)


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
def element_id_value(element_id):
    """ElementId.IntegerValue was removed in Revit 2026; Value exists 2024+."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def get_template(view):
    if view.IsTemplate:
        return None
    tid = view.ViewTemplateId
    if tid is None or tid == DB.ElementId.InvalidElementId:
        return None
    return doc.GetElement(tid)


def template_controls_filters(template):
    non_controlled = template.GetNonControlledTemplateParameterIds()
    return not any(pid == FILTERS_PARAM_ID for pid in non_controlled)


def get_solid_fill_id():
    for fp in DB.FilteredElementCollector(doc).OfClass(DB.FillPatternElement):
        pattern = fp.GetFillPattern()
        if pattern.IsSolidFill and \
                pattern.Target == DB.FillPatternTarget.Drafting:
            return fp.Id
    return DB.ElementId.InvalidElementId


def red_overrides():
    ogs = DB.OverrideGraphicSettings()
    solid_id = get_solid_fill_id()
    ogs.SetProjectionLineColor(RED)
    ogs.SetCutLineColor(RED)
    ogs.SetHalftone(False)
    if solid_id != DB.ElementId.InvalidElementId:
        ogs.SetSurfaceForegroundPatternId(solid_id)
        ogs.SetSurfaceForegroundPatternColor(RED)
        ogs.SetSurfaceForegroundPatternVisible(True)
        ogs.SetCutForegroundPatternId(solid_id)
        ogs.SetCutForegroundPatternColor(RED)
        ogs.SetCutForegroundPatternVisible(True)
    return ogs


def find_filter(name):
    for f in DB.FilteredElementCollector(doc).OfClass(
            DB.ParameterFilterElement):
        if f.Name == name:
            return f
    return None


def get_or_create_filter(category_ids):
    from System.Collections.Generic import List
    cats = List[DB.ElementId](category_ids)
    existing = find_filter(FILTER_NAME)
    if existing:
        existing.SetCategories(cats)
        existing.ClearRules()  # category-only: every element in the category
        return existing, False
    return DB.ParameterFilterElement.Create(doc, FILTER_NAME, cats), True


def apply_filter(view, filter_id, ogs):
    if not view.IsFilterApplied(filter_id):
        view.AddFilter(filter_id)
    view.SetFilterVisibility(filter_id, True)
    try:
        view.SetIsFilterEnabled(filter_id, True)  # Revit 2021+
    except AttributeError:
        pass
    view.SetFilterOverrides(filter_id, ogs)


def unhide_categories(view, category_ids):
    """Make sure the light categories are visible (skipped when a template
    locks V/G model categories - Revit refuses the change then)."""
    for cid in category_ids:
        try:
            if view.CanCategoryBeHidden(cid) and view.GetCategoryHidden(cid):
                view.SetCategoryHidden(cid, False)
        except Exception:
            pass


def link_display_warnings(view, link_instances):
    """Links shown 'By Linked View' / 'Custom' ignore host filters (2024+)."""
    names = []
    if not hasattr(view, "GetLinkOverrides"):
        return names
    for link in link_instances:
        try:
            settings = view.GetLinkOverrides(link.Id)
        except Exception:
            continue
        if settings is None:
            continue
        try:
            vis_type = settings.LinkVisibilityType
        except AttributeError:
            continue
        if str(vis_type) != "ByHostView":
            names.append("{} ({})".format(link.Name, vis_type))
    return names


# -----------------------------------------------------------------------------
# 1. Links and light counts
# -----------------------------------------------------------------------------
link_instances = list(
    DB.FilteredElementCollector(doc).OfClass(DB.RevitLinkInstance))
if not link_instances:
    forms.alert("This model has no Revit links.", title=TITLE, exitscript=True)

# -----------------------------------------------------------------------------
# 2. Categories
# -----------------------------------------------------------------------------
filterable = set(element_id_value(cid) for cid in
                 DB.ParameterFilterUtilities.GetAllFilterableCategories())
cat_options = [name for name, bic in LIGHT_CATEGORIES
               if int(bic) in filterable]
picked_cats = forms.SelectFromList.show(
    cat_options, title="{} - light categories".format(TITLE),
    multiselect=True, button_name="Use these categories")
if not picked_cats:
    script.exit()
category_ids = [DB.ElementId(bic) for name, bic in LIGHT_CATEGORIES
                if name in picked_cats]

light_counts = []
for link in link_instances:
    link_doc = link.GetLinkDocument()
    if link_doc is None:
        light_counts.append("{}: not loaded".format(link.Name))
        continue
    count = 0
    for name, bic in LIGHT_CATEGORIES:
        if name in picked_cats:
            count += DB.FilteredElementCollector(link_doc).OfCategory(bic)\
                .WhereElementIsNotElementType().GetElementCount()
    light_counts.append("{}: {} light(s)".format(link.Name, count))

# -----------------------------------------------------------------------------
# 3. Views
# -----------------------------------------------------------------------------
scope = forms.CommandSwitchWindow.show(
    ["Active view", "Pick views..."], message="Make linked lights red in:")
if not scope:
    script.exit()

if scope == "Active view":
    views = [doc.ActiveView]
else:
    views = forms.select_views(
        title="{} - choose views".format(TITLE),
        button_name="Make lights red", multiple=True,
        filterfunc=lambda v: v.AreGraphicsOverridesAllowed()) or []
    if not views:
        script.exit()

views = [v for v in views if v.AreGraphicsOverridesAllowed()]
if not views:
    forms.alert("The active view does not support graphic overrides "
                "(sheets, schedules, legends...).", title=TITLE,
                exitscript=True)

# Views whose template locks V/G Filters
locked = [(v, get_template(v)) for v in views]
locked = [(v, t) for v, t in locked if t and template_controls_filters(t)]

mode = "template"
if locked:
    template_names = sorted(set(t.Name for v, t in locked))
    choice = forms.CommandSwitchWindow.show(
        ["Edit view template (recommended)", "Detach template from views"],
        message=("{} view(s) use a template that controls V/G Filters:\n  {}"
                 "\n\nEditing the template turns linked lights red in every "
                 "view that uses it.").format(
                     len(locked), "\n  ".join(template_names)))
    if not choice:
        script.exit()
    mode = "template" if choice.startswith("Edit") else "detach"

# -----------------------------------------------------------------------------
# 4. Apply
# -----------------------------------------------------------------------------
edited_views, edited_templates, detached, link_warnings, failed = \
    [], [], [], [], []
locked_ids = set(element_id_value(v.Id) for v, t in locked)

with revit.Transaction(TITLE, doc=doc):
    light_filter, created = get_or_create_filter(category_ids)
    ogs = red_overrides()
    done_templates = set()

    for view in views:
        template = get_template(view)
        is_locked = element_id_value(view.Id) in locked_ids
        try:
            if is_locked and mode == "template":
                key = element_id_value(template.Id)
                if key not in done_templates:
                    apply_filter(template, light_filter.Id, ogs)
                    unhide_categories(template, category_ids)
                    done_templates.add(key)
                    edited_templates.append(template.Name)
                target = template
            else:
                if is_locked:  # detach
                    view.ViewTemplateId = DB.ElementId.InvalidElementId
                    detached.append(view.Name)
                apply_filter(view, light_filter.Id, ogs)
                unhide_categories(view, category_ids)
                edited_views.append(view.Name)
                target = view
            bad_links = link_display_warnings(target, link_instances)
            if bad_links:
                link_warnings.append("{}: {}".format(
                    view.Name, ", ".join(bad_links)))
        except Exception as error:
            failed.append("{}: {}".format(view.Name, error))

# -----------------------------------------------------------------------------
# 5. Summary
# -----------------------------------------------------------------------------
summary = ["Filter '{}' {}.".format(
    FILTER_NAME, "created" if created else "updated")]
summary.append("\nLinked models:\n  " + "\n  ".join(light_counts))
if edited_templates:
    summary.append("\nView templates edited (all their views):\n  "
                   + "\n  ".join(edited_templates))
if edited_views:
    summary.append("\nViews edited:\n  " + "\n  ".join(edited_views))
if detached:
    summary.append("\nTemplate detached from:\n  " + "\n  ".join(detached))
if link_warnings:
    summary.append("\nThese links are NOT shown 'By Host View', so host "
                   "filters do not reach them - set them to By Host View in "
                   "V/G > Revit Links:\n  " + "\n  ".join(link_warnings))
if failed:
    summary.append("\nFailed:\n  " + "\n  ".join(failed))

forms.alert("\n".join(summary), title=TITLE, warn_icon=bool(failed))

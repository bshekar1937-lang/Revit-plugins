# -*- coding: utf-8 -*-
__title__ = "Linked Lights Red"
__doc__ = (
    "Shows the lights of the linked Revit models you pick in red in the "
    "chosen views, "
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
#     1. lets you pick the linked models whose lights should turn red,
#     2. creates (or reuses) a filter on the light categories you pick
#        (Lighting Fixtures / Lighting Devices):
#          - ALL links picked -> "Linked Lights - Red", category only
#          - SOME links picked -> "Linked Lights - Red - <link names>", with
#            rules matching the Family + Type names of the lights found in
#            those links (a filter cannot tell which link an element is in,
#            so family/type names are what makes it link specific),
#     3. sets red projection + cut lines and a solid red surface + cut fill,
#     4. adds it to every chosen view.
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
#   - The filter cannot see which model an element belongs to. With all
#     links picked, host lights in the same categories turn red too. With
#     some links picked, any light (host or other link) that uses the SAME
#     family + type name turns red too - the summary lists such shared types.
#   - Several instances of one link share one model, so links are picked by
#     link type (all its instances go red together).
#   - Run the tool again after the link gains new light types.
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


def safe_filter_name(name):
    """Filter names may not contain {}[]|;<>?`~:\\ and should stay short."""
    for ch in '{}[]|;<>?`~:\\':
        name = name.replace(ch, "_")
    return name[:120]


def string_equals_rule(param_bip, value):
    pid = DB.ElementId(param_bip)
    try:
        return DB.ParameterFilterRuleFactory.CreateEqualsRule(pid, value)
    except Exception:  # older signature with caseSensitive
        return DB.ParameterFilterRuleFactory.CreateEqualsRule(pid, value, True)


def param_filter(param_bip, value):
    return DB.ElementParameterFilter(string_equals_rule(param_bip, value))


def combine(filters, logical):
    from System.Collections.Generic import List
    if len(filters) == 1:
        return filters[0]
    return logical(List[DB.ElementFilter](filters))


def family_type_filter(family_types, by_type=True):
    """OR over families of (Family Name == f AND Type Name in types)."""
    per_family = []
    for family in sorted(family_types):
        fam = param_filter(DB.BuiltInParameter.ALL_MODEL_FAMILY_NAME, family)
        if not by_type:
            per_family.append(fam)
            continue
        types = [param_filter(DB.BuiltInParameter.ALL_MODEL_TYPE_NAME, t)
                 for t in sorted(family_types[family])]
        per_family.append(combine(
            [fam, combine(types, DB.LogicalOrFilter)], DB.LogicalAndFilter))
    return combine(per_family, DB.LogicalOrFilter)


def build_rule_filter(cats, family_types):
    """Family + type rule filter; falls back to family name only if Revit
    does not accept the nested filter."""
    for by_type in (True, False):
        elem_filter = family_type_filter(family_types, by_type)
        if DB.ParameterFilterElement.\
                ElementFilterIsAcceptableForParameterFilterElement(
                    doc, cats, elem_filter):
            return elem_filter, by_type
    raise Exception("Revit does not accept Family/Type Name rules for the "
                    "chosen categories.")


def get_or_create_filter(name, category_ids, family_types=None):
    """family_types None -> category only filter (every element)."""
    from System.Collections.Generic import HashSet
    # ISet needed by ElementFilterIsAcceptableForParameterFilterElement;
    # a HashSet is also an ICollection for Create / SetCategories.
    cats = HashSet[DB.ElementId]()
    for cid in category_ids:
        cats.Add(cid)
    elem_filter, by_type = None, True
    if family_types:
        elem_filter, by_type = build_rule_filter(cats, family_types)

    existing = find_filter(name)
    if existing:
        existing.SetCategories(cats)
        if elem_filter is None:
            existing.ClearRules()
        else:
            existing.SetElementFilter(elem_filter)
        return existing, False, by_type
    if elem_filter is None:
        return DB.ParameterFilterElement.Create(doc, name, cats), True, by_type
    return (DB.ParameterFilterElement.Create(doc, name, cats, elem_filter),
            True, by_type)


def family_and_type(element, source_doc):
    """Family name and type name as a filter rule reads them."""
    etype = source_doc.GetElement(element.GetTypeId())
    if etype is None:
        return None, None
    family = getattr(etype, "FamilyName", None)
    if not family:
        p = etype.get_Parameter(DB.BuiltInParameter.ALL_MODEL_FAMILY_NAME)
        family = p.AsString() if p else None
    p = etype.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
    type_name = p.AsString() if p else None
    if not type_name:
        type_name = DB.Element.Name.__get__(etype)
    return family, type_name


def collect_family_types(source_doc, bics):
    """{family: set(types)} and element count for the light categories."""
    result, count = {}, 0
    for bic in bics:
        for el in DB.FilteredElementCollector(source_doc).OfCategory(bic)\
                .WhereElementIsNotElementType():
            count += 1
            family, type_name = family_and_type(el, source_doc)
            if family and type_name:
                result.setdefault(family, set()).add(type_name)
    return result, count


def pairs(family_types):
    return set((f, t) for f, ts in family_types.items() for t in ts)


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
# 1. Links
# -----------------------------------------------------------------------------
link_instances = list(
    DB.FilteredElementCollector(doc).OfClass(DB.RevitLinkInstance))
if not link_instances:
    forms.alert("This model has no Revit links.", title=TITLE, exitscript=True)

# Group instances by link type: instances of one type share one document.
links_by_type = {}
for inst in link_instances:
    links_by_type.setdefault(element_id_value(inst.GetTypeId()), []).append(
        inst)


class LinkOption(object):
    def __init__(self, type_id, instances):
        self.type_id = type_id
        self.instances = instances
        self.link_type = doc.GetElement(instances[0].GetTypeId())
        self.name = DB.Element.Name.__get__(self.link_type)
        self.link_doc = None
        for inst in instances:
            self.link_doc = inst.GetLinkDocument()
            if self.link_doc is not None:
                break

    @property
    def label(self):
        state = "" if self.link_doc else "   [NOT LOADED]"
        extra = "" if len(self.instances) == 1 else \
            "   ({} instances)".format(len(self.instances))
        return "{}{}{}".format(self.name, extra, state)


link_options = sorted(
    (LinkOption(tid, insts) for tid, insts in links_by_type.items()),
    key=lambda o: o.name.lower())
loaded_options = [o for o in link_options if o.link_doc is not None]
if not loaded_options:
    forms.alert("None of the Revit links is loaded.", title=TITLE,
                exitscript=True)

picked_links = forms.SelectFromList.show(
    loaded_options, name_attr="label",
    title="{} - pick the links whose lights turn red".format(TITLE),
    multiselect=True, button_name="Use these links")
if not picked_links:
    script.exit()
all_links = len(picked_links) == len(loaded_options)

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
picked_bics = [bic for name, bic in LIGHT_CATEGORIES if name in picked_cats]
category_ids = [DB.ElementId(bic) for bic in picked_bics]

# Lights in the picked links
light_counts = []
family_types = {}
for option in picked_links:
    ft, count = collect_family_types(option.link_doc, picked_bics)
    for family, types in ft.items():
        family_types.setdefault(family, set()).update(types)
    light_counts.append("{}: {} light(s), {} type(s)".format(
        option.name, count, len(pairs(ft))))

if not family_types:
    forms.alert("The picked links contain no {}.".format(
        " / ".join(picked_cats)), title=TITLE, exitscript=True)

# Types that also exist elsewhere would turn red there too.
shared_types = []
if not all_links:
    picked_pairs = pairs(family_types)
    others = [(o.name, o.link_doc) for o in loaded_options
              if o not in picked_links]
    others.append(("Host model", doc))
    for other_name, other_doc in others:
        ft, _ = collect_family_types(other_doc, picked_bics)
        common = picked_pairs & pairs(ft)
        if common:
            shared_types.append("{}: {}".format(other_name, ", ".join(
                "{} : {}".format(f, t) for f, t in sorted(common))))

if all_links:
    filter_name = FILTER_NAME
else:
    filter_name = safe_filter_name("{} - {}".format(
        FILTER_NAME, ", ".join(o.name for o in picked_links)))

if shared_types:
    if not forms.alert(
            "These light types of the picked link(s) are also used in other "
            "models, so those lights will turn red too:\n\n  {}\n\n"
            "Continue?".format("\n  ".join(shared_types)),
            title=TITLE, yes=True, no=True):
        script.exit()

picked_instances = [inst for o in picked_links for inst in o.instances]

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
    light_filter, created, by_type = get_or_create_filter(
        filter_name, category_ids, None if all_links else family_types)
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
            bad_links = link_display_warnings(target, picked_instances)
            if bad_links:
                link_warnings.append("{}: {}".format(
                    view.Name, ", ".join(bad_links)))
        except Exception as error:
            failed.append("{}: {}".format(view.Name, error))

# -----------------------------------------------------------------------------
# 5. Summary
# -----------------------------------------------------------------------------
summary = ["Filter '{}' {}.".format(
    filter_name, "created" if created else "updated")]
if all_links:
    summary.append("Matches every light in the chosen categories "
                   "(all links, and the host model).")
elif by_type:
    summary.append("Matches the Family + Type names of the picked links' "
                   "lights.")
else:
    summary.append("Matches the Family names of the picked links' lights "
                   "(Revit refused the Type Name rules).")
summary.append("\nPicked links:\n  " + "\n  ".join(light_counts))
if shared_types:
    summary.append("\nShared types (also red elsewhere):\n  "
                   + "\n  ".join(shared_types))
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

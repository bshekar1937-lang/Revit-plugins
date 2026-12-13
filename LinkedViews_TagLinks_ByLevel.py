# -*- coding: utf-8 -*-
__title__ = "Linked Views & Tags by Level"
__doc__ = (
    "Level by level: set every Revit link in the chosen plan views (or their "
    "view templates) to 'By linked view' with the linked plan of the same "
    "level, then tag the linked mechanical, plumbing / water supply and "
    "electrical elements that are visible in each view. Elements that are "
    "already tagged are skipped, so the tool can be run again at any time."
)

# =============================================================================
# LINKED VIEWS & TAGS BY LEVEL
# -----------------------------------------------------------------------------
# Typical use (BMS / coordination drawings):
#   - The MEP models (mechanical, plumbing, electrical...) are linked.
#   - For every level (Basement 2, Level 1, ...) the host plan must show each
#     link "By linked view" using that discipline's plan of the SAME level,
#     and the linked equipment must be tagged.
#
# What it does, for every plan view you tick:
#   1. LINKED VIEWS - for each ticked link, the linked plan of the same level
#      is found:
#         a) linked level = the one whose elevation (after the link's
#            position transform) is nearest the host level, within the
#            tolerance; if none is close enough, a level with the same name;
#         b) linked plans on that level of the same view type (floor plan /
#            ceiling plan / structural plan), not templates;
#         c) the "name contains" keywords of that link (e.g. MECH or
#            "HVAC, MECHANICAL") narrow the list, the global "ignore views
#            containing" words remove working / coordination copies;
#         d) of what is left, the shortest name wins (alternatives are listed
#            in the report).
#      The link is then set, as chosen, to:
#         - BY HOST VIEW (default): the linked model's own tags and text
#           are NEVER drawn (the only reliable way - the API cannot switch
#           off a link's annotation categories). The linked equipment uses
#           the BMS view's own settings. The linked plan found above is
#           still the source the tags are copied from.
#         - CUSTOM: V/G Custom with that linked plan; filters,
#           object styles, colour fill, nested links, discipline, phase,
#           phase filter, detail level and view range come from the linked
#           plan; annotation categories cannot be set by the API, and in
#           practice the linked tags may still show.
#         - BY LINKED VIEW: everything from the linked plan, its tags too.
#      SCOPE: only plan views whose name or view template contains the scope
#      words (default "BMS") are listed and changed, so fire alarm, PAVA and
#      other layouts are not disturbed. A template that is ALSO used by any
#      view outside the scope is never written to (only 'RVT Links' may be
#      unchecked, which leaves those views as they are): the BMS view
#      gets its own per-level copy instead ("BMS - <template> - <level>" if
#      the template name has no scope word).
#      Where the view's template controls "RVT Links", you choose:
#         - TEMPLATE  : write it into the template (skipped when the same
#                       template is used by views of different levels, as a
#                       template can only show one linked view per link);
#         - PER LEVEL : copy the template as "<template> - <level>", set the
#                       links there and assign it to that level's views
#                       (the copy is reused on later runs);
#         - RELEASE (default): uncheck "RVT Links" in the template and set
#                       the links on each view. Other views using the
#                       template keep their current link display (it only
#                       becomes editable per view), so this is allowed on
#                       shared templates and reported.
#   LINKS & EQUIPMENT - only links LOADED in this model are offered. Each
#      link's discipline is read from its file name (changeable per link)
#      and only that discipline's EQUIPMENT is tagged:
#         Mechanical       -> Mechanical Equipment
#         Electrical       -> Electrical Equipment
#         Fire alarm       -> Electrical Equipment (FA panels; tick Fire
#                             Alarm Devices if panels are modelled so)
#         Fire protection  -> Mechanical + Plumbing Equipment (pumps, tanks)
#         Drainage / water -> Plumbing + Mechanical Equipment (a ticked
#                             link switched off in the view / template is
#                             turned on first, so it is shown and tagged)
#         Other            -> not used (architecture, structure, ...)
#      Fixtures, devices, pipes, ducts etc. are never tagged.
#   1b. TURN OFF UNNEEDED (option, default on) - with 'By host view' the
#      links follow the BMS view's categories, so every MEP category except
#      the ticked equipment (fixtures, lighting, devices, wires, conduits,
#      cable trays, pipes, ducts, fittings, accessories, sprinklers...) is
#      switched off in the BMS view or its BMS-only template. Categories
#      this model itself shows in the view (your BMS cable trays, DDC
#      panels...) stay on. Architecture / structure is never touched. A
#      template shared with non-BMS views only gets 'V/G Overrides Model'
#      unchecked (those views keep their look); the BMS views are changed.
#   2. TAGS - for the elements of the ticked categories that are visible in
#      the view from the ticked links (elements already tagged in the view
#      and nested sub-components are skipped):
#         COPY mode (default) - the tags the MEP designers already placed in
#            the linked plan (the one shown 'By linked view', else the plan
#            of the same level) are recreated in the host view: same tag
#            family & type, same head position, leader end condition, elbow,
#            free end and rotation, all moved by the link's position.
#            Missing tag families are copied in from the link (optional;
#            same-named types already in the model are kept). Optionally the
#            elements nobody tagged in the link get a tag at their centre.
#            EXACT FORMAT (default): the tag family is opened from the link
#            and loaded as it is, named '<family> [<link>]' - a same-named
#            family of another version in this model is what shows '?'.
#            Tags are taken from the plan shown in pass 1 first, then from
#            the link's other plans of the same level (FCUs are often
#            tagged there). Equipment still untagged gets the tag type the
#            link uses for that family (or most for the category).
#         CENTRE mode - every element gets a tag of the chosen type at its
#            centre (+ optional offset / leader).
#      Tag text size follows the host view scale; keep the host view at the
#      linked plan's scale so copied tags sit exactly as in the link.
#
#   QUICK PROCESS (default) - fast, the links are never switched to
#   By linked view:
#      1. ticked links (and any other link still 'By linked view') ->
#         By host view; hidden ticked links (drainage, water supply...)
#         turned on
#      2. pipes, ducts, trays, conduits, light fixtures, sockets, devices,
#         sprinklers... turned off in the BMS template (equipment on)
#      3. the linked plan's tags (same level) are copied - read straight
#         from the link - with the link's exact tag families; equipment
#         the link left untagged (or a link with no matching plan) gets
#         the link's tag for that family / the step 4 type at its centre
#      4. only clashing tags are arranged
#   LINKS' GRIDS: the API cannot untick a link's Grids. Set ONE view or
#      template up by hand (V/G > Revit Links > link > Custom > Annotation
#      Categories: Custom > untick Grids) and pick it in 'copy V/G Revit
#      Links from': every BMS view gets exactly those link settings
#      (ApplyViewTemplateParameters with only 'RVT Links'). Links already
#      set to Custom by hand are never reset by the quick process.
#   FULL PROCESS ('Linked view first, then off'):
#      pass 1  links By linked view (plan of the same level)
#      tags    copied from that linked plan into this model
#      pass 2  linked view off (By host view): the linked model's own tags
#              and text disappear; unwanted categories switched off
#      arrange ALL tags on linked equipment (also earlier runs'): tags of
#              equipment close together are stacked in one column beside
#              the group with leaders (all horizontal, leaders never
#              cross); a tag clashing with this model's elements,
#              annotations or other tags moves a little away. Clearance is
#              in mm on the sheet (scaled by the view).
#   3. GREY CHECK - linked equipment drawn grey is explained per view and
#      link: halftone ticked for the link (V/G > Revit Links; removed by
#      the tool when 'Remove link halftone' is ticked - BMS views and
#      BMS-only templates only), and, for 'By linked view', the linked
#      plan's own settings (Display Model 'As underlay', halftone
#      categories / filters, equipment EXISTING or DEMOLISHED in the
#      linked view's phase). Linked models are read-only, so those are
#      reported with the fix.
#
# "Preview only" runs everything inside transactions that are ROLLED BACK
# and prints what would happen - nothing is changed.
#
# MODIFIES THE MODEL - one Undo group per run ("Linked Views & Tags").
# Revit versions: 2024, 2025, 2026, 2027 (pyRevit, IronPython engine).
#   - View.SetLinkOverrides / RevitLinkGraphicsSettings and the
#     FilteredElementCollector(doc, viewId, linkId) constructor need 2024+.
#   - Element ids are read through element_id_value() (IntegerValue was
#     removed in 2026).
# =============================================================================

import clr
import math
import os
import tempfile

from Autodesk.Revit import DB
from pyrevit import forms, revit, script

clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
from System.Collections.Generic import List
from System.Windows import GridLength, GridUnitType, SystemParameters, Thickness
from System.Windows import (
    CornerRadius, FontWeights, VerticalAlignment, Visibility
)
from System.Windows.Controls import (
    Border, CheckBox, ColumnDefinition, ComboBox, Grid, StackPanel,
    TextBlock, TextBox, WrapPanel
)
from System.Windows.Input import Cursors
from System.Windows.Media import BrushConverter

_BRUSHES = BrushConverter()


def brush(hex_colour):
    return _BRUSHES.ConvertFromString(hex_colour)

doc = revit.doc
uidoc = revit.uidoc
output = script.get_output()

TITLE = "Linked Views & Tags by Level"
PLAN_TYPES = (DB.ViewType.FloorPlan, DB.ViewType.CeilingPlan,
              DB.ViewType.EngineeringPlan)

# EQUIPMENT ONLY - (label, element category, tag category). Fixtures,
# devices, pipes, ducts... are deliberately not offered. Categories that do
# not exist in the running Revit version are left out.
ME, EE, PE, FAD = ("Mechanical Equipment", "Electrical Equipment",
                   "Plumbing Equipment", "Fire Alarm Devices")
CATEGORY_SPECS = [
    (ME, "OST_MechanicalEquipment", "OST_MechanicalEquipmentTags"),
    (EE, "OST_ElectricalEquipment", "OST_ElectricalEquipmentTags"),
    (PE, "OST_PlumbingEquipment", "OST_PlumbingEquipmentTags"),
    (FAD, "OST_FireAlarmDevices", "OST_FireAlarmDeviceTags"),
]

# Link disciplines, detected from the link file name. Each takes only its
# own equipment by default; the categories can be changed per link.
#   (key, label, phrases in the name, short codes as separate words,
#    default categories)
DISCIPLINES = [
    ("fa", "Fire alarm", ["FIRE ALARM", "FIREALARM", "FIRE-ALARM"],
     ["FA", "FAS", "FD"], [EE]),
    ("fp", "Fire protection",
     ["FIRE PROTECTION", "FIREPROTECTION", "FIRE FIGHTING",
      "FIREFIGHTING", "SPRINKLER", "FIRE SUPPRESSION"],
     ["FP", "FF", "FPS", "SPK"], [ME, PE]),
    ("dr", "Drainage / water supply",
     ["DRAINAGE", "PLUMBING", "SANITARY", "WATER SUPPLY", "WATERSUPPLY",
      "WATER", "DOMESTIC", "STORM", "SOIL", "WASTE", "IRRIGATION"],
     ["DR", "PL", "PLU", "PHE", "PH", "WS", "SD", "SW", "DWS", "CWS", "HWS",
      "CW", "HW", "DW", "WT", "PD"], [PE, ME]),
    ("mech", "Mechanical", ["MECHANICAL", "MECH", "HVAC"],
     ["M", "ME", "AC", "MEC"], [ME]),
    ("elec", "Electrical", ["ELECTRICAL", "ELEC", "POWER", "LIGHTING"],
     ["E", "EL", "ELE", "LV"], [EE]),
    ("other", "Other - not used", [], [], []),
]
DISCIPLINE_KEYS = [d[0] for d in DISCIPLINES]


def detect_discipline(link_name):
    """-> discipline key from the link file name ('other' if unknown)."""
    text = link_name.upper()
    words = set(w for w in "".join(
        ch if ch.isalnum() else " " for ch in text).split())
    for key, _, phrases, codes, _ in DISCIPLINES:
        if any(phrase in text for phrase in phrases) or \
                any(code in words for code in codes):
            return key
    return "other"


def discipline_defaults(key):
    for d_key, _, _, _, defaults in DISCIPLINES:
        if d_key == key:
            return list(defaults)
    return []


DEFAULT_SETTINGS = {
    "scope_words": "BMS",
    "template_mode": "release",
    "link_display_v2": "by_host",
    "tolerance_mm": "300",
    "ignore_words": "",
    "do_links": "1",
    "do_tags": "1",
    "leader": "0",
    "arrange": "1",
    "beside": "1",
    "arrange_ee_only2": "0",
    "tag_colour": "grey",
    "arrange_scope2": "clashing",
    "exact_tags": "1",
    "all_sources": "1",
    "tag_gap": "2",
    "offset_x": "0",
    "offset_y": "0",
    "skip_nested": "1",
    "clear_halftone": "1",
    "hide_words": "SHAFT",
    "hide_unneeded": "1",
    "switch_all": "1",
    "hide_grids": "1",
    "link_master": "",
    "process": "quick",
    "unhide_links": "1",
    "containment_keyword": "BMS",
    "clear_tags": "0",
    "preview": "0",
    "tag_mode2": "copy",
    "tag_rest": "1",
    "load_tag_types": "1",
    "link_config": "",          # "<link>=discipline~cat;cat~keywords|..."
    "tag_types": "",            # "label=tag name|..." chosen last time
}


# =============================================================================
# Small helpers
# =============================================================================
def element_id_value(element_id):
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def mm_to_internal(value):
    return DB.UnitUtils.ConvertToInternalUnits(value, DB.UnitTypeId.Millimeters)


def internal_to_mm(value):
    return value / mm_to_internal(1.0)


def element_name(element):
    try:
        return DB.Element.Name.__get__(element)
    except Exception:
        parameter = element.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
        return parameter.AsString() if parameter else "?"


def symbol_label(symbol):
    return "{} : {}".format(symbol.FamilyName, element_name(symbol))


def bic(name):
    return getattr(DB.BuiltInCategory, name, None)


def category_exists(built_in):
    try:
        return DB.Category.GetCategory(doc, built_in) is not None
    except Exception:
        return False


def split_words(text):
    return [w.strip().upper() for w in (text or "").replace(";", ",")
            .split(",") if w.strip()]


def normalise(text):
    return "".join(ch for ch in (text or "").upper() if ch.isalnum())


def parse_mm(text, label, allow_negative=True):
    try:
        value = float(str(text).strip().replace(",", "."))
    except ValueError:
        raise ValueError("'{}' must be a number in mm.".format(label))
    if not allow_negative and value < 0:
        raise ValueError("'{}' cannot be negative.".format(label))
    return value


def level_of_view(view):
    level = view.GenLevel
    if level is None:
        return None
    return level


def rvt_links_parameter_id():
    return DB.ElementId(DB.BuiltInParameter.VIS_GRAPHICS_RVT_LINKS)


def link_settings_holder(view):
    """The element whose link settings the view really shows: its template
    when the template controls 'RVT Links', otherwise the view itself."""
    template = doc.GetElement(view.ViewTemplateId)
    if template is not None and template_controls_links(template):
        return template
    return view


def template_controls_links(template):
    target = element_id_value(rvt_links_parameter_id())
    for pid in template.GetNonControlledTemplateParameterIds():
        if element_id_value(pid) == target:
            return False
    return True


def in_scope(view, scope_words):
    """A view belongs to the scope (e.g. BMS) when its name or its view
    template's name contains one of the scope words. No words = all."""
    if not scope_words:
        return True
    names = [view.Name.upper()]
    template = doc.GetElement(view.ViewTemplateId)
    if template is not None:
        names.append(element_name(template).upper())
    return any(w in n for w in scope_words for n in names)


_TEMPLATE_USERS = {}


def template_users(template):
    """Every (non-template) view in the model that uses this template."""
    key = element_id_value(template.Id)
    if key not in _TEMPLATE_USERS:
        _TEMPLATE_USERS[key] = [
            v for v in DB.FilteredElementCollector(doc).OfClass(DB.View)
            if not v.IsTemplate and v.ViewTemplateId == template.Id
        ]
    return _TEMPLATE_USERS[key]


def outside_users(template, scope_words):
    """Views using the template that are NOT in scope (fire alarm, PAVA...).
    Such a template must never be changed."""
    return [v for v in template_users(template)
            if not in_scope(v, scope_words)]


# =============================================================================
# Settings
# =============================================================================
def load_settings():
    settings = dict(DEFAULT_SETTINGS)
    try:
        config = script.get_config()
    except Exception:
        return settings, None
    for key in DEFAULT_SETTINGS:
        try:
            stored = config.get_option(key, None)
        except Exception:
            stored = None
        if stored is not None:
            settings[key] = str(stored)
    return settings, config


def save_settings(config, settings):
    if config is None:
        return
    try:
        for key, value in settings.items():
            setattr(config, key, value)
        script.save_config()
    except Exception:
        pass


def decode_pairs(text):
    pairs = {}
    for chunk in (text or "").split("|"):
        if "=" in chunk:
            key, value = chunk.split("=", 1)
            pairs[key] = value
    return pairs


def encode_pairs(pairs):
    return "|".join("{}={}".format(k.replace("|", " ").replace("=", " "),
                                   v.replace("|", " "))
                    for k, v in pairs.items())


# =============================================================================
# Model data
# =============================================================================
class LinkInfo(object):
    def __init__(self, instance):
        self.instance = instance
        self.link_doc = instance.GetLinkDocument()
        self.transform = instance.GetTotalTransform()
        self.tag_categories = set()     # equipment labels chosen per link
        link_type = doc.GetElement(instance.GetTypeId())
        self.name = element_name(link_type) if link_type else instance.Name
        # Instance name shows "file.rvt : location" - keep it readable.
        self.label = "{}  (id {})".format(self.name,
                                          element_id_value(instance.Id))
        self._levels = None
        self._plans = None

    def levels(self):
        """[(level, elevation in HOST coordinates)]"""
        if self._levels is None:
            self._levels = []
            for level in DB.FilteredElementCollector(self.link_doc) \
                    .OfClass(DB.Level):
                z = self.transform.OfPoint(
                    DB.XYZ(0, 0, level.ProjectElevation)).Z
                self._levels.append((level, z))
        return self._levels

    def plans(self):
        if self._plans is None:
            self._plans = [
                v for v in DB.FilteredElementCollector(self.link_doc)
                .OfClass(DB.ViewPlan)
                if not v.IsTemplate and v.ViewType in PLAN_TYPES
                and v.GenLevel is not None
            ]
        return self._plans

    def match_level(self, host_level, tolerance):
        host_z = host_level.ProjectElevation
        best, best_gap = None, None
        for level, z in self.levels():
            gap = abs(z - host_z)
            if gap <= tolerance and (best_gap is None or gap < best_gap):
                best, best_gap = level, gap
        if best is not None:
            return best, "elevation"
        wanted = normalise(host_level.Name)
        for level, _ in self.levels():
            if normalise(level.Name) == wanted:
                return level, "name"
        return None, None

    def match_view(self, host_view, tolerance, keywords, ignore_words):
        """-> (linked view or None, note, alternatives)"""
        host_level = level_of_view(host_view)
        if host_level is None:
            return None, "host view has no level", []
        level, how = self.match_level(host_level, tolerance)
        if level is None:
            return None, "no linked level near '{}'".format(
                host_level.Name), []
        lid = element_id_value(level.Id)
        candidates = [v for v in self.plans()
                      if v.ViewType == host_view.ViewType
                      and element_id_value(v.GenLevel.Id) == lid]
        if not candidates:
            return None, "no {} on linked level '{}'".format(
                host_view.ViewType, level.Name), []
        if ignore_words:
            candidates = [v for v in candidates
                          if not any(w in v.Name.upper()
                                     for w in ignore_words)]
        if keywords:
            candidates = [v for v in candidates
                          if any(w in v.Name.upper() for w in keywords)]
        if not candidates:
            return None, "no view on '{}' matches the name filters".format(
                level.Name), []
        candidates.sort(key=lambda v: (len(v.Name), v.Name))
        note = "level '{}' by {}".format(level.Name, how)
        return candidates[0], note, [v.Name for v in candidates[1:]]


class CategoryInfo(object):
    def __init__(self, label, element_bic, tag_bic, default_on):
        self.label = label
        self.element_bic = element_bic
        self.tag_bic = tag_bic
        self.default_on = default_on
        self.tag_types = []        # [(label, symbol)]
        self.default_index = -1
        self._collect_tag_types()

    def _collect_tag_types(self):
        own = []
        if self.tag_bic is not None:
            own = sorted(DB.FilteredElementCollector(doc)
                         .OfClass(DB.FamilySymbol).OfCategory(self.tag_bic),
                         key=symbol_label)
        multi = sorted(DB.FilteredElementCollector(doc)
                       .OfClass(DB.FamilySymbol)
                       .OfCategory(DB.BuiltInCategory.OST_MultiCategoryTags),
                       key=symbol_label)
        self.tag_types = [(symbol_label(s), s) for s in own] + \
                         [("[Multi-Category] " + symbol_label(s), s)
                          for s in multi]
        if not self.tag_types:
            return
        self.default_index = 0
        if self.tag_bic is not None:
            try:
                default_id = doc.GetDefaultFamilyTypeId(
                    DB.ElementId(self.tag_bic))
                for index, (_, symbol) in enumerate(self.tag_types):
                    if symbol.Id == default_id:
                        self.default_index = index
                        break
            except Exception:
                pass


def collect_links():
    links = []
    for instance in DB.FilteredElementCollector(doc) \
            .OfClass(DB.RevitLinkInstance):
        try:
            if instance.GetLinkDocument() is not None:
                links.append(LinkInfo(instance))
        except Exception:
            pass
    links.sort(key=lambda l: l.label.upper())
    return links


def collect_plan_views():
    views = [v for v in DB.FilteredElementCollector(doc).OfClass(DB.ViewPlan)
             if not v.IsTemplate and v.ViewType in PLAN_TYPES
             and v.GenLevel is not None]
    views.sort(key=lambda v: (v.GenLevel.ProjectElevation, v.Name))
    return views


def collect_categories():
    result = []
    for label, element_name_, tag_name in CATEGORY_SPECS:
        element_bic = bic(element_name_)
        if element_bic is None or not category_exists(element_bic):
            continue
        tag_bic = bic(tag_name)
        result.append(CategoryInfo(label, element_bic, tag_bic, False))
    return result


# =============================================================================
# Dialog
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Linked Views &amp; Tags by Level" Width="1220" Height="880"
        MinWidth="1000" MinHeight="640"
        WindowStartupLocation="CenterScreen" ShowInTaskbar="False"
        Background="#F1F4F9" FontFamily="Segoe UI" FontSize="12"
        Foreground="#1E293B" UseLayoutRounding="True">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="16,14"/>
      <Setter Property="Margin" Value="0,0,12,12"/>
    </Style>
    <Style x:Key="Badge" TargetType="Border">
      <Setter Property="Width" Value="24"/>
      <Setter Property="Height" Value="24"/>
      <Setter Property="CornerRadius" Value="12"/>
      <Setter Property="Background" Value="#DBEAFE"/>
      <Setter Property="Margin" Value="0,0,10,0"/>
    </Style>
    <Style x:Key="BadgeText" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#1D4ED8"/>
      <Setter Property="FontWeight" Value="Bold"/>
      <Setter Property="HorizontalAlignment" Value="Center"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style x:Key="CardTitle" TargetType="TextBlock">
      <Setter Property="FontSize" Value="14"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#0F172A"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style x:Key="Label" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#334155"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Margin" Value="0,8,0,4"/>
    </Style>
    <Style x:Key="Hint" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
      <Setter Property="Margin" Value="0,2,0,6"/>
    </Style>
    <Style TargetType="CheckBox">
      <Setter Property="Margin" Value="0,3"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Height" Value="30"/>
      <Setter Property="Padding" Value="8,0"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="TextBox">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    BorderBrush="{TemplateBinding BorderBrush}"
                    BorderThickness="1" CornerRadius="6">
              <ScrollViewer x:Name="PART_ContentHost"
                            Margin="{TemplateBinding Padding}"
                            VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="BorderBrush" Value="#93C5FD"/>
              </Trigger>
              <Trigger Property="IsKeyboardFocused" Value="True">
                <Setter TargetName="bd" Property="BorderBrush" Value="#2563EB"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="30"/>
      <Setter Property="Padding" Value="8,0"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style x:Key="PrimaryButton" TargetType="Button">
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="Background" Value="#2563EB"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Height" Value="36"/>
      <Setter Property="Padding" Value="22,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    CornerRadius="8" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#1D4ED8"/>
              </Trigger>
              <Trigger Property="IsPressed" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#1E40AF"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="SecondaryButton" TargetType="Button">
      <Setter Property="Foreground" Value="#334155"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Height" Value="36"/>
      <Setter Property="Padding" Value="20,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    BorderBrush="#CBD5E1" BorderThickness="1"
                    CornerRadius="8" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#F1F5F9"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Chip" TargetType="Button">
      <Setter Property="Foreground" Value="#1D4ED8"/>
      <Setter Property="Background" Value="#EFF6FF"/>
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Height" Value="26"/>
      <Setter Property="Padding" Value="10,0"/>
      <Setter Property="Margin" Value="0,0,6,6"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    BorderBrush="#BFDBFE" BorderThickness="1"
                    CornerRadius="13" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#DBEAFE"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
  </Window.Resources>

  <Grid Margin="18,16,6,16">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>
    <Grid.ColumnDefinitions>
      <ColumnDefinition Width="290"/>
      <ColumnDefinition Width="*"/>
      <ColumnDefinition Width="*"/>
    </Grid.ColumnDefinitions>

    <!-- header -->
    <StackPanel Grid.Row="0" Grid.ColumnSpan="3" Margin="0,0,12,14">
      <TextBlock Text="Linked Views &amp; Tags by Level" FontSize="20"
                 FontWeight="SemiBold" Foreground="#0F172A"/>
      <TextBlock Foreground="#64748B" Margin="0,2,0,0"
                 Text="Pick the levels, then the BMS views. Links are shown from the linked plan of the same level, the linked model's own tags are hidden and its equipment is tagged in this model."/>
    </StackPanel>

    <!-- 1. LEVELS -->
    <Border Grid.Row="1" Grid.Column="0" Style="{StaticResource Card}">
      <DockPanel>
        <StackPanel DockPanel.Dock="Top" Orientation="Horizontal"
                    Margin="0,0,0,8">
          <Border Style="{StaticResource Badge}">
            <TextBlock Style="{StaticResource BadgeText}" Text="1"/>
          </Border>
          <TextBlock Style="{StaticResource CardTitle}" Text="Levels"/>
          <TextBlock x:Name="lblLevelCount" Foreground="#64748B"
                     VerticalAlignment="Center" Margin="10,0,0,0"/>
        </StackPanel>
        <TextBox DockPanel.Dock="Top" x:Name="tbLevelFilter"
                 ToolTip="Type to find a level, e.g. B2 or L01"
                 Margin="0,0,0,8"/>
        <WrapPanel DockPanel.Dock="Top">
          <Button x:Name="btnLevelsAll" Style="{StaticResource Chip}"
                  Content="All"/>
          <Button x:Name="btnLevelsNone" Style="{StaticResource Chip}"
                  Content="None"/>
          <Button x:Name="btnLevelsBelow" Style="{StaticResource Chip}"
                  Content="Basements"/>
          <Button x:Name="btnLevelsAbove" Style="{StaticResource Chip}"
                  Content="Above ground"/>
          <Button x:Name="btnLevelsActive" Style="{StaticResource Chip}"
                  Content="Active view's level"/>
        </WrapPanel>
        <TextBlock DockPanel.Dock="Bottom" Style="{StaticResource Hint}"
                   Text="Click a level card to tick it. The badge shows how many BMS views it has; levels without any are dimmed."/>
        <ScrollViewer VerticalScrollBarVisibility="Auto">
          <StackPanel x:Name="spLevels"/>
        </ScrollViewer>
      </DockPanel>
    </Border>

    <!-- 2 + 3. VIEWS / LINKS -->
    <Grid Grid.Row="1" Grid.Column="1">
      <Grid.RowDefinitions>
        <RowDefinition Height="2*"/>
        <RowDefinition Height="3*"/>
      </Grid.RowDefinitions>
      <Border Grid.Row="0" Style="{StaticResource Card}">
        <DockPanel>
          <StackPanel DockPanel.Dock="Top" Orientation="Horizontal"
                      Margin="0,0,0,8">
            <Border Style="{StaticResource Badge}">
              <TextBlock Style="{StaticResource BadgeText}" Text="2"/>
            </Border>
            <TextBlock Style="{StaticResource CardTitle}" Text="BMS views"/>
            <TextBlock x:Name="lblViewCount" Foreground="#64748B"
                       VerticalAlignment="Center" Margin="10,0,0,0"/>
          </StackPanel>
          <Grid DockPanel.Dock="Top" Margin="0,0,0,8">
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="Auto"/>
              <ColumnDefinition Width="110"/>
              <ColumnDefinition Width="Auto"/>
              <ColumnDefinition Width="*"/>
            </Grid.ColumnDefinitions>
            <TextBlock Text="Only named " VerticalAlignment="Center"
                       FontWeight="SemiBold" Foreground="#334155"/>
            <TextBox Grid.Column="1" x:Name="tbScope"
                     ToolTip="Only views whose name or view template contains one of these words (comma separated) are listed and changed - fire alarm, PAVA and other plans are not touched. Empty = all plan views."/>
            <TextBlock Grid.Column="2" Text="   Find " VerticalAlignment="Center"
                       Foreground="#334155"/>
            <TextBox Grid.Column="3" x:Name="tbViewFilter"/>
          </Grid>
          <WrapPanel DockPanel.Dock="Top">
            <Button x:Name="btnViewsAll" Style="{StaticResource Chip}"
                    Content="Tick all shown"/>
            <Button x:Name="btnViewsNone" Style="{StaticResource Chip}"
                    Content="Untick all"/>
          </WrapPanel>
          <ScrollViewer VerticalScrollBarVisibility="Auto">
            <StackPanel x:Name="spViews"/>
          </ScrollViewer>
        </DockPanel>
      </Border>
      <Border Grid.Row="1" Style="{StaticResource Card}">
        <DockPanel>
          <StackPanel DockPanel.Dock="Top" Orientation="Horizontal"
                      Margin="0,0,0,4">
            <Border Style="{StaticResource Badge}">
              <TextBlock Style="{StaticResource BadgeText}" Text="3"/>
            </Border>
            <TextBlock Style="{StaticResource CardTitle}"
                       Text="Loaded links  /  equipment to tag"/>
          </StackPanel>
          <TextBlock DockPanel.Dock="Top" Style="{StaticResource Hint}"
                     Text="Only links loaded in this model are listed. The discipline is read from the file name and picks that link's own equipment: Mechanical - Mechanical Equip.; Electrical / Fire alarm - Electrical Equip.; Fire protection and Drainage / water supply - Plumbing + Mechanical Equip. Change it if a name is not recognised. 'Other' links (architecture, structure...) are not used."/>
          <ScrollViewer VerticalScrollBarVisibility="Auto">
            <StackPanel x:Name="spLinks"/>
          </ScrollViewer>
        </DockPanel>
      </Border>
    </Grid>

    <!-- 4 + 5. CATEGORIES / OPTIONS -->
    <Grid Grid.Row="1" Grid.Column="2">
      <Grid.RowDefinitions>
        <RowDefinition Height="Auto"/>
        <RowDefinition Height="*"/>
      </Grid.RowDefinitions>
      <Border Grid.Row="0" Style="{StaticResource Card}">
        <DockPanel>
          <StackPanel DockPanel.Dock="Top" Orientation="Horizontal"
                      Margin="0,0,0,8">
            <Border Style="{StaticResource Badge}">
              <TextBlock Style="{StaticResource BadgeText}" Text="4"/>
            </Border>
            <TextBlock Style="{StaticResource CardTitle}"
                       Text="Tag type per equipment category"/>
          </StackPanel>
          <ScrollViewer VerticalScrollBarVisibility="Auto">
            <StackPanel x:Name="spCategories"/>
          </ScrollViewer>
        </DockPanel>
      </Border>
      <Border Grid.Row="1" Style="{StaticResource Card}">
        <DockPanel>
          <StackPanel DockPanel.Dock="Top" Orientation="Horizontal"
                      Margin="0,0,0,4">
            <Border Style="{StaticResource Badge}">
              <TextBlock Style="{StaticResource BadgeText}" Text="5"/>
            </Border>
            <TextBlock Style="{StaticResource CardTitle}" Text="Options"/>
          </StackPanel>
          <ScrollViewer VerticalScrollBarVisibility="Auto">
            <StackPanel Margin="0,0,6,0">
              <TextBlock Style="{StaticResource Label}" Text="Process"/>
              <ComboBox x:Name="cbProcess">
                <ComboBoxItem Tag="quick"
                  Content="Quick: host view - turn off unwanted - tag (recommended)"/>
                <ComboBoxItem Tag="full"
                  Content="Full: copy the tags from the linked plans (slow)"/>
              </ComboBox>
              <TextBlock Style="{StaticResource Hint}"
                         Text="Quick: the links go straight to By host view, pipes / ducts / trays / conduits / light fixtures / sockets / devices are turned off in the BMS template, then the equipment is tagged: the linked plan's tags are copied (same family and position, read straight from the link - the view is not switched to By linked view), and equipment the link left untagged gets the link's own tag at its centre."/>
              <TextBlock Style="{StaticResource Label}" Text="Linked views"/>
              <CheckBox x:Name="cbDoLinks"
                        Content="Show each link from its plan of the same level"/>
              <ComboBox x:Name="cbLinkDisplay" Margin="0,4,0,0">
                <ComboBoxItem Tag="by_host"
                  Content="Linked view first, then off: linked tags hidden (recommended)"/>
                <ComboBoxItem Tag="custom_hide"
                  Content="Custom with linked plan (linked tags may still show)"/>
                <ComboBoxItem Tag="by_link_view"
                  Content="By linked view (linked model's tags shown)"/>
              </ComboBox>
              <TextBlock Style="{StaticResource Hint}"
                         Text="Pass 1: each link is shown By linked view (its plan of the same level) and the equipment tags are copied from it. Pass 2: the linked view is switched off (By host view) so the linked model's tags and text disappear, and the unwanted elements are turned off. Then all tags are arranged."/>
              <TextBlock Margin="0,4,0,4" Foreground="#334155"
                         Text="View template:"/>
              <ComboBox x:Name="cbTemplateMode">
                <ComboBoxItem Tag="release"
                  Content="Uncheck 'RVT Links' in the template, set on each view"/>
                <ComboBoxItem Tag="per_level"
                  Content="Copy the template per level ('Template - Level')"/>
                <ComboBoxItem Tag="template"
                  Content="Write into the existing template"/>
              </ComboBox>
              <Grid Margin="0,6,0,0">
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="Auto"/>
                  <ColumnDefinition Width="80"/>
                  <ColumnDefinition Width="Auto"/>
                  <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <TextBlock Text="Level tolerance (mm)  "
                           VerticalAlignment="Center"/>
                <TextBox Grid.Column="1" x:Name="tbTolerance"/>
                <TextBlock Grid.Column="2" Text="   Ignore plans named  "
                           VerticalAlignment="Center"/>
                <TextBox Grid.Column="3" x:Name="tbIgnore"
                         ToolTip="e.g. WORKING, COORD, OLD"/>
              </Grid>
              <CheckBox x:Name="cbUnhideLinks"
                        Content="Turn on ticked links that are switched off (e.g. drainage, water supply)"
                        ToolTip="Before tagging, a ticked link hidden in the BMS view / template (V/G > Revit Links visibility, or the whole RVT Links category) is turned on, so its equipment shows and is tagged."/>
              <CheckBox x:Name="cbSwitchAll"
                        Content="Also switch every other 'By linked view' link to By host view"
                        ToolTip="After the tags are copied, any loaded link still drawn By linked view (also links not ticked above, e.g. an electrical or ELV file) is set to By host view - its equipment stays visible, its tags and other elements go. Links set to Custom (architecture underlay...) are not touched."/>
              <CheckBox x:Name="cbHideUnneeded" FontWeight="SemiBold"
                        Content="Turn off everything except the ticked equipment"
                        ToolTip="Switches off fixtures, lighting, devices, wires, conduits, cable trays, pipes, ducts, fittings, accessories, sprinklers... in the BMS view / BMS-only template. Categories your own model shows in the view (e.g. your BMS cable trays) stay on. Walls, doors and other architecture stay."/>
              <Grid Margin="22,0,0,4">
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="Auto"/>
                  <ColumnDefinition Width="90"/>
                </Grid.ColumnDefinitions>
                <TextBlock Text="Also keep service types named  "
                           VerticalAlignment="Center"
                           ToolTip="Linked cable trays / conduits are hidden with one view filter per Service Type found in the links. Service types THIS model's own containment uses are always kept; service types containing this word are kept too."/>
                <TextBox Grid.Column="1" x:Name="tbContainment"/>
              </Grid>
              <CheckBox x:Name="cbHideGrids"
                        Content="Turn off the grids coming from the links"
                        ToolTip="Switches off the Grids category in the BMS template / view when this model has no grids of its own there (with By host view the links' grids follow it). If this model has grids, it is reported instead."/>
              <TextBlock Margin="22,2,0,2" Foreground="#334155"
                         Text="Links' grids when this model has its own - copy V/G 'Revit Links' from:"/>
              <ComboBox x:Name="cbLinkMaster" Margin="22,0,0,2"
                        ToolTip="Revit's API cannot untick a link's Grids. Set it up ONCE by hand in one view or template, pick it here, and every BMS view gets exactly those link settings - grids from the links off, yours on."/>
              <TextBlock Style="{StaticResource Hint}" Margin="22,0,0,4"
                         Text="Set up once by hand: V/G &gt; Revit Links &gt; each link &gt; Custom &gt; Basics: By host view, Annotation Categories: Custom &gt; untick Grids. Then pick that view / template here."/>
              <CheckBox x:Name="cbClearHalftone"
                        Content="Remove link halftone (grey equipment)"/>
              <Grid Margin="0,4,0,4">
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="Auto"/>
                  <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <TextBlock Text="Hide tags / text containing  "
                           VerticalAlignment="Center"
                           ToolTip="Room tags, space tags, other tags and text notes in the BMS views whose text contains one of these words (comma separated) are hidden in the view (not deleted - Reveal Hidden Elements brings them back). Empty = off."/>
                <TextBox Grid.Column="1" x:Name="tbHideWords"/>
              </Grid>

              <TextBlock Style="{StaticResource Label}" Text="Tags"/>
              <CheckBox x:Name="cbDoTags"
                        Content="Tag the linked equipment in this model"/>
              <ComboBox x:Name="cbTagMode" Margin="0,4,0,4">
                <ComboBoxItem Tag="copy"
                  Content="Copy the linked plan's tags (same type &amp; position)"/>
                <ComboBoxItem Tag="centre"
                  Content="New tags at equipment centre (tag types above)"/>
              </ComboBox>
              <CheckBox x:Name="cbClearTags" Foreground="#B91C1C"
                        Content="Delete earlier tags on linked equipment first (start clean)"/>
              <CheckBox x:Name="cbTagRest"
                        Content="Also tag equipment the link left untagged"/>
              <CheckBox x:Name="cbExactTags" FontWeight="SemiBold"
                        Content="Use the link's exact tag families (same format, no '?')"
                        ToolTip="The tag family is opened from the link and loaded as it is. If this model has a different family with the same name, the link's one is loaded next to it as 'Family [link]'."/>
              <CheckBox x:Name="cbAllSources"
                        Content="Also copy tags from the link's other plans of the same level"/>
              <CheckBox x:Name="cbLoadTagTypes"
                        Content="Load missing tag families from the link"/>
              <CheckBox x:Name="cbArrange" FontWeight="SemiBold"
                        Content="Arrange tags: no clashes with each other or this model"/>
              <TextBlock Margin="0,4,0,2" Foreground="#334155"
                         Text="Colour of the tags on linked equipment:"/>
              <ComboBox x:Name="cbTagColour" Margin="0,0,0,4"
                        ToolTip="Set in this view only (V/G of the tag element), so your own BMS tags stay black. Applies to every tag on linked equipment in the view, also earlier ones.">
                <ComboBoxItem Tag="grey" Content="Grey (linked services read as background)"/>
                <ComboBoxItem Tag="halftone" Content="Halftone"/>
                <ComboBoxItem Tag="black" Content="Normal / black (remove grey)"/>
                <ComboBoxItem Tag="keep" Content="Do not change"/>
              </ComboBox>
              <CheckBox x:Name="cbBeside" FontWeight="SemiBold"
                        Content="Tags right next to the equipment, leaders only where needed"
                        ToolTip="Each tag sits just beside its equipment without a leader. Where that clashes (other tags, this model's door / room tags, the arch link's tags and text, walls, trays...), it goes to the nearest open spot - close equipment as one aligned column - with a leader."/>
              <CheckBox x:Name="cbArrangeEEOnly" Margin="22,0,0,2"
                        Content="Move only Electrical Equipment tags off their spot (others stay right of the equipment)"
                        ToolTip="Electrical tags are moved to the nearest clear side of their panel (right, left, above, below, then stepped up / down) so they do not clash. Mechanical and other tags stay right next to their equipment, not moved further."/>
              <ComboBox x:Name="cbArrangeScope" Margin="22,2,0,2">
                <ComboBoxItem Tag="clashing"
                  Content="Only tags that clash - keep the link's layout (recommended)"/>
                <ComboBoxItem Tag="linked"
                  Content="All tags on linked equipment (also earlier ones)"/>
                <ComboBoxItem Tag="new"
                  Content="Only the tags placed in this run"/>
                <ComboBoxItem Tag="all"
                  Content="Every tag in the view (also tags of this model)"/>
              </ComboBox>
              <Grid Margin="22,2,0,2">
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="Auto"/>
                  <ColumnDefinition Width="60"/>
                  <ColumnDefinition Width="Auto"/>
                  <ColumnDefinition Width="60"/>
                  <ColumnDefinition Width="60"/>
                </Grid.ColumnDefinitions>
                <TextBlock Text="Clearance (mm on sheet) "
                           VerticalAlignment="Center"/>
                <TextBox Grid.Column="1" x:Name="tbTagGap"/>
                <TextBlock Grid.Column="2" Text="   Offset X / Y (mm) "
                           VerticalAlignment="Center"/>
                <TextBox Grid.Column="3" x:Name="tbOffsetX"/>
                <TextBox Grid.Column="4" x:Name="tbOffsetY"
                         Margin="4,0,0,0"/>
              </Grid>
              <CheckBox x:Name="cbLeader"
                        Content="Always add a leader to new tags"/>
              <CheckBox x:Name="cbSkipNested"
                        Content="Skip nested sub-components"/>
            </StackPanel>
          </ScrollViewer>
        </DockPanel>
      </Border>
    </Grid>

    <!-- footer -->
    <Grid Grid.Row="2" Grid.ColumnSpan="3" Margin="0,2,12,0">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="Auto"/>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <CheckBox x:Name="cbPreview" FontWeight="SemiBold"
                VerticalAlignment="Center"
                Content="Preview only (everything is rolled back, report only)"/>
      <TextBlock Grid.Column="1" x:Name="lblStatus" Foreground="#B91C1C"
                 TextWrapping="Wrap" VerticalAlignment="Center"
                 Margin="16,0"/>
      <StackPanel Grid.Column="2" Orientation="Horizontal">
        <Button x:Name="btnCancel" Style="{StaticResource SecondaryButton}"
                Content="Cancel" IsCancel="True" Margin="0,0,10,0"/>
        <Button x:Name="btnRun" Style="{StaticResource PrimaryButton}"
                Content="Run" IsDefault="True"/>
      </StackPanel>
    </Grid>
  </Grid>
</Window>
"""


class LinkedViewsForm(forms.WPFWindow):
    def __init__(self, views, links, categories, settings, preselect_ids):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True)
        self.views = views
        self.links = links
        self.categories = categories
        self.settings = settings
        self.values = None
        try:
            self.MaxHeight = SystemParameters.WorkArea.Height - 20
        except Exception:
            pass

        # --- levels: one card per level, sorted by elevation -----------
        self.level_rows = []          # dicts: id, level, box, card, badge
        seen = {}
        for view in views:
            level = view.GenLevel
            key = element_id_value(level.Id)
            if key in seen:
                continue
            seen[key] = True
            self.level_rows.append(self.make_level_card(level, key))
        active = doc.ActiveView
        self.active_level = element_id_value(active.GenLevel.Id) \
            if active is not None and getattr(active, "GenLevel", None) \
            else None

        # --- views (all built once, shown / hidden by the filters) --------
        self.view_boxes = []
        for view in views:
            template = doc.GetElement(view.ViewTemplateId)
            text = "{}   [{}]".format(view.Name, view.GenLevel.Name)
            if template is not None:
                text += "   template: " + element_name(template)
            box = CheckBox()
            box.Content = text
            box.Tag = view
            box.Margin = Thickness(0, 2, 0, 2)
            box.Click += self.update_count
            if element_id_value(view.Id) in preselect_ids:
                box.IsChecked = True
                for row in self.level_rows:
                    if row["id"] == element_id_value(view.GenLevel.Id):
                        row["box"].IsChecked = True
            self.view_boxes.append(box)
            self.spViews.Children.Add(box)

        # --- links: one card per LOADED link ------------------------------
        stored = decode_pairs(settings["link_config"])
        self.link_rows = []
        for link in links:
            self.link_rows.append(self.make_link_card(
                link, stored.get(link.name)))
        if not links:
            note = TextBlock()
            note.Text = "No loaded Revit links in this model."
            self.spLinks.Children.Add(note)

        # --- categories: tag type per equipment category -----------------
        chosen_tags = decode_pairs(settings["tag_types"])
        self.category_rows = []
        for category in categories:
            row = Grid()
            row.Margin = Thickness(0, 3, 0, 3)
            col_a = ColumnDefinition()
            col_a.Width = GridLength(150)
            col_b = ColumnDefinition()
            col_b.Width = GridLength(1, GridUnitType.Star)
            row.ColumnDefinitions.Add(col_a)
            row.ColumnDefinitions.Add(col_b)
            label = TextBlock()
            label.Text = category.label
            label.VerticalAlignment = VerticalAlignment.Center
            label.FontWeight = FontWeights.SemiBold
            label.Foreground = brush("#334155")
            combo = ComboBox()
            Grid.SetColumn(combo, 1)
            if category.tag_types:
                for tag_label, _ in category.tag_types:
                    combo.Items.Add(tag_label)
                index = category.default_index
                wanted = chosen_tags.get(category.label)
                for i, (tag_label, _) in enumerate(category.tag_types):
                    if tag_label == wanted:
                        index = i
                combo.SelectedIndex = index
            else:
                combo.Items.Add("(none loaded - copied from the link)")
                combo.SelectedIndex = 0
                combo.IsEnabled = False
            row.Children.Add(label)
            row.Children.Add(combo)
            self.spCategories.Children.Add(row)
            self.category_rows.append((category, combo))

        # --- options ------------------------------------------------------
        self.cbDoLinks.IsChecked = settings["do_links"] == "1"
        self.cbDoTags.IsChecked = settings["do_tags"] == "1"
        self.cbLeader.IsChecked = settings["leader"] == "1"
        self.cbArrange.IsChecked = settings["arrange"] == "1"
        self.cbBeside.IsChecked = settings["beside"] == "1"
        self.cbTagColour.SelectedIndex = max(0, [
            "grey", "halftone", "black", "keep"].index(settings["tag_colour"])
            if settings["tag_colour"] in ("grey", "halftone", "black",
                                          "keep") else 0)
        self.cbArrangeEEOnly.IsChecked = settings["arrange_ee_only2"] == "1"
        self.cbArrangeScope.SelectedIndex = 0
        self.cbExactTags.IsChecked = settings["exact_tags"] == "1"
        self.cbAllSources.IsChecked = settings["all_sources"] == "1"
        for i in range(self.cbArrangeScope.Items.Count):
            if str(self.cbArrangeScope.Items[i].Tag) == \
                    settings["arrange_scope2"]:
                self.cbArrangeScope.SelectedIndex = i
        self.tbTagGap.Text = settings["tag_gap"]
        self.cbSkipNested.IsChecked = settings["skip_nested"] == "1"
        self.cbClearHalftone.IsChecked = settings["clear_halftone"] == "1"
        self.tbHideWords.Text = settings["hide_words"]
        self.cbHideUnneeded.IsChecked = settings["hide_unneeded"] == "1"
        self.cbSwitchAll.IsChecked = settings["switch_all"] == "1"
        self.cbHideGrids.IsChecked = settings["hide_grids"] == "1"
        self.master_views = link_master_candidates()
        self.cbLinkMaster.Items.Add("(none)")
        self.cbLinkMaster.SelectedIndex = 0
        for index, (label, _) in enumerate(self.master_views):
            self.cbLinkMaster.Items.Add(label)
            if label == settings["link_master"]:
                self.cbLinkMaster.SelectedIndex = index + 1
        self.cbProcess.SelectedIndex = 1 if settings["process"] == "full" \
            else 0
        self.cbUnhideLinks.IsChecked = settings["unhide_links"] == "1"
        self.tbContainment.Text = settings["containment_keyword"]
        self.cbClearTags.IsChecked = settings["clear_tags"] == "1"
        self.cbPreview.IsChecked = settings["preview"] == "1"
        self.cbTagRest.IsChecked = settings["tag_rest"] == "1"
        self.cbLoadTagTypes.IsChecked = settings["load_tag_types"] == "1"
        self.cbTagMode.SelectedIndex = 1 if settings["tag_mode2"] == \
            "centre" else 0
        self.tbTolerance.Text = settings["tolerance_mm"]
        self.tbOffsetX.Text = settings["offset_x"]
        self.tbOffsetY.Text = settings["offset_y"]
        self.tbIgnore.Text = settings["ignore_words"]
        self.tbScope.Text = settings["scope_words"]
        self.cbTemplateMode.SelectedIndex = 0
        self.cbLinkDisplay.SelectedIndex = 0
        for i in range(self.cbLinkDisplay.Items.Count):
            if str(self.cbLinkDisplay.Items[i].Tag) == \
                    settings["link_display_v2"]:
                self.cbLinkDisplay.SelectedIndex = i
        for i in range(self.cbTemplateMode.Items.Count):
            if str(self.cbTemplateMode.Items[i].Tag) == \
                    settings["template_mode"]:
                self.cbTemplateMode.SelectedIndex = i

        self.btnLevelsAll.Click += lambda s, e: self.set_levels(
            lambda row: True)
        self.btnLevelsNone.Click += lambda s, e: self.set_levels(
            lambda row: False)
        self.btnLevelsBelow.Click += lambda s, e: self.set_levels(
            lambda row: row["level"].ProjectElevation < -1e-6)
        self.btnLevelsAbove.Click += lambda s, e: self.set_levels(
            lambda row: row["level"].ProjectElevation >= -1e-6)
        self.btnLevelsActive.Click += lambda s, e: self.set_levels(
            lambda row: row["id"] == self.active_level)
        self.tbLevelFilter.TextChanged += self.filter_levels
        self.btnViewsAll.Click += lambda s, e: self.set_views(True)
        self.btnViewsNone.Click += lambda s, e: self.set_views(False)
        self.tbViewFilter.TextChanged += self.refresh_views
        self.tbScope.TextChanged += self.refresh_views
        self.btnRun.Click += self.on_run
        self.btnCancel.Click += lambda s, e: self.Close()
        self.refresh_views(None, None)

    # ----------------------------------------------------------------------
    def make_link_card(self, link, stored):
        """Card: [x] link name  [discipline v]
                 [x] Mechanical Equip. [x] Electrical Equip. ...
                 Linked plan name contains [.......]"""
        discipline, cats, keywords = None, None, ""
        if stored:
            parts = stored.split("~")
            if parts and parts[0] in DISCIPLINE_KEYS:
                discipline = parts[0]
            if len(parts) > 1:
                cats = [c for c in parts[1].split(";") if c]
            if len(parts) > 2:
                keywords = parts[2]
        if discipline is None:
            discipline = detect_discipline(link.name)
        if cats is None:
            cats = discipline_defaults(discipline)

        card = Border()
        card.CornerRadius = CornerRadius(8)
        card.BorderThickness = Thickness(1)
        card.BorderBrush = brush("#E2E8F0")
        card.Background = brush("#F8FAFC")
        card.Padding = Thickness(10, 8, 10, 8)
        card.Margin = Thickness(0, 0, 0, 6)
        panel = StackPanel()
        top = Grid()
        for width in (GridLength(1, GridUnitType.Star), GridLength(150)):
            column = ColumnDefinition()
            column.Width = width
            top.ColumnDefinitions.Add(column)
        box = CheckBox()
        box.Content = link.label
        box.FontWeight = FontWeights.SemiBold
        box.VerticalAlignment = VerticalAlignment.Center
        combo = ComboBox()
        combo.Height = 26
        for _, label, _, _, _ in DISCIPLINES:
            combo.Items.Add(label)
        combo.SelectedIndex = DISCIPLINE_KEYS.index(discipline)
        Grid.SetColumn(combo, 1)
        top.Children.Add(box)
        top.Children.Add(combo)
        panel.Children.Add(top)

        chips = WrapPanel()
        chips.Margin = Thickness(22, 4, 0, 2)
        chip_boxes = {}
        for category in self.categories:
            chip = CheckBox()
            chip.Content = category.label.replace(" Equipment", " Equip.")
            chip.Margin = Thickness(0, 2, 12, 2)
            chip.IsChecked = category.label in cats
            chips.Children.Add(chip)
            chip_boxes[category.label] = chip
        panel.Children.Add(chips)

        line = Grid()
        line.Margin = Thickness(22, 2, 0, 0)
        for width in (GridLength.Auto, GridLength(1, GridUnitType.Star)):
            column = ColumnDefinition()
            column.Width = width
            line.ColumnDefinitions.Add(column)
        hint = TextBlock()
        hint.Text = "Linked plan name contains  "
        hint.FontSize = 11
        hint.Foreground = brush("#64748B")
        hint.VerticalAlignment = VerticalAlignment.Center
        text = TextBox()
        text.Height = 26
        text.Text = keywords
        text.ToolTip = "Optional, comma separated, e.g. MECH, HVAC"
        Grid.SetColumn(text, 1)
        line.Children.Add(hint)
        line.Children.Add(text)
        panel.Children.Add(line)
        card.Child = panel

        row = {"link": link, "box": box, "combo": combo, "chips": chip_boxes,
               "text": text, "card": card}

        def restyle():
            on = bool(box.IsChecked)
            card.Background = brush("#EFF6FF" if on else "#F8FAFC")
            card.BorderBrush = brush("#2563EB" if on else "#E2E8F0")
            card.Opacity = 1.0 if on else 0.6

        def on_discipline(sender, args):
            key = DISCIPLINE_KEYS[combo.SelectedIndex]
            defaults = discipline_defaults(key)
            for label, chip in chip_boxes.items():
                chip.IsChecked = label in defaults
            box.IsChecked = key != "other"
            restyle()

        box.IsChecked = discipline != "other" and bool(cats)
        combo.SelectionChanged += on_discipline
        box.Click += lambda s, e: restyle()
        restyle()
        self.spLinks.Children.Add(card)
        return row

    def make_level_card(self, level, key):
        card = Border()
        card.CornerRadius = CornerRadius(8)
        card.BorderThickness = Thickness(1)
        card.Padding = Thickness(10, 7, 10, 7)
        card.Margin = Thickness(0, 0, 0, 6)
        card.Cursor = Cursors.Hand
        grid = Grid()
        for width in (GridLength.Auto, GridLength(1, GridUnitType.Star),
                      GridLength.Auto):
            column = ColumnDefinition()
            column.Width = width
            grid.ColumnDefinitions.Add(column)
        box = CheckBox()
        box.VerticalAlignment = VerticalAlignment.Center
        box.Margin = Thickness(0, 0, 10, 0)
        text = StackPanel()
        name = TextBlock()
        name.Text = level.Name
        name.FontWeight = FontWeights.SemiBold
        name.Foreground = brush("#0F172A")
        elevation = TextBlock()
        elevation.Text = "EL {:+.3f} m".format(
            internal_to_mm(level.ProjectElevation) / 1000.0)
        elevation.FontSize = 11
        elevation.Foreground = brush("#64748B")
        text.Children.Add(name)
        text.Children.Add(elevation)
        Grid.SetColumn(text, 1)
        badge = Border()
        badge.CornerRadius = CornerRadius(10)
        badge.Padding = Thickness(8, 1, 8, 1)
        badge.VerticalAlignment = VerticalAlignment.Center
        badge_text = TextBlock()
        badge_text.FontSize = 11
        badge_text.FontWeight = FontWeights.SemiBold
        badge.Child = badge_text
        Grid.SetColumn(badge, 2)
        grid.Children.Add(box)
        grid.Children.Add(text)
        grid.Children.Add(badge)
        card.Child = grid
        row = {"id": key, "level": level, "box": box, "card": card,
               "badge": badge, "badge_text": badge_text}

        def on_card(sender, args):
            if args.OriginalSource is not box and \
                    not isinstance(args.OriginalSource, CheckBox):
                box.IsChecked = not box.IsChecked
            self.refresh_views(None, None)

        card.MouseLeftButtonUp += on_card
        box.Click += lambda s, e: self.refresh_views(None, None)
        self.spLevels.Children.Add(card)
        return row

    def style_level_cards(self, scope):
        ticked = 0
        for row in self.level_rows:
            count = len([v for v in self.views
                         if element_id_value(v.GenLevel.Id) == row["id"]
                         and in_scope(v, scope)])
            row["badge_text"].Text = "{} view{}".format(
                count, "" if count == 1 else "s")
            on = bool(row["box"].IsChecked)
            ticked += 1 if on else 0
            row["card"].Background = brush("#EFF6FF" if on else "#F8FAFC")
            row["card"].BorderBrush = brush("#2563EB" if on else "#E2E8F0")
            row["badge"].Background = brush("#DBEAFE" if count else "#F1F5F9")
            row["badge_text"].Foreground = brush("#1D4ED8" if count
                                                 else "#94A3B8")
            row["card"].Opacity = 1.0 if count else 0.55
        self.lblLevelCount.Text = "{} of {} ticked".format(
            ticked, len(self.level_rows))

    def filter_levels(self, sender, args):
        words = split_words(self.tbLevelFilter.Text)
        for row in self.level_rows:
            show = not words or all(w in row["level"].Name.upper()
                                    for w in words)
            row["card"].Visibility = Visibility.Visible if show else \
                Visibility.Collapsed

    def set_levels(self, rule):
        for row in self.level_rows:
            if row["card"].Visibility == Visibility.Visible:
                row["box"].IsChecked = bool(rule(row))
        self.refresh_views(None, None)

    def visible_view_boxes(self):
        return [b for b in self.view_boxes
                if b.Visibility == Visibility.Visible]

    def set_views(self, state):
        for box in self.visible_view_boxes():
            box.IsChecked = state
        self.update_count(None, None)

    def refresh_views(self, sender, args):
        levels = set(r["id"] for r in self.level_rows if r["box"].IsChecked)
        words = split_words(self.tbViewFilter.Text)
        scope = split_words(self.tbScope.Text)
        self.style_level_cards(scope)
        for box in self.view_boxes:
            view = box.Tag
            show = element_id_value(view.GenLevel.Id) in levels \
                and in_scope(view, scope)
            if show and words:
                text = str(box.Content).upper()
                show = all(w in text for w in words)
            box.Visibility = Visibility.Visible if show else \
                Visibility.Collapsed
            if not show:
                box.IsChecked = False
        self.update_count(None, None)

    def update_count(self, sender, args):
        shown = len(self.visible_view_boxes())
        ticked = len([b for b in self.view_boxes if b.IsChecked])
        self.lblViewCount.Text = "{} ticked of {} shown".format(ticked, shown)

    # ----------------------------------------------------------------------
    def on_run(self, sender, args):
        try:
            self.values = self.read_values()
        except ValueError as error:
            self.lblStatus.Text = str(error)
            return
        self.Close()

    def read_values(self):
        scope = split_words(self.tbScope.Text)
        views = [b.Tag for b in self.view_boxes
                 if b.IsChecked and in_scope(b.Tag, scope)]
        if not views:
            raise ValueError("Tick at least one plan view (step 2).")
        links = []
        for row in self.link_rows:
            if not row["box"].IsChecked:
                continue
            link = row["link"]
            link.tag_categories = set(
                label for label, chip in row["chips"].items()
                if chip.IsChecked)
            links.append((link, split_words(row["text"].Text)))
        if not links:
            raise ValueError("Tick at least one link (step 3).")
        do_links = bool(self.cbDoLinks.IsChecked)
        do_tags = bool(self.cbDoTags.IsChecked)
        if not (do_links or do_tags or self.cbArrange.IsChecked or
                self.cbBeside.IsChecked):
            raise ValueError("Tick at least one of: linked views, tag the "
                             "linked equipment, arrange tags (options).")
        categories = []
        wanted = set()
        for link, _ in links:
            wanted.update(link.tag_categories)
        for category, combo in self.category_rows:
            if category.label not in wanted:
                continue
            symbol = None
            if category.tag_types and combo.SelectedIndex >= 0:
                symbol = category.tag_types[combo.SelectedIndex][1]
            categories.append((category, symbol))
        tag_mode = str(self.cbTagMode.SelectedItem.Tag)
        process = str(self.cbProcess.SelectedItem.Tag)
        if do_tags and not categories:
            raise ValueError("Tick at least one equipment category on a "
                             "link (step 3).")
        if do_tags and tag_mode == "centre" and \
                not [c for c, s in categories if s is not None]:
            raise ValueError("No tag family is loaded for the ticked "
                             "categories - load one, or use 'Copy tags "
                             "from the linked view'.")
        tolerance = parse_mm(self.tbTolerance.Text, "Level tolerance",
                             allow_negative=False)
        return {
            "views": views,
            "process": process,
            "all_links": [row["link"] for row in self.link_rows],
            "arrange_scope": str(self.cbArrangeScope.SelectedItem.Tag),
            "exact_tags": bool(self.cbExactTags.IsChecked),
            "all_sources": bool(self.cbAllSources.IsChecked),
            "scope_words": scope,
            "links": links,
            "categories": categories,
            "do_links": do_links,
            "do_tags": do_tags,
            "template_mode": str(self.cbTemplateMode.SelectedItem.Tag),
            "link_display": "by_host_direct" if process == "quick" else
            str(self.cbLinkDisplay.SelectedItem.Tag),
            "tolerance": mm_to_internal(tolerance),
            "tolerance_mm": tolerance,
            "offset_x": mm_to_internal(parse_mm(self.tbOffsetX.Text,
                                                "Tag offset X")),
            "offset_y": mm_to_internal(parse_mm(self.tbOffsetY.Text,
                                                "Tag offset Y")),
            "ignore_words": split_words(self.tbIgnore.Text),
            "leader": bool(self.cbLeader.IsChecked),
            "arrange": bool(self.cbArrange.IsChecked),
            "beside": bool(self.cbBeside.IsChecked),
            "tag_colour": str(self.cbTagColour.SelectedItem.Tag),
            "arrange_ee_only": bool(self.cbArrangeEEOnly.IsChecked),
            "tag_gap_mm": parse_mm(self.tbTagGap.Text, "Tag clearance",
                                   allow_negative=False),
            "skip_nested": bool(self.cbSkipNested.IsChecked),
            "clear_halftone": bool(self.cbClearHalftone.IsChecked),
            "hide_words": split_words(self.tbHideWords.Text),
            "hide_unneeded": bool(self.cbHideUnneeded.IsChecked),
            "switch_all": bool(self.cbSwitchAll.IsChecked),
            "hide_grids": bool(self.cbHideGrids.IsChecked),
            "link_master": self.master_views[
                self.cbLinkMaster.SelectedIndex - 1][1]
            if self.cbLinkMaster.SelectedIndex > 0 else None,
            "unhide_links": bool(self.cbUnhideLinks.IsChecked),
            "containment_keyword": self.tbContainment.Text.strip().upper(),
            "clear_tags": bool(self.cbClearTags.IsChecked),
            "preview": bool(self.cbPreview.IsChecked),
            "tag_mode": tag_mode,
            "tag_rest": bool(self.cbTagRest.IsChecked),
            "load_tag_types": bool(self.cbLoadTagTypes.IsChecked),
            # for remembering
            "_settings": {
                "scope_words": self.tbScope.Text.strip(),
                "link_display_v2": str(self.cbLinkDisplay.SelectedItem.Tag),
                "process": process,
                "template_mode": str(self.cbTemplateMode.SelectedItem.Tag),
                "tolerance_mm": self.tbTolerance.Text.strip(),
                "ignore_words": self.tbIgnore.Text.strip(),
                "do_links": "1" if do_links else "0",
                "do_tags": "1" if do_tags else "0",
                "leader": "1" if self.cbLeader.IsChecked else "0",
                "arrange": "1" if self.cbArrange.IsChecked else "0",
                "beside": "1" if self.cbBeside.IsChecked else "0",
                "tag_colour": str(self.cbTagColour.SelectedItem.Tag),
                "arrange_ee_only2":
                    "1" if self.cbArrangeEEOnly.IsChecked else "0",
                "arrange_scope2": str(self.cbArrangeScope.SelectedItem.Tag),
                "exact_tags": "1" if self.cbExactTags.IsChecked else "0",
                "all_sources": "1" if self.cbAllSources.IsChecked else "0",
                "tag_gap": self.tbTagGap.Text.strip(),
                "offset_x": self.tbOffsetX.Text.strip(),
                "offset_y": self.tbOffsetY.Text.strip(),
                "skip_nested": "1" if self.cbSkipNested.IsChecked else "0",
                "containment_keyword": self.tbContainment.Text.strip(),
                "clear_tags": "1" if self.cbClearTags.IsChecked else "0",
                "switch_all": "1" if self.cbSwitchAll.IsChecked else "0",
                "hide_grids": "1" if self.cbHideGrids.IsChecked else "0",
                "link_master": str(self.cbLinkMaster.SelectedItem)
                if self.cbLinkMaster.SelectedIndex > 0 else "",
                "unhide_links": "1" if self.cbUnhideLinks.IsChecked else "0",
                "hide_unneeded":
                    "1" if self.cbHideUnneeded.IsChecked else "0",
                "hide_words": self.tbHideWords.Text.strip(),
                "clear_halftone":
                    "1" if self.cbClearHalftone.IsChecked else "0",
                "preview": "1" if self.cbPreview.IsChecked else "0",
                "tag_mode2": tag_mode,
                "tag_rest": "1" if self.cbTagRest.IsChecked else "0",
                "load_tag_types":
                    "1" if self.cbLoadTagTypes.IsChecked else "0",
                "link_config": encode_pairs(dict(
                    (row["link"].name, "{}~{}~{}".format(
                        DISCIPLINE_KEYS[row["combo"].SelectedIndex],
                        ";".join(label for label, chip in
                                 row["chips"].items() if chip.IsChecked),
                        row["text"].Text.strip().replace("~", " ")))
                    for row in self.link_rows)),
                "tag_types": encode_pairs(dict(
                    (c.label, str(combo.SelectedItem))
                    for c, combo in self.category_rows
                    if c.tag_types and combo.SelectedIndex >= 0)),
            },
        }


# =============================================================================
# Step 1 - linked views
# =============================================================================
CUSTOM_FROM_LINKED_VIEW = ["ViewFilterType", "ObjectStyles", "ColorFill",
                           "NestedLinks", "Discipline", "Phase",
                           "PhaseFilter", "DetailLevel", "ViewRange"]


def link_settings_for(linked_view, display):
    """display 'by_link_view': V/G 'By linked view' (the linked plan's tags
    and text show too).
    display 'custom_hide': V/G 'Custom' with the same linked plan and every
    setting the API offers taken 'By linked view' (filters, object styles,
    colour fill, nested links, discipline, phase, phase filter, detail
    level, view range). Annotation categories are NOT among them, so they
    stay at Custom's default ('By host view') - the linked plan's own tags
    are no longer drawn. Returns (settings, note)."""
    settings = DB.RevitLinkGraphicsSettings()
    if display == "by_host":
        settings.LinkVisibilityType = DB.LinkVisibility.ByHostView
        return settings, "By host view - linked tags hidden; tags copied " \
            "from this plan"
    if display != "custom_hide":
        settings.LinkVisibilityType = DB.LinkVisibility.ByLinkView
        settings.LinkedViewId = linked_view.Id
        return settings, ""
    settings.LinkVisibilityType = DB.LinkVisibility.Custom
    settings.LinkedViewId = linked_view.Id
    missed = []
    for name in CUSTOM_FROM_LINKED_VIEW:
        if name == "ViewRange":
            try:
                if not DB.LinkVisibility.IsViewRangeSupported(linked_view):
                    continue
            except Exception:
                pass
        try:
            setattr(settings, name, DB.LinkVisibility.ByLinkView)
        except Exception:
            missed.append(name)
    note = "Custom, linked tags hidden"
    if missed:
        note += " (by host: {})".format(", ".join(missed))
    return settings, note


def uses_linked_view(settings):
    """True when a link setting draws from a linked view (By linked view or
    Custom with a linked view)."""
    if settings is None:
        return False
    if settings.LinkVisibilityType not in (DB.LinkVisibility.ByLinkView,
                                           DB.LinkVisibility.Custom):
        return False
    return settings.LinkedViewId != DB.ElementId.InvalidElementId


def find_template_by_name(name):
    for view in DB.FilteredElementCollector(doc).OfClass(DB.View):
        if view.IsTemplate and view.Name == name:
            return view
    return None


def copy_template(template, new_name, scope_words):
    """Reuse '<name>' if it exists and only scope views use it; otherwise
    make a fresh copy (name suffixed (2), (3)... if taken)."""
    existing = find_template_by_name(new_name)
    if existing is not None and not outside_users(existing, scope_words):
        return existing, False
    if existing is not None:
        number = 2
        while find_template_by_name("{} ({})".format(new_name, number)):
            number += 1
        new_name = "{} ({})".format(new_name, number)
    new_id = None
    try:
        new_id = template.Duplicate(DB.ViewDuplicateOption.Duplicate)
    except Exception:
        ids = List[DB.ElementId]([template.Id])
        copied = DB.ElementTransformUtils.CopyElements(
            doc, ids, doc, DB.Transform.Identity, DB.CopyPasteOptions())
        new_id = list(copied)[0]
    new_template = doc.GetElement(new_id)
    new_template.Name = new_name
    return new_template, True


def plan_targets(values, log):
    """Decide, for every ticked view, which element receives the link
    overrides (the view itself or a template). Returns
    [(view, how, template)] and changes nothing yet.
    SAFETY: a template that is also used by views outside the scope
    (fire alarm, PAVA...) is never written to - those BMS
    views get their own per-level copy instead."""
    mode = values["template_mode"]
    scope = values["scope_words"]
    plans = []
    for view in values["views"]:
        template = doc.GetElement(view.ViewTemplateId)
        if template is None or not template_controls_links(template):
            plans.append((view, "view", None))
            continue
        how = mode
        others = outside_users(template, scope)
        if mode == "release" and others:
            log.append((view.Name, "-", "'RVT Links' unchecked in template "
                        "'{}'. It is also used by {} other view(s) (e.g. "
                        "'{}'); their link display stays exactly as it is "
                        "now, it just becomes editable per view".format(
                            element_name(template), len(others),
                            others[0].Name)))
        elif mode == "template" and others:
            how = "per_level"
            log.append((view.Name, "-", "Template '{}' is also used by {} "
                        "non-{} view(s) (e.g. '{}') - left untouched; a "
                        "per-level copy is used for this view".format(
                            element_name(template), len(others),
                            "/".join(scope) or "scope", others[0].Name)))
        elif mode == "template":
            levels = set(element_id_value(v.GenLevel.Id)
                         for v in template_users(template)
                         if v.GenLevel is not None)
            if len(levels) > 1:
                how = "per_level"
                log.append((view.Name, "-", "Template '{}' is used on {} "
                            "levels - a per-level copy is used for this "
                            "view".format(element_name(template),
                                          len(levels))))
        plans.append((view, how, template))
    return plans


def apply_links_to_view(view, how, template, values, report, created):
    """Inside an open transaction. Returns False if the view was skipped."""
    if how == "skip":
        return False
    target = view
    if how == "template":
        target = template
    elif how == "release" and template_controls_links(template):
        ids = list(template.GetNonControlledTemplateParameterIds())
        ids.append(rvt_links_parameter_id())
        template.SetNonControlledTemplateParameterIds(
            List[DB.ElementId](ids))
    elif how == "per_level":
        scope = values["scope_words"]
        base = element_name(template)
        if scope and not any(w in base.upper() for w in scope):
            base = "{} - {}".format(scope[0], base)   # e.g. "BMS - MEP Plan"
        name = "{} - {}".format(base, view.GenLevel.Name)
        if element_name(template).endswith(" - " + view.GenLevel.Name) \
                and not outside_users(template, scope):
            target = template            # already this level's own copy
        else:
            target, is_new = copy_template(template, name, scope)
            if is_new:
                created.append(name)
            view.ViewTemplateId = target.Id

    if values["process"] == "quick":
        set_links_by_host_view(view, target, values, report)
        return True

    for link, keywords in values["links"]:
        linked_view, note, others = link.match_view(
            view, values["tolerance"], keywords, values["ignore_words"])
        if linked_view is None and values["link_display"] == "by_host":
            try:
                target.SetLinkOverrides(link.instance.Id,
                                        link_settings_for(None, "by_host")[0])
                report.append((view.Name, link.name, "By host view set "
                               "(linked tags hidden) - NO linked plan to "
                               "copy tags from: " + note))
            except Exception as error:
                report.append((view.Name, link.name,
                               "FAILED: {}".format(error)))
            continue
        if linked_view is None:
            report.append((view.Name, link.name, "NOT SET: " + note))
            continue
        first_pass = "by_link_view" if values["link_display"] == "by_host" \
            else values["link_display"]
        try:
            link_graphics, display_note = link_settings_for(
                linked_view, first_pass)
            if values["link_display"] == "by_host":
                display_note = ("pass 1: By linked view (tags copied from "
                                "it) -> pass 2: By host view, linked tags "
                                "and unwanted elements off")
            target.SetLinkOverrides(link.instance.Id, link_graphics)
            if values["link_display"] == "by_host":
                # file (type) row too, so pass 2 can switch both off
                try:
                    target.SetLinkOverrides(link.instance.GetTypeId(),
                                            link_graphics)
                except Exception:
                    pass
        except Exception as error:
            report.append((view.Name, link.name,
                           "FAILED on {}: {}".format(
                               "template '" + element_name(target) + "'"
                               if target.IsTemplate else "view", error)))
            continue
        where = "template '{}'".format(element_name(target)) \
            if target.IsTemplate else "view"
        text = "{}  ({}, on {})".format(linked_view.Name, note, where)
        if display_note:
            text += "  | " + display_note
        if others:
            text += "  | other matches: " + ", ".join(others[:4])
        if values["clear_halftone"]:
            holders = [view]
            if target.IsTemplate:
                holders.append(target)    # only BMS-only templates get here
            cleared = clear_link_halftone(holders, link)
            if cleared:
                text += "  | halftone removed on " + " + ".join(cleared)
        report.append((view.Name, link.name, text))
    return True


# =============================================================================
# Step 1b - turn off the MEP categories that are not needed
# -----------------------------------------------------------------------------
# With 'By host view' the linked models are drawn with the BMS view's own
# category settings, so every fixture, device, pipe, duct... of the links
# shows. These MEP categories are switched OFF in the BMS view (or its
# BMS-only template), except:
#   - the equipment categories ticked on the links (kept on), and
#   - categories THIS model itself shows in that view (e.g. your own BMS
#     cable trays or DDC panels) - they stay on and are reported, because
#     switching them off would hide your own BMS work.
# Architecture / structure categories (walls, doors, floors...) are never
# touched, so the background stays.
# =============================================================================
UNNEEDED_MEP_CATEGORIES = [
    "OST_ElectricalFixtures", "OST_LightingFixtures", "OST_LightingDevices",
    "OST_DataDevices", "OST_CommunicationDevices", "OST_SecurityDevices",
    "OST_NurseCallDevices", "OST_TelephoneDevices", "OST_FireAlarmDevices",
    "OST_Wire", "OST_Conduit", "OST_ConduitFitting", "OST_ConduitRun",
    "OST_CableTray", "OST_CableTrayFitting", "OST_CableTrayRun",
    "OST_DuctCurves", "OST_DuctFitting", "OST_DuctAccessory",
    "OST_DuctTerminal", "OST_FlexDuctCurves", "OST_DuctInsulations",
    "OST_DuctLinings", "OST_PlaceHolderDucts", "OST_PipeCurves",
    "OST_PipeFitting", "OST_PipeAccessory", "OST_FlexPipeCurves",
    "OST_PipeInsulations", "OST_PlaceHolderPipes", "OST_PlumbingFixtures",
    "OST_Sprinklers", "OST_MechanicalControlDevices", "OST_FireProtection",
    "OST_FabricationDuctwork", "OST_FabricationPipework",
    "OST_FabricationContainment", "OST_FabricationHangers",
    "OST_MechanicalEquipment", "OST_ElectricalEquipment",
    "OST_PlumbingEquipment",
]


def model_categories_parameter_id():
    return DB.ElementId(DB.BuiltInParameter.VIS_GRAPHICS_MODEL)


def template_controls_model(template):
    target = element_id_value(model_categories_parameter_id())
    for pid in template.GetNonControlledTemplateParameterIds():
        if element_id_value(pid) == target:
            return False
    return True


def host_shows_category(views, category_id):
    """True if THIS model has elements of the category visible in any of
    the views (linked elements are not returned by this collector)."""
    for view in views:
        try:
            if DB.FilteredElementCollector(doc, view.Id) \
                    .OfCategoryId(category_id) \
                    .WhereElementIsNotElementType().FirstElement() is not None:
                return True
        except Exception:
            pass
    return False


def hide_unneeded_categories(view, values, done_holders, report):
    """Inside an open transaction."""
    keep = set()
    for link, _ in values["links"]:
        keep.update(link.tag_categories)
    keep.update([ME, EE, PE])     # equipment always stays visible
    keep_ids = set()
    for label, element_name_, _ in CATEGORY_SPECS:
        built_in = bic(element_name_)
        if label in keep and built_in is not None:
            keep_ids.add(element_id_value(DB.ElementId(built_in)))

    holder = view
    views = [view]
    template = doc.GetElement(view.ViewTemplateId)
    note = ""
    if template is not None and template_controls_model(template):
        others = outside_users(template, values["scope_words"])
        if others:
            # shared with fire alarm / PAVA...: stop the template
            # controlling Model categories (their display stays as it is)
            ids = list(template.GetNonControlledTemplateParameterIds())
            ids.append(model_categories_parameter_id())
            template.SetNonControlledTemplateParameterIds(
                List[DB.ElementId](ids))
            note = ("'V/G Overrides Model' unchecked in template '{}' "
                    "(also used by {} non-BMS view(s), unchanged)").format(
                        element_name(template), len(others))
        else:
            holder = template
            views = [v for v in template_users(template)]
    key = element_id_value(holder.Id)
    if key in done_holders:
        return
    done_holders.add(key)

    hidden, kept_for_host, shown = [], [], []
    for name in UNNEEDED_MEP_CATEGORIES:
        built_in = bic(name)
        if built_in is None or not category_exists(built_in):
            continue
        category_id = DB.ElementId(built_in)
        label = DB.Category.GetCategory(doc, built_in).Name
        if element_id_value(category_id) in keep_ids:
            try:
                if holder.GetCategoryHidden(category_id):
                    holder.SetCategoryHidden(category_id, False)
                    shown.append(label)
            except Exception:
                pass
            continue
        try:
            if not holder.CanCategoryBeHidden(category_id) or \
                    holder.GetCategoryHidden(category_id):
                continue
        except Exception:
            continue
        if host_shows_category(views, category_id):
            kept_for_host.append(label)
            continue
        try:
            holder.SetCategoryHidden(category_id, True)
            hidden.append(label)
        except Exception:
            pass
    where = "template '{}'".format(element_name(holder)) \
        if holder.IsTemplate else "view '{}'".format(holder.Name)
    report.append((where, ", ".join(hidden) or "-",
                   ", ".join(kept_for_host) or "-",
                   ", ".join(shown) or "-", note))


def link_ids(link):
    """The link's instance id and its type id: V/G > Revit Links keeps a
    setting on the file (type) row AND on each instance row."""
    ids = [link.instance.Id]
    type_id = link.instance.GetTypeId()
    if type_id != DB.ElementId.InvalidElementId:
        ids.append(type_id)
    return ids


def link_state(holder, link_id):
    try:
        settings = holder.GetLinkOverrides(link_id)
    except Exception:
        return "?"
    if settings is None:
        return "By host view"
    kind = settings.LinkVisibilityType
    if kind == DB.LinkVisibility.ByLinkView:
        return "By linked view"
    if kind == DB.LinkVisibility.Custom:
        return "Custom (linked view)" if uses_linked_view(settings) \
            else "Custom"
    return "By host view"


def set_links_by_host_view(view, holder, values, report):
    """QUICK process: every ticked link - and every other link still drawn
    By linked view - straight to By host view (file row and instance
    row). No linked plans are opened, so it is fast. The linked models'
    own tags and text are never drawn in By host view."""
    where = "template '{}'".format(element_name(holder)) \
        if holder.IsTemplate else "view"
    links = [link for link, _ in values["links"]]
    if values["switch_all"]:
        ticked = set(element_id_value(l.instance.Id) for l in links)
        for link in values["all_links"]:
            if element_id_value(link.instance.Id) not in ticked and any(
                    link_state(holder, i) == "By linked view"
                    for i in link_ids(link)):
                links.append(link)
    for link in links:
        states = []
        if all(link_state(holder, i) in ("Custom", "By host view")
                for i in link_ids(link)) and any(
                link_state(holder, i) == "Custom" for i in link_ids(link)):
            # set up by hand (e.g. Custom > Annotation > Grids off): keep
            report.append((view.Name, link.name, "kept your Custom setting "
                           "on {} (e.g. links' grids off)".format(where)))
            continue
        for link_id in link_ids(link):
            try:
                holder.RemoveLinkOverrides(link_id)
            except Exception:
                pass
            if link_state(holder, link_id) != "By host view":
                try:
                    holder.SetLinkOverrides(
                        link_id, link_settings_for(None, "by_host")[0])
                except Exception:
                    pass
            states.append(link_state(holder, link_id))
        text = "By host view on {}".format(where) if all(
            st == "By host view" for st in states) else \
            "FAILED on {} - instance: {}, file row: {}".format(
                where, states[0], states[1] if len(states) > 1 else "-")
        if values["clear_halftone"]:
            cleared = clear_link_halftone(
                [view] + ([holder] if holder.IsTemplate else []), link)
            if cleared:
                text += "  | halftone removed"
        report.append((view.Name, link.name, text))


def turn_on_links(view, values, done_holders, report):
    """Inside an open transaction, BEFORE tagging: a ticked link that is
    switched off in the BMS view (V/G > Revit Links > Visibility, or the
    whole 'RVT Links' category) is switched back on - otherwise nothing
    of it can be seen or tagged."""
    holder = link_settings_holder(view)
    key = element_id_value(holder.Id)
    if key in done_holders:
        return
    done_holders.add(key)
    where = "template '{}'".format(element_name(holder)) \
        if holder.IsTemplate else "view"
    links_category = DB.ElementId(DB.BuiltInCategory.OST_RvtLinks)
    try:
        if holder.GetCategoryHidden(links_category):
            holder.SetCategoryHidden(links_category, False)
            report.append((view.Name, "-", "'RVT Links' category was off - "
                           "turned on ({})".format(where)))
    except Exception:
        pass
    for link, _ in values["links"]:
        hidden = []
        for link_id in link_ids(link):
            element = doc.GetElement(link_id)
            try:
                if element is not None and element.IsHidden(holder):
                    hidden.append(link_id)
            except Exception:
                pass
        if not hidden:
            continue
        try:
            holder.UnhideElements(List[DB.ElementId](hidden))
            report.append((view.Name, link.name, "link was OFF - turned on "
                           "({}) so its equipment shows and gets "
                           "tagged".format(where)))
        except Exception as error:
            report.append((view.Name, link.name, "link is OFF and could not "
                           "be turned on ({}): {} - tick it in V/G > Revit "
                           "Links".format(where, error)))


def switch_links_to_host_view(view, values, done_holders, report):
    """Pass 2 (inside an open transaction): the tags are copied, so the
    linked view is no longer needed. Every override is removed from the
    link's type row AND instance row, so both fall back to 'By host view'
    (the linked model's own tags and text are then never drawn). The
    result is read back and reported."""
    holder = link_settings_holder(view)
    key = element_id_value(holder.Id)
    if key in done_holders:
        return
    done_holders.add(key)
    where = "template '{}'".format(element_name(holder)) \
        if holder.IsTemplate else "view"
    links = [link for link, _ in values["links"]]
    if values["switch_all"]:
        # every other loaded link still drawn 'By linked view' (e.g. an
        # electrical / ELV file not ticked or not recognised) is switched
        # too. 'Custom' links (architecture underlay...) are left alone.
        ticked = set(element_id_value(l.instance.Id) for l in links)
        for link in values["all_links"]:
            if element_id_value(link.instance.Id) in ticked:
                continue
            if any(link_state(holder, i) == "By linked view"
                   for i in link_ids(link)):
                links.append(link)
    for link in links:
        states = []
        for link_id in link_ids(link):
            try:
                holder.RemoveLinkOverrides(link_id)
            except Exception:
                pass
            if link_state(holder, link_id) != "By host view":
                try:
                    holder.SetLinkOverrides(
                        link_id, link_settings_for(None, "by_host")[0])
                except Exception:
                    pass
            states.append(link_state(holder, link_id))
        if all(state == "By host view" for state in states):
            report.append((view.Name, link.name, "pass 2 OK: linked view "
                           "OFF (By host view) on {}".format(where)))
        else:
            report.append((view.Name, link.name, "pass 2 FAILED on {} - "
                           "instance: {}, file row: {}. Set it to By host "
                           "view in V/G > Revit Links".format(
                               where, states[0],
                               states[1] if len(states) > 1 else "-")))


# -----------------------------------------------------------------------------
# Linked containment: Cable Trays / Conduits must stay ON for this model's
# own BMS containment, so the links' containment is hidden with view
# filters instead - one per SERVICE TYPE the links use (that this model's
# own containment does not use).
# -----------------------------------------------------------------------------
CONTAINMENT_CATEGORIES = ["OST_CableTray", "OST_CableTrayFitting",
                          "OST_Conduit", "OST_ConduitFitting"]


def filters_parameter_id():
    return DB.ElementId(DB.BuiltInParameter.VIS_GRAPHICS_FILTERS)


def template_controls(template, parameter_id):
    target = element_id_value(parameter_id)
    for pid in template.GetNonControlledTemplateParameterIds():
        if element_id_value(pid) == target:
            return False
    return True


def string_equals_rule(parameter_id, value):
    try:
        return DB.ParameterFilterRuleFactory.CreateEqualsRule(
            parameter_id, value)
    except TypeError:
        return DB.ParameterFilterRuleFactory.CreateEqualsRule(
            parameter_id, value, False)


def holder_for(view, parameter_id, label, values):
    """Element that holds a V/G setting for the view: its template when the
    template controls it and only BMS views use the template; for a shared
    template the setting is released (other views keep their look) and the
    view itself is used. -> (holder, note)"""
    template = doc.GetElement(view.ViewTemplateId)
    if template is None or not template_controls(template, parameter_id):
        return view, ""
    if outside_users(template, values["scope_words"]):
        ids = list(template.GetNonControlledTemplateParameterIds())
        ids.append(parameter_id)
        template.SetNonControlledTemplateParameterIds(
            List[DB.ElementId](ids))
        return view, "'{}' unchecked in shared template '{}'".format(
            label, element_name(template))
    return template, ""


SERVICE_FILTER_PREFIX = "LVT - hide linked containment - "


def service_types_in(document, categories):
    """{service type: count} of the containment in a document
    ('' = no service type)."""
    found = {}
    parameter_id = getattr(DB.BuiltInParameter, "RBS_CTC_SERVICE_TYPE", None)
    if parameter_id is None:
        return found
    for built_in in categories:
        for element in DB.FilteredElementCollector(document) \
                .OfCategory(built_in).WhereElementIsNotElementType():
            parameter = element.get_Parameter(parameter_id)
            value = (parameter.AsString() or "").strip() \
                if parameter is not None else ""
            found[value] = found.get(value, 0) + 1
    return found


def hide_linked_containment(view, values, done_holders, report):
    """Linked cable trays / conduits off by SERVICE TYPE.
    The service types used by the links' trays, conduits and fittings are
    read; every one that THIS model's own containment does not use (and
    that does not contain the keyword, e.g. BMS) gets its own view filter
    'LVT - hide linked containment - <service type>', switched off in the
    BMS template (or view). Your own trays always stay. Linked containment
    WITHOUT a service type gets a 'no service type' filter, only when this
    model has none without one."""
    holder, note = holder_for(view, filters_parameter_id(),
                              "V/G Overrides Filters", values)
    key = element_id_value(holder.Id)
    if key in done_holders:
        return
    done_holders.add(key)
    keyword = values["containment_keyword"]
    where = "template '{}'".format(element_name(holder)) \
        if holder.IsTemplate else "view '{}'".format(holder.Name)

    built_ins = [bic(n) for n in CONTAINMENT_CATEGORIES]
    built_ins = [b for b in built_ins if b is not None and category_exists(b)]
    service_param = getattr(DB.BuiltInParameter, "RBS_CTC_SERVICE_TYPE", None)
    if not built_ins or service_param is None:
        return
    service_id = DB.ElementId(service_param)
    # categories where Service Type can be used in a filter
    categories = []
    for built_in in built_ins:
        ids = List[DB.ElementId]([DB.ElementId(built_in)])
        try:
            usable = set(element_id_value(i) for i in
                         DB.ParameterFilterUtilities
                         .GetFilterableParametersInCommon(doc, ids))
        except Exception:
            usable = set()
        if element_id_value(service_id) in usable:
            categories.append(DB.ElementId(built_in))
    if not categories:
        report.append((where, "-", "-", "-", "Service Type cannot be used "
                       "in filters for trays / conduits here"))
        return
    category_list = List[DB.ElementId](categories)

    host = service_types_in(doc, built_ins)
    linked = {}
    for link in values["all_links"]:
        for value, count in service_types_in(link.link_doc,
                                             built_ins).items():
            linked[value] = linked.get(value, 0) + count

    hidden, kept = [], []
    for value in sorted(linked):
        if value in host or (keyword and keyword in value.upper()):
            kept.append(value or "(none)")
            continue
        if value == "":
            try:
                rule = DB.ParameterFilterRuleFactory \
                    .CreateHasNoValueParameterRule(service_id)
            except Exception:
                kept.append("(none) - no rule available")
                continue
            name = SERVICE_FILTER_PREFIX + "no service type"
        else:
            rule = string_equals_rule(service_id, value)
            clean = "".join(" " if ch in '\\:{}[]|;<>?`~' else ch
                            for ch in value)
            name = SERVICE_FILTER_PREFIX + clean
        element_filter = DB.ElementParameterFilter(rule)
        try:
            existing = None
            for f in DB.FilteredElementCollector(doc) \
                    .OfClass(DB.ParameterFilterElement):
                if f.Name == name:
                    existing = f
                    break
            if existing is None:
                existing = DB.ParameterFilterElement.Create(
                    doc, name, category_list, element_filter)
            else:
                existing.SetCategories(category_list)
                existing.SetElementFilter(element_filter)
            if not holder.IsFilterApplied(existing.Id):
                holder.AddFilter(existing.Id)
            holder.SetFilterVisibility(existing.Id, False)
            hidden.append("{} ({})".format(value or "no service type",
                                           linked[value]))
        except Exception as error:
            kept.append("{} - filter failed: {}".format(value, error))

    # the old single filter of earlier versions is switched off again
    for f in DB.FilteredElementCollector(doc) \
            .OfClass(DB.ParameterFilterElement):
        if f.Name == "LVT - hide linked containment" or \
                f.Name.startswith("LVT - hide non-"):
            try:
                if holder.IsFilterApplied(f.Id):
                    holder.RemoveFilter(f.Id)
            except Exception:
                pass

    report.append((where, "Linked containment, by service type: " +
                   (", ".join(hidden) or "none found"),
                   "This model's / kept service types: " +
                   (", ".join(sorted(set(kept))) or "-"), "-", note))


GRID_FILTER_NAME = "LVT - hide linked grids"
HOST_GRID_SUFFIX = " (host)"


def string_not_equals_rule(parameter_id, value):
    try:
        return DB.ParameterFilterRuleFactory.CreateNotEqualsRule(
            parameter_id, value)
    except TypeError:
        return DB.ParameterFilterRuleFactory.CreateNotEqualsRule(
            parameter_id, value, False)


def grid_type_names(document):
    names = set()
    for grid in DB.FilteredElementCollector(document) \
            .OfCategory(DB.BuiltInCategory.OST_Grids) \
            .WhereElementIsNotElementType():
        grid_type = document.GetElement(grid.GetTypeId())
        if grid_type is not None:
            names.add(element_name(grid_type))
    return names


def hide_linked_grids_by_filter(view, values, report):
    """This model HAS grids, so the Grids category must stay on. A view
    filter on Grids hides every grid whose TYPE NAME is not one of this
    model's grid types - i.e. the links' grids (a host view filter also
    acts on linked elements shown By host view). If a link uses the same
    grid type name as this model, this model's grid type is renamed
    '<name> (host)' first (look unchanged). -> True when done."""
    grids = DB.ElementId(DB.BuiltInCategory.OST_Grids)
    holder, note = holder_for(view, filters_parameter_id(),
                              "V/G Overrides Filters", values)
    where = "template '{}'".format(element_name(holder)) \
        if holder.IsTemplate else "view '{}'".format(holder.Name)
    try:
        filterable = set(element_id_value(i) for i in
                         DB.ParameterFilterUtilities
                         .GetAllFilterableCategories())
    except Exception:
        filterable = set()
    if element_id_value(grids) not in filterable:
        return False
    usable = set(element_id_value(i) for i in
                 DB.ParameterFilterUtilities.GetFilterableParametersInCommon(
                     doc, List[DB.ElementId]([grids])))
    parameter_id = None
    for name in ("ALL_MODEL_TYPE_NAME", "SYMBOL_NAME_PARAM"):
        built_in = getattr(DB.BuiltInParameter, name, None)
        if built_in is not None and \
                element_id_value(DB.ElementId(built_in)) in usable:
            parameter_id = DB.ElementId(built_in)
            break
    if parameter_id is None:
        return False

    linked = set()
    for link in values["all_links"]:
        linked |= grid_type_names(link.link_doc)
    renamed = []
    used = set(element_name(t) for t in DB.FilteredElementCollector(doc)
               .OfClass(DB.GridType))
    for grid_type in DB.FilteredElementCollector(doc).OfClass(DB.GridType):
        old = element_name(grid_type)
        if old in linked:
            new = old + HOST_GRID_SUFFIX
            while new in used or new in linked:
                new += "+"
            try:
                grid_type.Name = new
                used.add(new)
                renamed.append("'{}' -> '{}'".format(old, new))
            except Exception:
                pass
    host = grid_type_names(doc)
    if not host or host & linked:
        return False

    rules = List[DB.FilterRule]([string_not_equals_rule(parameter_id, name)
                                 for name in sorted(host)])
    element_filter = DB.ElementParameterFilter(rules)
    categories = List[DB.ElementId]([grids])
    try:
        existing = None
        for f in DB.FilteredElementCollector(doc) \
                .OfClass(DB.ParameterFilterElement):
            if f.Name == GRID_FILTER_NAME:
                existing = f
                break
        if existing is None:
            existing = DB.ParameterFilterElement.Create(
                doc, GRID_FILTER_NAME, categories, element_filter)
        else:
            existing.SetCategories(categories)
            existing.SetElementFilter(element_filter)
        if not holder.IsFilterApplied(existing.Id):
            holder.AddFilter(existing.Id)
        holder.SetFilterVisibility(existing.Id, False)
    except Exception as error:
        report.append((where, "-", "Grids", "-",
                       "links' grids filter failed: {}".format(error)))
        return False
    text = "links' grids hidden by filter '{}' (keeps grid types: {})" \
        .format(GRID_FILTER_NAME, ", ".join(sorted(host)))
    if renamed:
        text += "; this model's grid type renamed " + ", ".join(renamed)
    report.append((where, "Grids from links", "-", "-",
                   text + ("; " + note if note else "")))
    return True


def hide_linked_grids(view, values, done_holders, report):
    """Grids of the links off. With By host view the links' grids follow
    this view's Grids category. If THIS model has no grids of its own in
    the BMS views, the Grids category is switched off (template or view).
    If it has, switching it off would hide them too - reported instead."""
    grids = DB.ElementId(DB.BuiltInCategory.OST_Grids)
    holder, note = holder_for(
        view, DB.ElementId(DB.BuiltInParameter.VIS_GRAPHICS_ANNOTATION),
        "V/G Overrides Annotation", values)
    key = element_id_value(holder.Id)
    if key in done_holders:
        return
    done_holders.add(key)
    views = template_users(holder) if holder.IsTemplate else [view]
    where = "template '{}'".format(element_name(holder)) \
        if holder.IsTemplate else "view '{}'".format(holder.Name)
    try:
        if holder.GetCategoryHidden(grids):
            return
    except Exception:
        return
    own = False
    for v in views:
        try:
            if DB.FilteredElementCollector(doc, v.Id).OfCategoryId(grids) \
                    .WhereElementIsNotElementType().FirstElement():
                own = True
                break
        except Exception:
            pass
    if own:
        if hide_linked_grids_by_filter(view, values, report):
            return
        report.append((where, "-", "Grids", "-", (note + "; " if note else "")
                       + "NOT turned off: this model has its own grids in "
                       "the view. To hide only the links' grids: set up one "
                       "view by hand (V/G > Revit Links > link > Custom > "
                       "Annotation Categories: Custom > untick Grids) and "
                       "pick it in 'copy V/G Revit Links from'."))
        return
    try:
        holder.SetCategoryHidden(grids, True)
        report.append((where, "Grids (links' grids - this model has none)",
                       "-", "-", note))
    except Exception as error:
        report.append((where, "-", "-", "-",
                       "grids could not be turned off: {}".format(error)))


def annotation_text(element):
    """Text shown by a tag / room tag / space tag / text note ('' if not
    readable)."""
    if isinstance(element, DB.TextNote):
        return element.Text or ""
    for attribute in ("TagText",):
        try:
            text = getattr(element, attribute)
            if text:
                return text
        except Exception:
            pass
    for attribute in ("Room", "Space"):          # room / space tags
        try:
            spatial = getattr(element, attribute)
            if spatial is not None:
                return element_name(spatial) or ""
        except Exception:
            pass
    return ""


def hide_annotations_with_words(view, values, report):
    """Tags / room tags / space tags / text notes of THIS model in the view
    whose text contains a word (e.g. SHAFT) are hidden in the view.
    Linked models' room tags shown from a linked plan cannot be hidden one
    by one - reported with the fix."""
    words = [w.upper() for w in values["hide_words"]]
    if not words:
        return
    doomed = []
    for cls in (DB.SpatialElementTag, DB.IndependentTag, DB.TextNote):
        for element in DB.FilteredElementCollector(doc, view.Id) \
                .OfClass(cls):
            text = annotation_text(element).upper()
            if text and any(w in text for w in words):
                try:
                    if not element.IsHidden(view) and \
                            element.CanBeHidden(view):
                        doomed.append(element.Id)
                except Exception:
                    pass
    if doomed:
        try:
            view.HideElements(List[DB.ElementId](doomed))
            report.append(("view '{}'".format(view.Name),
                           "Tags / text with {}".format(", ".join(words)),
                           "-", "-", "{} hidden in the view".format(
                               len(doomed))))
        except Exception as error:
            report.append(("view '{}'".format(view.Name), "-", "-", "-",
                           "tags with {} could not be hidden: {}".format(
                               ", ".join(words), error)))
    # links drawn from a linked plan show their own room tags
    holder = link_settings_holder(view)
    for link in values["all_links"]:
        linked_view = None
        for link_id in link_ids(link):
            try:
                settings = holder.GetLinkOverrides(link_id)
            except Exception:
                settings = None
            if uses_linked_view(settings):
                linked_view = link.link_doc.GetElement(settings.LinkedViewId)
                break
        if linked_view is None:
            continue
        found = 0
        for cls in (DB.SpatialElementTag, DB.IndependentTag, DB.TextNote):
            try:
                for element in DB.FilteredElementCollector(
                        link.link_doc, linked_view.Id).OfClass(cls):
                    text = annotation_text(element).upper()
                    if text and any(w in text for w in words):
                        found += 1
            except Exception:
                pass
        if found:
            report.append(("view '{}'".format(view.Name), link.name, "-",
                           "-", "{} tag(s) with {} come from the link's "
                           "plan '{}' and cannot be hidden one by one - set "
                           "this link to By host view, or Custom > "
                           "Annotation Categories: Custom > untick Room "
                           "Tags".format(found, ", ".join(words),
                                         linked_view.Name)))


def link_master_candidates():
    """[(label, view)] - templates and plans that can lend their V/G
    'Revit Links' settings (set up once by hand with the links' grids
    off). Templates first."""
    templates, plans = [], []
    for v in DB.FilteredElementCollector(doc).OfClass(DB.View):
        try:
            if v.ViewType not in (DB.ViewType.FloorPlan,
                                  DB.ViewType.CeilingPlan,
                                  DB.ViewType.EngineeringPlan):
                continue
        except Exception:
            continue
        if v.IsTemplate:
            templates.append(("[Template] " + element_name(v), v))
        else:
            plans.append(("[View] " + v.Name, v))
    templates.sort(key=lambda pair: pair[0])
    plans.sort(key=lambda pair: pair[0])
    return templates + plans


class LinkMaster(object):
    """Copies ONLY the V/G 'Revit Links' settings - including what the API
    cannot set, such as a link's annotation categories (Grids off) - from
    a view or template set up by hand: ApplyViewTemplateParameters with
    every other template parameter switched off for the moment."""

    def __init__(self, source):
        self.source = source
        self.temp = None

    def template(self):
        if self.source.IsTemplate:
            return self.source
        if self.temp is None:
            self.temp = self.source.CreateViewTemplate()
        return self.temp

    def apply(self, view):
        template = self.template()
        original = list(template.GetNonControlledTemplateParameterIds())
        links = element_id_value(rvt_links_parameter_id())
        others = [pid for pid in template.GetTemplateParameterIds()
                  if element_id_value(pid) != links]
        try:
            template.SetNonControlledTemplateParameterIds(
                List[DB.ElementId](others))
            view.ApplyViewTemplateParameters(template)
        finally:
            template.SetNonControlledTemplateParameterIds(
                List[DB.ElementId](original))

    def close(self):
        if self.temp is not None:
            try:
                doc.Delete(self.temp.Id)
            except Exception:
                pass
            self.temp = None


def apply_link_master(view, master, values, report):
    """The BMS view gets the master's 'Revit Links' settings. Its template
    stops controlling 'RVT Links' (other views keep their look), so the
    settings live on each view."""
    if view.Id == master.source.Id:
        return
    template = doc.GetElement(view.ViewTemplateId)
    note = ""
    if template is not None and template.Id != master.source.Id and \
            template_controls_links(template):
        ids = list(template.GetNonControlledTemplateParameterIds())
        ids.append(rvt_links_parameter_id())
        template.SetNonControlledTemplateParameterIds(
            List[DB.ElementId](ids))
        note = "; 'RVT Links' unchecked in template '{}'".format(
            element_name(template))
    try:
        master.apply(view)
        report.append((view.Name, "all links",
                       "V/G Revit Links copied from '{}' (links' grids as "
                       "set there){}".format(
                           element_name(master.source), note)))
    except Exception as error:
        report.append((view.Name, "all links",
                       "Revit Links settings could not be copied from "
                       "'{}': {}".format(element_name(master.source), error)))


# =============================================================================
# Step 2 - tags
# =============================================================================
def tagged_link_elements(view):
    """{(link instance id, linked element id)} already tagged in the view."""
    tagged = set()
    for tag in DB.FilteredElementCollector(doc, view.Id) \
            .OfClass(DB.IndependentTag):
        try:
            for link_element_id in tag.GetTaggedElementIds():
                if link_element_id.LinkInstanceId != DB.ElementId.InvalidElementId:
                    tagged.add((element_id_value(link_element_id.LinkInstanceId),
                                element_id_value(
                                    link_element_id.LinkedElementId)))
        except Exception:
            pass
    return tagged


def element_centre(element, transform):
    location = element.Location
    point = None
    if isinstance(location, DB.LocationPoint):
        point = location.Point
    elif isinstance(location, DB.LocationCurve):
        point = location.Curve.Evaluate(0.5, True)
    if point is None:
        box = element.get_BoundingBox(None)
        if box is None:
            return None
        point = (box.Min + box.Max) * 0.5
    return transform.OfPoint(point)


def is_nested(element):
    try:
        return element.SuperComponent is not None
    except Exception:
        return False


class UseDestinationTypes(DB.IDuplicateTypeNamesHandler):
    """Copying a tag family from a link: where a type of the same name
    already exists in this model, keep this model's type."""

    def OnDuplicateTypeNamesFound(self, args):
        return DB.DuplicateTypeAction.UseDestinationTypes


class TagTypeMap(object):
    """Linked tag type -> tag type in this model.
    EXACT mode (default): the tag FAMILY THE LINK USES is brought in as it
    is in the link - opened from the link (EditFamily), saved to a temp
    .rfa and loaded as '<family> [<link>]', next to any same-named family
    of this model (another version of it is what makes tags show '?').
    Loaded once and reused on later runs.
    Otherwise: same family + type name in this model, copied from the link
    when missing."""

    def __init__(self, load_missing, exact):
        self.load_missing = load_missing
        self.exact = exact
        self.cache = {}
        self.loaded = []
        self.paths = {}          # (link name, family id) -> rfa path
        self.failed = {}

    @staticmethod
    def find(category_id, family, name):
        for symbol in DB.FilteredElementCollector(doc) \
                .OfClass(DB.FamilySymbol).OfCategoryId(category_id):
            if symbol.FamilyName == family and element_name(symbol) == name:
                return symbol
        return None

    @staticmethod
    def host_family_names():
        return set(f.Name for f in
                   DB.FilteredElementCollector(doc).OfClass(DB.Family))

    @staticmethod
    def link_short(link):
        name = link.name
        if name.lower().endswith(".rvt"):
            name = name[:-4]
        return name[-24:]

    def exact_name(self, link, family_name):
        """Name the link's family gets in this model: '<family> [<link>]',
        always - so it never mixes with a same-named family of another
        version, and later runs find and reuse it."""
        bad = '\\/:*?"<>|[]'
        clean = "".join("_" if ch in bad else ch for ch in family_name)
        short = "".join("_" if ch in bad else ch
                        for ch in self.link_short(link))
        return "{} [{}]".format(clean, short)

    def prepare(self, link, link_symbol):
        """OUTSIDE any transaction: export the link's tag family to a temp
        .rfa named as it will be called in this model."""
        if not self.exact or link_symbol is None:
            return
        family = link_symbol.Family
        key = (link.name, family.Name)
        if key in self.paths or key in self.failed:
            return
        target = self.exact_name(link, family.Name)
        if target in self.host_family_names():
            self.paths[key] = (None, target)       # already loaded
            return
        family_doc = None
        try:
            family_doc = link.link_doc.EditFamily(family)
            path = os.path.join(tempfile.gettempdir(), target + ".rfa")
            options = DB.SaveAsOptions()
            options.OverwriteExistingFile = True
            family_doc.SaveAs(path, options)
            self.paths[key] = (path, target)
        except Exception as error:
            self.failed[key] = str(error)
        finally:
            if family_doc is not None:
                try:
                    family_doc.Close(False)
                except Exception:
                    pass

    def host_symbol(self, link, link_symbol):
        if link_symbol is None or link_symbol.Category is None:
            return None
        key = (link.name, element_id_value(link_symbol.Id))
        if key in self.cache:
            return self.cache[key]
        # Built-in (tag) category ids are the same in every document.
        category_id = DB.ElementId(
            element_id_value(link_symbol.Category.Id))
        family = link_symbol.FamilyName
        name = element_name(link_symbol)
        found = None
        if self.exact:
            path, target = self.paths.get((link.name, family), (None, None))
            if target:
                found = self.find(category_id, target, name)
                if found is None and path:
                    try:
                        if doc.LoadFamily(path):
                            self.loaded.append(target)
                    except Exception:
                        pass
                    found = self.find(category_id, target, name)
        if found is None:
            found = self.find(category_id, family, name)
        if found is None and self.load_missing:
            try:
                options = DB.CopyPasteOptions()
                options.SetDuplicateTypeNamesHandler(UseDestinationTypes())
                DB.ElementTransformUtils.CopyElements(
                    link.link_doc, List[DB.ElementId]([link_symbol.Id]),
                    doc, DB.Transform.Identity, options)
                found = self.find(category_id, family, name)
                if found is not None:
                    self.loaded.append("{} : {}".format(family, name))
            except Exception:
                found = None
        if found is not None and not found.IsActive:
            found.Activate()
        self.cache[key] = found
        return found


def tag_source_views(view, link, keywords, values):
    """Linked plans to copy tags from: the one shown in pass 1 first, then
    (option) every other plan of the link on the same level and of the
    same view type - FCUs are often tagged in another plan."""
    primary = linked_view_for(view, link, keywords, values)
    if primary is None:
        return []
    sources = [primary]
    if values["all_sources"]:
        level_id = element_id_value(primary.GenLevel.Id)
        others = [v for v in link.plans()
                  if element_id_value(v.GenLevel.Id) == level_id
                  and v.ViewType == primary.ViewType
                  and v.Id != primary.Id]
        others.sort(key=lambda v: v.Name)
        sources.extend(others)
    return sources


def prepare_tag_families(views, values, tag_map):
    """OUTSIDE any transaction: export every tag family the source plans
    use, so they can be loaded exactly as the link has them."""
    if not tag_map.exact:
        return
    for link, _ in values["links"]:          # category fallbacks
        for category, _ in values["categories"]:
            if category.label not in link.tag_categories or \
                    category.tag_bic is None:
                continue
            try:
                link_id = link.link_doc.GetDefaultFamilyTypeId(
                    DB.ElementId(category.tag_bic))
                symbol = link.link_doc.GetElement(link_id)
            except Exception:
                symbol = None
            if symbol is None:
                symbol = DB.FilteredElementCollector(link.link_doc) \
                    .OfClass(DB.FamilySymbol) \
                    .OfCategory(category.tag_bic).FirstElement()
            if symbol is not None:
                tag_map.prepare(link, symbol)
    if values["tag_mode"] != "copy":
        return
    for view in views:
        for link, keywords in values["links"]:
            for source in tag_source_views(view, link, keywords, values):
                seen = set()
                for link_tag in DB.FilteredElementCollector(
                        link.link_doc, source.Id).OfClass(DB.IndependentTag):
                    type_id = element_id_value(link_tag.GetTypeId())
                    if type_id in seen:
                        continue
                    seen.add(type_id)
                    tag_map.prepare(link, link.link_doc.GetElement(
                        link_tag.GetTypeId()))


def linked_view_for(view, link, keywords, values):
    """The linked plan shown in this view (its 'By linked view' setting on
    the view or its template), else the matching plan of the same level."""
    for holder in [link_settings_holder(view)]:
        try:
            settings = holder.GetLinkOverrides(link.instance.Id)
        except Exception:
            settings = None
        if uses_linked_view(settings):
            linked_view = link.link_doc.GetElement(settings.LinkedViewId)
            if linked_view is not None:
                return linked_view
    linked_view, _, _ = link.match_view(
        view, values["tolerance"], keywords, values["ignore_words"])
    return linked_view


def copy_tag(link_tag, link, view, symbol, target_ids):
    """Recreate one tag of the linked view in the host view: same type,
    head position, leader (end condition, elbow, free end) and rotation."""
    transform = link.transform
    references = [
        DB.Reference(link.link_doc.GetElement(DB.ElementId(i)))
        .CreateLinkReference(link.instance) for i in target_ids
    ]
    head = transform.OfPoint(link_tag.TagHeadPosition)
    new_tag = DB.IndependentTag.Create(
        doc, symbol.Id, view.Id, references[0], link_tag.HasLeader,
        link_tag.TagOrientation, head)
    if len(references) > 1:
        new_tag.AddReferences(List[DB.Reference](references[1:]))
    note = ""
    try:
        if link_tag.HasLeader:
            new_tag.LeaderEndCondition = link_tag.LeaderEndCondition
            source = {}
            for reference in link_tag.GetTaggedReferences():
                source[element_id_value(reference.ElementId)] = reference
            for reference in new_tag.GetTaggedReferences():
                original = source.get(
                    element_id_value(reference.LinkedElementId))
                if original is None:
                    continue
                if link_tag.LeaderEndCondition == DB.LeaderEndCondition.Free:
                    new_tag.SetLeaderEnd(reference, transform.OfPoint(
                        link_tag.GetLeaderEnd(original)))
                if link_tag.HasLeaderElbow(original):
                    new_tag.SetLeaderElbow(reference, transform.OfPoint(
                        link_tag.GetLeaderElbow(original)))
    except Exception:
        note = "leader not copied"
    if link_tag.TagOrientation == DB.TagOrientation.AnyModelDirection:
        try:
            new_tag.RotationAngle = link_tag.RotationAngle
        except Exception:
            pass
    new_tag.TagHeadPosition = head          # Create may nudge the head
    return new_tag, note


def link_category_tag(link, category, tag_map):
    """Last resort when no tag type is chosen / loaded for a category (e.g.
    Mechanical Equipment Tags missing in this model): the tag family the
    LINK has loaded for that category - its default type first."""
    if category.tag_bic is None:
        return None
    try:
        symbols = list(DB.FilteredElementCollector(link.link_doc)
                       .OfClass(DB.FamilySymbol).OfCategory(category.tag_bic))
    except Exception:
        return None
    if not symbols:
        return None
    try:
        default_id = element_id_value(link.link_doc.GetDefaultFamilyTypeId(
            DB.ElementId(category.tag_bic)))
        symbols.sort(key=lambda s: element_id_value(s.Id) != default_id)
    except Exception:
        pass
    for symbol in symbols:
        try:
            tag_map.prepare(link, symbol)        # exports when allowed
        except Exception:
            pass
        try:
            found = tag_map.host_symbol(link, symbol)
        except Exception:
            found = None
        if found is not None:
            return found
    return None


def why_not_visible(view, link, category):
    """Why does none of the link's equipment of a category show in the view
    (By host view: THIS view's settings decide)? -> list of findings.
    The category switched off in the view is fixed on the spot."""
    found = []
    label = category.label
    built_in = category.element_bic
    category_id = DB.ElementId(built_in)
    link_doc = link.link_doc
    try:
        elements = list(DB.FilteredElementCollector(link_doc)
                        .OfCategory(built_in)
                        .WhereElementIsNotElementType())
    except Exception:
        elements = []

    # 1. closed worksets in the link -> elements not loaded at all
    closed = []
    try:
        if link_doc.IsWorkshared:
            for workset in DB.FilteredWorksetCollector(link_doc) \
                    .OfKind(DB.WorksetKind.UserWorkset):
                if not workset.IsOpen:
                    closed.append(workset.Name)
    except Exception:
        pass
    if not elements:
        found.append("the link has NO {} loaded{}".format(
            label, " - closed worksets in the link: " + ", ".join(closed) +
            " (Manage Links > Reload From / Manage Worksets: open them)"
            if closed else ""))
        return found
    if closed:
        found.append("closed worksets in the link (some equipment may be "
                     "missing): " + ", ".join(closed[:6]))

    # 2. category off in the view / its template -> turned on now
    holders = [view]
    template = doc.GetElement(view.ViewTemplateId)
    if template is not None:
        holders.append(template)
    for holder in holders:
        try:
            if holder.GetCategoryHidden(category_id):
                holder.SetCategoryHidden(category_id, False)
                found.append("{} was OFF in {} '{}' - turned on".format(
                    label, "template" if holder.IsTemplate else "view",
                    element_name(holder)))
        except Exception:
            pass

    # 3. view filters switched off that catch the linked equipment
    #    (with By host view this view's filters also act on the link)
    for holder in holders:
        try:
            filter_ids = list(holder.GetFilters())
        except Exception:
            continue
        for filter_id in filter_ids:
            try:
                if holder.GetFilterVisibility(filter_id):
                    continue
                parameter_filter = doc.GetElement(filter_id)
                categories = set(element_id_value(i) for i in
                                 parameter_filter.GetCategories())
                if element_id_value(category_id) not in categories:
                    continue
                element_filter = parameter_filter.GetElementFilter()
                if element_filter is None:
                    caught = len(elements)
                else:
                    caught = DB.FilteredElementCollector(link_doc) \
                        .OfCategory(built_in).WhereElementIsNotElementType() \
                        .WherePasses(element_filter).GetElementCount()
            except Exception:
                continue
            if caught:
                found.append("view filter '{}' (visibility OFF in {} '{}') "
                             "hides {} of the link's {} - tick it on, or "
                             "change its rules so it only catches this "
                             "model's elements".format(
                                 parameter_filter.Name,
                                 "template" if holder.IsTemplate else "view",
                                 element_name(holder), caught, label))

    # 4. the level / view range
    level = view.GenLevel
    if level is not None:
        z0 = link.transform.Origin.Z
        tolerance = mm_to_internal(300)
        on_level = 0
        for element in elements:
            level_id = getattr(element, "LevelId", None)
            if level_id is None or \
                    level_id == DB.ElementId.InvalidElementId:
                parameter = element.get_Parameter(
                    DB.BuiltInParameter.FAMILY_LEVEL_PARAM)
                level_id = parameter.AsElementId() if parameter else None
            linked_level = link_doc.GetElement(level_id) \
                if level_id is not None else None
            if linked_level is not None and abs(
                    linked_level.Elevation + z0 - level.Elevation) < tolerance:
                on_level += 1
        if on_level == 0:
            found.append("the link has no {} on a level at this view's "
                         "elevation ({}) - wrong level, or the link is not "
                         "placed at the right height".format(
                             label, level.Name))
        else:
            try:
                view_range = view.GetViewRange()
                top = doc.GetElement(view_range.GetLevelId(
                    DB.PlanViewPlane.TopClipPlane))
                depth = doc.GetElement(view_range.GetLevelId(
                    DB.PlanViewPlane.ViewDepthPlane))
                z_top = top.Elevation + view_range.GetOffset(
                    DB.PlanViewPlane.TopClipPlane) if top else None
                z_low = depth.Elevation + view_range.GetOffset(
                    DB.PlanViewPlane.ViewDepthPlane) if depth else None
                inside = 0
                for element in elements:
                    box = element.get_BoundingBox(None)
                    if box is None:
                        continue
                    lo = link.transform.OfPoint(box.Min).Z
                    hi = link.transform.OfPoint(box.Max).Z
                    if (z_top is None or lo <= z_top) and \
                            (z_low is None or hi >= z_low):
                        inside += 1
                if inside == 0:
                    found.append("{} {} on this level but all outside the "
                                 "view range (Top / View Depth)".format(
                                     on_level, label))
            except Exception:
                pass

    # 5. phase
    try:
        phase = doc.GetElement(view.get_Parameter(
            DB.BuiltInParameter.VIEW_PHASE).AsElementId())
        linked_phases = set()
        for element in elements:
            created = link_doc.GetElement(element.CreatedPhaseId)
            if created is not None:
                linked_phases.add(created.Name)
        if phase is not None and linked_phases and \
                phase.Name not in linked_phases:
            found.append("phase: view is '{}', the link's {} are in {} - "
                         "check the link's Phase Mapping (Manage Links / "
                         "link type properties)".format(
                             phase.Name, label,
                             ", ".join(sorted(linked_phases))))
    except Exception:
        pass
    return found


def tag_view(view, values, report, tag_map):
    """Inside an open transaction (links already regenerated)."""
    if values["clear_tags"]:
        ticked = set(element_id_value(l.instance.Id)
                     for l, _ in values["links"])
        doomed = []
        for tag in DB.FilteredElementCollector(doc, view.Id) \
                .OfClass(DB.IndependentTag):
            try:
                if any(element_id_value(i.LinkInstanceId) in ticked
                       for i in tag.GetTaggedElementIds()):
                    doomed.append(tag.Id)
            except Exception:
                pass
        if doomed:
            doc.Delete(List[DB.ElementId](doomed))
            report.append((view.Name, "-", "Earlier tags removed",
                           "", "", "", "{} tag(s) on linked equipment "
                           "deleted before tagging".format(len(doomed))))
    already = tagged_link_elements(view)
    offset = view.RightDirection.Multiply(values["offset_x"]) + \
        view.UpDirection.Multiply(values["offset_y"])
    copy_mode = values["tag_mode"] == "copy"
    arrange = values["arrange"]
    new_ids = set()         # tags created in this run (for arranging)
    total = 0
    for link, keywords in values["links"]:
        link_key = element_id_value(link.instance.Id)
        visible = {}                       # linked id -> (element, cat, sym)
        stats = {}                         # label -> [copied, centre, had, failed, note]

        def stat(category):
            return stats.setdefault(category.label, [0, 0, 0, 0, ""])

        def fail(category, message):
            row = stat(category)
            row[3] += 1
            if not row[4]:
                row[4] = message

        for category, tag_symbol in values["categories"]:
            if category.label not in link.tag_categories:
                continue       # only this link's own equipment
            try:
                elements = DB.FilteredElementCollector(
                    doc, view.Id, link.instance.Id) \
                    .OfCategory(category.element_bic) \
                    .WhereElementIsNotElementType().ToElements()
            except Exception as error:
                fail(category, "collector failed: {}".format(error))
                continue
            for element in elements:
                if values["skip_nested"] and is_nested(element):
                    continue
                element_key = element_id_value(element.Id)
                visible[element_key] = (element, category, tag_symbol)
                if (link_key, element_key) in already:
                    stat(category)[2] += 1

        source_name = ""
        family_tags = {}     # element family name -> link tag type
        category_tags = {}   # category -> {tag type id: [count, tag type]}
        if copy_mode and visible:
            sources = tag_source_views(view, link, keywords, values)
            if not sources:
                report.append((view.Name, link.name, "-", 0, 0, 0,
                               "no linked view found to copy tags from"))
            source_name = ", ".join(v.Name for v in sources[:3]) + \
                (" +{}".format(len(sources) - 3) if len(sources) > 3 else "")
            for source in sources:
                for link_tag in DB.FilteredElementCollector(
                        link.link_doc, source.Id) \
                        .OfClass(DB.IndependentTag):
                    try:
                        local = [element_id_value(i) for i in
                                 link_tag.GetTaggedLocalElementIds()]
                    except Exception:
                        continue
                    if not local:
                        continue
                    link_symbol = link.link_doc.GetElement(
                        link_tag.GetTypeId())
                    # remember which tag the link uses for each family
                    tagged_element = link.link_doc.GetElement(
                        DB.ElementId(local[0]))
                    family_name = getattr(getattr(
                        tagged_element, "Symbol", None), "FamilyName", None)
                    if family_name and family_name not in family_tags:
                        family_tags[family_name] = link_symbol
                    if tagged_element is not None and \
                            tagged_element.Category is not None:
                        counts = category_tags.setdefault(
                            tagged_element.Category.Name, {})
                        type_key = element_id_value(link_symbol.Id)
                        entry = counts.setdefault(type_key, [0, link_symbol])
                        entry[0] += 1
                    targets = [i for i in local if i in visible
                               and (link_key, i) not in already]
                    if not targets:
                        continue
                    _, category, fallback = visible[targets[0]]
                    symbol = tag_map.host_symbol(link, link_symbol)
                    if symbol is None:
                        symbol = fallback
                    if symbol is None:
                        fail(category, "tag type not in this model")
                        continue
                    try:
                        new_tag, note = copy_tag(link_tag, link, view, symbol,
                                                 targets)
                        new_ids.add(element_id_value(new_tag.Id))
                        for i in targets:
                            already.add((link_key, i))
                        stat(category)[0] += 1
                        total += 1
                        if note and not stat(category)[4]:
                            stat(category)[4] = note
                    except Exception as error:
                        fail(category, str(error))

        if not copy_mode or values["tag_rest"] or \
                (visible and not source_name):
            for element_key, (element, category, tag_symbol) in \
                    visible.items():
                if (link_key, element_key) in already:
                    continue
                # the link's own tag for this family (else the one it uses
                # most for the category) - same format, no '?'
                link_symbol = family_tags.get(getattr(getattr(
                    element, "Symbol", None), "FamilyName", None))
                if link_symbol is None and element.Category is not None:
                    counts = category_tags.get(element.Category.Name)
                    if counts:
                        link_symbol = max(counts.values(),
                                          key=lambda entry: entry[0])[1]
                if link_symbol is not None:
                    tag_symbol = tag_map.host_symbol(link, link_symbol) \
                        or tag_symbol
                if tag_symbol is None:
                    tag_symbol = link_category_tag(link, category, tag_map)
                if tag_symbol is None:
                    fail(category, "no tag type loaded for the category")
                    continue
                if not tag_symbol.IsActive:
                    tag_symbol.Activate()
                point = element_centre(element, link.transform)
                if point is None:
                    fail(category, "no location")
                    continue
                try:
                    reference = DB.Reference(element) \
                        .CreateLinkReference(link.instance)
                    new_tag = DB.IndependentTag.Create(
                        doc, tag_symbol.Id, view.Id, reference,
                        values["leader"] and not arrange and
                        not values["beside"],
                        DB.TagOrientation.Horizontal, point + offset)
                    new_ids.add(element_id_value(new_tag.Id))
                    already.add((link_key, element_key))
                    stat(category)[1] += 1
                    total += 1
                except Exception as error:
                    fail(category, str(error))

        if not visible:
            wanted = [c.label for c, _ in values["categories"]
                      if c.label in link.tag_categories]
            if wanted:
                causes = []
                for category, _ in values["categories"]:
                    if category.label in link.tag_categories:
                        causes.extend(why_not_visible(view, link, category))
                note = "NOT VISIBLE in the view - " + (
                    " | ".join(causes) if causes else
                    "no cause found (check V/G > Revit Links for this link)")
            else:
                note = "no equipment category ticked for this link"
            report.append((view.Name, link.name, ", ".join(wanted) or "-",
                           0, 0, 0, note))
        for label in sorted(stats):
            copied, centre, had, failed, note = stats[label]
            notes = []
            if source_name:
                notes.append("from '{}'".format(source_name))
            if failed:
                notes.append("{} failed ({})".format(failed, note))
            elif note:
                notes.append(note)
            report.append((view.Name, link.name, label, copied, centre, had,
                           "; ".join(notes)))

    return total, new_ids


# =============================================================================
# Step 2b - tag arrangement (close equipment -> stacked column, clash nudge)
# -----------------------------------------------------------------------------
# All layout work is done in the view plane: u = along the view's right
# direction, v = along its up direction (model units, so tag sizes already
# follow the view scale). Tags always stay HORIZONTAL.
#   - Tags whose boxes would touch (equipment close together) form a group.
#     A group's tags are stacked in one column beside the group (right /
#     left, above / below - whichever side is clear), every tag with a
#     leader: free end on the equipment, elbow straight above / below it,
#     the farthest equipment on the outer row so leaders never cross.
#   - A single tag that clashes with host model elements, annotations,
#     other tags or other equipment is moved to the nearest clear spot
#     (rings around the equipment); a leader is added when it no longer
#     sits on its equipment.
#   - Every tag in scope is arranged: copied tags, centre tags and (scope
#     'linked', default) the tags placed on linked equipment in earlier
#     runs; scope 'all' also takes the tags of this model. Leaders are
#     taken off first so only the tag text is measured, then put back
#     where a tag no longer sits on its equipment.
# =============================================================================
HOST_SKIP_CATEGORIES = [
    "OST_Rooms", "OST_Areas", "OST_MEPSpaces", "OST_Levels", "OST_Grids",
    "OST_CLines", "OST_Cameras", "OST_Elev", "OST_Sections",
    "OST_VolumeOfInterest", "OST_RvtLinks", "OST_Floors", "OST_Ceilings",
    "OST_Roofs", "OST_Topography", "OST_SectionBox", "OST_Viewers",
    "OST_IOSModelGroups", "OST_IOSDetailGroups", "OST_Matchline",
    "OST_SketchLines", "OST_RoomSeparationLines", "OST_AreaSchemeLines",
    "OST_RasterImages", "OST_ReferenceViewer", "OST_GridChains",
]                               # room / area / space tags ARE obstacles
THICKNESS_PARAMETERS = [
    "WALL_ATTR_WIDTH_PARAM", "RBS_CABLETRAY_WIDTH_PARAM",
    "RBS_CURVE_WIDTH_PARAM", "RBS_PIPE_OUTER_DIAMETER",
    "RBS_CONDUIT_OUTER_DIAM_PARAM", "RBS_CURVE_DIAMETER_PARAM",
]
MAX_GROUP = 6                   # most tags stacked in one column
LARGE_ELEMENT_MM = 8000.0       # boxes bigger than this both ways are
                                # backgrounds (filled regions...) - ignored


class Frame(object):
    """View plane coordinates."""

    def __init__(self, view):
        self.origin = view.Origin
        self.right = view.RightDirection
        self.up = view.UpDirection

    def uv(self, point):
        d = point - self.origin
        return d.DotProduct(self.right), d.DotProduct(self.up)

    def xyz(self, u, v, like=None):
        point = self.origin + self.right.Multiply(u) + self.up.Multiply(v)
        if like is not None:          # keep the depth of a reference point
            normal = self.right.CrossProduct(self.up)
            point = point + normal.Multiply(
                (like - self.origin).DotProduct(normal))
        return point

    def box_rect(self, box, transform=None):
        if box is None:
            return None
        us, vs = [], []
        for x in (box.Min.X, box.Max.X):
            for y in (box.Min.Y, box.Max.Y):
                for z in (box.Min.Z, box.Max.Z):
                    point = box.Transform.OfPoint(DB.XYZ(x, y, z))
                    if transform is not None:
                        point = transform.OfPoint(point)
                    u, v = self.uv(point)
                    us.append(u)
                    vs.append(v)
        return (min(us), min(vs), max(us), max(vs))


def rect_at(cu, cv, w, h):
    return (cu - w / 2.0, cv - h / 2.0, cu + w / 2.0, cv + h / 2.0)


def inflate(rect, d):
    return (rect[0] - d, rect[1] - d, rect[2] + d, rect[3] + d)


def rects_overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def segment_hits_rect(x0, y0, x1, y1, rect):
    """Liang-Barsky clip of a segment against a rectangle."""
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x0 - rect[0]), (dx, rect[2] - x0),
                 (-dy, y0 - rect[1]), (dy, rect[3] - y0)):
        if abs(p) < 1e-12:
            if q < 0:
                return False
            continue
        t = q / p
        if p < 0:
            if t > t1:
                return False
            t0 = max(t0, t)
        else:
            if t < t0:
                return False
            t1 = min(t1, t)
    return True


class Obstacle(object):
    def __init__(self, kind, bounds, segment=None, owner=None):
        self.kind = kind            # 'host' / 'tag' / 'equipment'
        self.bounds = bounds
        self.segment = segment      # (u0, v0, u1, v1, half thickness)
        self.owner = owner

    def hits(self, rect):
        if not rects_overlap(self.bounds, rect):
            return False
        if self.segment is None:
            return True
        u0, v0, u1, v1, half = self.segment
        return segment_hits_rect(u0, v0, u1, v1, inflate(rect, half))


class SpatialGrid(object):
    def __init__(self, cell):
        self.cell = cell
        self.cells = {}

    def _keys(self, rect):
        c = self.cell
        for i in range(int(math.floor(rect[0] / c)),
                       int(math.floor(rect[2] / c)) + 1):
            for j in range(int(math.floor(rect[1] / c)),
                           int(math.floor(rect[3] / c)) + 1):
                yield (i, j)

    def add(self, obstacle):
        for key in self._keys(obstacle.bounds):
            self.cells.setdefault(key, []).append(obstacle)

    def query(self, rect):
        seen = set()
        for key in self._keys(rect):
            for obstacle in self.cells.get(key, ()):
                if id(obstacle) not in seen:
                    seen.add(id(obstacle))
                    yield obstacle


def clash_count(grid, rect, gap, kinds=None, ignore=None):
    test = inflate(rect, gap)
    count = 0
    for obstacle in grid.query(test):
        if ignore and obstacle.owner is not None and \
                obstacle.owner in ignore:
            continue
        if kinds is not None and obstacle.kind not in kinds:
            continue
        if obstacle.hits(test):
            count += 1
    return count


def element_thickness(element):
    if isinstance(element, DB.Wall):
        try:
            return element.Width
        except Exception:
            pass
    for name in THICKNESS_PARAMETERS:
        built_in = getattr(DB.BuiltInParameter, name, None)
        if built_in is None:
            continue
        parameter = element.get_Parameter(built_in)
        if parameter is not None and parameter.HasValue:
            try:
                value = parameter.AsDouble()
                if value > 0:
                    return value
            except Exception:
                pass
    return 0.0


def host_obstacles(view, frame, exclude_ids):
    """Host model elements and annotations visible in the view."""
    skip = set()
    for name in HOST_SKIP_CATEGORIES:
        built_in = bic(name)
        if built_in is not None:
            skip.add(element_id_value(DB.ElementId(built_in)))
    large = mm_to_internal(LARGE_ELEMENT_MM)
    obstacles = []
    for element in DB.FilteredElementCollector(doc, view.Id) \
            .WhereElementIsNotElementType():
        if element_id_value(element.Id) in exclude_ids:
            continue
        category = element.Category
        if category is None or element_id_value(category.Id) in skip:
            continue
        if isinstance(element, (DB.View, DB.RevitLinkInstance)):
            continue
        curve = None
        location = element.Location
        if isinstance(location, DB.LocationCurve):
            curve = location.Curve
        elif isinstance(element, DB.CurveElement):
            curve = element.GeometryCurve
        if isinstance(curve, DB.Line):
            u0, v0 = frame.uv(curve.GetEndPoint(0))
            u1, v1 = frame.uv(curve.GetEndPoint(1))
            half = element_thickness(element) / 2.0
            bounds = (min(u0, u1) - half, min(v0, v1) - half,
                      max(u0, u1) + half, max(v0, v1) + half)
            obstacles.append(Obstacle("host", bounds,
                                      (u0, v0, u1, v1, half),
                                      ("host", element_id_value(element.Id))))
            continue
        try:
            rect = frame.box_rect(element.get_BoundingBox(view))
        except Exception:
            rect = None
        if rect is None:
            continue
        if rect[2] - rect[0] > large and rect[3] - rect[1] > large:
            continue
        kind = "tag" if isinstance(element, (DB.IndependentTag,
                                             DB.SpatialElementTag,
                                             DB.TextNote)) else "host"
        obstacles.append(Obstacle(kind, rect, owner=(
            None if kind == "tag" else ("host", element_id_value(element.Id)))))
    return obstacles


def measure_tag(tag, view, frame):
    """-> (rect, (du, dv)) where (du, dv) = box centre - tag head."""
    rect = frame.box_rect(tag.get_BoundingBox(view))
    if rect is None:
        return None, None
    hu, hv = frame.uv(tag.TagHeadPosition)
    return rect, ((rect[0] + rect[2]) / 2.0 - hu,
                  (rect[1] + rect[3]) / 2.0 - hv)


def move_tag(tag, frame, centre_u, centre_v, head_offset, like):
    tag.TagHeadPosition = frame.xyz(centre_u - head_offset[0],
                                    centre_v - head_offset[1], like)


def set_leader(tag, frame, end_uv, elbow_uv, like):
    """Leader from the tag to the equipment; with an elbow so the last leg
    runs straight up / down to the equipment. Each step is tried on its
    own: a linked reference may refuse a free end but still take the
    elbow (then the leader stays attached to the equipment)."""
    try:
        tag.HasLeader = True
    except Exception:
        return
    try:
        reference = list(tag.GetTaggedReferences())[0]
    except Exception:
        return
    try:
        tag.LeaderEndCondition = DB.LeaderEndCondition.Free
        tag.SetLeaderEnd(reference, frame.xyz(end_uv[0], end_uv[1], like))
    except Exception:
        try:
            tag.LeaderEndCondition = DB.LeaderEndCondition.Attached
        except Exception:
            pass
    if elbow_uv is not None:
        try:
            tag.SetLeaderElbow(reference,
                               frame.xyz(elbow_uv[0], elbow_uv[1], like))
        except Exception:
            pass


def ring_positions(cu, cv, w, h, gap, rings=6):
    yield cu, cv
    for k in range(1, rings + 1):
        sx = k * (w * 0.6 + gap)
        sy = k * (h + gap)
        for du, dv in ((0, sy), (sx, 0), (0, -sy), (-sx, 0),
                       (sx, sy), (-sx, sy), (sx, -sy), (-sx, -sy)):
            yield cu + du, cv + dv


def best_ring_spot(grid, cu, cv, w, h, gap, kinds, ignore):
    """ignore: list of obstacle owners to skip (own equipment / tag)."""
    best = None
    for u, v in ring_positions(cu, cv, w, h, gap):
        count = clash_count(grid, rect_at(u, v, w, h), gap, kinds, ignore)
        if count == 0:
            return u, v, 0
        if best is None or count < best[2]:
            best = (u, v, count)
    return best


def column_layout(members, side, vertical, gap, leader, push):
    """Stack the group's tags in one column. -> [(item, u, v)]"""
    umin = min(m["box"][0] for m in members)
    umax = max(m["box"][2] for m in members)
    vmin = min(m["box"][1] for m in members)
    vmax = max(m["box"][3] for m in members)
    row = max(m["h"] for m in members) + gap
    widest = max(m["w"] for m in members)
    reverse = side == "left"
    # farthest equipment from the column -> outer row: leaders never cross
    ordered = sorted(members, key=lambda m: m["eu"], reverse=reverse)
    count = len(ordered)
    result = []
    for index, member in enumerate(ordered):
        level = count - 1 - index          # 0 = row nearest the group
        if vertical == "above":
            v = vmax + 2 * gap + row / 2.0 + level * row
        else:
            v = vmin - 2 * gap - row / 2.0 - level * row
        # text left-aligned in the column, like a hand-made stack
        if side == "right":
            u = umax + leader + push + member["w"] / 2.0
        else:
            u = umin - leader - push - widest + member["w"] / 2.0
        result.append((member, u, v, (member["eu"], v)))
    return result


def side_column_layout(members, side, gap, leader, push):
    """CROWDED ROOM (as drawn by hand): every tag in one column out in the
    open beside the group, evenly spaced, text left-aligned, in the same
    top-to-bottom order as the equipment. Leader: a horizontal shoulder
    from the tag to a common elbow line, then straight to the equipment.
    -> [(item, u, v, elbow_uv)]"""
    umin = min(m["box"][0] for m in members)
    umax = max(m["box"][2] for m in members)
    vmid = (min(m["box"][1] for m in members) +
            max(m["box"][3] for m in members)) / 2.0
    row = max(m["h"] for m in members) + 2 * gap
    widest = max(m["w"] for m in members)
    ordered = sorted(members, key=lambda m: (-m["ev"], m["eu"]))
    top = vmid + row * (len(ordered) - 1) / 2.0
    shoulder = leader
    if side == "right":
        left_edge = umax + push + 2 * shoulder
        elbow_u = left_edge - shoulder
    else:
        left_edge = umin - push - 2 * shoulder - widest
        elbow_u = left_edge + widest + shoulder
    result = []
    for index, member in enumerate(ordered):
        v = top - index * row
        u = left_edge + member["w"] / 2.0
        result.append((member, u, v, (elbow_u, v)))
    return result


def leader_length(layout):
    total = 0.0
    for member, u, v, elbow in layout:
        for x0, y0, x1, y1 in leader_segments(member, u, v, elbow):
            total += math.hypot(x1 - x0, y1 - y0)
    return total


def best_group_layout(members, clashes, gap, leader):
    """Equipment close together -> the best of:
      - SPLIT (a row, as drawn by hand): left half's tags stacked left of
        the row, right half's right of it, each below or above, leaders
        straight down / up then across - never crossing;
      - one column on one side, above / below;
      - CROWDED ROOM: one evenly spaced column out in the open beside
        the group, leaders with a shoulder then straight to the
        equipment (pushed further out until clear).
    Fewest clashes (leaders over other equipment included) first, then
    the shortest leaders. -> (clash count, layout [(m, u, v, elbow)])"""
    by_u = sorted(members, key=lambda m: m["eu"])
    half = (len(by_u) + 1) // 2
    left_half, right_half = by_u[:half], by_u[half:]
    best = None
    for push in (0.0, leader, 2 * leader, 4 * leader, 8 * leader,
                 16 * leader, 32 * leader):
        options = [side_column_layout(members, side, gap, leader, push)
                   for side in ("left", "right")]
        for vertical in ("below", "above"):
            for side in ("right", "left"):
                options.append(column_layout(members, side, vertical, gap,
                                             leader, push))
        if right_half:
            for v_left in ("below", "above"):
                for v_right in ("below", "above"):
                    options.append(
                        column_layout(left_half, "left", v_left, gap,
                                      leader, push) +
                        column_layout(right_half, "right", v_right, gap,
                                      leader, push))
        for layout in options:
            score = (sum(clashes(m, u, v, elbow)
                         for m, u, v, elbow in layout),
                     leader_length(layout))
            if best is None or score < best[0]:
                best = (score, layout)
        if best[0][0] == 0:
            break
    return best[0][0], best[1]


def tag_target(tag, links_by_id):
    """-> (element, transform, owner) of the first element the tag tags,
    linked or local; None if it cannot be resolved."""
    try:
        tagged = list(tag.GetTaggedElementIds())
    except Exception:
        return None
    for link_element_id in tagged:
        if link_element_id.LinkInstanceId != DB.ElementId.InvalidElementId:
            key = element_id_value(link_element_id.LinkInstanceId)
            link = links_by_id.get(key)
            if link is None:
                continue
            element = link.link_doc.GetElement(link_element_id.LinkedElementId)
            if element is not None:
                return (element, link.transform,
                        (key, element_id_value(element.Id)))
        else:
            element = doc.GetElement(link_element_id.HostElementId)
            if element is not None:
                return (element, DB.Transform.Identity,
                        ("host", element_id_value(element.Id)))
    return None


def beside_spots(box, w, h, gap, steps=6):
    """Tag centres just outside the equipment box: right, left, above,
    below, then stepped up / down along the right and left sides."""
    cv = (box[1] + box[3]) / 2.0
    cu = (box[0] + box[2]) / 2.0
    right = box[2] + gap + w / 2.0
    left = box[0] - gap - w / 2.0
    yield right, cv
    yield left, cv
    yield cu, box[3] + gap + h / 2.0
    yield cu, box[1] - gap - h / 2.0
    for k in range(1, steps + 1):
        dv = k * (h + gap)
        for u, v in ((right, cv + dv), (right, cv - dv),
                     (left, cv + dv), (left, cv - dv)):
            yield u, v


def linked_annotation_obstacles(view, frame, links):
    """Tags, room tags and text of links drawn from a linked view (e.g. the
    architectural model By linked view / Custom): their boxes in that
    linked plan, moved into this view - so our tags keep off arch tags."""
    obstacles = []
    holder = link_settings_holder(view)
    for link in links:
        linked_view = None
        for link_id in link_ids(link):
            try:
                settings = holder.GetLinkOverrides(link_id)
            except Exception:
                settings = None
            if uses_linked_view(settings):
                linked_view = link.link_doc.GetElement(settings.LinkedViewId)
                break
        if linked_view is None:
            continue
        for cls in (DB.IndependentTag, DB.SpatialElementTag, DB.TextNote):
            try:
                found = DB.FilteredElementCollector(
                    link.link_doc, linked_view.Id).OfClass(cls)
            except Exception:
                continue
            for element in found:
                try:
                    rect = frame.box_rect(element.get_BoundingBox(
                        linked_view), link.transform)
                except Exception:
                    rect = None
                if rect is not None:
                    obstacles.append(Obstacle("tag", rect))
    return obstacles


def leader_segments(item, u, v, elbow):
    """Leader path from the equipment to the tag box at (u, v):
    elbow=(u, v) point: tag's near side -> elbow -> equipment;
    elbow=True: straight up / down, then across to the tag's near side;
    elbow=False/None: one straight line to the nearest point of the tag."""
    w, h = item["w"], item["h"]
    eu, ev = item["eu"], item["ev"]
    if isinstance(elbow, tuple):
        edge = u - w / 2.0 if elbow[0] <= u else u + w / 2.0
        return [(edge, v, elbow[0], elbow[1]), (elbow[0], elbow[1], eu, ev)]
    if elbow:
        edge = u - w / 2.0 if eu <= u else u + w / 2.0
        return [(eu, ev, eu, v), (eu, v, edge, v)]
    nu = min(max(eu, u - w / 2.0), u + w / 2.0)
    nv = min(max(ev, v - h / 2.0), v + h / 2.0)
    return [(eu, ev, nu, nv)]


def leader_crossings(grid, item, segments):
    """Other equipment and tags a leader runs over (its own equipment and
    tag do not count)."""
    hits = 0
    own = (item["owner"], item.get("tag_owner"))
    for x0, y0, x1, y1 in segments:
        span = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        seen = set()
        for obstacle in grid.query(span):
            if obstacle.kind not in ("equipment", "tag") or \
                    id(obstacle) in seen:
                continue
            if obstacle.owner is not None and obstacle.owner in own:
                continue
            seen.add(id(obstacle))
            if segment_hits_rect(x0, y0, x1, y1, obstacle.bounds):
                hits += 1
    return hits


def near_box(rect, box, reach):
    """The tag touches (or nearly touches) the equipment box."""
    return rects_overlap(inflate(rect, reach), box)


def arrange_beside(view, values, new_tag_ids, links_by_id):
    """Tags on linked equipment (this run's and earlier ones):
      1. right next to the equipment, NO leader, when that spot is clear
         (right, left, above, below, then a step up / down);
      2. still clashing: equipment close together -> their tags stacked
         in one aligned column in the nearest open space, with leaders;
         a single tag -> the nearest open spot, lined up under / over a
         tag already moved nearby when that is clear, with a leader.
    Clear = no clash with other tags, this model's tags (doors, rooms...),
    the arch link's tags and text when shown from its plan, this model's
    elements and other equipment. Option: only Electrical Equipment is
    moved off its spot; the rest stays right of its equipment."""
    frame = Frame(view)
    gap = mm_to_internal(values["tag_gap_mm"]) * max(view.Scale, 1)
    leader = gap * 4
    declash_all = values["arrange"] and not values["arrange_ee_only"]
    declash_ee = values["arrange"]
    ee = element_id_value(DB.ElementId(
        DB.BuiltInCategory.OST_ElectricalEquipment))
    targets = []
    for tag in DB.FilteredElementCollector(doc, view.Id) \
            .OfClass(DB.IndependentTag):
        target = tag_target(tag, links_by_id)
        if target is None:
            continue
        element, transform, owner = target
        if owner[0] == "host" and \
                element_id_value(tag.Id) not in new_tag_ids:
            continue                     # this model's own tags: untouched
        try:
            box = frame.box_rect(element.get_BoundingBox(None), transform)
        except Exception:
            box = None
        if box is None:
            continue
        category = element.Category
        is_ee = category is not None and \
            element_id_value(category.Id) == ee
        centre = element_centre(element, transform)
        eu, ev = frame.uv(centre) if centre is not None else (
            (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
        targets.append({"tag": tag, "owner": owner, "box": box,
                        "eu": eu, "ev": ev,
                        "declash": declash_all or (declash_ee and is_ee),
                        "like": centre or tag.TagHeadPosition})
    if not targets:
        return None
    for item in targets:                 # leaders off; back where needed
        try:
            if item["tag"].HasLeader:
                item["tag"].HasLeader = False
        except Exception:
            pass
    doc.Regenerate()
    for item in targets:
        item["rect"], item["offset"] = measure_tag(item["tag"], view, frame)
    targets = [t for t in targets if t["rect"] is not None]
    for item in targets:
        item["w"] = item["rect"][2] - item["rect"][0]
        item["h"] = item["rect"][3] - item["rect"][1]
        item["tag_owner"] = ("tag", element_id_value(item["tag"].Id))

    exclude = set(element_id_value(t["tag"].Id) for t in targets)
    grid = SpatialGrid(max(gap * 60, mm_to_internal(1500)))
    for obstacle in host_obstacles(view, frame, exclude):
        grid.add(obstacle)
    for obstacle in linked_annotation_obstacles(view, frame,
                                                values["all_links"]):
        grid.add(obstacle)
    for item in targets:
        grid.add(Obstacle("equipment", item["box"], owner=item["owner"]))

    summary = {"tags": len(targets), "groups": 0, "grouped": 0,
               "moved": 0, "unresolved": 0, "kept": 0, "leaders": 0}
    placed_far = []          # moved tags with leaders: alignment anchors

    def place(item, u, v, with_leader, elbow=None):
        move_tag(item["tag"], frame, u, v, item["offset"], item["like"])
        rect = rect_at(u, v, item["w"], item["h"])
        if with_leader:
            set_leader(item["tag"], frame, (item["eu"], item["ev"]), elbow,
                       item["like"])
            summary["leaders"] += 1
            placed_far.append(rect)
        grid.add(Obstacle("tag", rect, owner=item["tag_owner"]))
        summary["moved"] += 1

    def clashes(item, u, v):
        return clash_count(grid, rect_at(u, v, item["w"], item["h"]),
                           gap * 0.5, None, [item["owner"]])

    # 1. right next to the equipment, no leader
    fixed = [t for t in targets if not t["declash"]]
    free = sorted([t for t in targets if t["declash"]],
                  key=lambda t: (-t["box"][3], t["box"][0]))
    for item in fixed:
        u, v = next(beside_spots(item["box"], item["w"], item["h"], gap))
        place(item, u, v, False)
    # a row / cluster of 3+ close equipment: arranged together (split
    # stacks with leaders) - tags beside each would only fight
    parent0 = list(range(len(free)))

    def root0(i):
        while parent0[i] != i:
            parent0[i] = parent0[parent0[i]]
            i = parent0[i]
        return i

    for i in range(len(free)):
        reach = inflate(free[i]["box"], free[i]["w"] / 2.0 + gap)
        for j in range(i + 1, len(free)):
            if rects_overlap(reach, free[j]["box"]):
                parent0[root0(i)] = root0(j)
    sizes = {}
    for i in range(len(free)):
        sizes[root0(i)] = sizes.get(root0(i), 0) + 1
    waiting = [free[i] for i in range(len(free)) if sizes[root0(i)] >= 3]
    free = [free[i] for i in range(len(free)) if sizes[root0(i)] < 3]
    for item in free:
        spot = None
        for u, v in beside_spots(item["box"], item["w"], item["h"], gap,
                                 steps=1):
            if clashes(item, u, v) == 0:
                spot = (u, v)
                break
        if spot is None:
            waiting.append(item)
        else:
            place(item, spot[0], spot[1], False)

    # 2. the rest: close equipment -> one aligned column; else nearest
    #    open spot (aligned with a moved tag nearby when clear)
    parent = list(range(len(waiting)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(waiting)):
        reach = inflate(waiting[i]["box"], waiting[i]["w"] / 2.0 + gap)
        for j in range(i + 1, len(waiting)):
            if rects_overlap(reach, waiting[j]["box"]):
                parent[root(i)] = root(j)
    groups = {}
    for i in range(len(waiting)):
        groups.setdefault(root(i), []).append(waiting[i])
    ordered = []
    for members in groups.values():
        members.sort(key=lambda m: (-m["ev"], m["eu"]))
        for n in range(0, len(members), MAX_GROUP):
            ordered.append(members[n:n + MAX_GROUP])
    ordered.sort(key=len, reverse=True)

    for members in ordered:
        if len(members) > 1:
            def group_cost(m, u, v, elbow):
                return clashes(m, u, v) + leader_crossings(
                    grid, m, leader_segments(m, u, v, elbow))
            score, layout = best_group_layout(members, group_cost, gap,
                                              leader)
            for member, u, v, elbow in layout:
                place(member, u, v, True, elbow)
            summary["groups"] += 1
            summary["grouped"] += len(members)
            if score:
                summary["unresolved"] += 1
            continue
        item = members[0]
        w, h = item["w"], item["h"]
        candidates = []
        for u, v in ring_positions(item["eu"], item["ev"], w, h, gap,
                                   rings=10):
            candidates.append((u, v, 1.0))
        radius = 12 * (h + gap)
        for rect in placed_far:          # line up with moved tags nearby
            cu = (rect[0] + rect[2]) / 2.0
            if abs(cu - item["eu"]) > radius or \
                    abs((rect[1] + rect[3]) / 2.0 - item["ev"]) > radius:
                continue
            left_aligned = rect[0] + w / 2.0
            candidates.append((left_aligned, rect[1] - gap - h / 2.0, 0.6))
            candidates.append((left_aligned, rect[3] + gap + h / 2.0, 0.6))
        best = None
        for u, v, weight in candidates:
            if rects_overlap(rect_at(u, v, w, h), item["box"]):
                continue                 # not on top of its own equipment
            count = clashes(item, u, v)
            if not near_box(rect_at(u, v, w, h), item["box"], gap * 1.5):
                count += leader_crossings(           # leader over others
                    grid, item, leader_segments(item, u, v, False))
            distance = math.hypot(u - item["eu"], v - item["ev"]) * weight
            score = (count, distance)
            if best is None or score < best[0]:
                best = (score, u, v)
        if best is None:
            continue
        (count, _), u, v = best
        rect = rect_at(u, v, w, h)
        place(item, u, v, not near_box(rect, item["box"], gap * 1.5))
        if count:
            summary["unresolved"] += 1
    return summary


def arrange_view(view, values, new_tag_ids, links_by_id):
    """Arrange the tags of one view (inside an open transaction).
    Scope 'linked': every tag on linked equipment (+ this run's tags);
    'new': only this run's tags; 'all': every tag in the view.
    Returns a summary dict or None when there is nothing to arrange."""
    if values["beside"]:
        return arrange_beside(view, values, new_tag_ids, links_by_id)
    scope = values["arrange_scope"]
    frame = Frame(view)
    gap = mm_to_internal(values["tag_gap_mm"]) * max(view.Scale, 1)
    leader = gap * 4

    targets = []
    for tag in DB.FilteredElementCollector(doc, view.Id) \
            .OfClass(DB.IndependentTag):
        tag_id = element_id_value(tag.Id)
        if scope == "new" and tag_id not in new_tag_ids:
            continue
        target = tag_target(tag, links_by_id)
        if target is None:
            continue
        element, transform, owner = target
        if scope == "linked" and owner[0] == "host" and \
                tag_id not in new_tag_ids:
            continue
        centre = element_centre(element, transform)
        if centre is None:
            continue
        try:
            outline = frame.box_rect(element.get_BoundingBox(None), transform)
        except Exception:
            outline = None
        targets.append({"tag": tag, "centre": centre, "owner": owner,
                        "equipment_rect": outline})
    if not targets:
        return None

    # Measure every tag WITHOUT its leader (text box only) inside a
    # sub-transaction that is rolled back - nothing moves yet.
    sub = DB.SubTransaction(doc)
    sub.Start()
    try:
        for item in targets:
            try:
                if item["tag"].HasLeader:
                    item["tag"].HasLeader = False
            except Exception:
                pass
        doc.Regenerate()
        for item in targets:
            item["rect"], item["offset"] = measure_tag(item["tag"], view,
                                                        frame)
    finally:
        sub.RollBack()
    targets = [t for t in targets if t["rect"] is not None]
    for item in targets:
        item["tag_owner"] = ("tag", element_id_value(item["tag"].Id))
        eu, ev = frame.uv(item["centre"])
        item.update({"eu": eu, "ev": ev,
                     "w": item["rect"][2] - item["rect"][0],
                     "h": item["rect"][3] - item["rect"][1],
                     "box": item["equipment_rect"] or (eu, ev, eu, ev)})

    exclude = set(element_id_value(i["tag"].Id) for i in targets)
    grid = SpatialGrid(max(gap * 60, mm_to_internal(1500)))
    for obstacle in host_obstacles(view, frame, exclude):
        grid.add(obstacle)
    for item in targets:
        if item["equipment_rect"] is not None:
            grid.add(Obstacle("equipment", item["equipment_rect"],
                              owner=item["owner"]))

    # Which tags move? Scope 'clashing' (default): only tags whose text
    # really overlaps another tag or this model's elements / notes - every
    # other tag keeps the linked model's position and leader exactly.
    if scope == "clashing":
        probe = SpatialGrid(grid.cell)
        for item in targets:
            probe.add(Obstacle("tag", item["rect"], owner=item["tag_owner"]))
        for obstacle_list in grid.cells.values():
            for obstacle in obstacle_list:
                if obstacle.kind == "host":
                    probe.add(obstacle)
        movers = [t for t in targets
                  if clash_count(probe, t["rect"], 0.0, ("tag", "host"),
                                 [t["tag_owner"], t["owner"]])]
    else:
        movers = list(targets)
    mover_ids = set(element_id_value(t["tag"].Id) for t in movers)
    for item in targets:                  # tags that stay = obstacles
        if element_id_value(item["tag"].Id) not in mover_ids:
            grid.add(Obstacle("tag", item["rect"], owner=item["tag_owner"]))
    for item in movers:                   # movers: leader off, re-added
        try:
            if item["tag"].HasLeader:
                item["tag"].HasLeader = False
        except Exception:
            pass

    summary = {"tags": len(targets), "groups": 0, "grouped": 0,
               "moved": 0, "unresolved": 0, "kept": len(targets) -
               len(movers)}
    items = movers

    # 3. group tags that would touch each other (union-find)
    parent = list(range(len(items)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(items)):
        grown = inflate(items[i]["rect"], gap)
        for j in range(i + 1, len(items)):
            if rects_overlap(grown, items[j]["rect"]):
                parent[root(i)] = root(j)
    chained = {}
    for i in range(len(items)):
        chained.setdefault(root(i), []).append(items[i])
    # Overlaps can chain a whole row of equipment into one group; a column
    # of 20 tags with long leaders is worse than the clash. Split chains
    # into neighbours of at most MAX_GROUP along the longer direction.
    groups = {}
    for key, members in chained.items():
        if len(members) <= MAX_GROUP:
            groups[key] = members
            continue
        span_u = max(m["eu"] for m in members) - min(m["eu"] for m in members)
        span_v = max(m["ev"] for m in members) - min(m["ev"] for m in members)
        axis = "eu" if span_u >= span_v else "ev"
        members.sort(key=lambda m: m[axis])
        for n in range(0, len(members), MAX_GROUP):
            groups[(key, n)] = members[n:n + MAX_GROUP]

    # 4. place: biggest groups first, they need the most room
    for members in sorted(groups.values(), key=len, reverse=True):
        if len(members) == 1:
            item = members[0]
            cu = (item["rect"][0] + item["rect"][2]) / 2.0
            cv = (item["rect"][1] + item["rect"][3]) / 2.0
            u, v, left = best_ring_spot(grid, cu, cv, item["w"], item["h"],
                                        gap, None, [item["owner"]])
            rect = rect_at(u, v, item["w"], item["h"])
            if (u, v) != (cu, cv):
                move_tag(item["tag"], frame, u, v, item["offset"],
                         item["centre"])
                summary["moved"] += 1
            sits_on = rect[0] <= item["eu"] <= rect[2] and \
                rect[1] <= item["ev"] <= rect[3]
            if values["leader"] or not sits_on:
                set_leader(item["tag"], frame, (item["eu"], item["ev"]),
                           None, item["centre"])
            if left:
                summary["unresolved"] += 1
            grid.add(Obstacle("tag", rect))
            continue

        score, layout = best_group_layout(
            members, lambda m, u, v, elbow: clash_count(
                grid, rect_at(u, v, m["w"], m["h"]), gap, None, None),
            gap, leader)
        for member, u, v, elbow in layout:
            move_tag(member["tag"], frame, u, v, member["offset"],
                     member["centre"])
            set_leader(member["tag"], frame, (member["eu"], member["ev"]),
                       elbow, member["centre"])
            grid.add(Obstacle("tag", rect_at(u, v, member["w"],
                                             member["h"])))
        summary["groups"] += 1
        summary["grouped"] += len(members)
        if score:
            summary["unresolved"] += 1
    return summary


# =============================================================================
# Step 3 - why are the linked elements grey?
# =============================================================================
def colour_linked_tags(view, mode, links_by_id):
    """Every tag on linked equipment in the view: grey / halftone / back to
    normal - an element override in this view only. -> count"""
    if mode == "keep":
        return 0
    count = 0
    for tag in DB.FilteredElementCollector(doc, view.Id) \
            .OfClass(DB.IndependentTag):
        target = tag_target(tag, links_by_id)
        if target is None or target[2][0] == "host":
            continue
        settings = view.GetElementOverrides(tag.Id)
        if mode == "grey":
            settings.SetProjectionLineColor(DB.Color(128, 128, 128))
            settings.SetHalftone(False)
        elif mode == "halftone":
            settings.SetProjectionLineColor(DB.Color.InvalidColorValue)
            settings.SetHalftone(True)
        else:
            settings.SetProjectionLineColor(DB.Color.InvalidColorValue)
            settings.SetHalftone(False)
        try:
            view.SetElementOverrides(tag.Id, settings)
            count += 1
        except Exception:
            pass
    return count


def clear_link_halftone(holders, link):
    """Untick 'Halftone' for the link (V/G > Revit Links) on the view and,
    where Revit allows it, its template. -> list of where it was cleared."""
    cleared = []
    for holder in holders:
        if holder is None:
            continue
        try:
            overrides = holder.GetElementOverrides(link.instance.Id)
            if overrides.Halftone:
                overrides.SetHalftone(False)
                holder.SetElementOverrides(link.instance.Id, overrides)
                cleared.append("template" if holder.IsTemplate else "view")
        except Exception:
            pass
    return cleared


def model_display_is_underlay(view):
    parameter = view.get_Parameter(DB.BuiltInParameter.VIEW_MODEL_DISPLAY_MODE)
    try:
        return parameter is not None and parameter.AsInteger() != 0
    except Exception:
        return False


def view_phase(view, owner_doc):
    parameter = view.get_Parameter(DB.BuiltInParameter.VIEW_PHASE)
    if parameter is None:
        return None
    return owner_doc.GetElement(parameter.AsElementId())


def grey_reasons(view, link, values):
    """Read-only check of everything that draws linked elements grey.
    Returns [(reason, fix)]."""
    reasons = []
    holders = [view, doc.GetElement(view.ViewTemplateId)]

    # 1. Host: link halftone (V/G > Revit Links > Halftone)
    for holder in holders:
        if holder is None:
            continue
        try:
            if holder.GetElementOverrides(link.instance.Id).Halftone:
                reasons.append((
                    "Halftone ticked for this link on the host {}".format(
                        "template '" + element_name(holder) + "'"
                        if holder.IsTemplate else "view"),
                    "Tick 'Remove link halftone' and run again, or untick "
                    "V/G > Revit Links > Halftone"))
        except Exception:
            pass

    # Which linked view is really used?
    linked_view = None
    mode = None
    try:
        settings = link_settings_holder(view).GetLinkOverrides(
            link.instance.Id)
    except Exception:
        settings = None
    if settings is not None:
        mode = settings.LinkVisibilityType
        if uses_linked_view(settings):
            linked_view = link.link_doc.GetElement(settings.LinkedViewId)

    categories = [c for c, _ in values["categories"]
                  if c.label in link.tag_categories]
    if linked_view is None or mode == DB.LinkVisibility.Custom:
        # By host view / Custom: model categories follow the HOST view.
        for category in categories:
            try:
                overrides = view.GetCategoryOverrides(
                    DB.ElementId(category.element_bic))
                if view.GetCategoryHidden(DB.ElementId(category.element_bic)):
                    reasons.append((
                        "'{}' is HIDDEN in the host view / template - the "
                        "linked equipment will not show".format(
                            category.label),
                        "Tick the category in V/G > Model Categories"))
                if overrides.Halftone:
                    reasons.append((
                        "'{}' is halftone in the host view / template "
                        "(link model categories follow the host)".format(
                            category.label),
                        "Untick Halftone for the category in V/G"))
            except Exception:
                pass
    if linked_view is None:
        return reasons

    # 2. Linked view settings (By linked view uses ALL of them)
    name = "linked view '{}'".format(linked_view.Name)
    if model_display_is_underlay(linked_view):
        reasons.append((
            "{}: 'Display Model' is set to 'As underlay'".format(name),
            "Pick another linked view (name keyword) or ask the MEP team"))
    for category in categories:
        try:
            if linked_view.GetCategoryOverrides(
                    DB.ElementId(category.element_bic)).Halftone:
                reasons.append((
                    "{}: '{}' is halftone".format(name, category.label),
                    "Pick another linked view or ask the MEP team; or use "
                    "'Copy template per level' + set the link to "
                    "'By host view' / 'Custom'"))
        except Exception:
            pass
    try:
        for filter_id in linked_view.GetFilters():
            if linked_view.GetFilterVisibility(filter_id) and \
                    linked_view.GetFilterOverrides(filter_id).Halftone:
                filter_element = link.link_doc.GetElement(filter_id)
                reasons.append((
                    "{}: filter '{}' makes elements halftone".format(
                        name, element_name(filter_element)),
                    "Pick another linked view or ask the MEP team"))
    except Exception:
        pass

    # 3. Phase: existing / demolished elements are drawn grey by the
    #    phase filter of the linked view.
    phase = view_phase(linked_view, link.link_doc)
    if phase is not None:
        existing = 0
        checked = 0
        for category in categories:
            try:
                elements = DB.FilteredElementCollector(
                    link.link_doc, linked_view.Id) \
                    .OfCategory(category.element_bic) \
                    .WhereElementIsNotElementType().ToElements()
            except Exception:
                continue
            for element in elements:
                checked += 1
                try:
                    status = element.GetPhaseStatus(phase.Id)
                except Exception:
                    continue
                if status in (DB.ElementOnPhaseStatus.Existing,
                              DB.ElementOnPhaseStatus.Demolished):
                    existing += 1
        if existing:
            reasons.append((
                "{}: {} of {} elements are EXISTING / DEMOLISHED in phase "
                "'{}' - the phase filter draws them grey".format(
                    name, existing, checked, element_name(phase)),
                "Ask the MEP team to put the equipment in the right phase, "
                "or pick a linked view whose phase filter shows them as new"))
    return reasons


# =============================================================================
# Run
# =============================================================================
def run(values):
    link_report = []
    tag_report = []
    grey_report = []
    hidden_report = []
    arrange_report = []
    created_templates = []
    total_tags = 0
    plans = plan_targets(values, link_report)
    preview = values["preview"]
    tag_map = TagTypeMap(values["load_tag_types"], values["exact_tags"])

    group = DB.TransactionGroup(doc, "Linked Views & Tags")
    group.Start()
    try:
        links_by_id = dict((element_id_value(l.instance.Id), l)
                           for l in values["all_links"])
        new_ids = {}                     # view id -> tags made this run

        # PASS 1 - links By linked view (the linked plan of the level)
        processed = []
        if values["do_links"]:
            t = DB.Transaction(doc, "Set linked views by level")
            t.Start()
            for view, how, template in plans:
                if apply_links_to_view(view, how, template, values,
                                       link_report, created_templates):
                    processed.append(view)
            t.Commit()
        else:
            processed = [view for view, how, _ in plans]

        # Links switched OFF in the view / template (e.g. drainage, water
        # supply) are turned on, and the unwanted categories (pipes, trays,
        # light fixtures, sockets...) turned off in the template - BEFORE
        # tagging, so exactly the equipment is visible and tagged
        if values["unhide_links"] or values["hide_words"] or (
                values["do_links"] and values["hide_unneeded"]):
            t = DB.Transaction(doc, "Links on, unwanted elements off")
            t.Start()
            if values["unhide_links"]:
                done = set()
                for view in processed:
                    turn_on_links(view, values, done, link_report)
            if values["do_links"] and values["hide_unneeded"]:
                done = set()
                for view in processed:
                    hide_unneeded_categories(view, values, done,
                                             hidden_report)
                done = set()
                for view in processed:
                    hide_linked_containment(view, values, done,
                                            hidden_report)
                if values["hide_grids"]:
                    done = set()
                    for view in processed:
                        hide_linked_grids(view, values, done, hidden_report)
            if values["hide_words"]:
                for view in processed:
                    hide_annotations_with_words(view, values, hidden_report)
            t.Commit()

        # TAGS - copied from the linked plan / placed at the equipment
        if values["do_tags"]:
            prepare_tag_families(processed, values, tag_map)
        if values["do_tags"]:
            for view in processed:
                t = DB.Transaction(doc, "Tag linked elements - " + view.Name)
                t.Start()
                doc.Regenerate()
                made, ids = tag_view(view, values, tag_report, tag_map)
                total_tags += made
                new_ids[element_id_value(view.Id)] = ids
                t.Commit()

        # PASS 2 (full process) - linked view off (By host view)
        if values["do_links"] and values["link_display"] == "by_host":
            t = DB.Transaction(doc, "Linked tags and unwanted elements off")
            t.Start()
            if values["link_display"] == "by_host":
                done = set()
                for view in processed:
                    switch_links_to_host_view(view, values, done, link_report)
            t.Commit()

        # LINKS' GRIDS - V/G 'Revit Links' copied from the view / template
        # set up by hand (Custom > Annotation > Grids off)
        if values.get("link_master") is not None:
            t = DB.Transaction(doc, "Revit Links settings from master")
            t.Start()
            master = LinkMaster(values["link_master"])
            try:
                for view in processed:
                    apply_link_master(view, master, values, link_report)
            finally:
                master.close()
            if values["unhide_links"]:
                done = set()
                for view in processed:
                    turn_on_links(view, values, done, link_report)
            t.Commit()

        # ARRANGE - every tag clear of the others and of this model
        if values["arrange"] or values["beside"]:
            for view in processed:
                t = DB.Transaction(doc, "Arrange tags - " + view.Name)
                t.Start()
                try:
                    doc.Regenerate()
                    summary = arrange_view(
                        view, values,
                        new_ids.get(element_id_value(view.Id), set()),
                        links_by_id)
                    t.Commit()
                except Exception as error:
                    t.RollBack()
                    summary = {"error": str(error)}
                if summary is None:
                    continue
                if "error" in summary:
                    text = "arrangement failed: " + summary["error"]
                elif values["beside"]:
                    text = ("{tags} tag(s) next to their equipment; "
                            "{leaders} moved to open space with a leader "
                            "({groups} aligned column(s), {grouped} tags)"
                            ).format(**summary)
                    if summary["unresolved"]:
                        text += "; {} place(s) still tight - check by " \
                                "eye".format(summary["unresolved"])
                else:
                    text = ("{tags} tag(s) checked, {kept} kept exactly as "
                            "placed; {groups} group(s) of clashing tags "
                            "stacked ({grouped} tags), {moved} tag(s) moved "
                            "clear").format(**summary)
                    if summary["unresolved"]:
                        text += "; {} place(s) still tight - check by " \
                                "eye".format(summary["unresolved"])
                arrange_report.append((view.Name, text))

        # COLOUR - tags on linked equipment grey (or halftone / normal)
        if values["tag_colour"] != "keep":
            t = DB.Transaction(doc, "Linked equipment tags colour")
            t.Start()
            for view in processed:
                count = colour_linked_tags(view, values["tag_colour"],
                                           links_by_id)
                if count:
                    arrange_report.append((view.Name, "{} tag(s) on linked "
                                           "equipment set to {}".format(
                                               count, values["tag_colour"])))
            t.Commit()

        # Read-only: why would linked elements still look grey?
        for view in processed:
            for link, _ in values["links"]:
                for reason, fix in grey_reasons(view, link, values):
                    grey_report.append((view.Name, link.name, reason, fix))
    except Exception:
        group.RollBack()
        raise
    if preview:
        group.RollBack()
    else:
        group.Assimilate()

    # ---- report --------------------------------------------------------
    output.set_title(TITLE)
    output.print_md("# {}{}".format(
        TITLE, "  -  PREVIEW (nothing changed)" if preview else ""))
    if values["do_links"]:
        output.print_md("## Linked views")
        output.print_table(table_data=[list(r) for r in link_report],
                           columns=["Host view", "Link", "Linked view"])
        if created_templates:
            output.print_md("**View templates created:** " +
                            ", ".join(created_templates))
    if values["do_tags"]:
        output.print_md("## Tags")
        output.print_table(
            table_data=[list(r) for r in tag_report],
            columns=["Host view", "Link", "Category", "Copied from link",
                     "New at centre", "Already tagged", "Notes"])
        if tag_map.loaded:
            output.print_md("**Tag families loaded exactly as in the "
                            "links:** " + ", ".join(sorted(set(
                                tag_map.loaded))))
        if tag_map.failed:
            output.print_md("**Could not open from the link (used this "
                            "model's family of the same name):** " +
                            ", ".join("{} ({})".format(k[1], v[:60]) for
                                      k, v in tag_map.failed.items()))
    if arrange_report:
        output.print_md("## Tag arrangement")
        output.print_table(table_data=[list(r) for r in arrange_report],
                           columns=["Host view", "Result"])
    if hidden_report:
        output.print_md("## Categories turned off")
        output.print_table(
            table_data=[list(r) for r in hidden_report],
            columns=["Where", "Turned off", "Kept on - used by this model",
                     "Equipment turned back on", "Notes"])
    output.print_md("## Grey / halftone check")
    if grey_report:
        output.print_table(table_data=[list(r) for r in grey_report],
                           columns=["Host view", "Link", "Why it is grey",
                                    "Fix"])
    else:
        output.print_md("Nothing found that draws the linked elements "
                        "grey.")
    output.print_md("**{} tag(s) {}.**".format(
        total_tags, "would be placed" if preview else "placed"))

    problems = len([r for r in link_report if not r[2] or
                    r[2].startswith(("NOT SET", "FAILED", "SKIPPED"))])
    message = "{} view(s) processed.\n{} tag(s) {}.".format(
        len(values["views"]), total_tags,
        "would be placed" if preview else "placed")
    if created_templates:
        message += "\n{} per-level template(s) created.".format(
            len(created_templates))
    if problems:
        message += "\n{} link(s) could not be set - see the report.".format(
            problems)
    if grey_report:
        message += ("\n{} reason(s) why linked elements look grey - see "
                    "'Grey / halftone check' in the report.").format(
                        len(grey_report))
    if preview:
        message += "\n\nPREVIEW ONLY - nothing was changed."
    forms.alert(message, title=TITLE)


def main():
    if not hasattr(DB.View, "SetLinkOverrides"):
        forms.alert("This tool needs Revit 2024 or newer.", title=TITLE,
                    exitscript=True)
    links = collect_links()
    if not links:
        forms.alert("No loaded Revit links in this model.", title=TITLE,
                    exitscript=True)
    views = collect_plan_views()
    if not views:
        forms.alert("No plan views with a level in this model.",
                    title=TITLE, exitscript=True)

    preselect = set()
    active = doc.ActiveView
    if active is not None and not active.IsTemplate:
        preselect.add(element_id_value(active.Id))
    for element_id in uidoc.Selection.GetElementIds():
        preselect.add(element_id_value(element_id))   # project browser

    settings, config = load_settings()
    form = LinkedViewsForm(views, links, collect_categories(), settings,
                           preselect)
    form.ShowDialog()
    values = form.values
    if values is None:
        return
    save_settings(config, values.pop("_settings"))
    run(values)


main()

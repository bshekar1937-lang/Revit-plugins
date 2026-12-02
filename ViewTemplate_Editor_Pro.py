# -*- coding: utf-8 -*-
__title__ = "View Template\nEditor Pro"
__doc__ = (
    "Interactive editor for view templates with a live preview beside it. "
    "Pick a template, change its name, discipline, detail level, scale, "
    "visual style and category visibility / graphics, and see the result "
    "immediately in a real Revit view. Auto-suggest completes category "
    "names as you type and proposes settings that match the template's "
    "name (discipline, background halftone, detail level, scale, naming). "
    "Nothing is kept unless you press Apply - Cancel undoes every change."
)

# =============================================================================
# VIEW TEMPLATE EDITOR PRO
# -----------------------------------------------------------------------------
# Layout of the window
#   LEFT    list of every view template in the project (searchable, shows
#           the view type and how many views use each template).
#   MIDDLE  the editor:
#             - General: name, discipline, detail level, scale, visual style
#             - Smart suggestions: recommendations worked out from the
#               template's name and view type, each with an Apply button
#             - Visibility / Graphics: every model and annotation category
#               with Visible, Halftone, projection line colour and weight.
#               The search box AUTO-SUGGESTS category names as you type
#               (fuzzy match: prefix, word start, initials, letters in order)
#               - use Up / Down and Enter or Tab to jump to a category.
#   RIGHT   LIVE PREVIEW - a real Revit view (PreviewControl) of a view of
#           the same type with the template applied. Every edit is
#           committed straight away so the preview updates as you click.
#           "Template on" toggles between before / after.
#           Below it, a change log of everything edited in this session.
#
# How changes are kept safe
#   The whole session runs inside one TransactionGroup:
#     Apply & Close -> everything is merged into ONE undo step (Ctrl+Z in
#                      Revit removes it again).
#     Cancel / X    -> the group is rolled back, the model is untouched.
#   The preview view only borrows the template while the window is open;
#   its own view template is always put back.
#   Undo (Ctrl+Z inside the window) steps back one edit at a time.
#
# Keyboard
#   Ctrl+F  search categories      Ctrl+Z  undo last edit
#   Ctrl+S  apply & close          Esc     close suggestions / cancel
#
# MODIFIES THE MODEL - only the view templates you edit (after Apply).
# Revit versions: 2023, 2024, 2025, 2026, 2027 (pyRevit, IronPython engine).
#   - Element ids are read through element_id_value(): ElementId.IntegerValue
#     was removed in Revit 2026 (ElementId.Value exists from 2024).
#   - Smart suggestions identify categories by BuiltInCategory, so they work
#     in every Revit language; only the name keywords are English.
# =============================================================================

import datetime
import re

from Autodesk.Revit import DB
from Autodesk.Revit.UI import PreviewControl
from pyrevit import forms, revit, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
clr.AddReference("System.Windows.Forms")
clr.AddReference("System.Drawing")
import System
from System.Windows import (
    FontWeights, GridLength, GridUnitType, HorizontalAlignment, TextTrimming,
    TextWrapping, Thickness, VerticalAlignment, Visibility, CornerRadius,
)
from System.Windows.Controls import (
    Border, Button, CheckBox, ColumnDefinition, ComboBoxItem, ContextMenu,
    Grid, ListBoxItem, MenuItem, StackPanel, TextBlock,
)
from System.Windows.Controls.Primitives import PlacementMode
from System.Windows.Documents import Run
from System.Windows.Input import Key, Keyboard, ModifierKeys
from System.Windows.Media import BrushConverter, Color as WpfColor
from System.Windows.Media import SolidColorBrush
from System.Windows.Shapes import Ellipse


doc = revit.doc
uidoc = revit.uidoc

TITLE = "View Template Editor Pro"
MAX_SUGGESTIONS = 8          # rows in the auto-suggest popup


# =============================================================================
# Small helpers
# =============================================================================
def element_id_value(element_id):
    """ElementId -> integer on every Revit version (2023 - 2027)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


_BRUSH_CONVERTER = BrushConverter()
_BRUSHES = {}


def brush(hex_colour):
    if hex_colour not in _BRUSHES:
        _BRUSHES[hex_colour] = _BRUSH_CONVERTER.ConvertFromString(hex_colour)
    return _BRUSHES[hex_colour]


def revit_colour_brush(colour):
    return SolidColorBrush(WpfColor.FromRgb(colour.Red, colour.Green,
                                            colour.Blue))


def colour_is_valid(colour):
    try:
        return colour is not None and colour.IsValid
    except Exception:
        return False


def invalid_pen():
    return getattr(DB.OverrideGraphicSettings, "InvalidPenNumber", -1)


def safe(getter, default=None):
    try:
        return getter()
    except Exception:
        return default


def pretty_view_type(view_type):
    text = str(view_type)
    special = {"ThreeD": "3D View", "DrawingSheet": "Sheet",
               "EngineeringPlan": "Structural Plan"}
    if text in special:
        return special[text]
    return re.sub(r"(?<!^)(?=[A-Z])", " ", text)


def now_text():
    return datetime.datetime.now().strftime("%H:%M:%S")


# =============================================================================
# Fuzzy matching used by the auto-suggest boxes
# =============================================================================
_WORD_SPLIT = re.compile(r"[\s\-_/()\.,]+")


def match_score(query, text):
    """(score, matched character positions) or None. Lower score = better.
    0 exact, 1 prefix, 2 word start, 3 initials, 4 substring,
    5+ letters in order (the more spread out, the worse)."""
    q = query.lower().strip()
    t = text.lower()
    if not q:
        return (9, [])
    if t == q:
        return (0, list(range(len(t))))
    if t.startswith(q):
        return (1, list(range(len(q))))
    # word start
    position = 0
    for word in _WORD_SPLIT.split(t):
        index = t.find(word, position)
        if word and word.startswith(q):
            return (2, list(range(index, index + len(q))))
        if index >= 0:
            position = index + len(word)
    # initials ("ef" -> Electrical Fixtures)
    starts = [0] + [m.end() for m in _WORD_SPLIT.finditer(t) if m.end() < len(t)]
    initials = "".join(t[i] for i in starts)
    if len(q) > 1 and initials.startswith(q.replace(" ", "")):
        return (3, starts[:len(q)])
    index = t.find(q)
    if index >= 0:
        return (4, list(range(index, index + len(q))))
    # letters in order
    positions = []
    start = 0
    for char in q.replace(" ", ""):
        found = t.find(char, start)
        if found < 0:
            return None
        positions.append(found)
        start = found + 1
    spread = positions[-1] - positions[0] - len(positions) + 1
    return (5 + spread / 10.0, positions)


def highlighted_text_block(text, positions, size=12):
    """TextBlock with the matched letters in bold blue."""
    block = TextBlock()
    block.FontSize = size
    marks = set(positions)
    chunk = ""
    bold = False
    for index, char in enumerate(text):
        is_mark = index in marks
        if is_mark != bold and chunk:
            block.Inlines.Add(_run(chunk, bold))
            chunk = ""
        bold = is_mark
        chunk += char
    if chunk:
        block.Inlines.Add(_run(chunk, bold))
    return block


def _run(text, bold):
    run = Run(text)
    if bold:
        run.FontWeight = FontWeights.Bold
        run.Foreground = brush("#1D4ED8")
    return run


# =============================================================================
# Smart suggestion rules
# =============================================================================
DISCIPLINE_KEYWORDS = [
    ("Electrical", ["electrical", "elec", "power", "small power", "lighting",
                    "light", "cable", "cable tray", "containment", "conduit",
                    "fire alarm", "data", "comms", "security", "lv"]),
    ("Mechanical", ["mechanical", "mech", "hvac", "duct", "ductwork",
                    "ventilation", "heating", "cooling", "air"]),
    ("Plumbing", ["plumbing", "plumb", "drainage", "sanitary", "water",
                  "pipe", "piping", "sprinkler", "phe"]),
    ("Structural", ["structural", "structure", "struct", "framing",
                    "foundation", "foundations", "rebar", "steel",
                    "concrete"]),
    ("Coordination", ["coordination", "coord", "clash", "combined",
                      "federated", "mep", "services"]),
    ("Architectural", ["architectural", "arch", "general arrangement", "ga",
                       "furniture", "finishes", "layout", "room"]),
]
DISCIPLINE_CODES = {
    "Architectural": "AR", "Structural": "ST", "Mechanical": "ME",
    "Electrical": "EL", "Plumbing": "PL", "Coordination": "CO",
}
CODE_TO_DISCIPLINE = dict((code, name)
                          for name, code in DISCIPLINE_CODES.items())

# BuiltInCategory names: language independent.
FOCUS_CATEGORIES = {
    "Electrical": ["OST_ElectricalEquipment", "OST_ElectricalFixtures",
                   "OST_LightingFixtures", "OST_LightingDevices",
                   "OST_CableTray", "OST_CableTrayFitting", "OST_Conduit",
                   "OST_ConduitFitting", "OST_CommunicationDevices",
                   "OST_DataDevices", "OST_FireAlarmDevices",
                   "OST_SecurityDevices", "OST_Wire"],
    "Mechanical": ["OST_DuctCurves", "OST_DuctFitting", "OST_DuctAccessory",
                   "OST_DuctTerminal", "OST_MechanicalEquipment",
                   "OST_FlexDuctCurves", "OST_DuctInsulations"],
    "Plumbing": ["OST_PipeCurves", "OST_PipeFitting", "OST_PipeAccessory",
                 "OST_PlumbingFixtures", "OST_Sprinklers",
                 "OST_FlexPipeCurves", "OST_PipeInsulations"],
    "Structural": ["OST_StructuralFraming", "OST_StructuralColumns",
                   "OST_StructuralFoundation", "OST_Rebar", "OST_Floors",
                   "OST_Walls"],
    "Architectural": ["OST_Walls", "OST_Doors", "OST_Windows", "OST_Rooms",
                      "OST_Furniture", "OST_Casework", "OST_Stairs"],
    "Coordination": ["OST_DuctCurves", "OST_PipeCurves", "OST_CableTray",
                     "OST_Conduit", "OST_StructuralFraming",
                     "OST_MechanicalEquipment", "OST_ElectricalEquipment"],
}
BACKGROUND_CATEGORIES = [
    "OST_Walls", "OST_Doors", "OST_Windows", "OST_Floors", "OST_Ceilings",
    "OST_Stairs", "OST_StairsRailing", "OST_Furniture", "OST_Casework",
    "OST_Columns", "OST_CurtainWallPanels", "OST_CurtainWallMullions",
    "OST_GenericModel", "OST_Roofs",
]
NON_STRUCTURAL = [
    "OST_Furniture", "OST_FurnitureSystems", "OST_PlumbingFixtures",
    "OST_ElectricalFixtures", "OST_LightingFixtures", "OST_Casework",
    "OST_SpecialityEquipment",
]
MEP = ("Electrical", "Mechanical", "Plumbing")

PRESENTATION_WORDS = ["presentation", "present", "render", "rendered",
                      "client", "marketing", "visual"]
WORKING_WORDS = ["working", "wip", "draft", "sketch", "design"]
DETAIL_WORDS = ["detail", "details", "enlarged", "typical", "callout"]
SITE_WORDS = ["site", "location", "key plan", "keyplan", "block"]

SCALES = [1, 2, 5, 10, 20, 25, 50, 75, 100, 200, 250, 500, 1000, 1250, 2500]

DISPLAY_STYLES = [
    ("Wireframe", "Wireframe"), ("HLR", "Hidden Line"),
    ("Shading", "Shaded"), ("ShadingWithEdges", "Shaded + Edges"),
    ("Rendering", "Consistent Colors"), ("Realistic", "Realistic"),
    ("RealisticWithEdges", "Realistic + Edges"),
    ("FlatColors", "Flat Colors"),
]

PALETTE = [
    "#000000", "#404040", "#808080", "#C0C0C0", "#FFFFFF", "#8B4513",
    "#FF0000", "#FF6A00", "#FFC800", "#9ACD32", "#00A000", "#008080",
    "#00AAFF", "#0050FF", "#4B0082", "#8000FF", "#FF00C8", "#FF8FA3",
]


def has_word(text, word):
    pattern = r"(^|[^a-z0-9])" + re.escape(word) + r"($|[^a-z0-9])"
    return re.search(pattern, text) is not None


def detect_discipline(name):
    """Discipline name suggested by a template name, or None."""
    match = re.match(r"^\s*([A-Za-z]{2})\s*[-_ ]", name)
    if match and match.group(1).upper() in CODE_TO_DISCIPLINE:
        return CODE_TO_DISCIPLINE[match.group(1).upper()]
    lower = name.lower()
    best, best_hits = None, 0
    for discipline, words in DISCIPLINE_KEYWORDS:
        hits = sum(1 for word in words if has_word(lower, word))
        if hits > best_hits:
            best, best_hits = discipline, hits
    return best


def any_word(text, words):
    return any(has_word(text, word) for word in words)


# =============================================================================
# Model data
# =============================================================================
class CategoryInfo(object):
    def __init__(self, category):
        self.id = category.Id
        self.key = element_id_value(category.Id)
        self.name = category.Name
        self.is_model = category.CategoryType == DB.CategoryType.Model
        self.kind = "Model" if self.is_model else "Annotation"


def collect_categories():
    result = []
    for category in doc.Settings.Categories:
        try:
            if category.CategoryType not in (DB.CategoryType.Model,
                                             DB.CategoryType.Annotation):
                continue
            if not getattr(category, "IsVisibleInUI", True):
                continue
            if category.Name.lower().endswith((".dwg", ".dxf", ".dgn")):
                continue
            result.append(CategoryInfo(category))
        except Exception:
            continue
    result.sort(key=lambda info: (not info.is_model, info.name.lower()))
    return result


def collect_views():
    templates, views_by_type, usage = [], {}, {}
    for view in DB.FilteredElementCollector(doc).OfClass(DB.View):
        try:
            if view.IsTemplate:
                templates.append(view)
                continue
            if isinstance(view, DB.ViewSheet) or not view.CanBePrinted:
                continue
            views_by_type.setdefault(str(view.ViewType), []).append(view)
            template_key = element_id_value(view.ViewTemplateId)
            if template_key > 0:
                usage[template_key] = usage.get(template_key, 0) + 1
        except Exception:
            continue
    templates.sort(key=lambda v: (pretty_view_type(v.ViewType), v.Name))
    for views in views_by_type.values():
        views.sort(key=lambda v: v.Name)
    return templates, views_by_type, usage


def builtin_key(bic_name):
    bic = getattr(DB.BuiltInCategory, bic_name, None)
    return None if bic is None else int(bic)


# =============================================================================
# Transactions: one group for the whole session, one transaction per edit
# =============================================================================
class WarningSwallower(DB.IFailuresPreprocessor):
    def PreprocessFailures(self, accessor):
        for failure in accessor.GetFailureMessages():
            if failure.GetSeverity() == DB.FailureSeverity.Warning:
                accessor.DeleteWarning(failure)
        return DB.FailureProcessingResult.Continue


class EditSession(object):
    def __init__(self, document):
        self.doc = document
        self.group = DB.TransactionGroup(document, TITLE)
        self.group.Start()
        self.history = []
        self.preview_originals = {}     # view key -> (view, template id)
        self.closed = False

    def run(self, name, action):
        transaction = DB.Transaction(self.doc, name)
        options = transaction.GetFailureHandlingOptions()
        options.SetFailuresPreprocessor(WarningSwallower())
        transaction.SetFailureHandlingOptions(options)
        transaction.Start()
        try:
            action()
            status = transaction.Commit()
        except Exception:
            if transaction.GetStatus() == DB.TransactionStatus.Started:
                transaction.RollBack()
            raise
        if status != DB.TransactionStatus.Committed:
            raise Exception("Revit did not accept the change.")

    def edit(self, label, template, action, undo):
        self.run(label, action)
        entry = {"label": label, "undo": undo, "time": now_text(),
                 "template_key": element_id_value(template.Id),
                 "template_name": template.Name}
        self.history.append(entry)
        return entry

    def undo_last(self):
        entry = self.history.pop()
        try:
            self.run("Undo " + entry["label"], entry["undo"])
        except Exception:
            self.history.append(entry)
            raise
        return entry

    # --- preview view borrows the template -------------------------------
    def attach_preview(self, view, template):
        key = element_id_value(view.Id)
        if key not in self.preview_originals:
            self.preview_originals[key] = (view, view.ViewTemplateId)

        def action():
            view.ViewTemplateId = template.Id
        self.run("Preview template", action)

    def detach_preview(self, view):
        key = element_id_value(view.Id)
        if key not in self.preview_originals:
            return
        original = self.preview_originals[key][1]
        if element_id_value(view.ViewTemplateId) == element_id_value(original):
            return

        def action():
            view.ViewTemplateId = original
        self.run("Restore preview view", action)

    def finish(self, keep):
        if self.closed:
            return
        self.closed = True
        if not keep:
            self.group.RollBack()
            return
        for view, original in self.preview_originals.values():
            try:
                if (element_id_value(view.ViewTemplateId)
                        != element_id_value(original)):
                    def action(v=view, o=original):
                        v.ViewTemplateId = o
                    self.run("Restore preview view", action)
            except Exception:
                pass
        self.group.Assimilate()


# =============================================================================
# One row of the Visibility / Graphics table
# =============================================================================
COLUMN_WIDTHS = [44, None, 84, 66, 58, 56, 34]


def add_columns(grid):
    for width in COLUMN_WIDTHS:
        column = ColumnDefinition()
        if width is None:
            column.Width = GridLength(1, GridUnitType.Star)
        else:
            column.Width = GridLength(width)
        grid.ColumnDefinitions.Add(column)


def place(grid, element, column):
    Grid.SetColumn(element, column)
    grid.Children.Add(element)


class CategoryRow(object):
    def __init__(self, editor, info):
        self.editor = editor
        self.info = info
        self.score = None
        self.overridden = False
        self.hidden = False

        self.border = Border()
        self.border.Padding = Thickness(4, 3, 4, 3)
        self.border.Margin = Thickness(0, 0, 0, 1)
        self.border.CornerRadius = CornerRadius(4)
        self.border.BorderThickness = Thickness(3, 0, 0, 0)
        self.border.BorderBrush = brush("#00000000")
        self.border.Background = brush("#00FFFFFF")
        self.border.MouseEnter += self.on_enter
        self.border.MouseLeave += self.on_leave

        grid = Grid()
        add_columns(grid)

        self.cb_visible = CheckBox()
        self.cb_visible.HorizontalAlignment = HorizontalAlignment.Center
        self.cb_visible.VerticalAlignment = VerticalAlignment.Center
        self.cb_visible.ToolTip = "Visible in views using this template"
        self.cb_visible.Click += self.on_visible
        place(grid, self.cb_visible, 0)

        self.tb_name = TextBlock()
        self.tb_name.Text = info.name
        self.tb_name.VerticalAlignment = VerticalAlignment.Center
        self.tb_name.TextTrimming = TextTrimming.CharacterEllipsis
        place(grid, self.tb_name, 1)

        self.tb_kind = TextBlock()
        self.tb_kind.Text = info.kind
        self.tb_kind.FontSize = 11
        self.tb_kind.Foreground = brush("#94A3B8")
        self.tb_kind.VerticalAlignment = VerticalAlignment.Center
        place(grid, self.tb_kind, 2)

        self.cb_halftone = CheckBox()
        self.cb_halftone.HorizontalAlignment = HorizontalAlignment.Center
        self.cb_halftone.VerticalAlignment = VerticalAlignment.Center
        self.cb_halftone.ToolTip = "Halftone"
        self.cb_halftone.Click += self.on_halftone
        place(grid, self.cb_halftone, 3)

        self.swatch = Border()
        self.swatch.Width = 30
        self.swatch.Height = 14
        self.swatch.CornerRadius = CornerRadius(3)
        self.swatch.BorderThickness = Thickness(1)
        self.swatch.BorderBrush = brush("#94A3B8")
        self.btn_colour = Button()
        self.btn_colour.Content = self.swatch
        self.btn_colour.Padding = Thickness(4, 2, 4, 2)
        self.btn_colour.HorizontalAlignment = HorizontalAlignment.Center
        self.btn_colour.ToolTip = ("Projection line colour - click to pick, "
                                   "right-click to clear")
        self.btn_colour.Click += self.on_colour
        self.btn_colour.MouseRightButtonUp += self.on_colour_clear
        place(grid, self.btn_colour, 4)

        self.btn_weight = Button()
        self.btn_weight.Padding = Thickness(4, 1, 4, 1)
        self.btn_weight.MinWidth = 40
        self.btn_weight.HorizontalAlignment = HorizontalAlignment.Center
        self.btn_weight.ToolTip = "Projection line weight"
        self.btn_weight.Click += self.on_weight
        place(grid, self.btn_weight, 5)

        self.btn_reset = Button()
        self.btn_reset.Content = u"↺"
        self.btn_reset.Padding = Thickness(4, 0, 4, 1)
        self.btn_reset.HorizontalAlignment = HorizontalAlignment.Center
        self.btn_reset.ToolTip = "Clear all graphic overrides of this category"
        self.btn_reset.Click += self.on_reset
        place(grid, self.btn_reset, 6)

        self.border.Child = grid

    # --- state -------------------------------------------------------------
    def update(self, view, changed):
        cid = self.info.id
        can_hide = safe(lambda: view.CanCategoryBeHidden(cid), False)
        self.hidden = safe(lambda: view.GetCategoryHidden(cid), False)
        ogs = safe(lambda: view.GetCategoryOverrides(cid))
        self.cb_visible.IsEnabled = can_hide
        self.cb_visible.IsChecked = not self.hidden
        editable = ogs is not None and can_hide
        for control in (self.cb_halftone, self.btn_colour, self.btn_weight,
                        self.btn_reset):
            control.IsEnabled = editable
        halftone = bool(ogs and ogs.Halftone)
        colour = ogs.ProjectionLineColor if ogs else None
        weight = ogs.ProjectionLineWeight if ogs else invalid_pen()
        self.cb_halftone.IsChecked = halftone
        if colour_is_valid(colour):
            self.swatch.Background = revit_colour_brush(colour)
        else:
            self.swatch.Background = brush("#00FFFFFF")
        self.btn_weight.Content = (u"—" if weight == invalid_pen()
                                   else str(weight))
        self.overridden = (halftone or colour_is_valid(colour)
                           or weight != invalid_pen())
        self.border.BorderBrush = brush("#3B82F6" if self.overridden
                                        else "#00000000")
        self.tb_name.Opacity = 0.55 if self.hidden else 1.0
        self.tb_name.FontWeight = (FontWeights.SemiBold if changed
                                   else FontWeights.Normal)
        self.tb_name.Foreground = brush("#1D4ED8" if changed else "#1F2937")

    def set_highlight(self, on):
        self.border.Background = brush("#DBEAFE" if on else "#00FFFFFF")

    # --- events ------------------------------------------------------------
    def on_enter(self, sender, args):
        if self.editor.highlight_row is not self:
            self.border.Background = brush("#F1F5F9")

    def on_leave(self, sender, args):
        self.set_highlight(self.editor.highlight_row is self)

    def on_visible(self, sender, args):
        visible = self.cb_visible.IsChecked == True
        self.editor.edit_categories(
            "{} {}".format("Show" if visible else "Hide", self.info.name),
            [self], hidden=not visible)

    def on_halftone(self, sender, args):
        on = self.cb_halftone.IsChecked == True
        self.editor.edit_categories(
            "Halftone {} {}".format("on" if on else "off", self.info.name),
            [self], halftone=on)

    def on_colour(self, sender, args):
        self.editor.open_palette(self)

    def on_colour_clear(self, sender, args):
        args.Handled = True
        self.editor.edit_categories("Clear colour of " + self.info.name,
                                    [self], colour=None)

    def on_weight(self, sender, args):
        menu = ContextMenu()
        for weight in [None] + list(range(1, 17)):
            item = MenuItem()
            item.Header = "By category" if weight is None else str(weight)
            item.Tag = weight
            item.Click += self.on_weight_pick
            menu.Items.Add(item)
        menu.PlacementTarget = self.btn_weight
        menu.Placement = PlacementMode.Bottom
        menu.MaxHeight = 360
        menu.IsOpen = True

    def on_weight_pick(self, sender, args):
        weight = sender.Tag
        self.editor.edit_categories(
            "Line weight {} on {}".format(weight or "by category",
                                          self.info.name),
            [self], weight=invalid_pen() if weight is None else weight)

    def on_reset(self, sender, args):
        self.editor.edit_categories("Clear overrides of " + self.info.name,
                                    [self], reset=True)


# =============================================================================
# Window
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="View Template Editor Pro" Width="1440" Height="880"
        MinWidth="1100" MinHeight="640"
        WindowStartupLocation="CenterScreen" Background="#EEF1F6"
        FontFamily="Segoe UI" FontSize="12" Foreground="#1F2937"
        UseLayoutRounding="True"
        PreviewKeyDown="on_window_key" Closing="on_closing">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="12"/>
    </Style>
    <Style x:Key="Heading" TargetType="TextBlock">
      <Setter Property="FontSize" Value="14"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Foreground" Value="#0F172A"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style x:Key="Label" TargetType="TextBlock">
      <Setter Property="Foreground" Value="#475569"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
      <Setter Property="Margin" Value="0,0,10,0"/>
    </Style>
    <Style x:Key="Caption" TargetType="TextBlock">
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Padding" Value="6,4"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="26"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style TargetType="Button">
      <Setter Property="Background" Value="#F1F5F9"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="Foreground" Value="#1F2937"/>
      <Setter Property="Padding" Value="12,5"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="{TemplateBinding Background}"
                    BorderBrush="{TemplateBinding BorderBrush}"
                    BorderThickness="1" CornerRadius="6"
                    Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Opacity" Value="0.8"/>
              </Trigger>
              <Trigger Property="IsPressed" Value="True">
                <Setter TargetName="bd" Property="Opacity" Value="0.6"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Opacity" Value="0.35"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Primary" TargetType="Button"
           BasedOn="{StaticResource {x:Type Button}}">
      <Setter Property="Background" Value="#2563EB"/>
      <Setter Property="BorderBrush" Value="#2563EB"/>
      <Setter Property="Foreground" Value="White"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
    </Style>
    <Style x:Key="Ghost" TargetType="Button"
           BasedOn="{StaticResource {x:Type Button}}">
      <Setter Property="Background" Value="Transparent"/>
      <Setter Property="BorderBrush" Value="Transparent"/>
      <Setter Property="Foreground" Value="#2563EB"/>
      <Setter Property="Padding" Value="6,3"/>
    </Style>
    <Style TargetType="ListBoxItem">
      <Setter Property="Padding" Value="8,5"/>
      <Setter Property="Margin" Value="0,1"/>
    </Style>
  </Window.Resources>

  <Grid Margin="14">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <!-- ============ header ============ -->
    <Grid Grid.Row="0" Margin="2,0,2,12">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <StackPanel>
        <TextBlock Text="View Template Editor" FontSize="20"
                   FontWeight="SemiBold" Foreground="#0F172A"/>
        <TextBlock Style="{StaticResource Caption}" Margin="0,2,0,0"
                   Text="Edit on the left, watch the live preview on the right. Nothing is kept until you press Apply."/>
      </StackPanel>
      <Border Grid.Column="1" Background="#DBEAFE" CornerRadius="16"
              Padding="12,6" VerticalAlignment="Center">
        <CheckBox x:Name="cb_autosuggest" IsChecked="True"
                  VerticalContentAlignment="Center"
                  Click="on_autosuggest_click"
                  ToolTip="Complete category names while typing and propose settings that match the template name">
          <TextBlock Text="Auto-suggest" FontWeight="SemiBold"
                     Foreground="#1D4ED8"/>
        </CheckBox>
      </Border>
    </Grid>

    <!-- ============ main 3 panels ============ -->
    <Grid Grid.Row="1">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="260" MinWidth="200"/>
        <ColumnDefinition Width="10"/>
        <ColumnDefinition Width="1.15*" MinWidth="460"/>
        <ColumnDefinition Width="10"/>
        <ColumnDefinition Width="*" MinWidth="320"/>
      </Grid.ColumnDefinitions>

      <!-- templates -->
      <Border Style="{StaticResource Card}" Grid.Column="0">
        <Grid>
          <Grid.RowDefinitions>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="*"/>
          </Grid.RowDefinitions>
          <DockPanel Margin="0,0,0,8">
            <TextBlock x:Name="lbl_template_count" DockPanel.Dock="Right"
                       Style="{StaticResource Caption}"/>
            <TextBlock Text="View templates" Style="{StaticResource Heading}"/>
          </DockPanel>
          <Grid Grid.Row="1" Margin="0,0,0,8">
            <TextBox x:Name="tb_template_search"
                     TextChanged="on_template_search_changed"/>
            <TextBlock x:Name="ph_template_search" Text="Search templates..."
                       Foreground="#94A3B8" Margin="9,0,0,0"
                       VerticalAlignment="Center" IsHitTestVisible="False"/>
          </Grid>
          <ListBox x:Name="lb_templates" Grid.Row="2" BorderThickness="0"
                   ScrollViewer.HorizontalScrollBarVisibility="Disabled"
                   SelectionChanged="on_template_selected"/>
        </Grid>
      </Border>

      <GridSplitter Grid.Column="1" Width="10" HorizontalAlignment="Stretch"
                    Background="Transparent"/>

      <!-- editor -->
      <Grid Grid.Column="2">
        <Grid.RowDefinitions>
          <RowDefinition Height="Auto"/>
          <RowDefinition Height="Auto"/>
          <RowDefinition Height="*"/>
        </Grid.RowDefinitions>

        <!-- general -->
        <Border Style="{StaticResource Card}" Margin="0,0,0,10">
          <StackPanel>
            <DockPanel Margin="0,0,0,10">
              <Border DockPanel.Dock="Right" Background="#F1F5F9"
                      CornerRadius="10" Padding="8,2">
                <TextBlock x:Name="lbl_view_type" FontSize="11"
                           Foreground="#475569"/>
              </Border>
              <TextBlock Text="General" Style="{StaticResource Heading}"/>
            </DockPanel>
            <Grid>
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="Auto"/>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="16"/>
                <ColumnDefinition Width="Auto"/>
                <ColumnDefinition Width="*"/>
              </Grid.ColumnDefinitions>
              <Grid.RowDefinitions>
                <RowDefinition Height="Auto"/>
                <RowDefinition Height="8"/>
                <RowDefinition Height="Auto"/>
                <RowDefinition Height="8"/>
                <RowDefinition Height="Auto"/>
              </Grid.RowDefinitions>
              <TextBlock Text="Name" Style="{StaticResource Label}"/>
              <TextBox x:Name="tb_name" Grid.Column="1" Grid.ColumnSpan="4"
                       KeyDown="on_name_key" LostFocus="on_name_lost_focus"
                       TextChanged="on_name_changed"
                       ToolTip="Press Enter to rename"/>
              <TextBlock Grid.Row="2" Text="Discipline"
                         Style="{StaticResource Label}"/>
              <ComboBox x:Name="cb_discipline" Grid.Row="2" Grid.Column="1"
                        SelectionChanged="on_discipline_changed"/>
              <TextBlock Grid.Row="2" Grid.Column="3" Text="Detail level"
                         Style="{StaticResource Label}"/>
              <ComboBox x:Name="cb_detail" Grid.Row="2" Grid.Column="4"
                        SelectionChanged="on_detail_changed"/>
              <TextBlock Grid.Row="4" Text="Scale"
                         Style="{StaticResource Label}"/>
              <ComboBox x:Name="cb_scale" Grid.Row="4" Grid.Column="1"
                        IsEditable="True"
                        SelectionChanged="on_scale_changed"
                        PreviewKeyDown="on_scale_key"
                        ToolTip="Pick, or type e.g. 1:75 and press Enter"/>
              <TextBlock Grid.Row="4" Grid.Column="3" Text="Visual style"
                         Style="{StaticResource Label}"/>
              <ComboBox x:Name="cb_style" Grid.Row="4" Grid.Column="4"
                        SelectionChanged="on_style_changed"/>
            </Grid>
          </StackPanel>
        </Border>

        <!-- smart suggestions -->
        <Border Grid.Row="1" Style="{StaticResource Card}" Margin="0,0,0,10"
                Background="#F8FAFF" BorderBrush="#BFDBFE">
          <StackPanel>
            <DockPanel Margin="0,0,0,6">
              <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
                <Button x:Name="btn_apply_all" Content="Apply all"
                        Style="{StaticResource Ghost}"
                        Click="on_apply_all_suggestions"/>
                <Button Content="Refresh" Style="{StaticResource Ghost}"
                        Click="on_refresh_suggestions"/>
              </StackPanel>
              <TextBlock x:Name="lbl_suggestions" Text="Smart suggestions"
                         Style="{StaticResource Heading}"/>
            </DockPanel>
            <ScrollViewer MaxHeight="150" VerticalScrollBarVisibility="Auto">
              <StackPanel x:Name="sp_suggestions"/>
            </ScrollViewer>
          </StackPanel>
        </Border>

        <!-- visibility / graphics -->
        <Border Grid.Row="2" Style="{StaticResource Card}">
          <Grid>
            <Grid.RowDefinitions>
              <RowDefinition Height="Auto"/>
              <RowDefinition Height="Auto"/>
              <RowDefinition Height="Auto"/>
              <RowDefinition Height="Auto"/>
              <RowDefinition Height="*"/>
            </Grid.RowDefinitions>
            <DockPanel Margin="0,0,0,8">
              <TextBlock x:Name="lbl_cat_count" DockPanel.Dock="Right"
                         Style="{StaticResource Caption}"/>
              <TextBlock Text="Visibility / Graphics"
                         Style="{StaticResource Heading}"/>
            </DockPanel>
            <Grid Grid.Row="1" Margin="0,0,0,8">
              <Grid.ColumnDefinitions>
                <ColumnDefinition Width="*"/>
                <ColumnDefinition Width="8"/>
                <ColumnDefinition Width="150"/>
              </Grid.ColumnDefinitions>
              <TextBox x:Name="tb_cat_search"
                       TextChanged="on_cat_search_changed"
                       PreviewKeyDown="on_cat_search_key"
                       GotKeyboardFocus="on_cat_search_focus"/>
              <TextBlock x:Name="ph_cat_search"
                         Text="Search categories - suggestions appear as you type  (Ctrl+F)"
                         Foreground="#94A3B8" Margin="9,0,0,0"
                         VerticalAlignment="Center" IsHitTestVisible="False"/>
              <ComboBox x:Name="cb_cat_filter" Grid.Column="2"
                        SelectionChanged="on_cat_filter_changed"/>
            </Grid>
            <StackPanel Grid.Row="2" Orientation="Horizontal"
                        Margin="0,0,0,8">
              <TextBlock x:Name="lbl_bulk" Style="{StaticResource Caption}"
                         Margin="0,0,8,0"/>
              <Button Content="Show" Click="on_bulk_show" Margin="0,0,4,0"
                      Padding="10,3"/>
              <Button Content="Hide" Click="on_bulk_hide" Margin="0,0,4,0"
                      Padding="10,3"/>
              <Button Content="Halftone" Click="on_bulk_halftone"
                      Margin="0,0,4,0" Padding="10,3"/>
              <Button Content="Clear overrides" Click="on_bulk_clear"
                      Padding="10,3"/>
            </StackPanel>
            <Border Grid.Row="3" Background="#F8FAFC" CornerRadius="6"
                    Padding="7,5,4,5" Margin="0,0,16,4">
              <Grid x:Name="grid_header"/>
            </Border>
            <ScrollViewer x:Name="sv_categories" Grid.Row="4"
                          VerticalScrollBarVisibility="Auto">
              <StackPanel x:Name="sp_categories"/>
            </ScrollViewer>
          </Grid>
        </Border>
      </Grid>

      <GridSplitter Grid.Column="3" Width="10" HorizontalAlignment="Stretch"
                    Background="Transparent"/>

      <!-- live preview -->
      <Border Grid.Column="4" Style="{StaticResource Card}">
        <Grid>
          <Grid.RowDefinitions>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="*"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="140"/>
          </Grid.RowDefinitions>
          <DockPanel Margin="0,0,0,8">
            <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
              <Button Content="Fit" Style="{StaticResource Ghost}"
                      Click="on_fit" ToolTip="Zoom the preview to fit"/>
              <Button Content="Refresh" Style="{StaticResource Ghost}"
                      Click="on_refresh_preview"/>
            </StackPanel>
            <Ellipse x:Name="dot_live" Width="9" Height="9"
                     Fill="#22C55E" Margin="0,0,7,0"
                     VerticalAlignment="Center"/>
            <TextBlock Text="Live preview" Style="{StaticResource Heading}"/>
          </DockPanel>
          <Grid Grid.Row="1" Margin="0,0,0,8">
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="*"/>
              <ColumnDefinition Width="10"/>
              <ColumnDefinition Width="Auto"/>
            </Grid.ColumnDefinitions>
            <ComboBox x:Name="cb_preview_view"
                      SelectionChanged="on_preview_view_changed"
                      ToolTip="View shown in the preview (same view type as the template)"/>
            <CheckBox x:Name="cb_template_on" Grid.Column="2"
                      IsChecked="True" VerticalAlignment="Center"
                      Content="Template on" Click="on_template_on_click"
                      ToolTip="Untick to compare with the view as it was (before / after)"/>
          </Grid>
          <Border x:Name="preview_host" Grid.Row="2" Background="#F8FAFC"
                  BorderBrush="#E2E8F0" BorderThickness="1"
                  CornerRadius="6" ClipToBounds="True"/>
          <DockPanel Grid.Row="3" Margin="0,10,0,6">
            <TextBlock x:Name="lbl_changes" DockPanel.Dock="Right"
                       Style="{StaticResource Caption}"/>
            <TextBlock Text="Change log" Style="{StaticResource Heading}"
                       FontSize="13"/>
          </DockPanel>
          <ListBox x:Name="lb_log" Grid.Row="4" BorderThickness="1"
                   BorderBrush="#E2E8F0" FontSize="11"/>
        </Grid>
      </Border>
    </Grid>

    <!-- ============ footer ============ -->
    <Grid Grid.Row="2" Margin="2,12,0,0">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <TextBlock x:Name="tb_status" VerticalAlignment="Center"
                 TextTrimming="CharacterEllipsis" Foreground="#475569"/>
      <StackPanel Grid.Column="1" Orientation="Horizontal">
        <Button x:Name="btn_undo" Content="Undo  (Ctrl+Z)"
                Click="on_undo" Margin="0,0,8,0"/>
        <Button Content="Cancel" Click="on_cancel" Margin="0,0,8,0"
                MinWidth="90"/>
        <Button Content="Apply &amp; Close" Click="on_apply"
                Style="{StaticResource Primary}" MinWidth="130"/>
      </StackPanel>
    </Grid>

    <!-- ============ popups ============ -->
    <Popup x:Name="suggest_popup" StaysOpen="False"
           AllowsTransparency="True" Placement="Bottom">
      <Border Background="White" BorderBrush="#CBD5E1" BorderThickness="1"
              CornerRadius="8" Padding="4" Margin="0,4,10,10" MinWidth="340">
        <Border.Effect>
          <DropShadowEffect BlurRadius="14" ShadowDepth="2" Opacity="0.25"/>
        </Border.Effect>
        <StackPanel>
          <TextBlock x:Name="suggest_header" Style="{StaticResource Caption}"
                     Margin="8,4,8,4"/>
          <ListBox x:Name="suggest_list" BorderThickness="0" MaxHeight="280"
                   PreviewMouseLeftButtonUp="on_suggest_click"/>
          <TextBlock Style="{StaticResource Caption}" Margin="8,4,8,2"
                     FontSize="10"
                     Text="Up/Down to move - Enter or Tab to jump - Esc to close"/>
        </StackPanel>
      </Border>
    </Popup>

    <Popup x:Name="palette_popup" StaysOpen="False"
           AllowsTransparency="True" Placement="Bottom">
      <Border Background="White" BorderBrush="#CBD5E1" BorderThickness="1"
              CornerRadius="8" Padding="8" Margin="0,4,10,10">
        <Border.Effect>
          <DropShadowEffect BlurRadius="14" ShadowDepth="2" Opacity="0.25"/>
        </Border.Effect>
        <StackPanel>
          <TextBlock Text="Projection line colour"
                     Style="{StaticResource Caption}" Margin="2,0,0,6"/>
          <WrapPanel x:Name="palette_panel" Width="174"/>
          <StackPanel Orientation="Horizontal" Margin="0,8,0,0">
            <Button Content="Custom..." Click="on_palette_custom"
                    Padding="8,3" Margin="0,0,6,0"/>
            <Button Content="Clear" Click="on_palette_clear" Padding="8,3"/>
          </StackPanel>
        </StackPanel>
      </Border>
    </Popup>
  </Grid>
</Window>
"""


class Suggestion(object):
    def __init__(self, key, title, detail, action):
        self.key = key          # one suggestion per key (dedupe)
        self.title = title
        self.detail = detail
        self.action = action


class TemplateEditor(forms.WPFWindow):
    def __init__(self, templates, views_by_type, usage, categories,
                 settings):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True,
                                 handle_esc=False)
        self.templates = templates
        self.views_by_type = views_by_type
        self.usage = usage
        self.session = EditSession(doc)
        self.template = None
        self.preview_view = None
        self.preview_ctrl = None
        self.preview_views = []
        self.preview_choice = {}        # template key -> preview view key
        self.changed = {}               # template key -> set(category keys)
        self.loading = False
        self.applied = False
        self.highlight_row = None
        self.suppress_suggest = False
        self.palette_row = None
        self.suggestions = []
        self.template_items = {}        # template key -> (item, name block)

        self.cb_autosuggest.IsChecked = settings.get("autosuggest", True)
        self.suggest_popup.PlacementTarget = self.tb_cat_search
        self.build_static_controls()

        # Category rows are built ONCE; switching template only refreshes.
        self.rows = [CategoryRow(self, info) for info in categories]
        self.rows_by_key = dict((row.info.key, row) for row in self.rows)
        for row in self.rows:
            self.sp_categories.Children.Add(row.border)

        self.fill_template_list("")
        start = 0
        for index, template in enumerate(templates):
            if template.Name == settings.get("last_template"):
                start = index
        self.select_template_in_list(templates[start])
        self.update_footer()
        self.set_status("Ready - {} templates, {} categories.".format(
            len(templates), len(categories)))

    # ------------------------------------------------------------------ setup
    def build_static_controls(self):
        for name in ["Architectural", "Structural", "Mechanical",
                     "Electrical", "Plumbing", "Coordination"]:
            value = getattr(DB.ViewDiscipline, name, None)
            if value is not None:
                self.cb_discipline.Items.Add(self.combo_item(name, value))
        for name in ["Coarse", "Medium", "Fine"]:
            self.cb_detail.Items.Add(
                self.combo_item(name, getattr(DB.ViewDetailLevel, name)))
        for scale in SCALES:
            self.cb_scale.Items.Add("1:{}".format(scale))
        for enum_name, label in DISPLAY_STYLES:
            value = getattr(DB.DisplayStyle, enum_name, None)
            if value is not None:
                self.cb_style.Items.Add(self.combo_item(label, value))
        for label in ["All categories", "Model", "Annotation", "Hidden",
                      "Overridden", "Changed"]:
            self.cb_cat_filter.Items.Add(label)
        self.cb_cat_filter.SelectedIndex = 0

        add_columns(self.grid_header)
        for column, text in enumerate(["Visible", "Category", "Type",
                                       "Halftone", "Colour", "Weight", ""]):
            block = TextBlock()
            block.Text = text
            block.FontSize = 11
            block.FontWeight = FontWeights.SemiBold
            block.Foreground = brush("#64748B")
            if column != 1 and column != 2:
                block.HorizontalAlignment = HorizontalAlignment.Center
            place(self.grid_header, block, column)

        for hex_colour in PALETTE:
            swatch = Button()
            swatch.Width = 24
            swatch.Height = 24
            swatch.Margin = Thickness(2)
            swatch.Padding = Thickness(0)
            swatch.Background = brush(hex_colour)
            swatch.BorderBrush = brush("#CBD5E1")
            swatch.Tag = hex_colour
            swatch.ToolTip = hex_colour
            swatch.Click += self.on_palette_pick
            self.palette_panel.Children.Add(swatch)

    @staticmethod
    def combo_item(label, value):
        item = ComboBoxItem()
        item.Content = label
        item.Tag = value
        return item

    @staticmethod
    def select_by_tag(combo, value):
        combo.SelectedIndex = -1
        for index in range(combo.Items.Count):
            try:
                if combo.Items[index].Tag == value:
                    combo.SelectedIndex = index
                    return
            except Exception:
                pass

    # ------------------------------------------------------------ status/log
    def set_status(self, text, kind="info"):
        colours = {"info": "#475569", "ok": "#15803D", "warn": "#B45309",
                   "err": "#B91C1C"}
        self.tb_status.Text = text
        self.tb_status.Foreground = brush(colours.get(kind, "#475569"))

    def add_log(self, entry):
        block = TextBlock()
        block.TextWrapping = TextWrapping.Wrap
        time_run = Run(entry["time"] + "  ")
        time_run.Foreground = brush("#94A3B8")
        name_run = Run(entry["template_name"] + ":  ")
        name_run.FontWeight = FontWeights.SemiBold
        block.Inlines.Add(time_run)
        block.Inlines.Add(name_run)
        block.Inlines.Add(Run(entry["label"]))
        self.lb_log.Items.Insert(0, block)

    def update_footer(self):
        count = len(self.session.history)
        self.btn_undo.IsEnabled = count > 0
        templates = len(set(e["template_key"] for e in self.session.history))
        self.lbl_changes.Text = ("no changes yet" if not count else
                                 "{} change{} in {} template{}".format(
                                     count, "" if count == 1 else "s",
                                     templates, "" if templates == 1 else "s"))

    # ------------------------------------------------------- template list
    def fill_template_list(self, query):
        self.lb_templates.Items.Clear()
        self.template_items = {}
        scored = []
        for order, template in enumerate(self.templates):
            score = match_score(query, template.Name) if query else (0, [])
            if score is None:
                score = match_score(query, pretty_view_type(template.ViewType))
                if score is not None:
                    score = (score[0] + 1, [])  # no letters to mark in name
            if score is not None:
                scored.append((score[0] if query else 0, order, template,
                               score[1] if query else []))
        scored.sort(key=lambda item: (item[0], item[1]))
        for _, _, template, positions in scored:
            key = element_id_value(template.Id)
            panel = StackPanel()
            name_block = highlighted_text_block(template.Name, positions, 12)
            name_block.FontWeight = FontWeights.SemiBold
            name_block.TextTrimming = TextTrimming.CharacterEllipsis
            info_block = TextBlock()
            uses = self.usage.get(key, 0)
            info_block.Text = u"{}  ·  {} view{}".format(
                pretty_view_type(template.ViewType), uses,
                "" if uses == 1 else "s")
            info_block.FontSize = 11
            info_block.Foreground = brush("#64748B")
            panel.Children.Add(name_block)
            panel.Children.Add(info_block)
            item = ListBoxItem()
            item.Content = panel
            item.Tag = template
            self.lb_templates.Items.Add(item)
            self.template_items[key] = (item, name_block)
            if self.template is not None and key == element_id_value(
                    self.template.Id):
                self.loading = True
                item.IsSelected = True
                self.loading = False
        self.lbl_template_count.Text = "{} / {}".format(
            len(scored), len(self.templates))

    def select_template_in_list(self, template):
        key = element_id_value(template.Id)
        if key not in self.template_items:
            self.tb_template_search.Text = ""
        if key in self.template_items:
            item = self.template_items[key][0]
            item.IsSelected = True
            item.BringIntoView()
        if self.template is None or element_id_value(
                self.template.Id) != key:
            self.load_template(template)

    def on_template_search_changed(self, sender, args):
        text = self.tb_template_search.Text
        self.ph_template_search.Visibility = (Visibility.Collapsed if text
                                              else Visibility.Visible)
        self.fill_template_list(text)

    def on_template_selected(self, sender, args):
        if self.loading:
            return
        item = self.lb_templates.SelectedItem
        if item is not None and item.Tag is not None:
            self.load_template(item.Tag)

    # ---------------------------------------------------- load a template
    def load_template(self, template):
        self.commit_name()
        self.template = template
        self.lbl_view_type.Text = pretty_view_type(template.ViewType)
        self.load_general()
        self.refresh_rows()
        self.fill_preview_views()
        self.update_suggestions()

    def load_general(self):
        template = self.template
        self.loading = True
        try:
            self.tb_name.Text = template.Name
            self.select_by_tag(self.cb_discipline,
                               safe(lambda: template.Discipline))
            self.select_by_tag(self.cb_detail,
                               safe(lambda: template.DetailLevel))
            self.select_by_tag(self.cb_style,
                               safe(lambda: template.DisplayStyle))
            scale = safe(lambda: template.Scale)
            self.cb_scale.Text = "1:{}".format(scale) if scale else ""
            self.cb_scale.IsEnabled = bool(scale)
            self.cb_discipline.IsEnabled = self.cb_discipline.SelectedIndex >= 0
            self.cb_detail.IsEnabled = self.cb_detail.SelectedIndex >= 0
            self.cb_style.IsEnabled = self.cb_style.SelectedIndex >= 0
        finally:
            self.loading = False

    def changed_set(self):
        return self.changed.setdefault(element_id_value(self.template.Id),
                                       set())

    def refresh_rows(self, rows=None):
        changed = self.changed_set()
        for row in (rows or self.rows):
            row.update(self.template, row.info.key in changed)
        self.apply_filter()

    # ---------------------------------------------------------- edits
    def do_edit(self, label, action, undo):
        try:
            entry = self.session.edit(label, self.template, action, undo)
        except Exception as error:
            self.set_status(u"Could not {}: {}".format(label.lower(), error),
                            "err")
            return False
        self.add_log(entry)
        self.update_footer()
        self.set_status(u"✔ " + label, "ok")
        return True

    def set_property(self, label, prop, value):
        template = self.template
        old = safe(lambda: getattr(template, prop))
        if old == value:
            return

        def action():
            setattr(template, prop, value)

        def undo():
            setattr(template, prop, old)
        self.do_edit(label, action, undo)
        self.load_general()
        if prop == "Name":
            key = element_id_value(template.Id)
            if key in self.template_items:
                block = self.template_items[key][1]
                block.Inlines.Clear()
                block.Inlines.Add(Run(template.Name))
        self.update_suggestions()

    def edit_categories(self, label, rows, hidden=None, halftone=None,
                        colour="unset", weight=None, reset=False):
        """One undoable edit for one or many category rows."""
        template = self.template
        rows = [r for r in rows
                if safe(lambda: template.CanCategoryBeHidden(r.info.id),
                        False)]
        if not rows:
            self.set_status("Nothing to change for the shown categories.",
                            "warn")
            return
        before = [(row.info.id, template.GetCategoryHidden(row.info.id),
                   template.GetCategoryOverrides(row.info.id))
                  for row in rows]
        touches_graphics = (reset or halftone is not None
                            or colour != "unset" or weight is not None)

        def action():
            for row in rows:
                cid = row.info.id
                if hidden is not None:
                    template.SetCategoryHidden(cid, hidden)
                if not touches_graphics:
                    continue
                if reset:
                    ogs = DB.OverrideGraphicSettings()
                else:
                    ogs = DB.OverrideGraphicSettings(
                        template.GetCategoryOverrides(cid))
                if halftone is not None:
                    ogs.SetHalftone(halftone)
                if colour != "unset":
                    ogs = self.with_colour(ogs, colour)
                if weight is not None:
                    ogs.SetProjectionLineWeight(weight)
                template.SetCategoryOverrides(cid, ogs)

        def undo():
            for cid, was_hidden, was_ogs in before:
                template.SetCategoryHidden(cid, was_hidden)
                template.SetCategoryOverrides(cid, was_ogs)

        if self.do_edit(label, action, undo):
            changed = self.changed_set()
            for row in rows:
                changed.add(row.info.key)
        self.refresh_rows(rows if len(rows) < 20 else None)
        self.update_suggestions()

    @staticmethod
    def with_colour(ogs, colour):
        if colour is not None:
            ogs.SetProjectionLineColor(colour)
            return ogs
        invalid = getattr(DB.Color, "InvalidColorValue", None)
        if invalid is not None:
            ogs.SetProjectionLineColor(invalid)
            return ogs
        # Very old API: rebuild without the colour, keeping the basics.
        fresh = DB.OverrideGraphicSettings()
        fresh.SetHalftone(ogs.Halftone)
        fresh.SetProjectionLineWeight(ogs.ProjectionLineWeight)
        return fresh

    # ------------------------------------------------- general handlers
    def commit_name(self):
        if self.template is None or self.loading:
            return
        name = (self.tb_name.Text or "").strip()
        if name and name != self.template.Name:
            self.set_property(u"Rename to “{}”".format(name),
                              "Name", name)
        elif not name:
            self.load_general()

    def on_name_key(self, sender, args):
        if args.Key == Key.Enter:
            self.commit_name()
            args.Handled = True
        elif args.Key == Key.Escape:
            self.load_general()
            args.Handled = True

    def on_name_lost_focus(self, sender, args):
        self.commit_name()

    def on_name_changed(self, sender, args):
        # live suggestions while typing the name
        if not self.loading and self.cb_autosuggest.IsChecked == True:
            self.update_suggestions()

    def on_discipline_changed(self, sender, args):
        item = self.cb_discipline.SelectedItem
        if not self.loading and item is not None:
            self.set_property("Discipline " + item.Content, "Discipline",
                              item.Tag)

    def on_detail_changed(self, sender, args):
        item = self.cb_detail.SelectedItem
        if not self.loading and item is not None:
            self.set_property("Detail level " + item.Content, "DetailLevel",
                              item.Tag)

    def on_style_changed(self, sender, args):
        item = self.cb_style.SelectedItem
        if not self.loading and item is not None:
            self.set_property("Visual style " + item.Content, "DisplayStyle",
                              item.Tag)

    @staticmethod
    def parse_scale(text):
        match = re.match(r"^\s*(?:1\s*[:/]\s*)?(\d{1,5})\s*$", text or "")
        if match and int(match.group(1)) > 0:
            return int(match.group(1))
        return None

    def apply_scale_text(self, text):
        scale = self.parse_scale(text)
        if scale is None:
            self.set_status("Type a scale such as 1:50 or 100.", "warn")
            self.load_general()
            return
        self.set_property("Scale 1:{}".format(scale), "Scale", scale)

    def on_scale_changed(self, sender, args):
        if not self.loading and self.cb_scale.SelectedItem is not None:
            self.apply_scale_text(str(self.cb_scale.SelectedItem))

    def on_scale_key(self, sender, args):
        if args.Key == Key.Enter:
            self.apply_scale_text(self.cb_scale.Text)
            args.Handled = True

    # --------------------------------------------------- category filter
    def current_filter(self):
        return str(self.cb_cat_filter.SelectedItem or "All categories")

    def apply_filter(self):
        query = (self.tb_cat_search.Text or "").strip()
        mode = self.current_filter()
        changed = self.changed_set() if self.template else set()
        shown = 0
        for row in self.rows:
            visible = True
            if query and match_score(query, row.info.name) is None:
                visible = False
            elif mode == "Model" and not row.info.is_model:
                visible = False
            elif mode == "Annotation" and row.info.is_model:
                visible = False
            elif mode == "Hidden" and not row.hidden:
                visible = False
            elif mode == "Overridden" and not row.overridden:
                visible = False
            elif mode == "Changed" and row.info.key not in changed:
                visible = False
            row.border.Visibility = (Visibility.Visible if visible
                                     else Visibility.Collapsed)
            if visible:
                shown += 1
        self.lbl_cat_count.Text = "{} of {} shown".format(shown,
                                                         len(self.rows))
        self.lbl_bulk.Text = "Apply to the {} shown:".format(shown)

    def shown_rows(self):
        return [row for row in self.rows
                if row.border.Visibility == Visibility.Visible]

    def on_cat_filter_changed(self, sender, args):
        if self.template is not None:
            self.apply_filter()

    def on_bulk_show(self, sender, args):
        rows = self.shown_rows()
        self.edit_categories("Show {} categories".format(len(rows)), rows,
                             hidden=False)

    def on_bulk_hide(self, sender, args):
        rows = self.shown_rows()
        self.edit_categories("Hide {} categories".format(len(rows)), rows,
                             hidden=True)

    def on_bulk_halftone(self, sender, args):
        rows = self.shown_rows()
        self.edit_categories("Halftone {} categories".format(len(rows)),
                             rows, halftone=True)

    def on_bulk_clear(self, sender, args):
        rows = self.shown_rows()
        self.edit_categories("Clear overrides of {} categories".format(
            len(rows)), rows, reset=True)

    # ------------------------------------------- AUTO-SUGGEST (categories)
    def on_cat_search_changed(self, sender, args):
        text = self.tb_cat_search.Text or ""
        self.ph_cat_search.Visibility = (Visibility.Collapsed if text
                                         else Visibility.Visible)
        self.apply_filter()
        if self.suppress_suggest:
            return
        self.show_suggest_popup(text)

    def on_cat_search_focus(self, sender, args):
        if not self.suppress_suggest:
            self.show_suggest_popup(self.tb_cat_search.Text or "")

    def show_suggest_popup(self, text):
        if self.cb_autosuggest.IsChecked != True or self.template is None:
            self.suggest_popup.IsOpen = False
            return
        query = text.strip()
        self.suggest_list.Items.Clear()
        if query:
            matches = []
            for row in self.rows:
                score = match_score(query, row.info.name)
                if score is not None:
                    matches.append((score[0], row.info.name.lower(), row,
                                    score[1]))
            matches.sort(key=lambda m: (m[0], m[1]))
            matches = matches[:MAX_SUGGESTIONS]
            self.suggest_header.Text = "Matching categories"
        else:
            discipline = self.current_discipline_name()
            matches = []
            for bic_name in FOCUS_CATEGORIES.get(discipline, []):
                row = self.rows_by_key.get(builtin_key(bic_name))
                if row is not None:
                    matches.append((0, "", row, []))
            matches = matches[:MAX_SUGGESTIONS]
            self.suggest_header.Text = (
                "Suggested for {} templates".format(discipline)
                if discipline else "")
        if not matches:
            self.suggest_popup.IsOpen = False
            return
        for _, _, row, positions in matches:
            self.suggest_list.Items.Add(self.suggest_item(row, positions))
        self.suggest_list.SelectedIndex = 0
        self.suggest_popup.IsOpen = True

    def suggest_item(self, row, positions):
        grid = Grid()
        grid.ColumnDefinitions.Add(ColumnDefinition())
        grid.ColumnDefinitions[0].Width = GridLength(1, GridUnitType.Star)
        grid.ColumnDefinitions.Add(ColumnDefinition())
        grid.ColumnDefinitions[1].Width = GridLength(1, GridUnitType.Auto)
        name = highlighted_text_block(row.info.name, positions, 12)
        place(grid, name, 0)
        state = TextBlock()
        state.FontSize = 10
        state.Margin = Thickness(12, 0, 0, 0)
        state.VerticalAlignment = VerticalAlignment.Center
        bits = [row.info.kind, "hidden" if row.hidden else "visible"]
        if row.overridden:
            bits.append("overridden")
        state.Text = u" · ".join(bits)
        state.Foreground = brush("#B45309" if row.hidden else "#64748B")
        place(grid, state, 1)
        item = ListBoxItem()
        item.Content = grid
        item.Tag = row
        return item

    def on_cat_search_key(self, sender, args):
        popup_open = self.suggest_popup.IsOpen
        count = self.suggest_list.Items.Count
        if args.Key == Key.Down and popup_open and count:
            self.suggest_list.SelectedIndex = min(
                count - 1, self.suggest_list.SelectedIndex + 1)
            self.suggest_list.ScrollIntoView(self.suggest_list.SelectedItem)
            args.Handled = True
        elif args.Key == Key.Up and popup_open and count:
            self.suggest_list.SelectedIndex = max(
                0, self.suggest_list.SelectedIndex - 1)
            self.suggest_list.ScrollIntoView(self.suggest_list.SelectedItem)
            args.Handled = True
        elif args.Key in (Key.Enter, Key.Tab) and popup_open and count:
            self.accept_suggestion(self.suggest_list.SelectedItem)
            args.Handled = True
        elif args.Key == Key.Escape and popup_open:
            self.suggest_popup.IsOpen = False
            args.Handled = True

    def on_suggest_click(self, sender, args):
        item = self.suggest_list.SelectedItem
        if item is not None:
            self.accept_suggestion(item)

    def accept_suggestion(self, item):
        if item is None:
            return
        row = item.Tag
        self.suggest_popup.IsOpen = False
        self.suppress_suggest = True
        try:
            self.tb_cat_search.Text = row.info.name
            self.tb_cat_search.CaretIndex = len(row.info.name)
        finally:
            self.suppress_suggest = False
        if row.border.Visibility != Visibility.Visible:
            self.cb_cat_filter.SelectedIndex = 0
            self.apply_filter()
        if self.highlight_row is not None:
            self.highlight_row.set_highlight(False)
        self.highlight_row = row
        row.set_highlight(True)
        row.border.BringIntoView()
        self.set_status(u"Jumped to “{}” - {}.".format(
            row.info.name, "hidden" if row.hidden else "visible"))

    def on_autosuggest_click(self, sender, args):
        if self.cb_autosuggest.IsChecked != True:
            self.suggest_popup.IsOpen = False
        self.update_suggestions()

    # ------------------------------------------- SMART SUGGESTIONS (panel)
    def current_discipline_name(self):
        name = self.tb_name.Text or (self.template.Name if self.template
                                     else "")
        detected = detect_discipline(name)
        if detected:
            return detected
        current = safe(lambda: self.template.Discipline)
        return str(current) if current is not None else None

    def rows_for(self, bic_names):
        result = []
        for bic_name in bic_names:
            row = self.rows_by_key.get(builtin_key(bic_name))
            if row is not None:
                result.append(row)
        return result

    def compute_suggestions(self):
        template = self.template
        name = (self.tb_name.Text or template.Name).strip()
        lower = name.lower()
        view_type = str(template.ViewType)
        found = []
        keys = set()

        def add(key, title, detail, action):
            if key not in keys:
                keys.add(key)
                found.append(Suggestion(key, title, detail, action))

        # --- discipline from the name ---------------------------------
        discipline = detect_discipline(name)
        current_discipline = safe(lambda: template.Discipline)
        if discipline and current_discipline is not None:
            target = getattr(DB.ViewDiscipline, discipline, None)
            if target is not None and current_discipline != target:
                add("discipline", "Set discipline to " + discipline,
                    u"The name “{}” reads as {} work.".format(
                        name, discipline.lower()),
                    lambda t=target, d=discipline: self.set_property(
                        "Discipline " + d, "Discipline", t))

        # --- graphics for the discipline ------------------------------
        if discipline in MEP:
            hidden_focus = [r for r in self.rows_for(
                FOCUS_CATEGORIES[discipline]) if r.hidden]
            if hidden_focus:
                add("focus", "Show {} {} categories".format(
                    len(hidden_focus), discipline.lower()),
                    ", ".join(r.info.name for r in hidden_focus[:4])
                    + (u" …" if len(hidden_focus) > 4 else ""),
                    lambda rows=hidden_focus: self.edit_categories(
                        "Show {} categories".format(discipline.lower()),
                        rows, hidden=False))
            background = [r for r in self.rows_for(BACKGROUND_CATEGORIES)
                          if not r.hidden and not r.cb_halftone.IsChecked]
            if background:
                add("background", "Halftone {} architectural categories"
                    .format(len(background)),
                    "Pushes the building into the background so the "
                    "{} services stand out.".format(discipline.lower()),
                    lambda rows=background: self.edit_categories(
                        "Halftone background", rows, halftone=True))
        elif discipline == "Structural":
            clutter = [r for r in self.rows_for(NON_STRUCTURAL)
                       if not r.hidden]
            if clutter:
                add("clutter", "Hide {} non-structural categories".format(
                    len(clutter)),
                    ", ".join(r.info.name for r in clutter[:4])
                    + (u" …" if len(clutter) > 4 else ""),
                    lambda rows=clutter: self.edit_categories(
                        "Hide non-structural", rows, hidden=True))

        # --- detail level / visual style from purpose words -----------
        detail = safe(lambda: template.DetailLevel)
        style = safe(lambda: template.DisplayStyle)
        scale = safe(lambda: template.Scale)
        fine = DB.ViewDetailLevel.Fine
        medium = DB.ViewDetailLevel.Medium
        coarse = DB.ViewDetailLevel.Coarse

        def detail_suggestion(level, label, why):
            if detail is not None and detail != level:
                add("detail", "Use {} detail level".format(label), why,
                    lambda: self.set_property("Detail level " + label,
                                              "DetailLevel", level))

        def style_suggestion(enum_name, label, why):
            value = getattr(DB.DisplayStyle, enum_name, None)
            if value is not None and style is not None and style != value:
                add("style", "Use {} visual style".format(label), why,
                    lambda: self.set_property("Visual style " + label,
                                              "DisplayStyle", value))

        def scale_suggestion(value, why):
            if scale and scale != value:
                add("scale", "Set scale to 1:{}".format(value), why,
                    lambda: self.set_property("Scale 1:{}".format(value),
                                              "Scale", value))

        match = re.search(r"\b1\s*[:/]\s*(\d{1,5})\b", lower)
        if match:
            scale_suggestion(int(match.group(1)),
                             "The scale written in the name.")
        if any_word(lower, PRESENTATION_WORDS):
            detail_suggestion(fine, "Fine", "Presentation views read best "
                              "with full detail.")
            if view_type == "ThreeD":
                style_suggestion("Realistic", "Realistic",
                                 "Presentation 3D views look best rendered.")
        if any_word(lower, DETAIL_WORDS) or view_type == "Detail":
            detail_suggestion(fine, "Fine", "Detail and enlarged views need "
                              "full detail.")
            if scale and scale > 50:
                scale_suggestion(20, "Typical scale for detail views.")
        if any_word(lower, SITE_WORDS):
            detail_suggestion(coarse, "Coarse", "Site / key plans only need "
                              "outlines.")
            if scale and scale < 200:
                scale_suggestion(500, "Typical scale for site plans.")
        if any_word(lower, WORKING_WORDS) and detail == fine:
            detail_suggestion(medium, "Medium", "Working views regenerate "
                              "faster at medium detail.")
        if view_type == "ThreeD":
            wire = getattr(DB.DisplayStyle, "Wireframe", None)
            if style == wire or discipline == "Coordination":
                style_suggestion("ShadingWithEdges", "Shaded + Edges",
                                 "Easier to read for 3D coordination.")
        if view_type in ("Section", "Elevation") and detail == coarse:
            detail_suggestion(medium, "Medium", "Sections and elevations "
                              "usually need more than coarse detail.")

        # --- naming convention --------------------------------------
        if discipline and not re.match(r"^\s*[A-Za-z]{2,3}\s*[-_]", name):
            code = DISCIPLINE_CODES.get(discipline)
            if code:
                new_name = u"{} - {}".format(code, name)
                add("naming", u"Rename to “{}”".format(new_name),
                    "Prefix with the discipline code so templates sort "
                    "and filter together.",
                    lambda n=new_name: self.set_property(
                        u"Rename to “{}”".format(n), "Name", n))
        return found

    def update_suggestions(self):
        self.sp_suggestions.Children.Clear()
        if self.template is None:
            return
        if self.cb_autosuggest.IsChecked != True:
            self.suggestions = []
            self.lbl_suggestions.Text = "Smart suggestions (off)"
            self.sp_suggestions.Children.Add(self.note_block(
                "Auto-suggest is switched off - tick it in the top right."))
            self.btn_apply_all.IsEnabled = False
            return
        try:
            self.suggestions = self.compute_suggestions()
        except Exception as error:
            self.suggestions = []
            self.sp_suggestions.Children.Add(self.note_block(
                "Suggestions unavailable: {}".format(error)))
        count = len(self.suggestions)
        self.lbl_suggestions.Text = ("Smart suggestions ({})".format(count)
                                     if count else "Smart suggestions")
        self.btn_apply_all.IsEnabled = count > 1
        if not count:
            self.sp_suggestions.Children.Add(self.note_block(
                u"✔ Looks good - nothing to suggest for this template."))
            return
        for suggestion in self.suggestions:
            self.sp_suggestions.Children.Add(self.suggestion_row(suggestion))

    @staticmethod
    def note_block(text):
        block = TextBlock()
        block.Text = text
        block.Foreground = brush("#64748B")
        block.TextWrapping = TextWrapping.Wrap
        block.Margin = Thickness(2, 2, 2, 4)
        return block

    def suggestion_row(self, suggestion):
        grid = Grid()
        for width in (GridLength(18), GridLength(1, GridUnitType.Star),
                      GridLength(1, GridUnitType.Auto)):
            column = ColumnDefinition()
            column.Width = width
            grid.ColumnDefinitions.Add(column)
        dot = Ellipse()
        dot.Width = 8
        dot.Height = 8
        dot.Fill = brush("#3B82F6")
        dot.VerticalAlignment = VerticalAlignment.Top
        dot.Margin = Thickness(0, 5, 0, 0)
        place(grid, dot, 0)
        text = StackPanel()
        title = TextBlock()
        title.Text = suggestion.title
        title.FontWeight = FontWeights.SemiBold
        title.TextWrapping = TextWrapping.Wrap
        detail = TextBlock()
        detail.Text = suggestion.detail
        detail.FontSize = 11
        detail.Foreground = brush("#64748B")
        detail.TextWrapping = TextWrapping.Wrap
        text.Children.Add(title)
        text.Children.Add(detail)
        place(grid, text, 1)
        button = Button()
        button.Content = "Apply"
        button.Padding = Thickness(12, 3, 12, 3)
        button.Margin = Thickness(8, 0, 0, 0)
        button.VerticalAlignment = VerticalAlignment.Center
        button.Background = brush("#2563EB")
        button.BorderBrush = brush("#2563EB")
        button.Foreground = brush("#FFFFFF")
        button.Tag = suggestion
        button.Click += self.on_apply_suggestion
        place(grid, button, 2)
        border = Border()
        border.Child = grid
        border.Padding = Thickness(8, 6, 8, 6)
        border.Margin = Thickness(0, 0, 0, 4)
        border.CornerRadius = CornerRadius(6)
        border.Background = brush("#FFFFFF")
        border.BorderBrush = brush("#DBEAFE")
        border.BorderThickness = Thickness(1)
        return border

    def on_apply_suggestion(self, sender, args):
        suggestion = sender.Tag
        self.commit_name()
        suggestion.action()
        self.update_suggestions()

    def on_apply_all_suggestions(self, sender, args):
        self.commit_name()
        # Recompute between steps: one change can make another obsolete.
        for _ in range(12):
            pending = self.compute_suggestions()
            if not pending:
                break
            before = len(self.session.history)
            pending[0].action()
            if len(self.session.history) == before:
                break   # change failed - stop rather than loop
        self.update_suggestions()

    def on_refresh_suggestions(self, sender, args):
        self.update_suggestions()

    # ------------------------------------------------------ colour palette
    def open_palette(self, row):
        self.palette_row = row
        self.palette_popup.PlacementTarget = row.btn_colour
        self.palette_popup.IsOpen = True

    def on_palette_pick(self, sender, args):
        self.palette_popup.IsOpen = False
        row = self.palette_row
        if row is None:
            return
        hex_colour = sender.Tag
        colour = DB.Color(int(hex_colour[1:3], 16), int(hex_colour[3:5], 16),
                          int(hex_colour[5:7], 16))
        self.edit_categories(u"Colour {} on {}".format(hex_colour,
                                                       row.info.name),
                             [row], colour=colour)

    def on_palette_custom(self, sender, args):
        self.palette_popup.IsOpen = False
        row = self.palette_row
        if row is None:
            return
        from System.Windows.Forms import ColorDialog, DialogResult
        dialog = ColorDialog()
        dialog.FullOpen = True
        if dialog.ShowDialog() == DialogResult.OK:
            c = dialog.Color
            colour = DB.Color(c.R, c.G, c.B)
            self.edit_categories(
                "Colour {},{},{} on {}".format(c.R, c.G, c.B, row.info.name),
                [row], colour=colour)

    def on_palette_clear(self, sender, args):
        self.palette_popup.IsOpen = False
        if self.palette_row is not None:
            self.edit_categories("Clear colour of " +
                                 self.palette_row.info.name,
                                 [self.palette_row], colour=None)

    # ---------------------------------------------------------- LIVE PREVIEW
    def fill_preview_views(self):
        template = self.template
        self.preview_views = list(self.views_by_type.get(
            str(template.ViewType), []))
        self.loading = True
        try:
            self.cb_preview_view.Items.Clear()
            for view in self.preview_views:
                label = view.Name
                level = safe(lambda: view.GenLevel)
                if level is not None:
                    label += u"  ·  " + level.Name
                self.cb_preview_view.Items.Add(label)
            remembered = self.preview_choice.get(
                element_id_value(template.Id))
            index = 0
            for i, view in enumerate(self.preview_views):
                if element_id_value(view.Id) == remembered:
                    index = i
            self.cb_preview_view.SelectedIndex = (index if self.preview_views
                                                  else -1)
            self.cb_preview_view.IsEnabled = bool(self.preview_views)
        finally:
            self.loading = False
        self.set_preview_view(self.preview_views[index]
                              if self.preview_views else None)

    def on_preview_view_changed(self, sender, args):
        if self.loading:
            return
        index = self.cb_preview_view.SelectedIndex
        if 0 <= index < len(self.preview_views):
            view = self.preview_views[index]
            self.preview_choice[element_id_value(self.template.Id)] = \
                element_id_value(view.Id)
            self.set_preview_view(view)

    def set_preview_view(self, view):
        old = self.preview_view
        if old is not None and (view is None or element_id_value(old.Id)
                                != element_id_value(view.Id)):
            try:
                self.session.detach_preview(old)
            except Exception:
                pass
        self.preview_view = view
        self.apply_template_to_preview()
        self.show_preview()

    def apply_template_to_preview(self):
        view = self.preview_view
        if view is None:
            return
        try:
            if self.cb_template_on.IsChecked == True:
                self.session.attach_preview(view, self.template)
                self.dot_live.Fill = brush("#22C55E")
            else:
                self.session.detach_preview(view)
                self.dot_live.Fill = brush("#F59E0B")
        except Exception as error:
            self.dot_live.Fill = brush("#EF4444")
            self.set_status("Preview cannot use this template: {}".format(
                error), "warn")

    def show_preview(self):
        self.dispose_preview()
        view = self.preview_view
        if view is None:
            self.preview_host.Child = self.preview_message(
                u"No {} view in the project to preview this template on.\n"
                u"Create one and reopen the editor.".format(
                    pretty_view_type(self.template.ViewType).lower()))
            return
        try:
            control = PreviewControl(doc, view.Id)
            self.preview_host.Child = control
            self.preview_ctrl = control
        except Exception as error:
            self.preview_host.Child = self.preview_message(
                u"Preview not available for this view:\n{}".format(error))

    @staticmethod
    def preview_message(text):
        block = TextBlock()
        block.Text = text
        block.TextWrapping = TextWrapping.Wrap
        block.TextAlignment = System.Windows.TextAlignment.Center
        block.Foreground = brush("#94A3B8")
        block.HorizontalAlignment = HorizontalAlignment.Center
        block.VerticalAlignment = VerticalAlignment.Center
        block.Margin = Thickness(24)
        return block

    def dispose_preview(self):
        control = self.preview_ctrl
        self.preview_ctrl = None
        self.preview_host.Child = None
        if control is not None:
            try:
                control.Dispose()
            except Exception:
                pass

    def on_template_on_click(self, sender, args):
        self.apply_template_to_preview()
        self.set_status("Preview: {}".format(
            "with the template (after)" if self.cb_template_on.IsChecked
            else "view as it was (before)"))

    def on_fit(self, sender, args):
        try:
            self.preview_ctrl.UIView.ZoomToFit()
        except Exception:
            self.show_preview()

    def on_refresh_preview(self, sender, args):
        self.show_preview()

    # ---------------------------------------------------------- undo/close
    def on_undo(self, sender, args):
        self.undo_last()

    def undo_last(self):
        if not self.session.history:
            self.set_status("Nothing to undo.", "warn")
            return
        try:
            entry = self.session.undo_last()
        except Exception as error:
            self.set_status("Undo failed: {}".format(error), "err")
            return
        if self.lb_log.Items.Count:
            self.lb_log.Items.RemoveAt(0)
        target = None
        for template in self.templates:
            if element_id_value(template.Id) == entry["template_key"]:
                target = template
        if target is not None and element_id_value(
                self.template.Id) != entry["template_key"]:
            self.select_template_in_list(target)
        else:
            self.load_general()
            self.refresh_rows()
            self.update_suggestions()
        key = element_id_value(self.template.Id)
        if key in self.template_items:
            block = self.template_items[key][1]
            block.Inlines.Clear()
            block.Inlines.Add(Run(self.template.Name))
        self.update_footer()
        self.set_status(u"↶ Undone: " + entry["label"], "ok")

    def on_window_key(self, sender, args):
        ctrl = (Keyboard.Modifiers & ModifierKeys.Control) == \
            ModifierKeys.Control
        in_text = isinstance(Keyboard.FocusedElement,
                             System.Windows.Controls.TextBox)
        if ctrl and args.Key == Key.F:
            self.tb_cat_search.Focus()
            self.tb_cat_search.SelectAll()
            args.Handled = True
        elif ctrl and args.Key == Key.Z and not in_text:
            self.undo_last()
            args.Handled = True
        elif ctrl and args.Key == Key.S:
            self.on_apply(None, None)
            args.Handled = True
        elif args.Key == Key.Escape and not args.Handled:
            if Keyboard.FocusedElement is self.tb_name:
                self.load_general()     # Esc in the name box = revert
            elif self.suggest_popup.IsOpen or self.palette_popup.IsOpen:
                self.suggest_popup.IsOpen = False
                self.palette_popup.IsOpen = False
            else:
                self.Close()
            args.Handled = True

    def on_apply(self, sender, args):
        self.commit_name()
        self.applied = True
        self.Close()

    def on_cancel(self, sender, args):
        self.applied = False
        self.Close()

    def on_closing(self, sender, args):
        if (not self.applied and self.session.history
                and not self.session.closed):
            discard = forms.alert(
                "Discard {} change(s) and close?".format(
                    len(self.session.history)),
                title=TITLE, yes=True, no=True)
            if not discard:
                args.Cancel = True
                return
        self.dispose_preview()
        try:
            self.session.finish(keep=self.applied)
        except Exception as error:
            forms.alert("Could not finish the edit session:\n{}".format(
                error), title=TITLE, warn_icon=True)


# =============================================================================
# Settings (remembered between runs)
# =============================================================================
def load_settings():
    settings = {"autosuggest": True, "last_template": ""}
    try:
        config = script.get_config()
        settings["autosuggest"] = config.get_option("autosuggest",
                                                    "1") == "1"
        settings["last_template"] = config.get_option("last_template", "")
    except Exception:
        pass
    return settings


def save_settings(form):
    try:
        config = script.get_config()
        config.autosuggest = "1" if form.cb_autosuggest.IsChecked else "0"
        if form.template is not None:
            config.last_template = form.template.Name
        script.save_config()
    except Exception:
        pass    # remembering settings is only a convenience


# =============================================================================
# Main
# =============================================================================
def main():
    if doc is None or doc.IsFamilyDocument:
        forms.alert("Open a project (not a family) to edit view templates.",
                    title=TITLE, exitscript=True)
    templates, views_by_type, usage = collect_views()
    if not templates:
        forms.alert("This project has no view templates.\n\nCreate one "
                    "from a view (View > View Templates > Create Template "
                    "from Current View) and run the tool again.",
                    title=TITLE, exitscript=True)
    categories = collect_categories()
    form = TemplateEditor(templates, views_by_type, usage, categories,
                          load_settings())
    form.ShowDialog()
    save_settings(form)
    count = len(form.session.history)
    if form.applied and count:
        names = sorted(set(e["template_name"] for e in form.session.history))
        print("{} change(s) applied to: {}  (one Ctrl+Z in Revit undoes "
              "them all)".format(count, ", ".join(names)))


main()

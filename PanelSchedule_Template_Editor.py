# -*- coding: utf-8 -*-
__title__ = "Panel Schedule\nTemplate Editor"
__doc__ = (
    "Interactive editor for electrical panel schedule templates. The editor "
    "is on the left and the panel schedule is drawn on the right - click any "
    "cell to edit it, double-click to type straight into the schedule. "
    "Auto-suggest offers matching parameters and standard labels as you "
    "type, and proposes the right parameter for a cell from the label next "
    "to it. Preview the template layout or real panel data. Nothing is kept "
    "until you press Apply - Cancel undoes every change."
)

# =============================================================================
# PANEL SCHEDULE TEMPLATE EDITOR
# -----------------------------------------------------------------------------
# Layout of the window
#   LEFT  - EDITOR
#     Template    pick a panel schedule template (Branch / Switchboard /
#                 Data), rename it, see how many panels use it.
#     Cell        the selected cell: text or parameter, with AUTO-SUGGEST:
#                   - typing shows matching parameters (blue P) and standard
#                     panel schedule labels (grey T); Up / Down, Enter / Tab
#                   - an empty cell suggests parameters from the label to its
#                     left or above it ("VOLTS:" -> Voltage, "TRIP" -> Rating)
#                 Bold / Italic / Underline, alignment, text colour.
#     Borders & shading  pick a Revit line style (Thin / Medium / Wide
#                 Lines, <Invisible lines>...) and click All / Outside /
#                 Inside / Top / Bottom / Left / Right for the selected
#                 cells. Cell shading: one-click colour swatches, More
#                 colours (palette + Custom...), No shading, Banded rows
#                 (every second row shaded). The preview draws ONLY the
#                 border lines Revit draws (panel schedules have no
#                 automatic grid); cells without a border show a faint
#                 grey guide. Selected cells keep showing
#                 their shading - a see-through blue box marks the
#                 selection. Borders stay with the grid when cells
#                 are moved or pasted, like merges.
#     Rows & columns   insert / delete rows and columns, column width and
#                 row height in mm, merge / unmerge cells.
#     Template options every on/off and number setting of the template's
#                 PanelScheduleData (number of slots etc.), read from the API
#                 itself so it adapts to your Revit version.
#     Change log.
#   RIGHT - PANEL SCHEDULE
#     The schedule drawn as on a sheet: Header, Body, Summary, Footer.
#     Source: "Template layout" (parameters shown as blue chips) or any panel
#     - panels already using the template show their real values, other
#     panels get a temporary schedule that is deleted again on close.
#     Click = select, double-click / F2 / typing = edit in place, arrows move,
#     Delete clears, Ctrl+B / I / U style, Ctrl+wheel zooms.
#     Several cells: Shift+click, drag, Shift+arrows, Ctrl+A (whole section).
#     DRAG & DROP: drag a multi-cell selection (or the blue frame of one
#     selected cell) to another place to MOVE it - hold Ctrl when letting go
#     to COPY. Target cells show green while dragging; Esc cancels. Content
#     and format move; merges and column sizes stay where they are.
#     COPY / PASTE: Ctrl+C, Ctrl+X, Ctrl+V (content + format),
#     Ctrl+Shift+V (content only), "Paste format" (format only) - also as
#     buttons on the left and on the right-click menu. One copied cell
#     pastes into every selected cell; a block pastes from the top-left.
#     Text copied from Excel / Notepad pastes as a grid of text cells, and
#     copied cells go to the Windows clipboard as tab-separated text.
#     CALCULATED VALUES (formulas such as (Total Connected / 1000 W) / 0.9)
#     show as purple "fx" chips. Copy / paste carries them - also into
#     ANOTHER template (copy, switch the template, paste). "Copy to other
#     templates..." copies the selected cells (formulas, parameters, text,
#     format, merges) to the same place in several templates at once, one
#     undoable step per template. LIMIT: Revit copies a calculated value's
#     name / discipline / type but NOT its formula text (kept per template)
#     - the report says so. "Copy whole template from..." (Template card)
#     replaces this template's whole table with another's, like Revit's
#     Duplicate, which may bring the formula text too (keeps the name and
#     the panel schedules; undoable). Formula cells are found even when Revit
#     reports them as ParameterText (it often does). "Copy all formulas..."
#     does the same for
#     EVERY calculated value of the template (all sections, optionally with
#     the label cell left of each), no selection needed. The API can copy a formula but cannot
#     read or type its text, so create it once in Revit, then copy it.
#
# Getting the changes into the panel schedules
#   Editing a template does not change the panel schedules already made
#   from it - Revit needs them re-generated (its "Apply template"). So:
#     - "Update panel schedules on Apply" (footer, on by default) re-generates
#       every schedule that uses an edited template when you press Apply.
#     - "Update N panel schedules now" (Template card) does it right away,
#       e.g. for template edits made earlier.
#     - "Apply to other schedules..." switches other panel schedules of the
#       same panel type to this template.
#     - Previewing a real panel re-generates it first, so the preview shows
#       what Revit will show. Cancel rolls all of it back.
#     - Every update is CHECKED cell by cell against the template (text,
#       parameter, shading, font, alignment, borders). Anything the
#       re-generation did not bring across is copied straight into the
#       schedule cells and checked again; what still differs is listed
#       (status bar / dialog / output window). "Check schedules" runs the
#       same comparison without changing anything.
#   Merging uses TableSectionData.MergeCells and reads the merge back to
#   confirm it; merged cells are also compared / copied into the panel
#   schedules. The window title shows the script version.
#   Shading is read back from the template after every shading edit.
#   DARK CANVAS (Revit 2024+): Revit changes how panel schedule shading
#   looks on screen when the canvas theme is dark - light shades turn dark
#   and look like no shading, although the colour is stored and prints.
#   The editor detects this (UIThemeManager.CurrentCanvasTheme), shows a
#   note under Cell shading with a "Show Light canvas in Revit" button,
#   and adds the note to the Apply / Check schedules reports.
#
# How changes are kept safe
#   The whole session runs inside one TransactionGroup:
#     Apply & Close -> one undo step in Revit (Ctrl+Z removes it again).
#     Cancel / X    -> everything rolled back, the model is untouched.
#   Each edit is a TransactionGroup nested inside the previous edit's group,
#   so Undo (Ctrl+Z in the window) rolls back exactly the last edit.
#   Temporary preview schedules are always deleted.
#
# Speed (big templates stay responsive)
#   - Text / parameter / format / paste / move edits redraw only the cells
#     they touched; only row / column / merge changes and Undo redraw the
#     whole schedule. The time of the last redraw is shown next to Zoom.
#   - Clicking or drag-selecting repaints only the cells whose selection
#     look changed, not every cell.
#   - Each cell's style is read from Revit once, while drawing, and kept as
#     plain values for the inspector and repaints.
#   - One set of mouse handlers on the schedule instead of five per cell,
#     and no shadow effect on the schedule sheet (effects make WPF redraw
#     the whole sheet on every hover).
#
# MODIFIES THE MODEL - only the panel schedule templates you edit.
# Revit versions: 2023, 2024, 2025, 2026, 2027 (pyRevit, IronPython engine).
#   - Element ids are read through element_id_value(): ElementId.IntegerValue
#     was removed in Revit 2026 (ElementId.Value exists from 2024).
#   - Lengths: Revit stores column widths / row heights in decimal feet; the
#     editor shows mm.
# =============================================================================

import datetime
import re
import time

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import PanelScheduleTemplate, PanelScheduleView
from pyrevit import forms, revit, script

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
clr.AddReference("System.Windows.Forms")
clr.AddReference("System.Drawing")
import System
from System.Windows import (
    Clipboard, CornerRadius, FontStyles, FontWeights, GridLength, GridUnitType,
    HorizontalAlignment, TextDecorations, TextTrimming, TextWrapping,
    Thickness, VerticalAlignment,
)
from System.Windows.Controls import (
    Border, Button, Canvas, CheckBox, ColumnDefinition, ComboBoxItem,
    ContextMenu, StackPanel, Orientation, Panel,
    Grid, ItemsControl, ListBoxItem, MenuItem, RowDefinition, Separator,
    TextBlock, TextBox,
)
from System.Windows.Documents import Run
from System.Windows.Shapes import Line
from System.Windows.Input import (
    Cursors, Key, Keyboard, ModifierKeys, Mouse, MouseButtonState,
)
from System.Windows.Media import BrushConverter, Color as WpfColor
from System.Windows.Media import (
    ScaleTransform, SolidColorBrush, VisualTreeHelper,
)


doc = revit.doc
uidoc = revit.uidoc

TITLE = "Panel Schedule Template Editor"
VERSION = "1.15"
FEET_TO_MM = 304.8
PX_PER_MM = 2.8              # preview drawing scale at 100 % zoom
MAX_SUGGESTIONS = 10
SECTION_NAMES = ["Header", "Body", "Summary", "Footer"]

LABEL_LIBRARY = [
    "PANEL:", "LOCATION:", "SUPPLY FROM:", "MOUNTING:", "ENCLOSURE:",
    "VOLTS:", "PHASES:", "WIRES:", "MAINS TYPE:", "MAINS RATING:",
    "MCB RATING:", "A.I.C. RATING:", "NOTES:", "CKT", "CIRCUIT DESCRIPTION",
    "TRIP", "POLES", "LOAD (VA)", "A", "B", "C", "TOTAL LOAD:",
    "TOTAL AMPS:", "CONNECTED LOAD", "DEMAND FACTOR", "ESTIMATED DEMAND",
    "LOAD CLASSIFICATION", "SPARE", "SPACE", "FEED:", "NEUTRAL:", "GROUND:",
]

# label word -> phrases that appear in the matching parameter name
CONTEXT_SYNONYMS = {
    "panel": ["panel name"], "name": ["panel name", "load name"],
    "volts": ["voltage"], "voltage": ["voltage"], "volt": ["voltage"],
    "phases": ["number of phases", "phases"], "phase": ["phase"],
    "wires": ["number of wires", "wires"], "mains": ["mains"],
    "mcb": ["mcb rating", "main breaker"], "aic": ["short circuit rating"],
    "a.i.c.": ["short circuit rating"], "location": ["location"],
    "supply": ["supply from"], "fed": ["supply from"],
    "feed": ["feed", "supply from"], "mounting": ["mounting"],
    "enclosure": ["enclosure"], "ckt": ["circuit number"],
    "circuit": ["circuit number"], "description": ["load name"],
    "trip": ["rating", "trip"], "rating": ["rating"],
    "poles": ["number of poles", "poles"], "load": ["apparent load", "load"],
    "va": ["apparent load"], "total": ["total connected", "total"],
    "amps": ["current"], "current": ["current"], "demand": ["demand"],
    "notes": ["notes", "comments"], "neutral": ["neutral"],
    "ground": ["ground"], "classification": ["load classification"],
}

# one-click cell shading colours (light, so text stays readable)
SHADES = [
    "#F3F4F6", "#E5E7EB", "#D1D5DB", "#FEE2E2", "#FFEDD5", "#FEF9C3",
    "#DCFCE7", "#CCFBF1", "#DBEAFE", "#EDE9FE", "#FCE7F3",
]

PALETTE = [
    "#FFFFFF", "#F3F4F6", "#D1D5DB", "#9CA3AF", "#4B5563", "#000000",
    "#FEE2E2", "#FFEDD5", "#FEF9C3", "#DCFCE7", "#DBEAFE", "#EDE9FE",
    "#DC2626", "#EA580C", "#CA8A04", "#16A34A", "#2563EB", "#7C3AED",
]


# =============================================================================
# Helpers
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


def colour_is_valid(colour):
    try:
        return colour is not None and colour.IsValid
    except Exception:
        return False


def revit_colour_brush(colour):
    return SolidColorBrush(WpfColor.FromRgb(colour.Red, colour.Green,
                                            colour.Blue))


def revit_colour(red, green, blue):
    return DB.Color(System.Byte(red), System.Byte(green), System.Byte(blue))


def hex_to_revit(hex_colour):
    return revit_colour(int(hex_colour[1:3], 16), int(hex_colour[3:5], 16),
                        int(hex_colour[5:7], 16))


_RGB_BRUSHES = {}


def rgb_brush(rgb):
    if rgb not in _RGB_BRUSHES:
        _RGB_BRUSHES[rgb] = SolidColorBrush(WpfColor.FromRgb(
            System.Byte(rgb[0]), System.Byte(rgb[1]), System.Byte(rgb[2])))
    return _RGB_BRUSHES[rgb]


def colour_rgb(colour):
    try:
        if colour is not None and colour.IsValid:
            return (int(colour.Red), int(colour.Green), int(colour.Blue))
    except Exception:
        pass
    return None


def style_look(style):
    """The few style values the drawing needs, read ONCE per cell as plain
    Python values (faster than asking Revit again on every click)."""
    look = {"bold": False, "italic": False, "underline": False,
            "align": "Left", "background": None, "text": None,
            "edges": dict((side, None) for side in BORDER_SIDES)}
    if style is None:
        return look
    for key, prop in (("bold", "IsFontBold"), ("italic", "IsFontItalic"),
                      ("underline", "IsFontUnderline")):
        try:
            look[key] = bool(getattr(style, prop))
        except Exception:
            pass
    try:
        look["align"] = str(style.FontHorizontalAlignment)
    except Exception:
        pass
    try:
        look["background"] = colour_rgb(style.BackgroundColor)
    except Exception:
        pass
    try:
        look["text"] = colour_rgb(style.TextColor)
    except Exception:
        pass
    for side in BORDER_SIDES:       # line style element id, None = default
        try:
            value = element_id_value(
                getattr(style, "Border{}LineStyle".format(side)))
            look["edges"][side] = value if value != -1 else None
        except Exception:
            pass
    return look


THICK_ACTIVE = Thickness(2)
THICK_GRID = Thickness(0, 0, 1, 1)
GRID_RGB = (55, 65, 81)                 # default grid line colour
FAINT_RGB = (209, 213, 219)             # <Invisible lines>, shown faintly

# ---------------------------------------------------------------- borders
BORDER_SIDES = ("Top", "Bottom", "Left", "Right")
BORDER_PRESETS = [
    ("all", "All borders - every line of the selected cells"),
    ("outside", "Outside borders - the frame around the selection"),
    ("inside", "Inside borders - the lines between the selected cells"),
    ("top", "Top border"),
    ("bottom", "Bottom border"),
    ("left", "Left border"),
    ("right", "Right border"),
]
_ICON_LINES = {"top": (2, 2, 16, 2), "bottom": (2, 16, 16, 16),
               "left": (2, 2, 2, 16), "right": (16, 2, 16, 16),
               "hmid": (2, 9, 16, 9), "vmid": (9, 2, 9, 16)}
_ICON_DARK = {"all": set(_ICON_LINES),
              "outside": {"top", "bottom", "left", "right"},
              "inside": {"hmid", "vmid"}}


def border_icon(preset):
    """Small Excel-style picture of a border preset."""
    canvas = Canvas()
    canvas.Width = 18
    canvas.Height = 18
    dark = _ICON_DARK.get(preset, {preset})
    for name in sorted(_ICON_LINES, key=lambda n: n in dark):
        x1, y1, x2, y2 = _ICON_LINES[name]
        segment = Line()
        segment.X1, segment.Y1, segment.X2, segment.Y2 = x1, y1, x2, y2
        segment.Stroke = brush("#0F172A" if name in dark else "#CBD5E1")
        segment.StrokeThickness = 2 if name in dark else 1
        canvas.Children.Add(segment)
    return canvas


def line_px(weight):
    """Revit line weight number -> drawn thickness in the preview."""
    return min(5.0, 1.0 + (max(1, weight or 1) - 1) * 0.5)


def collect_line_styles(document):
    """Revit line styles (Manage > Additional Settings > Line Styles), the
    same list Revit's own Borders dialog offers."""
    styles = []
    try:
        lines = document.Settings.Categories.get_Item(
            DB.BuiltInCategory.OST_Lines)
        categories = list(lines.SubCategories)
    except Exception:
        return styles
    try:
        invisible_id = int(DB.BuiltInCategory.OST_InvisibleLines)
    except Exception:
        invisible_id = None
    for category in categories:
        try:
            graphics = category.GetGraphicsStyle(
                DB.GraphicsStyleType.Projection)
            if graphics is None:
                continue
            name = category.Name
        except Exception:
            continue
        try:
            weight = category.GetLineWeight(
                DB.GraphicsStyleType.Projection) or 1
        except Exception:
            weight = 1
        try:
            rgb = colour_rgb(category.LineColor) or (0, 0, 0)
        except Exception:
            rgb = (0, 0, 0)
        invisible = ("invisible" in name.lower()
                     or element_id_value(category.Id) == invisible_id)
        styles.append({
            "name": name, "id": element_id_value(graphics.Id),
            "category_id": element_id_value(category.Id),
            "element_id": graphics.Id, "weight": int(weight), "rgb": rgb,
            "invisible": invisible,
        })
    first = ["thin lines", "medium lines", "wide lines"]

    def order(style):
        lower = style["name"].lower()
        if lower in first:
            return (0, first.index(lower), lower)
        if style["invisible"]:
            return (1, 0, lower)
        return (3 if lower.startswith("<") else 2, 0, lower)
    styles.sort(key=order)
    return styles


def safe(getter, default=None):
    try:
        return getter()
    except Exception:
        return default


def now_text():
    return datetime.datetime.now().strftime("%H:%M:%S")


def column_letter(index):
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def pretty_name(text):
    return re.sub(r"(?<!^)(?=[A-Z][a-z])", " ", text)


def section_type(name):
    return getattr(DB.SectionType, name)


def is_calculated(section, row, col):
    """True for a Calculated Value cell (formula, e.g. Total Connected /
    1000 W ...). Revit often reports such a cell as ParameterText (or
    Parameter), not CalculatedValue - so for those cells (and empty text
    cells) it is asked for its calculated value: a formula has a name."""
    try:
        cell_type = str(section.GetCellType(row, col))
    except Exception:
        return False
    if "CalculatedValue" in cell_type:
        return True
    if "Parameter" not in cell_type:
        if "Text" not in cell_type or (safe(
                lambda: section.GetCellText(row, col), "") or "").strip():
            return False
    try:
        return bool(calculated_name(section.GetCellCalculatedValue(row, col)))
    except Exception:
        return False


def calculated_value(section, row, col):
    """The cell's TableCellCalculatedValueData, None for other cells. The
    API cannot read or type the formula text, but it CAN copy this object
    into another cell - that is how formulas reach other templates."""
    if not is_calculated(section, row, col):
        return None
    try:
        return section.GetCellCalculatedValue(row, col)
    except Exception:
        return None


def calculated_matches(section, row, col, name):
    """Did the cell take the calculated value? (Revit can report such a
    cell as CalculatedValue or as ParameterText, so check the name too.)"""
    found = calculated_name(safe(lambda: section.GetCellCalculatedValue(
        row, col)))
    if name:
        return found == name
    return is_calculated(section, row, col)


def write_calculated(section, row, col, data):
    """Put a calculated value into a cell, trying the ways the API offers;
    raise with Revit's own messages when none of them works."""
    name = calculated_name(data)
    errors = []

    def direct():
        section.SetCellCalculatedValue(row, col, data)

    def typed():
        section.SetCellType(row, col, DB.CellType.CalculatedValue)
        section.SetCellCalculatedValue(row, col, data)
    for label, attempt in (("SetCellCalculatedValue", direct),
                           ("cell type + SetCellCalculatedValue", typed)):
        try:
            attempt()
        except Exception as error:
            errors.append(u"{}: {}".format(label, error))
            continue
        if calculated_matches(section, row, col, name):
            return label
        errors.append(u"{}: no error, but the cell is {} afterwards".format(
            label, safe(lambda: str(section.GetCellType(row, col)), "?")))
    raise Exception(u"Revit refused the calculated value - " +
                    u" | ".join(errors))


def calculated_name(data):
    try:
        return data.GetName() or u""
    except Exception:
        return u""


def section_cell(section, source_section, row, col, anchor=True):
    """Same place (row / column from the section's start) in another
    template's section; None when it is outside it or (anchor) inside a
    merge."""
    try:
        row = section.FirstRowNumber + (row - source_section.FirstRowNumber)
        col = section.FirstColumnNumber + (
            col - source_section.FirstColumnNumber)
        if not (section.FirstRowNumber <= row <= section.LastRowNumber
                and section.FirstColumnNumber <= col
                <= section.LastColumnNumber):
            return None
    except Exception:
        return None
    if anchor and merged_area(section, row, col)[:2] != (row, col):
        return None
    return row, col


def template_kind(template):
    kind = safe(lambda: str(template.GetPanelScheduleType()), "")
    return {"Branch": "Branch panel", "Switchboard": "Switchboard",
            "Data": "Data panel"}.get(kind, kind or "Panel schedule")


def canvas_theme():
    """'Dark' / 'Light' for Revit's canvas (where views and schedules are
    drawn), None when this Revit has no canvas theme (before 2024).
    On a DARK canvas Revit changes how panel schedule shading looks on
    screen (light shades turn dark and look like no shading at all) -
    the stored colour and printing are not affected."""
    try:
        from Autodesk.Revit.UI import UIThemeManager
        return str(UIThemeManager.CurrentCanvasTheme)
    except Exception:
        return None


def set_canvas_theme(dark):
    """Switch Revit's canvas theme (same as View tab > Canvas Theme)."""
    from Autodesk.Revit.UI import UIThemeManager, UITheme
    UIThemeManager.CurrentCanvasTheme = UITheme.Dark if dark \
        else UITheme.Light
    return canvas_theme()


DARK_CANVAS_NOTE = (
    u"Revit's canvas is DARK. On a dark canvas Revit changes how panel "
    u"schedule shading looks on screen - light shades turn dark and look "
    u"like no shading at all. The colour IS stored and prints normally. "
    u"To see it in Revit: View tab > Canvas Theme > Light (or the "
    u"\u201CShow Light canvas\u201D button in the editor), or print / "
    u"export the sheet to PDF.")


def shaded_cells(signature):
    """How many cells of a template_signature() have shading."""
    return len([cell for cell in (signature or {}).values()
                if isinstance(cell, dict)
                and cell.get("background") is not None])


def shading_not_kept(template, name, cells, rgb):
    """Cells [(row, col)] whose shading in the template is NOT rgb after an
    edit - read back from Revit, like merges are."""
    section = template.GetTableData().GetSectionData(section_type(name))
    lost = []
    for row, col in cells:
        try:
            found = colour_rgb(section.GetTableCellStyle(
                row, col).BackgroundColor)
        except Exception:
            found = None
        if found != rgb and not (found is None and rgb == (255, 255, 255)):
            lost.append((row, col))
    return lost


def is_real_schedule(view):
    """A panel schedule of a panel - not a view template and not the view
    Revit uses while a panel schedule template is being edited."""
    if safe(lambda: view.IsTemplate, False):
        return False
    return not safe(lambda: view.IsPanelScheduleTemplate(), False)


def templates_in_use(document):
    """{template name: number of panel schedules made from it}."""
    used = {}
    for view in DB.FilteredElementCollector(document).OfClass(
            PanelScheduleView):
        if not is_real_schedule(view):
            continue
        template = safe(lambda: document.GetElement(view.GetTemplate()))
        name = template.Name if template is not None else "no template"
        used[name] = used.get(name, 0) + 1
    return used


def template_signature(template):
    """{(section, row, col): what the cell looks like} for a whole template
    - plain values, used to confirm the template really kept the edits."""
    found = {}
    data = template.GetTableData()
    for name in SECTION_NAMES:
        section = safe(lambda: data.GetSectionData(section_type(name)))
        if section is None:
            continue
        for row, col in section_anchors(section):
            found[(name, row, col)] = cell_signature(section, row, col)
    return found


def schedules_using(document, template_keys):
    """Panel schedule views (not templates) made from one of these
    templates."""
    found = []
    for view in DB.FilteredElementCollector(document).OfClass(
            PanelScheduleView):
        try:
            if not is_real_schedule(view):
                continue
            if element_id_value(view.GetTemplate()) in template_keys:
                found.append(view)
        except Exception:
            continue
    return found


def merged_area(section, row, col):
    """(top, left, bottom, right) of the merged cell (row, col) is part of
    - the cell itself when it is not merged."""
    try:
        merged = section.GetMergedCell(row, col)
        return (merged.Top, merged.Left, merged.Bottom, merged.Right)
    except Exception:
        return (row, col, row, col)


def merge_area(section, top, left, bottom, right):
    """Merge a block of cells. TableSectionData.MergeCells does the merge
    (SetMergedCell on the top-left cell alone does not); every attempt is
    CHECKED by reading the merge back, so a merge Revit ignored is reported
    instead of silently doing nothing."""
    wanted = (top, left, bottom, right)
    errors = []

    def with_merge_cells():
        section.MergeCells(DB.TableMergedCell(top, left, bottom, right))

    def cell_by_cell():
        for r in range(top, bottom + 1):
            for c in range(left, right + 1):
                section.SetMergedCell(r, c, DB.TableMergedCell(
                    top, left, bottom, right))
    for attempt in (with_merge_cells, cell_by_cell):
        try:
            attempt()
        except Exception as error:
            errors.append(str(error))
            continue
        if merged_area(section, top, left) == wanted:
            return
    raise Exception(u"Revit did not merge the cells{}".format(
        u" ({})".format(errors[0]) if errors else u""))


def unmerge_area(section, row, col):
    """Split the merged cell (row, col) is in back into single cells,
    checked afterwards. False when the cell was not merged."""
    top, left, bottom, right = merged_area(section, row, col)
    if (top, left) == (bottom, right):
        return False
    errors = []
    attempts = []
    unmerge = getattr(section, "UnmergeCells", None)
    if unmerge is not None:
        attempts.append(lambda: unmerge(DB.TableMergedCell(
            top, left, bottom, right)))

    def cell_by_cell():
        for r in range(top, bottom + 1):
            for c in range(left, right + 1):
                section.SetMergedCell(r, c, DB.TableMergedCell(r, c, r, c))
    attempts.append(cell_by_cell)
    for attempt in attempts:
        try:
            attempt()
        except Exception as error:
            errors.append(str(error))
            continue
        if merged_area(section, top, left) == (top, left, top, left):
            return True
    raise Exception(u"Revit did not unmerge the cells{}".format(
        u" ({})".format(errors[0]) if errors else u""))


_LOOK_FIELDS = ("background", "text_colour", "bold", "italic", "underline",
                "align")
FIELD_NAMES = {"text": "text", "param": "parameter", "background": "shading",
               "text_colour": "text colour", "bold": "bold",
               "italic": "italic", "underline": "underline",
               "align": "alignment", "merge": "merge"}


def cell_signature(section, row, col):
    """What a person sees in one cell: text or parameter, shading, font,
    alignment and border line styles."""
    sig = {}
    try:
        cell_type = str(section.GetCellType(row, col))
    except Exception:
        cell_type = ""
    if is_calculated(section, row, col):
        sig["text"] = u"fx " + calculated_name(safe(
            lambda: section.GetCellCalculatedValue(row, col)))
    elif "Parameter" in cell_type:
        try:
            sig["param"] = element_id_value(section.GetCellParamId(row, col))
        except Exception:
            pass
    else:
        try:
            sig["text"] = section.GetCellText(row, col) or ""
        except Exception:
            pass
    try:
        style = section.GetTableCellStyle(row, col)
    except Exception:
        style = None
    look = style_look(style)
    background = look["background"]
    sig["background"] = None if background == (255, 255, 255) else background
    sig["text_colour"] = look["text"]
    for key in ("bold", "italic", "underline", "align"):
        sig[key] = look[key]
    sig["edges"] = look["edges"]
    return sig


def section_anchors(section):
    """(row, col) of every cell, merged cells once (their top-left)."""
    try:
        rows = range(section.FirstRowNumber, section.LastRowNumber + 1)
        cols = range(section.FirstColumnNumber,
                     section.LastColumnNumber + 1)
    except Exception:
        return []
    covered, found = set(), []
    for row in rows:
        for col in cols:
            if (row, col) in covered:
                continue
            found.append((row, col))
            try:
                merged = section.GetMergedCell(row, col)
                if merged.Top == row and merged.Left == col and (
                        merged.Bottom != row or merged.Right != col):
                    for r in range(row, merged.Bottom + 1):
                        for c in range(col, merged.Right + 1):
                            covered.add((r, c))
            except Exception:
                pass
    return found


def compare_schedule(template, view):
    """Cells where the panel schedule does not look like its template:
    ([(section, row, col, field, template value, schedule value, address)],
     [sections not compared, with the reason])."""
    diffs, skipped = [], []
    template_data, view_data = template.GetTableData(), view.GetTableData()
    for name in SECTION_NAMES:
        st = section_type(name)
        ours = safe(lambda: template_data.GetSectionData(st))
        theirs = safe(lambda: view_data.GetSectionData(st))
        if ours is None or theirs is None:
            continue
        size = (safe(lambda: ours.NumberOfRows, 0),
                safe(lambda: ours.NumberOfColumns, 0))
        their_size = (safe(lambda: theirs.NumberOfRows, 0),
                      safe(lambda: theirs.NumberOfColumns, 0))
        if size[0] <= 0:
            continue
        if size != their_size:
            skipped.append(u"{}: {} x {} cells in the template, {} x {} in "
                           u"the schedule".format(name, size[0], size[1],
                                                  their_size[0],
                                                  their_size[1]))
            continue
        row0, col0 = ours.FirstRowNumber, ours.FirstColumnNumber
        for row, col in section_anchors(ours):
            a = cell_signature(ours, row, col)
            b = cell_signature(theirs, row, col)
            address = u"{} {}{}".format(name, column_letter(col - col0),
                                        row - row0 + 1)
            for field in ("text", "param") + _LOOK_FIELDS:
                if field in ("text", "param") and field not in a:
                    continue
                if a.get(field) != b.get(field):
                    diffs.append((name, row, col, field, a.get(field),
                                  b.get(field), address))
            for side in BORDER_SIDES:
                mine = a["edges"][side]
                if mine is not None and mine != b["edges"][side]:
                    diffs.append((name, row, col, "edge:" + side, mine,
                                  b["edges"][side], address))
        # merged cells: merged in one and not (or differently) in the other
        seen = set()
        for row, col in section_anchors(ours) + section_anchors(theirs):
            mine = merged_area(ours, row, col)
            other = merged_area(theirs, row, col)
            if mine == other or (mine[0], mine[1]) in seen:
                continue
            if mine == (row, col, row, col) and other[:2] != (row, col):
                continue            # inside a merge reported from its corner
            seen.add((mine[0], mine[1]))
            diffs.append((name, mine[0], mine[1], "merge", mine, other,
                          u"{} {}{}".format(name, column_letter(
                              mine[1] - col0), mine[0] - row0 + 1)))
    return diffs, skipped


def sync_cells(template, view, diffs):
    """Copy formatting / text the re-generation did not bring across
    straight from the template cells into the schedule cells."""
    template_data, view_data = template.GetTableData(), view.GetTableData()
    cells, sections, done = {}, {}, 0
    for name, row, col, field, _, _, _ in diffs:
        cells.setdefault((name, row, col), set()).add(field)
    for (name, row, col), fields in sorted(cells.items()):
        if name not in sections:
            st = section_type(name)
            target = safe(lambda: view.GetSectionData(st)) or \
                view_data.GetSectionData(st)
            sections[name] = (template_data.GetSectionData(st), target)
        ours, theirs = sections[name]
        try:
            if "merge" in fields:
                area = merged_area(ours, row, col)
                if area[:2] == area[2:]:
                    unmerge_area(theirs, row, col)
                else:
                    merge_area(theirs, *area)
                fields = fields - set(["merge"])
            if fields - set(["text", "param"]):
                theirs.SetCellStyle(row, col, ours.GetTableCellStyle(row, col))
            if "text" in fields:
                if is_calculated(ours, row, col):   # a formula, not text
                    write_calculated(theirs, row, col,
                                     ours.GetCellCalculatedValue(row, col))
                else:
                    theirs.SetCellText(row, col,
                                       ours.GetCellText(row, col) or "")
            done += 1
        except Exception:
            pass
    return done


def update_schedules(document, views, sync=True):
    """Re-generate each panel schedule from its template, then CHECK that
    it really looks like the template; what did not come across is copied
    into the schedule cells and checked again. Returns one result each."""
    results = []
    for view in views:
        result = {"name": safe(lambda: view.Name, "?"), "error": None,
                  "before": 0, "synced": 0, "diffs": [], "skipped": []}
        results.append(result)
        try:
            view.GenerateInstanceFromTemplate(view.GetTemplate())
        except Exception as error:
            result["error"] = str(error)
            continue
        try:
            document.Regenerate()
            template = document.GetElement(view.GetTemplate())
            diffs, result["skipped"] = compare_schedule(template, view)
            result["checked"] = True
            result["before"] = len(diffs)
            if diffs and sync:
                result["synced"] = sync_cells(template, view, diffs)
                document.Regenerate()
                diffs, _ = compare_schedule(template, view)
            result["diffs"] = diffs
        except Exception as error:
            result["skipped"].append(u"could not compare: {}".format(error))
    return results


def describe_value(field, value, styles):
    if field in ("background", "text_colour"):
        return ("#{:02X}{:02X}{:02X}".format(*value) if value
                else "none")
    if field.startswith("edge:"):
        style = styles.get(value) if value is not None else None
        return style["name"] if style else (
            "default" if value is None else "line style {}".format(value))
    if field in ("bold", "italic", "underline"):
        return "on" if value else "off"
    if field == "text":
        return u"\u201C{}\u201D".format(value or "")
    if field == "param":
        return "none" if value is None else u"parameter {}".format(value)
    if field == "merge":
        top, left, bottom, right = value
        return (u"not merged" if (top, left) == (bottom, right) else
                u"merged {} x {} cells".format(bottom - top + 1,
                                               right - left + 1))
    return u"{}".format(value)


def schedule_report(results, styles, limit=4):
    """Readable lines: one per panel schedule, plus example differences."""
    lines = []
    for result in results:
        name = result["name"]
        if result["error"]:
            lines.append(u"\u2716 {}: could not re-generate it from the "
                         u"template - {}".format(name, result["error"]))
            continue
        diffs = result["diffs"]
        if not result.get("checked"):
            lines.append(u"\u2022 {}: re-generated from the template, but "
                         u"it could not be checked".format(name))
        elif not diffs:
            text = u"\u2714 {}: matches the template".format(name)
            if result["synced"]:
                text += (u" (formatting of {} cell(s) copied in directly - "
                         u"re-generating alone did not update them)"
                         .format(result["synced"]))
            lines.append(text)
        else:
            lines.append(u"\u2716 {}: {} difference(s) with the template "
                         u"remain".format(name, len(diffs)))
            for _, _, _, field, mine, theirs, address in diffs[:limit]:
                label = (u"{} border".format(field[5:].lower())
                         if field.startswith("edge:")
                         else FIELD_NAMES.get(field, field))
                lines.append(u"      {} {}: template {}, schedule {}".format(
                    address, label, describe_value(field, mine, styles),
                    describe_value(field, theirs, styles)))
        for note in result["skipped"]:
            lines.append(u"      not compared - {}".format(note))
    return lines


def regenerate_schedules(views):
    """Re-apply each view's own template to it (Revit's "Apply template"):
    template changes only show in a panel schedule after this.
    Returns (updated names, [(name, error)])."""
    updated, failed = [], []
    for view in views:
        name = safe(lambda: view.Name, "?")
        try:
            view.GenerateInstanceFromTemplate(view.GetTemplate())
            updated.append(name)
        except Exception as error:
            failed.append((name, str(error)))
    return updated, failed


def panel_display_name(panel):
    parameter = panel.get_Parameter(DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
    name = parameter.AsString() if parameter is not None else None
    return name or panel.Name


# =============================================================================
# Fuzzy matching (auto-suggest)
# =============================================================================
_WORD_SPLIT = re.compile(r"[\s\-_/()\.,:]+")


def match_score(query, text):
    """(score, matched positions) or None. Lower score = better."""
    q = query.lower().strip()
    t = text.lower()
    if not q:
        return (9, [])
    if t == q:
        return (0, list(range(len(t))))
    if t.startswith(q):
        return (1, list(range(len(q))))
    position = 0
    for word in _WORD_SPLIT.split(t):
        index = t.find(word, position)
        if word and word.startswith(q):
            return (2, list(range(index, index + len(q))))
        if index >= 0:
            position = index + len(word)
    starts = [0] + [m.end() for m in _WORD_SPLIT.finditer(t)
                    if m.end() < len(t)]
    initials = "".join(t[i] for i in starts)
    if len(q) > 1 and initials.startswith(q.replace(" ", "")):
        return (3, starts[:len(q)])
    index = t.find(q)
    if index >= 0:
        return (4, list(range(index, index + len(q))))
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


def highlighted_text_block(text, positions):
    block = TextBlock()
    marks = set(positions)
    chunk, bold = "", False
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
# Copy / paste helpers. Everything copied is stored as PLAIN values - Revit
# objects (styles, table data) become invalid once the template changes.
# =============================================================================
# (override option name, TableCellStyle property, kind)
STYLE_FIELDS = [
    ("Bold", "IsFontBold", None),
    ("Italics", "IsFontItalic", None),
    ("Underline", "IsFontUnderline", None),
    ("HorizontalAlignment", "FontHorizontalAlignment", None),
    ("BackgroundColor", "BackgroundColor", "colour"),
    ("FontColor", "TextColor", "colour"),
    ("FontSize", "TextSize", None),
    ("Font", "FontName", None),
]


def read_style_values(style):
    """TableCellStyle -> {option: (overridden, plain value)}."""
    if style is None:
        return None
    options = safe(lambda: style.GetCellStyleOverrideOptions())
    if options is None:
        return None
    values = {}
    for option, prop, kind in STYLE_FIELDS:
        flag = safe(lambda: getattr(options, option))
        if flag is None:
            continue
        value = safe(lambda: getattr(style, prop))
        if kind == "colour":
            value = ((value.Red, value.Green, value.Blue)
                     if colour_is_valid(value) else None)
        values[option] = (bool(flag), value)
    return values


def write_style_values(section, row, col, values):
    """Give a cell exactly the copied format (overrides on / off)."""
    style = section.GetTableCellStyle(row, col)
    options = style.GetCellStyleOverrideOptions()
    for option, prop, kind in STYLE_FIELDS:
        if option not in values:
            continue
        flag, value = values[option]
        try:
            setattr(options, option, flag)
            if flag and value is not None:
                setattr(style, prop, revit_colour(*value) if kind == "colour"
                        else value)
        except Exception:
            pass
    style.SetCellStyleOverrideOptions(options)
    section.SetCellStyle(row, col, style)


def parse_clipboard_text(text):
    """Tab / newline separated text (Excel, Notepad) -> clip of text cells."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if len(lines) > 1 and lines[-1] == "":
        lines.pop()
    lines = lines[:200]
    cells, width = {}, 0
    for row, line in enumerate(lines):
        parts = line.split("\t")[:50]
        width = max(width, len(parts))
        for col, part in enumerate(parts):
            cells[(row, col)] = {"kind": "text", "text": part,
                                 "display": part, "style": None}
    return {"cells": cells, "rows": len(lines), "cols": width, "text": text,
            "external": True, "section": None}


# =============================================================================
# Parameters available for schedule cells
# =============================================================================
def parameter_name(parameter_id):
    value = element_id_value(parameter_id)
    if value < 0:
        try:
            bip = System.Enum.ToObject(DB.BuiltInParameter, int(value))
            return DB.LabelUtils.GetLabelFor(bip)
        except Exception:
            return "Parameter {}".format(value)
    element = doc.GetElement(parameter_id)
    return element.Name if element is not None else "Parameter {}".format(
        value)


def collect_parameters(bic):
    """[(name, parameter id)] usable in cells of the given category."""
    category_id = DB.ElementId(bic)
    ids = []
    try:
        ids = list(DB.TableView.GetAvailableParameters(doc, category_id))
    except Exception:
        ids = []
    found = {}
    for parameter_id in ids:
        name = safe(lambda: parameter_name(parameter_id))
        if name and name not in found:
            found[name] = parameter_id
    if not found:
        # Fallback: the parameters of one element of that category.
        element = (DB.FilteredElementCollector(doc).OfCategory(bic)
                   .WhereElementIsNotElementType().FirstElement())
        if element is not None:
            for parameter in element.Parameters:
                name = safe(lambda: parameter.Definition.Name)
                if name and name not in found:
                    found[name] = parameter.Id
    return sorted(found.items(), key=lambda item: item[0].lower())


# =============================================================================
# Transactions: one group for the session, one transaction per edit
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
        self.temp_views = []            # preview schedules to delete
        self.closed = False
        self.report = None              # schedules updated on finish
        self.update_requested = False

    def run(self, name, action):
        transaction = DB.Transaction(self.doc, name)
        options = transaction.GetFailureHandlingOptions()
        options.SetFailuresPreprocessor(WarningSwallower())
        transaction.SetFailureHandlingOptions(options)
        transaction.Start()
        try:
            result = action()
            status = transaction.Commit()
        except Exception:
            if transaction.GetStatus() == DB.TransactionStatus.Started:
                transaction.RollBack()
            raise
        if status != DB.TransactionStatus.Committed:
            raise Exception("Revit did not accept the change.")
        return result

    def edit(self, label, template, action):
        """Every edit gets its own TransactionGroup, nested inside the group
        of the edit before it, and the group is left open. Undo rolls the
        innermost group back, so Revit itself restores exactly what that
        edit changed - no copies of table data are kept (Revit invalidates
        those as soon as the template changes)."""
        group = DB.TransactionGroup(self.doc, label)
        group.Start()
        try:
            self.run(label, action)
        except Exception:
            group.RollBack()
            raise
        entry = {"label": label, "group": group, "time": now_text(),
                 "template_key": element_id_value(template.Id),
                 "template_name": template.Name}
        self.history.append(entry)
        return entry

    def undo_last(self):
        entry = self.history.pop()
        try:
            entry["group"].RollBack()
        except Exception:
            self.history.append(entry)
            raise
        return entry

    def finish(self, keep, update_views=False):
        """Close the nested edit groups innermost first, then the session
        group: Assimilate (keep, one undo step in Revit) or RollBack.
        update_views: first re-generate the panel schedules that use an
        edited template (and check them), so the changes show in them."""
        if self.closed:
            return
        self.closed = True
        if not keep:
            for entry in reversed(self.history):
                try:
                    entry["group"].RollBack()
                except Exception:
                    pass
            self.group.RollBack()
            return
        live = [view_id for view_id in self.temp_views
                if self.doc.GetElement(view_id) is not None]
        if live:
            def delete():
                for view_id in live:
                    try:
                        self.doc.Delete(view_id)
                    except Exception:
                        pass
            try:
                self.run("Delete preview schedules", delete)
            except Exception:
                pass
        self.update_requested = bool(update_views)
        if update_views and self.history:
            keys = set(entry["template_key"] for entry in self.history)
            views = schedules_using(self.doc, keys)
            if views:
                try:
                    self.report = self.run(
                        "Update panel schedules from templates",
                        lambda: update_schedules(self.doc, views))
                except Exception as error:
                    self.report = [{"name": "panel schedules",
                                    "error": str(error), "before": 0,
                                    "synced": 0, "diffs": [],
                                    "skipped": []}]
        for entry in reversed(self.history):
            entry["group"].Assimilate()
        self.group.Assimilate()


# =============================================================================
# Window
# =============================================================================
FORM_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Panel Schedule Template Editor" Width="1500" Height="900"
        MinWidth="1100" MinHeight="650"
        WindowStartupLocation="CenterScreen" Background="#EEF1F6"
        FontFamily="Segoe UI" FontSize="12" Foreground="#1F2937"
        UseLayoutRounding="True"
        PreviewKeyDown="on_window_key" PreviewTextInput="on_text_input"
        PreviewMouseLeftButtonUp="on_mouse_up" Closing="on_closing">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E2E8F0"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="10"/>
      <Setter Property="Padding" Value="14,12"/>
      <Setter Property="Margin" Value="0,0,0,10"/>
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
      <Setter Property="Margin" Value="0,0,8,0"/>
    </Style>
    <Style x:Key="Caption" TargetType="TextBlock">
      <Setter Property="FontSize" Value="11"/>
      <Setter Property="Foreground" Value="#64748B"/>
      <Setter Property="VerticalAlignment" Value="Center"/>
      <Setter Property="TextWrapping" Value="Wrap"/>
    </Style>
    <Style TargetType="TextBox">
      <Setter Property="Padding" Value="6,4"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style TargetType="ComboBox">
      <Setter Property="Height" Value="28"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style TargetType="Button">
      <Setter Property="Background" Value="#F1F5F9"/>
      <Setter Property="BorderBrush" Value="#CBD5E1"/>
      <Setter Property="Foreground" Value="#1F2937"/>
      <Setter Property="Padding" Value="10,5"/>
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
    <Style x:Key="Tool" TargetType="ToggleButton">
      <Setter Property="Width" Value="32"/>
      <Setter Property="Height" Value="28"/>
      <Setter Property="Margin" Value="0,0,4,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="ToggleButton">
            <Border x:Name="bd" Background="#F1F5F9" BorderBrush="#CBD5E1"
                    BorderThickness="1" CornerRadius="6">
              <ContentPresenter HorizontalAlignment="Center"
                                VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsChecked" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#DBEAFE"/>
                <Setter TargetName="bd" Property="BorderBrush" Value="#3B82F6"/>
              </Trigger>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Opacity" Value="0.8"/>
              </Trigger>
              <Trigger Property="IsEnabled" Value="False">
                <Setter TargetName="bd" Property="Opacity" Value="0.35"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
  </Window.Resources>

  <Grid Margin="14">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <!-- ============ header ============ -->
    <Grid Margin="2,0,2,12">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <StackPanel>
        <TextBlock Text="Panel Schedule Template Editor" FontSize="20"
                   FontWeight="SemiBold" Foreground="#0F172A"/>
        <TextBlock Style="{StaticResource Caption}" Margin="0,2,0,0"
                   Text="Edit on the left or click straight into the schedule on the right. Nothing is kept until you press Apply."/>
      </StackPanel>
      <Border Grid.Column="1" Background="#DBEAFE" CornerRadius="16"
              Padding="12,6" VerticalAlignment="Center">
        <CheckBox x:Name="cb_autosuggest" IsChecked="True"
                  VerticalContentAlignment="Center"
                  Click="on_autosuggest_click"
                  ToolTip="Suggest parameters and labels while typing in a cell">
          <TextBlock Text="Auto-suggest" FontWeight="SemiBold"
                     Foreground="#1D4ED8"/>
        </CheckBox>
      </Border>
    </Grid>

    <!-- ============ editor | schedule ============ -->
    <Grid Grid.Row="1">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="430" MinWidth="380"/>
        <ColumnDefinition Width="10"/>
        <ColumnDefinition Width="*" MinWidth="500"/>
      </Grid.ColumnDefinitions>

      <!-- ===== EDITOR ===== -->
      <ScrollViewer VerticalScrollBarVisibility="Auto" Padding="0,0,4,0">
        <StackPanel>

          <!-- template -->
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <DockPanel Margin="0,0,0,10">
                <Border DockPanel.Dock="Right" Background="#F1F5F9"
                        CornerRadius="10" Padding="8,2">
                  <TextBlock x:Name="lbl_kind" FontSize="11"
                             Foreground="#475569"/>
                </Border>
                <TextBlock Text="Template" Style="{StaticResource Heading}"/>
              </DockPanel>
              <ComboBox x:Name="cb_template"
                        SelectionChanged="on_template_changed"/>
              <Grid Margin="0,8,0,0">
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="Auto"/>
                  <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <TextBlock Text="Name" Style="{StaticResource Label}"/>
                <TextBox x:Name="tb_name" Grid.Column="1"
                         KeyDown="on_name_key" LostFocus="on_name_lost_focus"
                         ToolTip="Press Enter to rename"/>
              </Grid>
              <TextBlock x:Name="lbl_usage" Style="{StaticResource Caption}"
                         Margin="0,6,0,0"/>
              <WrapPanel Margin="0,8,0,0">
                <Button x:Name="btn_update_views" Click="on_update_views"
                        Margin="0,0,6,4" Content="Update panel schedules now"
                        ToolTip="Re-apply this template to every panel schedule that uses it, so they show the template's changes (same as Revit's Apply Template). Undo works."/>
                <Button Content="Check schedules" Click="on_check_views"
                        Margin="0,0,6,4"
                        ToolTip="Compare the panel schedules that use this template with it, cell by cell, and list what is different"/>
                <Button Content="Apply to other schedules..."
                        Click="on_assign_views" Margin="0,0,6,4"
                        Style="{StaticResource Ghost}"
                        ToolTip="Switch other panel schedules (same panel type) to this template"/>
                <Button Content="Copy whole template from..."
                        Click="on_copy_whole_template" Margin="0,0,0,4"
                        Style="{StaticResource Ghost}"
                        ToolTip="Make this template's table the same as another template's - every cell, WITH the formulas' text, rows, columns and options - like Revit's Duplicate, but this template keeps its name and its panel schedules"/>
              </WrapPanel>
            </StackPanel>
          </Border>

          <!-- cell -->
          <Border Style="{StaticResource Card}" BorderBrush="#BFDBFE">
            <StackPanel>
              <DockPanel Margin="0,0,0,8">
                <Border DockPanel.Dock="Right" Background="#DBEAFE"
                        CornerRadius="10" Padding="8,2">
                  <TextBlock x:Name="lbl_cell_loc" FontSize="11"
                             FontWeight="SemiBold" Foreground="#1D4ED8"/>
                </Border>
                <TextBlock Text="Selected cell"
                           Style="{StaticResource Heading}"/>
              </DockPanel>
              <TextBlock x:Name="lbl_cell_kind" Style="{StaticResource Caption}"
                         Margin="0,0,0,6"/>
              <Grid>
                <TextBox x:Name="tb_cell" FontSize="13" Padding="8,6"
                         TextChanged="on_cell_text_changed"
                         PreviewKeyDown="on_cell_text_key"
                         GotKeyboardFocus="on_cell_text_focus"/>
                <TextBlock x:Name="ph_cell" IsHitTestVisible="False"
                           Foreground="#94A3B8" Margin="11,0,0,0"
                           VerticalAlignment="Center"
                           Text="Type a label or a parameter name..."/>
              </Grid>
              <TextBlock Style="{StaticResource Caption}" Margin="0,4,0,8"
                         Text="Enter applies. Suggestions: P = parameter (live value), T = text label."/>
              <WrapPanel>
                <ToggleButton x:Name="tg_bold" Style="{StaticResource Tool}"
                              Click="on_bold" ToolTip="Bold (Ctrl+B)">
                  <TextBlock Text="B" FontWeight="Bold"/>
                </ToggleButton>
                <ToggleButton x:Name="tg_italic" Style="{StaticResource Tool}"
                              Click="on_italic" ToolTip="Italic (Ctrl+I)">
                  <TextBlock Text="I" FontStyle="Italic" FontFamily="Georgia"/>
                </ToggleButton>
                <ToggleButton x:Name="tg_underline"
                              Style="{StaticResource Tool}"
                              Click="on_underline" ToolTip="Underline (Ctrl+U)"
                              Margin="0,0,12,0">
                  <TextBlock Text="U" TextDecorations="Underline"/>
                </ToggleButton>
                <ToggleButton x:Name="tg_left" Style="{StaticResource Tool}"
                              Click="on_align_left" ToolTip="Align left">
                  <TextBlock Text="&#x2261;" FontSize="14"
                             HorizontalAlignment="Left"/>
                </ToggleButton>
                <ToggleButton x:Name="tg_center" Style="{StaticResource Tool}"
                              Click="on_align_center" ToolTip="Align centre">
                  <TextBlock Text="&#x2630;" FontSize="11"/>
                </ToggleButton>
                <ToggleButton x:Name="tg_right" Style="{StaticResource Tool}"
                              Click="on_align_right" ToolTip="Align right"
                              Margin="0,0,12,0">
                  <TextBlock Text="&#x2261;" FontSize="14"
                             HorizontalAlignment="Right"/>
                </ToggleButton>
                <Button x:Name="btn_text_colour" Click="on_text_colour"
                        Padding="6,3" ToolTip="Text colour">
                  <StackPanel Orientation="Horizontal">
                    <TextBlock Text="Text" Margin="0,0,5,0"/>
                    <Border x:Name="sw_text" Width="14" Height="14"
                            CornerRadius="3" BorderBrush="#94A3B8"
                            BorderThickness="1" Background="Black"/>
                  </StackPanel>
                </Button>
              </WrapPanel>
              <!-- borders & shading (Revit: Appearance > Borders / Shading) -->
              <Border Background="#F8FAFC" BorderBrush="#E2E8F0"
                      BorderThickness="1" CornerRadius="8" Padding="8,8,8,6"
                      Margin="0,10,0,0">
                <StackPanel>
                  <TextBlock Text="Borders &amp; shading" FontWeight="SemiBold"
                             Foreground="#334155" Margin="0,0,0,6"/>
                  <Grid>
                    <Grid.ColumnDefinitions>
                      <ColumnDefinition Width="Auto"/>
                      <ColumnDefinition Width="*"/>
                    </Grid.ColumnDefinitions>
                    <TextBlock Text="Line style" Style="{StaticResource Caption}"
                               VerticalAlignment="Center" Margin="0,0,8,0"/>
                    <ComboBox x:Name="cb_line_style" Grid.Column="1"
                              ToolTip="Revit line style for the border buttons below. Pick &lt;Invisible lines&gt; to hide lines."/>
                  </Grid>
                  <WrapPanel x:Name="wp_borders" Margin="0,6,0,0"/>
                  <TextBlock x:Name="lbl_borders" Style="{StaticResource Caption}"
                             TextWrapping="Wrap" Margin="0,0,0,2"/>
                  <TextBlock Style="{StaticResource Caption}"
                             TextWrapping="Wrap" Margin="0,0,0,8"
                             Foreground="#94A3B8"
                             Text="In the schedule: dark lines = lines Revit draws; faint grey = no line in Revit (only a guide). To get lines in Revit, select the cells, pick a line style and click a border button."/>
                  <TextBlock Text="Cell shading - one click colours the selected cells"
                             Style="{StaticResource Caption}"
                             Margin="0,0,0,4"/>
                  <WrapPanel x:Name="wp_shades" Margin="0,0,0,4"/>
                  <WrapPanel>
                    <Button x:Name="btn_fill" Click="on_fill_colour"
                            Padding="6,3" Margin="0,0,4,4"
                            ToolTip="All colours and Custom... for the shading of the selected cells">
                      <StackPanel Orientation="Horizontal">
                        <TextBlock Text="More colours" Margin="0,0,5,0"/>
                        <Border x:Name="sw_fill" Width="14" Height="14"
                                CornerRadius="3" BorderBrush="#94A3B8"
                                BorderThickness="1" Background="White"/>
                      </StackPanel>
                    </Button>
                    <Button Content="No shading" Click="on_no_shading"
                            Margin="0,0,4,4"
                            ToolTip="Remove the shading of the selected cells (white)"/>
                    <Button Content="Banded rows" Click="on_band_rows"
                            Margin="0,0,0,4"
                            ToolTip="Shade every second row of the selected cells with the last shading colour (whole section when one cell is selected)"/>
                  </WrapPanel>
                  <Border x:Name="bd_canvas" Visibility="Collapsed"
                          Background="#FFFBEB" BorderBrush="#FCD34D"
                          BorderThickness="1" CornerRadius="6"
                          Padding="8,6" Margin="0,4,0,0">
                    <StackPanel>
                      <TextBlock x:Name="lbl_canvas" TextWrapping="Wrap"
                                 Foreground="#92400E" FontSize="11"/>
                      <Button x:Name="btn_canvas" Click="on_canvas_theme"
                              HorizontalAlignment="Left" Padding="8,3"
                              Margin="0,6,0,0"/>
                    </StackPanel>
                  </Border>
                </StackPanel>
              </Border>
              <StackPanel Orientation="Horizontal" Margin="0,8,0,0">
                <Button Content="Clear" Click="on_clear_cell"
                        Margin="0,0,6,0" ToolTip="Clear the selected cells (Del)"/>
                <Button Content="Suggest for this cell"
                        Click="on_suggest_for_cell"
                        Style="{StaticResource Ghost}"/>
              </StackPanel>
              <Border Background="#F8FAFC" BorderBrush="#E2E8F0"
                      BorderThickness="1" CornerRadius="8" Padding="8,8,8,6"
                      Margin="0,10,0,0">
                <StackPanel>
                  <WrapPanel>
                    <Button Content="Copy" Click="on_copy" Margin="0,0,4,4"
                            ToolTip="Copy the selected cells (Ctrl+C)"/>
                    <Button Content="Cut" Click="on_cut" Margin="0,0,4,4"
                            ToolTip="Copy, then clear the selected cells (Ctrl+X)"/>
                    <Button Content="Paste" Click="on_paste" Margin="0,0,4,4"
                            Style="{StaticResource Primary}"
                            ToolTip="Paste content and format (Ctrl+V)"/>
                    <Button Content="Paste content" Click="on_paste_content"
                            Margin="0,0,4,4"
                            ToolTip="Paste text / parameters only, keep the cells' format (Ctrl+Shift+V)"/>
                    <Button Content="Paste format" Click="on_paste_format"
                            Margin="0,0,0,4"
                            ToolTip="Paste only bold, italic, alignment, colours, font"/>
                    <Button Content="Copy to other templates..."
                            Click="on_copy_to_templates" Margin="0,0,4,4"
                            Style="{StaticResource Primary}"
                            ToolTip="Copy the selected cells - calculated values (formulas), parameters, text, format and merges - to the SAME place in other panel schedule templates, all at once"/>
                    <Button Content="Copy all formulas..."
                            Click="on_copy_all_formulas" Margin="0,0,0,4"
                            ToolTip="Find EVERY calculated value (formula) in this template - all sections, no selection needed - and copy them (with their labels if you like) to the same place in other templates"/>
                  </WrapPanel>
                  <TextBlock x:Name="lbl_clip" Style="{StaticResource Caption}"
                             TextWrapping="Wrap"
                             Text="Select several cells: Shift+click, drag or Shift+arrows. Drag a selection (or the blue frame of one cell) to move it - hold Ctrl when you let go to copy. Right-click a cell for more."/>
                </StackPanel>
              </Border>
            </StackPanel>
          </Border>

          <!-- rows & columns -->
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Text="Rows &amp; columns" Margin="0,0,0,10"
                         Style="{StaticResource Heading}"/>
              <Grid>
                <Grid.ColumnDefinitions>
                  <ColumnDefinition Width="64"/>
                  <ColumnDefinition Width="*"/>
                </Grid.ColumnDefinitions>
                <Grid.RowDefinitions>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="6"/>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="6"/>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="6"/>
                  <RowDefinition Height="Auto"/>
                  <RowDefinition Height="6"/>
                  <RowDefinition Height="Auto"/>
                </Grid.RowDefinitions>
                <TextBlock Text="Row" Style="{StaticResource Label}"/>
                <WrapPanel Grid.Column="1">
                  <Button Content="+ Above" Click="on_row_above"
                          Margin="0,0,4,0"/>
                  <Button Content="+ Below" Click="on_row_below"
                          Margin="0,0,4,0"/>
                  <Button Content="Delete" Click="on_row_delete"/>
                </WrapPanel>
                <TextBlock Grid.Row="2" Text="Column"
                           Style="{StaticResource Label}"/>
                <WrapPanel Grid.Row="2" Grid.Column="1">
                  <Button Content="+ Left" Click="on_col_left"
                          Margin="0,0,4,0"/>
                  <Button Content="+ Right" Click="on_col_right"
                          Margin="0,0,4,0"/>
                  <Button Content="Delete" Click="on_col_delete"/>
                </WrapPanel>
                <TextBlock Grid.Row="4" Text="Width"
                           Style="{StaticResource Label}"/>
                <StackPanel Grid.Row="4" Grid.Column="1"
                            Orientation="Horizontal">
                  <Button Content="&#x2212;" Click="on_width_minus"
                          Width="30"/>
                  <TextBox x:Name="tb_width" Width="70" Margin="4,0"
                           KeyDown="on_width_key" TextAlignment="Center"/>
                  <Button Content="+" Click="on_width_plus" Width="30"/>
                  <TextBlock Text="mm   column" Style="{StaticResource Caption}"
                             Margin="6,0,0,0"/>
                </StackPanel>
                <TextBlock Grid.Row="6" Text="Height"
                           Style="{StaticResource Label}"/>
                <StackPanel Grid.Row="6" Grid.Column="1"
                            Orientation="Horizontal">
                  <Button Content="&#x2212;" Click="on_height_minus"
                          Width="30"/>
                  <TextBox x:Name="tb_height" Width="70" Margin="4,0"
                           KeyDown="on_height_key" TextAlignment="Center"/>
                  <Button Content="+" Click="on_height_plus" Width="30"/>
                  <TextBlock Text="mm   row" Style="{StaticResource Caption}"
                             Margin="6,0,0,0"/>
                </StackPanel>
                <TextBlock Grid.Row="8" Text="Merge"
                           Style="{StaticResource Label}"/>
                <WrapPanel Grid.Row="8" Grid.Column="1">
                  <Button Content="Merge &#x2192;" Click="on_merge_right"
                          Margin="0,0,4,0"/>
                  <Button Content="Merge &#x2193;" Click="on_merge_down"
                          Margin="0,0,4,0"/>
                  <Button Content="Merge selected" Click="on_merge_selection"
                          Margin="0,0,4,0"
                          ToolTip="Merge all selected cells into one"/>
                  <Button Content="Unmerge" Click="on_unmerge"/>
                </WrapPanel>
              </Grid>
            </StackPanel>
          </Border>

          <!-- template options -->
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <TextBlock Text="Template options" Margin="0,0,0,8"
                         Style="{StaticResource Heading}"/>
              <StackPanel x:Name="sp_options"/>
            </StackPanel>
          </Border>

          <!-- change log -->
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <DockPanel Margin="0,0,0,6">
                <TextBlock x:Name="lbl_changes" DockPanel.Dock="Right"
                           Style="{StaticResource Caption}"/>
                <TextBlock Text="Change log" Style="{StaticResource Heading}"/>
              </DockPanel>
              <ListBox x:Name="lb_log" Height="120" BorderThickness="1"
                       BorderBrush="#E2E8F0" FontSize="11"/>
            </StackPanel>
          </Border>
        </StackPanel>
      </ScrollViewer>

      <GridSplitter Grid.Column="1" Width="10" HorizontalAlignment="Stretch"
                    Background="Transparent"/>

      <!-- ===== PANEL SCHEDULE ===== -->
      <Border Grid.Column="2" Style="{StaticResource Card}" Margin="0">
        <Grid>
          <Grid.RowDefinitions>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="*"/>
          </Grid.RowDefinitions>
          <Grid Margin="0,0,0,10">
            <Grid.ColumnDefinitions>
              <ColumnDefinition Width="Auto"/>
              <ColumnDefinition Width="*"/>
              <ColumnDefinition Width="Auto"/>
            </Grid.ColumnDefinitions>
            <TextBlock Text="Panel schedule" Style="{StaticResource Heading}"
                       Margin="0,0,14,0"/>
            <ComboBox x:Name="cb_source" Grid.Column="1" MaxWidth="420"
                      HorizontalAlignment="Left" MinWidth="260"
                      SelectionChanged="on_source_changed"
                      ToolTip="Show the template layout, or the schedule of a real panel"/>
            <StackPanel Grid.Column="2" Orientation="Horizontal">
              <TextBlock x:Name="lbl_render" Style="{StaticResource Caption}"
                         Foreground="#94A3B8" Margin="10,0,4,0"/>
              <TextBlock Text="Zoom" Style="{StaticResource Caption}"
                         Margin="10,0,6,0"/>
              <Slider x:Name="sl_zoom" Width="120" Minimum="0.5"
                      Maximum="2.5" Value="1" VerticalAlignment="Center"
                      ValueChanged="on_zoom_changed"/>
              <TextBlock x:Name="lbl_zoom" Text="100 %" Width="44"
                         Style="{StaticResource Caption}" Margin="6,0,0,0"/>
              <Button Content="Refresh" Style="{StaticResource Ghost}"
                      Click="on_refresh"/>
            </StackPanel>
          </Grid>
          <ScrollViewer x:Name="sv_preview" Grid.Row="1"
                        HorizontalScrollBarVisibility="Auto"
                        VerticalScrollBarVisibility="Auto"
                        Background="#E5E7EB" Focusable="True"
                        PreviewMouseWheel="on_preview_wheel">
            <Border Background="White" Margin="24" Padding="22"
                    BorderBrush="#CBD5E1" BorderThickness="1"
                    CornerRadius="2"
                    HorizontalAlignment="Center" VerticalAlignment="Top">
              <!-- no DropShadowEffect here: an effect on a big panel makes
                   WPF redraw the whole schedule on every hover / click -->
              <StackPanel x:Name="sp_preview"
                          MouseLeftButtonDown="on_preview_down"
                          MouseRightButtonUp="on_preview_right"
                          MouseMove="on_preview_move"
                          MouseLeave="on_preview_leave"/>
            </Border>
          </ScrollViewer>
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
        <CheckBox x:Name="cb_update_views" IsChecked="True"
                  VerticalAlignment="Center" Margin="0,0,14,0"
                  Content="Update panel schedules on Apply"
                  ToolTip="On Apply, every panel schedule that uses an edited template is re-generated from it (like Revit's Apply Template), so your changes show in Revit. Changes typed directly into those schedules are replaced by the template."/>
        <Button x:Name="btn_undo" Content="Undo  (Ctrl+Z)" Click="on_undo"
                Margin="0,0,8,0"/>
        <Button Content="Discard" Click="on_cancel" Margin="0,0,8,0"
                MinWidth="90"
                ToolTip="Close and throw all changes away (asks first)"/>
        <Button Content="Apply to Revit &amp; Close" Click="on_apply"
                Style="{StaticResource Primary}" MinWidth="150"
                ToolTip="Keep the changes in the template and update the panel schedules (Ctrl+S)"/>
      </StackPanel>
    </Grid>

    <!-- ============ popups ============ -->
    <Popup x:Name="ac_popup" StaysOpen="False" AllowsTransparency="True"
           Placement="Bottom">
      <Border Background="White" BorderBrush="#CBD5E1" BorderThickness="1"
              CornerRadius="8" Padding="4" Margin="0,4,10,10" MinWidth="340">
        <Border.Effect>
          <DropShadowEffect BlurRadius="14" ShadowDepth="2" Opacity="0.25"/>
        </Border.Effect>
        <StackPanel>
          <TextBlock x:Name="ac_header" Style="{StaticResource Caption}"
                     Margin="8,4,8,4"/>
          <ListBox x:Name="ac_list" BorderThickness="0" MaxHeight="300"
                   Focusable="False"
                   PreviewMouseLeftButtonDown="on_ac_mouse"/>
          <TextBlock Style="{StaticResource Caption}" Margin="8,4,8,2"
                     FontSize="10"
                     Text="Up/Down to move - Enter or Tab to use - Esc to close"/>
        </StackPanel>
      </Border>
    </Popup>

    <Popup x:Name="palette_popup" StaysOpen="False" AllowsTransparency="True"
           Placement="Bottom">
      <Border Background="White" BorderBrush="#CBD5E1" BorderThickness="1"
              CornerRadius="8" Padding="8" Margin="0,4,10,10">
        <Border.Effect>
          <DropShadowEffect BlurRadius="14" ShadowDepth="2" Opacity="0.25"/>
        </Border.Effect>
        <StackPanel>
          <TextBlock x:Name="palette_title" Style="{StaticResource Caption}"
                     Margin="2,0,0,6"/>
          <WrapPanel x:Name="palette_panel" Width="174"/>
          <Button Content="Custom..." Click="on_palette_custom"
                  Padding="8,3" Margin="0,8,0,0"
                  HorizontalAlignment="Left"/>
        </StackPanel>
      </Border>
    </Popup>
  </Grid>
</Window>
"""


class PanelScheduleEditor(forms.WPFWindow):
    def __init__(self, templates, settings):
        forms.WPFWindow.__init__(self, FORM_XAML, literal_string=True,
                                 handle_esc=False)
        self.Title = u"{}  \u00B7  v{}".format(TITLE, VERSION)
        self.templates = templates
        self.session = EditSession(doc)
        self.template = None
        self.applied = False
        self.save_check = []            # (template name, cells lost) on close
        self.shaded = {}                # template name -> shaded cells
        self.canvas_switched = False    # canvas theme changed by the editor
        self.loading = False
        self.sel = None                 # (section name, row, column)
        self.sel_end = None             # (row, column) other range corner
        self.drag_mode = None           # None / "select" / "move"
        self.drag_origin = None         # cell the move drag started on
        self.drag_target = None         # cell under the mouse while moving
        self.drag_source = []           # cells being moved
        self.painted = {}               # cell -> selection look drawn
        self.preview_keys = []          # cells showing the green drop hint
        self.hover_key = None           # cell under the mouse
        self.sel_box = None             # see-through multi-selection box
        self.line_styles = []           # Revit line styles for borders
        self.line_style_lookup = {}     # style / category id -> style
        self.last_shade = "#E5E7EB"     # used by "Banded rows"
        self.clip = None                # last copied cells (plain values)
        self.layout = []                # sections as drawn
        self.cells = {}                 # (section, row, col) -> cell info
        self.inline_box = None
        self.inline_done = False
        self.ac_target = None
        self.suppress_ac = False
        self.palette_mode = None
        self.sources = []
        self.source_choice = {}         # template key -> source index
        self.temp_views = {}            # (template key, panel key) -> view
        self.temp_dirty = set()
        self.real_fresh = set()         # real schedules regenerated since
        self.render_count = 0           # the last edit (preview)

        self.cb_autosuggest.IsChecked = settings.get("autosuggest", True)
        self.cb_update_views.IsChecked = settings.get("update_views", True)
        self.parameters = {
            "equipment": collect_parameters(
                DB.BuiltInCategory.OST_ElectricalEquipment),
            "circuit": collect_parameters(
                DB.BuiltInCategory.OST_ElectricalCircuit),
        }
        self.parameter_names = {}
        for items in self.parameters.values():
            for name, parameter_id in items:
                self.parameter_names[element_id_value(parameter_id)] = name
        self.collect_panels()
        self.build_palette()
        self.build_context_menu()
        self.line_styles = collect_line_styles(doc)
        for style in self.line_styles:
            self.line_style_lookup[style["id"]] = style
            self.line_style_lookup.setdefault(style["category_id"], style)
        self.build_border_tools()
        self.show_canvas_theme()

        for template in templates:
            self.cb_template.Items.Add(u"{}   \u00B7  {}".format(
                template.Name, template_kind(template)))
        start = 0
        for index, template in enumerate(templates):
            if template.Name == settings.get("last_template"):
                start = index
        self.cb_template.SelectedIndex = start     # -> load_template
        self.update_footer()
        self.set_status("Click a cell in the schedule to edit it. "
                        "Double-click or start typing to edit in place.")

    # ------------------------------------------------------------- data
    def collect_panels(self):
        self.panel_views = {}           # panel key -> PanelScheduleView
        self.usage = {}                 # template key -> count
        for view in DB.FilteredElementCollector(doc).OfClass(
                PanelScheduleView):
            try:
                if not is_real_schedule(view):
                    continue
                panel_id = view.GetPanel()
                template_key = element_id_value(view.GetTemplate())
                self.panel_views[element_id_value(panel_id)] = view
                self.usage[template_key] = self.usage.get(template_key, 0) + 1
            except Exception:
                continue
        self.panels = []
        for panel in (DB.FilteredElementCollector(doc)
                      .OfCategory(DB.BuiltInCategory.OST_ElectricalEquipment)
                      .WhereElementIsNotElementType()):
            if isinstance(panel, DB.FamilyInstance):
                self.panels.append(panel)
        self.panels.sort(key=lambda p: panel_display_name(p).lower())

    # ----------------------------------------------------------- palette
    def build_palette(self):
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

    def on_fill_colour(self, sender, args):
        self.open_palette("fill", self.btn_fill, "Background colour")

    def on_text_colour(self, sender, args):
        self.open_palette("text", self.btn_text_colour, "Text colour")

    def open_palette(self, mode, target, title):
        if not self.require_cell():
            return
        self.palette_mode = mode
        self.palette_title.Text = title
        self.palette_popup.PlacementTarget = target
        self.palette_popup.IsOpen = True

    def on_palette_pick(self, sender, args):
        self.palette_popup.IsOpen = False
        self.apply_colour(hex_to_revit(sender.Tag), sender.Tag)

    def on_palette_custom(self, sender, args):
        self.palette_popup.IsOpen = False
        from System.Windows.Forms import ColorDialog, DialogResult
        dialog = ColorDialog()
        dialog.FullOpen = True
        if dialog.ShowDialog() == DialogResult.OK:
            c = dialog.Color
            self.apply_colour(DB.Color(c.R, c.G, c.B),
                              "#{:02X}{:02X}{:02X}".format(c.R, c.G, c.B))

    def apply_colour(self, colour, label):
        if self.palette_mode == "fill":
            if label.startswith("#"):
                self.last_shade = label
            self.edit_style("Shading " + label, background=colour)
        else:
            self.edit_style("Text colour " + label, text_colour=colour)

    # ------------------------------------------------ borders & shading
    def build_border_tools(self):
        for style in self.line_styles:
            sample = Border()
            sample.Width = 30
            sample.Height = max(1.0, line_px(style["weight"]))
            sample.Background = rgb_brush(FAINT_RGB if style["invisible"]
                                          else style["rgb"])
            sample.VerticalAlignment = VerticalAlignment.Center
            sample.Margin = Thickness(0, 0, 8, 0)
            label = TextBlock()
            label.Text = style["name"]
            row = StackPanel()
            row.Orientation = Orientation.Horizontal
            row.Children.Add(sample)
            row.Children.Add(label)
            item = ComboBoxItem()
            item.Content = row
            self.cb_line_style.Items.Add(item)
        names = [style["name"].lower() for style in self.line_styles]
        if "medium lines" in names:
            self.cb_line_style.SelectedIndex = names.index("medium lines")
        elif self.line_styles:
            self.cb_line_style.SelectedIndex = 0
        for preset, tip in BORDER_PRESETS:
            button = Button()
            button.Content = border_icon(preset)
            button.Width = 30
            button.Height = 26
            button.Padding = Thickness(0)
            button.Margin = Thickness(0, 0, 4, 4)
            button.Tag = preset
            button.ToolTip = tip
            button.Click += self.on_border_preset
            self.wp_borders.Children.Add(button)
        if not self.line_styles:
            self.lbl_borders.Text = "No line styles found in this model."
        for hex_colour in SHADES:
            swatch = Button()
            swatch.Width = 22
            swatch.Height = 22
            swatch.Margin = Thickness(0, 0, 3, 3)
            swatch.Padding = Thickness(0)
            swatch.Background = brush(hex_colour)
            swatch.BorderBrush = brush("#94A3B8")
            swatch.Tag = hex_colour
            swatch.ToolTip = u"Shade the selected cells {}".format(hex_colour)
            swatch.Click += self.on_shade_pick
            self.wp_shades.Children.Add(swatch)

    def show_canvas_theme(self):
        """Warn when Revit's canvas is dark: Revit then shows panel schedule
        shading darker on screen, so it looks like it did not arrive."""
        theme = canvas_theme()
        if theme == "Dark":
            self.bd_canvas.Visibility = System.Windows.Visibility.Visible
            self.lbl_canvas.Text = (
                u"Your Revit canvas is DARK. Revit then shows panel "
                u"schedule shading darker on screen - light shades look "
                u"like no shading. The colour is still in the schedule and "
                u"prints normally.")
            self.btn_canvas.Content = "Show Light canvas in Revit"
            self.btn_canvas.ToolTip = ("Same as View tab > Canvas Theme > "
                                       "Light. Switch back there any time.")
        elif theme == "Light" and getattr(self, "canvas_switched", False):
            self.bd_canvas.Visibility = System.Windows.Visibility.Visible
            self.lbl_canvas.Text = (
                u"Revit's canvas is now Light - panel schedules show the real "
                u"shading colours (you will see it after closing the "
                u"editor).")
            self.btn_canvas.Content = "Back to dark canvas"
            self.btn_canvas.ToolTip = "Same as View tab > Canvas Theme > Dark."
        else:
            self.bd_canvas.Visibility = System.Windows.Visibility.Collapsed

    def on_canvas_theme(self, sender, args):
        dark = canvas_theme() != "Dark"
        try:
            set_canvas_theme(dark)
        except Exception as error:
            self.set_status(u"Revit did not switch the canvas ({}) - use "
                            u"View tab > Canvas Theme.".format(error), "warn")
            return
        self.canvas_switched = True
        self.show_canvas_theme()
        self.set_status(u"Revit canvas switched to {}.".format(
            canvas_theme() or ("Dark" if dark else "Light")), "ok")

    def check_shading(self, name, cells, rgb):
        """Read the shading back from the template after an edit and say so
        when Revit did not keep it."""
        try:
            lost = shading_not_kept(self.template, name, cells, rgb)
        except Exception:
            return
        if lost:
            self.set_status(u"Revit did not keep the shading of {} of {} "
                            u"cell(s) in the template.".format(
                                len(lost), len(cells)), "err")
        elif rgb != (255, 255, 255) and canvas_theme() == "Dark":
            self.set_status(u"\u2714 Shading saved in the template. Your "
                            u"Revit canvas is dark, so Revit shows it darker "
                            u"on screen - see the note under Cell shading.",
                            "ok")

    def on_shade_pick(self, sender, args):
        self.palette_mode = "fill"
        self.apply_colour(hex_to_revit(sender.Tag), sender.Tag)

    def current_line_style(self):
        index = self.cb_line_style.SelectedIndex
        if 0 <= index < len(self.line_styles):
            return self.line_styles[index]
        return None

    def on_border_preset(self, sender, args):
        self.apply_borders(sender.Tag)

    def border_plan(self, preset, keys):
        """{(row, col) anchor: sides} for a preset on the selected cells.
        Lines on the selection's outside are shared with the neighbouring
        cells, so those get the same style (Revit and the preview agree)."""
        name = self.sel[0]
        top, left, bottom, right = self.selection_bounds(keys)
        plan = {}

        def add(row, col, side):
            info = self.cells.get((name, row, col))
            if info is not None and info["editable"]:
                plan.setdefault((info["row"], info["col"]), set()).add(side)
        for key in keys:
            info = self.cells[key]
            outer = {"Top": info["row"] == top,
                     "Bottom": info["last_row"] == bottom,
                     "Left": info["col"] == left,
                     "Right": info["last_col"] == right}
            for side in BORDER_SIDES:
                if preset == "all":
                    wanted = True
                elif preset == "outside":
                    wanted = outer[side]
                elif preset == "inside":
                    wanted = not outer[side]
                else:
                    wanted = outer[side] and side.lower() == preset
                if wanted:
                    add(info["row"], info["col"], side)
        if preset in ("all", "outside", "top"):
            for col in range(left, right + 1):
                add(top - 1, col, "Bottom")
        if preset in ("all", "outside", "bottom"):
            for col in range(left, right + 1):
                add(bottom + 1, col, "Top")
        if preset in ("all", "outside", "left"):
            for row in range(top, bottom + 1):
                add(row, left - 1, "Right")
        if preset in ("all", "outside", "right"):
            for row in range(top, bottom + 1):
                add(row, right + 1, "Left")
        return plan

    def apply_borders(self, preset):
        if not self.require_cell():
            return
        style = self.current_line_style()
        if style is None:
            self.set_status("No line styles found in this model.", "warn")
            return
        keys = [k for k in self.selection_cells()
                if self.cells[k]["editable"]]
        if not keys:
            return
        name = self.sel[0]
        plan = self.border_plan(preset, keys)
        element_id = style["element_id"]

        def mutate(data):
            section = self.section_of(data, name)
            for (row, col), sides in plan.items():
                cell_style = section.GetTableCellStyle(row, col)
                options = cell_style.GetCellStyleOverrideOptions()
                for side in sides:
                    prop = "Border{}LineStyle".format(side)
                    setattr(options, prop, True)
                    setattr(cell_style, prop, element_id)
                cell_style.SetCellStyleOverrideOptions(options)
                section.SetCellStyle(row, col, cell_style)
        label = dict(BORDER_PRESETS)[preset].split(" - ")[0]
        label = u"{}: {}".format(label, style["name"])
        if len(keys) > 1:
            label += " ({} cells)".format(len(keys))
        # borders change the neighbours' lines too -> full redraw
        self.edit_table(label, mutate, keep_selection=self.sel)

    def on_no_shading(self, sender, args):
        self.edit_style("No shading", background=revit_colour(255, 255, 255))

    def on_band_rows(self, sender, args):
        if not self.require_cell():
            return
        name = self.sel[0]
        keys = [k for k in self.selection_cells()
                if self.cells[k]["editable"]]
        whole = len(keys) <= 1
        if whole:
            keys, seen = [], set()
            for key, info in sorted(self.cells.items()):
                anchor = (info["section"], info["row"], info["col"])
                if key[0] == name and info["editable"] \
                        and anchor not in seen:
                    seen.add(anchor)
                    keys.append(anchor)
        if not keys:
            return
        top = min(key[1] for key in keys)
        shade_hex = self.last_shade

        def mutate(data):
            section = self.section_of(data, name)
            shade = hex_to_revit(shade_hex)
            white = revit_colour(255, 255, 255)
            for _, row, col in keys:
                cell_style = section.GetTableCellStyle(row, col)
                options = cell_style.GetCellStyleOverrideOptions()
                options.BackgroundColor = True
                cell_style.BackgroundColor = (shade if (row - top) % 2 == 1
                                              else white)
                cell_style.SetCellStyleOverrideOptions(options)
                section.SetCellStyle(row, col, cell_style)
        ok = self.edit_table(u"Banded rows {} ({}{} cells)".format(
            shade_hex, "whole section, " if whole else "", len(keys)),
            mutate, keep_selection=self.sel, cells=keys)
        shaded = [(row, col) for _, row, col in keys if (row - top) % 2 == 1]
        if ok and shaded:
            self.check_shading(name, shaded, colour_rgb(
                hex_to_revit(shade_hex)))

    def border_summary(self, info):
        edges = info["look"]["edges"]
        parts = []
        for side in BORDER_SIDES:
            style = self.line_style_lookup.get(edges[side]) \
                if edges[side] is not None else None
            if style is not None:
                parts.append(u"{} {}".format(side.lower(), style["name"]))
        if not parts:
            return ("This cell: no border lines - Revit draws no line "
                    "around it (faint grey in the preview).")
        return u"This cell: " + u" \u00B7 ".join(parts)

    # ------------------------------------------------------- status/log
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
        block.Inlines.Add(time_run)
        block.Inlines.Add(Run(entry["label"]))
        self.lb_log.Items.Insert(0, block)

    def update_footer(self):
        count = len(self.session.history)
        self.btn_undo.IsEnabled = count > 0
        self.lbl_changes.Text = ("no changes yet" if not count else
                                 "{} change{}".format(
                                     count, "" if count == 1 else "s"))

    # ------------------------------------------------------- templates
    def on_template_changed(self, sender, args):
        if self.loading:
            return
        index = self.cb_template.SelectedIndex
        if 0 <= index < len(self.templates):
            self.load_template(self.templates[index])

    def load_template(self, template):
        self.commit_name()
        self.template = template
        self.lbl_kind.Text = template_kind(template)
        self.loading = True
        self.tb_name.Text = template.Name
        self.loading = False
        self.show_usage()
        self.sel = None
        self.fill_sources()
        self.build_options()

    def show_usage(self):
        uses = self.usage.get(element_id_value(self.template.Id), 0)
        self.lbl_usage.Text = ("Used by {} panel schedule{}.".format(
            uses, "" if uses == 1 else "s") if uses else
            "Not used by any panel schedule yet.")
        self.btn_update_views.IsEnabled = uses > 0
        self.btn_update_views.Content = (
            "Update {} panel schedule{} now".format(
                uses, "" if uses == 1 else "s") if uses
            else "Update panel schedules now")

    def schedules_changed(self):
        """After schedules were (re)generated or that was undone."""
        self.collect_panels()
        self.real_fresh = set()
        self.show_usage()
        self.fill_sources()

    def on_update_views(self, sender, args):
        template = self.template
        views = schedules_using(doc, {element_id_value(template.Id)})
        if not views:
            self.set_status("No panel schedule uses this template.", "warn")
            return
        report = {}

        def action():
            report["result"] = update_schedules(doc, views)
            if all(result["error"] for result in report["result"]):
                raise Exception(report["result"][0]["error"])
        if self.do_edit("Update {} panel schedule{} from the template".format(
                len(views), "" if len(views) == 1 else "s"), action):
            self.show_schedule_report(report["result"], "updated")
        self.schedules_changed()

    def on_check_views(self, sender, args):
        template = self.template
        views = schedules_using(doc, {element_id_value(template.Id)})
        if not views:
            used = templates_in_use(doc)
            forms.alert(
                u"No panel schedule uses \u201C{}\u201D.".format(
                    template.Name),
                sub_msg=(u"Panel schedules in this model use: " + u", ".join(
                    u"{} ({})".format(name, count) for name, count in
                    sorted(used.items())) + u".\nUse \u201CApply to other "
                    u"schedules...\u201D to switch them to this template.")
                if used else "This model has no panel schedules yet.",
                title=TITLE)
            return
        results = []
        for view in views:
            result = {"name": safe(lambda: view.Name, "?"), "error": None,
                      "before": 0, "synced": 0, "diffs": [], "skipped": []}
            try:
                result["diffs"], result["skipped"] = compare_schedule(
                    template, view)
                result["checked"] = True
            except Exception as error:
                result["skipped"].append(u"could not compare: {}".format(
                    error))
            results.append(result)
        self.show_schedule_report(results, "checked")

    def show_schedule_report(self, results, verb):
        lines = schedule_report(results, self.line_style_lookup)
        bad = [r for r in results if r["error"] or r["diffs"]]
        unchecked = [r for r in results if not r["error"]
                     and not r.get("checked")]
        if not bad and unchecked:
            self.set_status(u"{} panel schedule(s) {}, {} could not be "
                            u"checked".format(len(results), verb,
                                              len(unchecked)), "warn")
            forms.alert(u"{} panel schedule(s) could not be checked against "
                        u"the template.".format(len(unchecked)),
                        expanded=u"\n".join(lines), title=TITLE)
            return
        notes = shading_notes({self.template.Name: shaded_cells(safe(
            lambda: template_signature(self.template)))})
        dark_note = DARK_CANVAS_NOTE if notes and canvas_theme() == "Dark" \
            else None
        if not bad:
            self.set_status(u"\u2714 {} panel schedule{} {} - all match the "
                            u"template".format(len(results), "" if len(
                                results) == 1 else "s", verb), "ok")
            if verb == "checked" or dark_note:
                forms.alert(u"All {} panel schedule(s) match the template "
                            u"(text, shading, fonts, borders, merges)."
                            .format(len(results)), sub_msg=dark_note,
                            expanded=u"\n".join(lines + notes), title=TITLE)
            return
        self.set_status(u"{} of {} panel schedule(s) differ from the "
                        u"template".format(len(bad), len(results)), "warn")
        hint = (u"Press \u201CUpdate panel schedules now\u201D (or Apply "
                u"with \u201CUpdate panel schedules on Apply\u201D ticked) to "
                u"push the template into them." if verb == "checked" else
                u"Revit did not take these changes into the schedules. "
                u"Please send this list to the person supporting the tool.")
        forms.alert(u"{} of {} panel schedule(s) differ from the template."
                    .format(len(bad), len(results)), sub_msg=hint,
                    expanded=u"\n".join(lines + notes), title=TITLE)

    def on_assign_views(self, sender, args):
        template = self.template
        key = element_id_value(template.Id)
        kind = template_kind(template)
        choices = {}
        for view in DB.FilteredElementCollector(doc).OfClass(
                PanelScheduleView):
            try:
                if not is_real_schedule(view):
                    continue
                current = doc.GetElement(view.GetTemplate())
                if current is not None and (
                        element_id_value(current.Id) == key
                        or template_kind(current) != kind):
                    continue
                label = u"{}   \u00B7  now: {}".format(
                    view.Name, current.Name if current is not None
                    else "no template")
                choices[label] = view
            except Exception:
                continue
        if not choices:
            self.set_status("No other {} schedules to switch to this "
                            "template.".format(kind.lower()), "warn")
            return
        picked = forms.SelectFromList.show(
            [forms.TemplateListItem(label) for label in sorted(choices)],
            title=u"Use \u201C{}\u201D for these panel schedules".format(
                template.Name),
            button_name="Apply template", multiselect=True)
        if not picked:
            return
        views = [choices[label] for label in picked if label in choices]
        template_id = template.Id
        report = {}

        def action():
            switched, failed = [], []
            for view in views:
                try:
                    view.GenerateInstanceFromTemplate(template_id)
                    switched.append(view)
                except Exception as error:
                    failed.append({"name": safe(lambda: view.Name, "?"),
                                   "error": str(error), "before": 0,
                                   "synced": 0, "diffs": [], "skipped": []})
            if not switched:
                raise Exception(failed[0]["error"])
            # same re-generate + cell-by-cell check as "Update now"
            report["result"] = update_schedules(doc, switched) + failed
        if self.do_edit(u"Apply template to {} panel schedule{}".format(
                len(views), "" if len(views) == 1 else "s"), action):
            self.show_schedule_report(report["result"],
                                      "switched to this template")
        self.schedules_changed()

    def commit_name(self):
        if self.template is None or self.loading:
            return
        name = (self.tb_name.Text or "").strip()
        template = self.template
        old = template.Name
        if not name or name == old:
            self.tb_name.Text = old
            return

        def action():
            template.Name = name
        if self.do_edit(u"Rename to \u201C{}\u201D".format(name), action):
            index = self.templates.index(template)
            self.loading = True
            self.cb_template.Items[index] = u"{}   \u00B7  {}".format(
                name, template_kind(template))
            self.cb_template.SelectedIndex = index
            self.loading = False
        else:
            self.tb_name.Text = old

    def on_name_key(self, sender, args):
        if args.Key == Key.Enter:
            self.commit_name()
            args.Handled = True

    def on_name_lost_focus(self, sender, args):
        self.commit_name()

    # ------------------------------------------------- template options
    def build_options(self):
        self.sp_options.Children.Clear()
        data = safe(lambda: self.template.GetTableData())
        if data is None:
            return
        rows = 0
        for prop in sorted(data.GetType().GetProperties(),
                           key=lambda p: p.Name):
            type_name = prop.PropertyType.FullName
            if (not prop.CanRead or not prop.CanWrite
                    or prop.GetIndexParameters().Length
                    or type_name not in ("System.Boolean", "System.Int32")):
                continue
            value = safe(lambda: prop.GetValue(data, None))
            if value is None:
                continue
            rows += 1
            if type_name == "System.Boolean":
                box = CheckBox()
                box.Content = pretty_name(prop.Name)
                box.IsChecked = bool(value)
                box.Margin = Thickness(0, 3, 0, 3)
                box.Tag = prop.Name
                box.Click += self.on_option_bool
                self.sp_options.Children.Add(box)
            else:
                line = Grid()
                for width in (GridLength(1, GridUnitType.Star),
                              GridLength(80)):
                    column = ColumnDefinition()
                    column.Width = width
                    line.ColumnDefinitions.Add(column)
                label = TextBlock()
                label.Text = pretty_name(prop.Name)
                label.VerticalAlignment = VerticalAlignment.Center
                line.Children.Add(label)
                box = TextBox()
                box.Text = str(value)
                box.Tag = prop.Name
                box.TextAlignment = System.Windows.TextAlignment.Center
                box.ToolTip = "Press Enter to apply"
                box.KeyDown += self.on_option_int
                Grid.SetColumn(box, 1)
                line.Children.Add(box)
                line.Margin = Thickness(0, 3, 0, 3)
                self.sp_options.Children.Add(line)
        if not rows:
            note = TextBlock()
            note.Text = "No editable options exposed by this Revit version."
            note.Foreground = brush("#64748B")
            self.sp_options.Children.Add(note)

    def set_option(self, name, value):
        def mutate(data):
            prop = data.GetType().GetProperty(name)
            prop.SetValue(data, value, None)
        self.edit_table(u"{} = {}".format(pretty_name(name), value), mutate)
        self.build_options()

    def on_option_bool(self, sender, args):
        self.set_option(sender.Tag, sender.IsChecked == True)

    def on_option_int(self, sender, args):
        if args.Key != Key.Enter:
            return
        args.Handled = True
        try:
            value = int(sender.Text.strip())
        except ValueError:
            self.set_status("Type a whole number.", "warn")
            return
        self.set_option(sender.Tag, value)

    # ------------------------------------------------------ edit core
    def do_edit(self, label, action):
        try:
            entry = self.session.edit(label, self.template, action)
        except Exception as error:
            self.set_status(u"Could not {}: {}".format(
                label[0].lower() + label[1:], error), "err")
            return False
        self.add_log(entry)
        self.update_footer()
        self.temp_dirty = set(self.temp_views.keys())
        self.real_fresh = set()
        self.set_status(u"\u2714 " + label, "ok")
        return True

    def edit_table(self, label, mutate, keep_selection=None, cells=None):
        """mutate(data) changes the template's table data, which is then
        written back - all inside one undoable edit. cells: the cells whose
        content / format changed - only those are redrawn (much faster than
        rebuilding the whole schedule). Structure changes pass None."""
        template = self.template

        def action():
            data = template.GetTableData()
            mutate(data)
            template.SetTableData(data)
        ok = self.do_edit(label, action)
        if ok and keep_selection is not None:
            self.sel = keep_selection
        if cells is not None and self.source_kind() == "template":
            try:
                self.refresh_cells(cells)
            except Exception:
                self.render()
        else:
            self.render()
        if not isinstance(Keyboard.FocusedElement, TextBox):
            self.sv_preview.Focus()     # arrows keep moving the selection
        return ok

    def require_cell(self, editable=True):
        if self.sel is None:
            self.set_status("Select a cell in the schedule first.", "warn")
            self.refresh_inspector()
            return False
        if editable and not self.sel_editable():
            self.set_status("This part of a real panel's schedule cannot be "
                            "mapped to the template - switch the source to "
                            "'Template layout' to edit it.", "warn")
            return False
        return True

    def sel_editable(self):
        info = self.cells.get(self.sel)
        return info is not None and info["editable"]

    def section_of(self, data, name):
        return data.GetSectionData(section_type(name))

    # cell content -----------------------------------------------------
    def apply_text(self, text):
        if not self.require_cell():
            return
        name, row, col = self.sel
        info = self.cells[self.sel]
        if not info["param"] and text == info["raw"]:
            return

        def mutate(data):
            section = self.section_of(data, name)
            try:
                section.SetCellType(row, col, DB.CellType.Text)
            except Exception:
                pass
            section.SetCellText(row, col, text)
        label = (u"Text \u201C{}\u201D in {} {}{}".format(
            text, name, column_letter(col - info["col0"]), row - info["row0"]
            + 1) if text else u"Clear {} {}{}".format(
            name, column_letter(col - info["col0"]), row - info["row0"] + 1))
        self.edit_table(label, mutate, keep_selection=self.sel,
                        cells=[(name, row, col)])

    def apply_parameter(self, parameter_id, parameter_label):
        if not self.require_cell():
            return
        name, row, col = self.sel
        category = (DB.BuiltInCategory.OST_ElectricalCircuit if name == "Body"
                    else DB.BuiltInCategory.OST_ElectricalEquipment)
        category_id = DB.ElementId(category)

        def mutate(data):
            section = self.section_of(data, name)
            section.SetCellParamIdAndCategoryId(row, col, parameter_id,
                                                category_id)
        info = self.cells[self.sel]
        self.edit_table(u"Parameter \u201C{}\u201D in {} {}{}".format(
            parameter_label, name, column_letter(col - info["col0"]),
            row - info["row0"] + 1), mutate, keep_selection=self.sel,
            cells=[(name, row, col)])

    def on_clear_cell(self, sender, args):
        self.clear_selection()

    def clear_selection(self, label=None):
        if not self.require_cell():
            return False
        name = self.sel[0]
        keys = [k for k in self.selection_cells()
                if self.cells[k]["editable"]]

        def mutate(data):
            section = self.section_of(data, name)
            for _, row, col in keys:
                try:
                    section.SetCellType(row, col, DB.CellType.Text)
                except Exception:
                    pass
                section.SetCellText(row, col, "")
        return self.edit_table(label or "Clear {} cell{}".format(
            len(keys), "" if len(keys) == 1 else "s"), mutate,
            keep_selection=self.sel, cells=keys)

    # cell style -------------------------------------------------------
    def edit_style(self, label, bold=None, italic=None, underline=None,
                   align=None, background=None, text_colour=None):
        if not self.require_cell():
            return
        name = self.sel[0]
        keys = [k for k in self.selection_cells()
                if self.cells[k]["editable"]]
        if len(keys) > 1:
            label += " ({} cells)".format(len(keys))

        def mutate(data):
            section = self.section_of(data, name)
            for _, row, col in keys:
                style_one(section, row, col)

        def style_one(section, row, col):
            style = section.GetTableCellStyle(row, col)
            options = style.GetCellStyleOverrideOptions()
            if bold is not None:
                options.Bold = True
                style.IsFontBold = bold
            if italic is not None:
                options.Italics = True
                style.IsFontItalic = italic
            if underline is not None:
                options.Underline = True
                style.IsFontUnderline = underline
            if align is not None:
                options.HorizontalAlignment = True
                style.FontHorizontalAlignment = getattr(
                    DB.HorizontalAlignmentStyle, align)
            if background is not None:
                options.BackgroundColor = True
                style.BackgroundColor = background
            if text_colour is not None:
                options.FontColor = True
                style.TextColor = text_colour
            style.SetCellStyleOverrideOptions(options)
            section.SetCellStyle(row, col, style)
        ok = self.edit_table(label, mutate, keep_selection=self.sel,
                             cells=keys)
        if ok and background is not None:
            self.check_shading(name, [(row, col) for _, row, col in keys],
                               colour_rgb(background))

    def on_bold(self, sender, args):
        self.toggle_style("bold")

    def on_italic(self, sender, args):
        self.toggle_style("italic")

    def on_underline(self, sender, args):
        self.toggle_style("underline")

    def toggle_style(self, what):
        if not self.require_cell():
            self.refresh_inspector()
            return
        name, row, col = self.sel
        # Read the style fresh from the template: objects read before an
        # edit or undo may no longer be valid.
        style = safe(lambda: self.template.GetTableData().GetSectionData(
            section_type(name)).GetTableCellStyle(row, col))
        current = {
            "bold": safe(lambda: style.IsFontBold, False),
            "italic": safe(lambda: style.IsFontItalic, False),
            "underline": safe(lambda: style.IsFontUnderline, False),
        }[what]
        self.edit_style("{} {}".format(what.capitalize(),
                                       "off" if current else "on"),
                        **{what: not current})

    def on_align_left(self, sender, args):
        self.edit_style("Align left", align="Left")

    def on_align_center(self, sender, args):
        self.edit_style("Align centre", align="Center")

    def on_align_right(self, sender, args):
        self.edit_style("Align right", align="Right")

    # rows / columns ---------------------------------------------------
    def structure_edit(self, label, operation, new_sel=None):
        if not self.require_cell():
            return
        name, row, col = self.sel

        def mutate(data):
            operation(self.section_of(data, name), row, col)
        self.edit_table(label, mutate,
                        keep_selection=new_sel(name, row, col) if new_sel
                        else self.sel)

    def on_row_above(self, sender, args):
        self.structure_edit("Insert row in " + self.sel_name(),
                            lambda s, r, c: s.InsertRow(r))

    def on_row_below(self, sender, args):
        self.structure_edit("Insert row in " + self.sel_name(),
                            lambda s, r, c: s.InsertRow(r + 1),
                            lambda n, r, c: (n, r + 1, c))

    def on_row_delete(self, sender, args):
        self.structure_edit("Delete row in " + self.sel_name(),
                            lambda s, r, c: s.RemoveRow(r),
                            lambda n, r, c: (n, max(r - 1, 0), c))

    def on_col_left(self, sender, args):
        self.structure_edit("Insert column in " + self.sel_name(),
                            lambda s, r, c: s.InsertColumn(c))

    def on_col_right(self, sender, args):
        self.structure_edit("Insert column in " + self.sel_name(),
                            lambda s, r, c: s.InsertColumn(c + 1),
                            lambda n, r, c: (n, r, c + 1))

    def on_col_delete(self, sender, args):
        self.structure_edit("Delete column in " + self.sel_name(),
                            lambda s, r, c: s.RemoveColumn(c),
                            lambda n, r, c: (n, r, max(c - 1, 0)))

    def sel_name(self):
        return self.sel[0] if self.sel else ""

    def size_edit(self, what, text=None, delta=None):
        if not self.require_cell():
            return
        info = self.cells[self.sel]
        current = info["width_mm"] if what == "width" else info["height_mm"]
        if text is not None:
            try:
                value = float(text.replace(",", ".").strip())
            except ValueError:
                self.set_status("Type a size in mm, e.g. 25.", "warn")
                return
        else:
            value = current + delta
        value = max(2.0, round(value, 1))
        feet = value / FEET_TO_MM
        if what == "width":
            operation = lambda s, r, c: s.SetColumnWidth(c, feet)
        else:
            operation = lambda s, r, c: s.SetRowHeight(r, feet)
        self.structure_edit("{} {} mm".format(
            "Column width" if what == "width" else "Row height", value),
            operation)

    def on_width_minus(self, sender, args):
        self.size_edit("width", delta=-2.0)

    def on_width_plus(self, sender, args):
        self.size_edit("width", delta=2.0)

    def on_width_key(self, sender, args):
        if args.Key == Key.Enter:
            self.size_edit("width", text=self.tb_width.Text)
            args.Handled = True

    def on_height_minus(self, sender, args):
        self.size_edit("height", delta=-1.0)

    def on_height_plus(self, sender, args):
        self.size_edit("height", delta=1.0)

    def on_height_key(self, sender, args):
        if args.Key == Key.Enter:
            self.size_edit("height", text=self.tb_height.Text)
            args.Handled = True

    def merge(self, label, grow_right, grow_down):
        def operation(section, row, col):
            top, left, bottom, right = merged_area(section, row, col)
            bottom += 1 if grow_down else 0
            right += 1 if grow_right else 0
            if (bottom > section.LastRowNumber
                    or right > section.LastColumnNumber):
                raise Exception("there is no cell to merge with")
            # a merge the new block only partly covers would block it
            for r in range(top, bottom + 1):
                for c in range(left, right + 1):
                    area = merged_area(section, r, c)
                    if area[0] < top or area[1] < left or \
                            area[2] > bottom or area[3] > right:
                        top, left = min(top, area[0]), min(left, area[1])
                        bottom = max(bottom, area[2])
                        right = max(right, area[3])
            merge_area(section, top, left, bottom, right)
        self.structure_edit(label, operation)

    def on_merge_right(self, sender, args):
        self.merge("Merge right", True, False)

    def on_merge_down(self, sender, args):
        self.merge("Merge down", False, True)

    def on_unmerge(self, sender, args):
        def operation(section, row, col):
            if not unmerge_area(section, row, col):
                raise Exception("this cell is not merged")
        self.structure_edit("Unmerge", operation)

    # ------------------------------------------------------------ sources
    def fill_sources(self):
        template = self.template
        key = element_id_value(template.Id)
        self.sources = [("template", None, "Template layout")]
        using, others = [], []
        for panel in self.panels:
            panel_key = element_id_value(panel.Id)
            view = self.panel_views.get(panel_key)
            if view is not None and element_id_value(
                    view.GetTemplate()) == key:
                using.append(("view", view, u"{}  \u00B7  uses this template"
                              .format(panel_display_name(panel))))
            elif view is None:
                others.append(("temp", panel, u"{}  \u00B7  temporary preview"
                               .format(panel_display_name(panel))))
        self.sources += using + others
        self.loading = True
        self.cb_source.Items.Clear()
        for kind, _, label in self.sources:
            item = ComboBoxItem()
            item.Content = label
            if kind == "template":
                item.FontWeight = FontWeights.SemiBold
            self.cb_source.Items.Add(item)
        self.cb_source.SelectedIndex = min(self.source_choice.get(key, 0),
                                           len(self.sources) - 1)
        self.loading = False
        self.render()

    def on_source_changed(self, sender, args):
        if self.loading or self.template is None:
            return
        self.source_choice[element_id_value(self.template.Id)] = \
            self.cb_source.SelectedIndex
        self.render()

    def current_view(self):
        """PanelScheduleView for the chosen source, or None (template)."""
        index = self.cb_source.SelectedIndex
        if not 0 <= index < len(self.sources):
            return None
        kind, obj, _ = self.sources[index]
        if kind == "view":
            key = element_id_value(obj.Id)
            if self.session.history and key not in self.real_fresh:
                # show what Revit will show after Apply: the schedule
                # re-generated from the edited template (undone with Cancel)
                self.session.run("Refresh panel schedule",
                                 lambda: regenerate_schedules([obj]))
                self.real_fresh.add(key)
            return obj
        if kind == "temp":
            key = (element_id_value(self.template.Id),
                   element_id_value(obj.Id))
            view = self.temp_views.get(key)
            if view is not None and not safe(lambda: view.IsValidObject,
                                             False):
                view = None             # its creation was undone
                del self.temp_views[key]
            if view is None:
                template_id = self.template.Id

                def create():
                    return PanelScheduleView.CreateInstanceView(
                        doc, template_id, obj.Id)
                view = self.session.run("Preview schedule", create)
                self.session.temp_views.append(view.Id)
                self.temp_views[key] = view
            elif key in self.temp_dirty:
                template_id = self.template.Id
                self.session.run("Refresh preview schedule",
                                 lambda: view.GenerateInstanceFromTemplate(
                                     template_id))
            self.temp_dirty.discard(key)
            return view
        return None

    # ------------------------------------------------------------- RENDER
    def source_kind(self):
        index = self.cb_source.SelectedIndex
        if 0 <= index < len(self.sources):
            return self.sources[index][0]
        return "template"

    def render(self):
        started = time.time()
        self.render_count += 1
        self.sp_preview.Children.Clear()
        self.cells = {}
        self.layout = []
        self.inline_box = None
        self.painted = {}
        self.preview_keys = []
        self.hover_key = None
        view = None
        try:
            view = self.current_view()
        except Exception as error:
            self.set_status("This panel cannot use the template: {}".format(
                error), "warn")
            self.loading = True
            self.cb_source.SelectedIndex = 0
            self.loading = False
            self.source_choice[element_id_value(self.template.Id)] = 0
        template_data = safe(lambda: self.template.GetTableData())
        data = safe(lambda: view.GetTableData()) if view else template_data
        if data is None:
            self.sp_preview.Children.Add(self.message(
                "Could not read this panel schedule."))
            return
        for name in SECTION_NAMES:
            section = safe(lambda: data.GetSectionData(section_type(name)))
            if section is None or safe(lambda: section.NumberOfRows, 0) <= 0:
                continue
            template_section = safe(lambda: template_data.GetSectionData(
                section_type(name)))
            editable = view is None or (
                template_section is not None
                and template_section.NumberOfRows == section.NumberOfRows
                and template_section.NumberOfColumns
                == section.NumberOfColumns)
            self.draw_section(name, section, view, editable)
        if self.sel not in self.cells:
            self.sel = self.first_cell()
            self.sel_end = None
        elif self.sel_end is not None and (
                self.sel[0], self.sel_end[0], self.sel_end[1]) \
                not in self.cells:
            self.sel_end = None
        self.paint_selection()
        self.refresh_inspector()
        count = len(set(id(info) for info in self.cells.values()))
        self.lbl_render.Text = u"{} cells \u00B7 {:.0f} ms".format(
            count, (time.time() - started) * 1000.0)

    def refresh_cells(self, keys):
        """Redraw just these cells after a content / format edit (template
        layout only - structure is unchanged, so they keep their place)."""
        started = time.time()
        self.render_count += 1
        self.inline_box = None
        data = self.template.GetTableData()
        sections, replaced = {}, {}
        for key in keys:
            old = self.cells.get(key)
            if old is None:
                continue
            anchor = (old["section"], old["row"], old["col"])
            if anchor in replaced:
                continue
            name = anchor[0]
            if name not in sections:
                sections[name] = data.GetSectionData(section_type(name))
            info = self.read_cell(name, section_type(name), sections[name],
                                  None, anchor[1], anchor[2])
            for field in ("editable", "row0", "col0", "width_mm",
                          "height_mm", "last_row", "last_col"):
                info[field] = old[field]
            stale = old.get("overlay")
            if stale is not None and stale.Parent is not None:
                stale.Parent.Children.Remove(stale)
            self.replace_border(info, old["border"])
            replaced[anchor] = (old, info)
        if replaced:
            new_for_old = dict((id(old), new) for old, new in replaced.values())
            for key, value in list(self.cells.items()):
                new = new_for_old.get(id(value))
                if new is not None:
                    self.cells[key] = new
            for anchor in replaced:
                self.painted.pop(anchor, None)
        self.paint_selection()
        self.refresh_inspector()
        self.lbl_render.Text = u"{} cell{} updated \u00B7 {:.0f} ms".format(
            len(replaced), "" if len(replaced) == 1 else "s",
            (time.time() - started) * 1000.0)

    def replace_border(self, info, old_border):
        """Draw info as a new cell in exactly old_border's grid slot."""
        border = self.cell_visual(info)
        Grid.SetRow(border, Grid.GetRow(old_border))
        Grid.SetColumn(border, Grid.GetColumn(old_border))
        Grid.SetRowSpan(border, Grid.GetRowSpan(old_border))
        Grid.SetColumnSpan(border, Grid.GetColumnSpan(old_border))
        grid = old_border.Parent
        index = grid.Children.IndexOf(old_border)
        grid.Children.RemoveAt(index)
        grid.Children.Insert(index, border)
        info["border"] = border
        self.apply_edges(info)

    def edge_look(self, style_id):
        """(thickness px, rgb, no line) of a border line style id.
        No line style (None) = Revit draws NO line there - panel schedules
        have no default grid, only the borders set in the template."""
        if style_id is None:
            return (0.0, FAINT_RGB, True)
        style = self.line_style_lookup.get(style_id)
        if style is None:
            return (1.0, GRID_RGB, False)       # a style we could not name
        return (line_px(style["weight"]), style["rgb"], style["invisible"])

    def shared_edge(self, own, other):
        """Line between two cells: a set style beats the default, a visible
        line beats an invisible one, then the heavier line wins."""
        if own is None or other is None:
            return self.edge_look(own if other is None else other)
        a, b = self.edge_look(own), self.edge_look(other)
        if a[2] != b[2]:
            return b if a[2] else a
        return a if a[0] >= b[0] else b

    def apply_edges(self, info):
        """Each cell draws its right and bottom line (shared with the
        neighbour) and, on the first row / column, its top / left line."""
        edges = info["look"]["edges"]
        name = info["section"]
        right_cell = self.cells.get((name, info["row"], info["last_col"] + 1))
        below_cell = self.cells.get((name, info["last_row"] + 1, info["col"]))
        sides = {
            "Right": self.shared_edge(edges["Right"], right_cell["look"][
                "edges"]["Left"] if right_cell else None),
            "Bottom": self.shared_edge(edges["Bottom"], below_cell["look"][
                "edges"]["Top"] if below_cell else None),
            "Left": (self.edge_look(edges["Left"])
                     if info["col"] == info["col0"] else None),
            "Top": (self.edge_look(edges["Top"])
                    if info["row"] == info["row0"] else None),
        }
        # sides this cell draws, and which of them Revit really draws
        mine = [side for side, look in sides.items() if look is not None]
        real = dict((side, look) for side, look in sides.items()
                    if look is not None and not look[2])

        def thickness(values):
            return Thickness(values.get("Left", 0), values.get("Top", 0),
                             values.get("Right", 0), values.get("Bottom", 0))
        guide = thickness(dict((side, 1) for side in mine))
        overlay_thick = None
        if not real:                    # no line in Revit: faint guide only
            info["edge_thick"], info["edge_brush"] = guide, rgb_brush(
                FAINT_RGB)
        else:
            rgb = max(real.values(), key=lambda look: look[0])[1]
            lines = thickness(dict((side, look[0])
                                   for side, look in real.items()))
            if len(real) == len(mine):  # every side is a real line
                info["edge_thick"], info["edge_brush"] = lines, rgb_brush(rgb)
            else:                       # mixed: guide below, lines on top
                info["edge_thick"], info["edge_brush"] = guide, rgb_brush(
                    FAINT_RGB)
                overlay_thick = (lines, rgb_brush(rgb))
        self.place_line_overlay(info, overlay_thick)
        # the active cell keeps its blue frame (repainted when deselected)
        anchor = (name, info["row"], info["col"])
        if self.painted.get(anchor, ("none",))[0] != "active":
            border = info["border"]
            border.BorderThickness = info["edge_thick"]
            border.BorderBrush = info["edge_brush"]

    def place_line_overlay(self, info, lines):
        """Real border lines drawn over a cell whose other sides have no
        line (a Border has one brush, so a guide and a line need two)."""
        overlay = info.get("overlay")
        grid = info["border"].Parent
        if lines is None:
            if overlay is not None and overlay.Parent is not None:
                overlay.Parent.Children.Remove(overlay)
            info["overlay"] = None
            return
        if overlay is None:
            overlay = Border()
            overlay.IsHitTestVisible = False
            Panel.SetZIndex(overlay, 20)        # under the selection box
            info["overlay"] = overlay
        overlay.BorderThickness, overlay.BorderBrush = lines
        if overlay.Parent is not grid:
            if overlay.Parent is not None:
                overlay.Parent.Children.Remove(overlay)
            grid.Children.Add(overlay)
        old = info["border"]
        Grid.SetRow(overlay, Grid.GetRow(old))
        Grid.SetColumn(overlay, Grid.GetColumn(old))
        Grid.SetRowSpan(overlay, Grid.GetRowSpan(old))
        Grid.SetColumnSpan(overlay, Grid.GetColumnSpan(old))

    def close_inline_cell(self, key, box):
        """Put a cell's normal drawing back after the text box closed
        without a change - no need to rebuild the whole schedule."""
        info = self.cells.get(key) if key else None
        if info is None or info["border"].Child is not box:
            self.render()
            return
        self.replace_border(info, info["border"])
        self.painted.pop((info["section"], info["row"], info["col"]), None)
        self.paint_selection()

    def message(self, text):
        block = TextBlock()
        block.Text = text
        block.Foreground = brush("#94A3B8")
        block.Margin = Thickness(40)
        return block

    def first_cell(self):
        for name, rows, cols in self.layout:
            if rows and cols:
                key = (name, rows[0], cols[0])
                if key in self.cells:
                    return key
        return None

    def draw_section(self, name, section, view, editable):
        rows = list(range(section.FirstRowNumber, section.LastRowNumber + 1))
        cols = list(range(section.FirstColumnNumber,
                          section.LastColumnNumber + 1))
        self.layout.append((name, rows, cols))

        caption = TextBlock()
        caption.Text = name.upper() + ("" if editable else
                                       u"   \u00B7  view only")
        caption.FontSize = 9
        caption.FontWeight = FontWeights.SemiBold
        caption.Foreground = brush("#94A3B8")
        caption.Margin = Thickness(0, 8 if self.layout[1:] else 0, 0, 3)
        self.sp_preview.Children.Add(caption)

        grid = Grid()
        grid.HorizontalAlignment = HorizontalAlignment.Left
        widths = {}
        for col in cols:
            try:
                width_mm = section.GetColumnWidth(col) * FEET_TO_MM
            except Exception:
                width_mm = 0.08 * FEET_TO_MM
            widths[col] = width_mm
            column = ColumnDefinition()
            column.Width = GridLength(max(22.0, width_mm * PX_PER_MM))
            grid.ColumnDefinitions.Add(column)
        heights = {}
        for row in rows:
            try:
                height_mm = section.GetRowHeight(row) * FEET_TO_MM
            except Exception:
                height_mm = 0.02 * FEET_TO_MM
            heights[row] = height_mm
            definition = RowDefinition()
            definition.Height = GridLength(max(18.0, height_mm * PX_PER_MM))
            grid.RowDefinitions.Add(definition)

        covered = set()
        st = section_type(name)
        for row in rows:
            for col in cols:
                if (row, col) in covered:
                    continue
                bottom, right = row, col
                try:
                    merged = section.GetMergedCell(row, col)
                    if merged.Top == row and merged.Left == col:
                        bottom, right = merged.Bottom, merged.Right
                except Exception:
                    pass
                if bottom != row or right != col:
                    for r in range(row, bottom + 1):
                        for c in range(col, right + 1):
                            covered.add((r, c))
                info = self.read_cell(name, st, section, view, row, col)
                info.update({
                    "editable": editable, "row0": rows[0], "col0": cols[0],
                    "width_mm": widths[col], "height_mm": heights[row],
                    "last_row": bottom, "last_col": right,
                })
                border = self.cell_visual(info)
                Grid.SetRow(border, row - rows[0])
                Grid.SetColumn(border, col - cols[0])
                Grid.SetRowSpan(border, bottom - row + 1)
                Grid.SetColumnSpan(border, right - col + 1)
                grid.Children.Add(border)
                info["border"] = border
                key = (name, row, col)
                self.cells[key] = info
                # covered cells of a merge select the merge's anchor
                for r in range(row, bottom + 1):
                    for c in range(col, right + 1):
                        if (r, c) != (row, col):
                            self.cells.setdefault((name, r, c), info)

        # grid lines from the border line styles (needs all neighbours)
        drawn = set()
        for key, info in self.cells.items():
            if key[0] == name and id(info) not in drawn:
                drawn.add(id(info))
                self.apply_edges(info)

        frame = Border()
        frame.HorizontalAlignment = HorizontalAlignment.Left
        frame.Child = grid
        self.sp_preview.Children.Add(frame)

    def read_cell(self, name, st, section, view, row, col):
        try:
            cell_type = str(section.GetCellType(row, col))
        except Exception:
            cell_type = "Text"
        try:
            raw = section.GetCellText(row, col) or ""
        except Exception:
            raw = ""
        param_id = None
        calc = None
        if is_calculated(section, row, col):
            calc = calculated_name(safe(
                lambda: section.GetCellCalculatedValue(row, col))) or u"formula"
        elif "Parameter" in cell_type:
            try:
                param_id = section.GetCellParamId(row, col)
                if element_id_value(param_id) == -1:
                    param_id = None
            except Exception:
                param_id = None
        param_label = None
        if param_id is not None:
            id_key = element_id_value(param_id)
            param_label = self.parameter_names.get(id_key)
            if param_label is None:
                param_label = safe(lambda: parameter_name(param_id),
                                   "Parameter")
                self.parameter_names[id_key] = param_label
        shown = raw
        if view is not None:
            try:
                shown = view.GetCellText(st, row, col) or ""
            except Exception:
                pass
        try:
            style = section.GetTableCellStyle(row, col)
        except Exception:
            style = None
        return {
            "section": name, "row": row, "col": col, "raw": raw,
            "shown": shown, "param": param_id is not None,
            "param_id": param_id, "param_label": param_label,
            "type": cell_type, "live": view is not None,
            "style": style, "look": style_look(style), "calc": calc,
        }

    def cell_visual(self, info):
        look = info["look"]
        border = Border()
        border.BorderBrush = brush("#374151")
        border.BorderThickness = THICK_GRID
        shaded = look["background"] not in (None, (255, 255, 255))
        info["shaded"] = shaded
        base = rgb_brush(look["background"]) if shaded else brush("#FFFFFF")
        info["base"] = base
        info["painted"] = base
        border.Background = base
        border.Padding = Thickness(3, 1, 3, 1)
        border.Cursor = Cursors.Hand
        h_align = {"Center": HorizontalAlignment.Center,
                   "Right": HorizontalAlignment.Right}.get(
                       look["align"], HorizontalAlignment.Left)

        calc = info.get("calc")
        if (info["param"] or calc) and not info["live"]:
            chip = Border()
            chip.Background = brush("#EDE9FE" if calc else "#DBEAFE")
            chip.BorderBrush = brush("#C4B5FD" if calc else "#93C5FD")
            chip.BorderThickness = Thickness(1)
            chip.CornerRadius = CornerRadius(3)
            chip.Padding = Thickness(4, 0, 4, 0)
            chip.HorizontalAlignment = h_align
            chip.VerticalAlignment = VerticalAlignment.Center
            text = TextBlock()
            text.Text = (u"fx " + calc) if calc else info["param_label"]
            text.FontSize = 10.5
            text.Foreground = brush("#6D28D9" if calc else "#1D4ED8")
            text.TextTrimming = TextTrimming.CharacterEllipsis
            chip.Child = text
            border.Child = chip
            border.ToolTip = (u"Calculated value: {}  (copy it with Ctrl+C / "
                              u"\u201CCopy to other templates...\u201D)"
                              .format(calc) if calc else
                              u"Parameter: {}".format(info["param_label"]))
        else:
            text = TextBlock()
            text.Text = info["shown"]
            text.FontSize = 11
            text.TextTrimming = TextTrimming.CharacterEllipsis
            text.HorizontalAlignment = h_align
            text.VerticalAlignment = VerticalAlignment.Center
            if look["bold"]:
                text.FontWeight = FontWeights.Bold
            if look["italic"]:
                text.FontStyle = FontStyles.Italic
            if look["underline"]:
                text.TextDecorations = TextDecorations.Underline
            if look["text"]:
                text.Foreground = rgb_brush(look["text"])
            border.Child = text
            if info["param"]:
                border.ToolTip = u"{}  (parameter: {})".format(
                    info["shown"], info["param_label"])
        # Mouse events are handled ONCE on the schedule panel (see
        # on_preview_*), which finds the cell from this Tag.
        border.Tag = (info["section"], info["row"], info["col"])
        return border

    # selection painting -----------------------------------------------
    def paint_selection(self):
        """Repaint ONLY the cells whose selection look changed (old and new
        selection), not every cell of the schedule."""
        in_range = self.selection_cells()
        multi = len(in_range) > 1
        state = dict((key, ("range", multi)) for key in in_range)
        active = self.cells.get(self.sel) if self.sel else None
        if active is not None:
            state[(active["section"], active["row"], active["col"])] = (
                "active", multi)
        plain = ("none", False)
        for key in set(self.painted) | set(state):
            info = self.cells.get(key)
            if info is None or key != (info["section"], info["row"],
                                       info["col"]):
                continue
            look = state.get(key, plain)
            if self.painted.get(key, plain) == look:
                continue
            self.apply_paint(info, look)
        self.painted = state
        self.place_selection_box(in_range)

    @staticmethod
    def apply_paint(info, look):
        kind, movable = look
        border = info["border"]
        # a multi-cell selection can be dragged: show the move cursor
        border.Cursor = Cursors.SizeAll if movable else Cursors.Hand
        if kind == "active":
            border.BorderBrush = brush("#2563EB")
            border.BorderThickness = THICK_ACTIVE
        else:
            border.BorderBrush = info.get("edge_brush") or brush("#374151")
            border.BorderThickness = info.get("edge_thick", THICK_GRID)
        # a selected cell keeps its real shading: the selection is shown by
        # the blue frame / the see-through selection box drawn over it
        info["painted"] = info["base"]
        border.Background = info["base"]

    def place_selection_box(self, keys):
        """One see-through blue box over a multi-cell selection (like
        Excel), so the cells' shading stays visible while selected."""
        box = self.sel_box
        if len(keys) < 2:
            if box is not None and box.Parent is not None:
                box.Parent.Children.Remove(box)
            return
        top, left, bottom, right = self.selection_bounds(keys)
        info = self.cells[keys[0]]
        grid = info["border"].Parent
        if box is None:
            box = Border()
            box.Background = SolidColorBrush(WpfColor.FromArgb(
                System.Byte(38), System.Byte(37), System.Byte(99),
                System.Byte(235)))
            box.BorderBrush = brush("#2563EB")
            box.BorderThickness = Thickness(1.5)
            box.IsHitTestVisible = False        # clicks go to the cells
            Panel.SetZIndex(box, 50)
            self.sel_box = box
        if box.Parent is not grid:
            if box.Parent is not None:
                box.Parent.Children.Remove(box)
            grid.Children.Add(box)
        Grid.SetRow(box, top - info["row0"])
        Grid.SetColumn(box, left - info["col0"])
        Grid.SetRowSpan(box, bottom - top + 1)
        Grid.SetColumnSpan(box, right - left + 1)

    # one set of mouse handlers for the whole schedule ---------------------
    def cell_key_from(self, element):
        """The cell (section, row, col) an element of the drawing is in."""
        for _ in range(10):
            if element is None or element is self.sp_preview:
                return None
            tag = getattr(element, "Tag", None)
            if isinstance(tag, tuple) and len(tag) == 3 and tag in self.cells:
                return tag
            try:
                element = VisualTreeHelper.GetParent(element)
            except Exception:
                element = getattr(element, "Parent", None)   # text runs
        return None

    @staticmethod
    def is_within(element, container):
        for _ in range(12):
            if element is None:
                return False
            if element is container:
                return True
            try:
                element = VisualTreeHelper.GetParent(element)
            except Exception:
                element = getattr(element, "Parent", None)
        return False

    def on_preview_down(self, sender, args):
        key = self.cell_key_from(args.OriginalSource)
        if key is not None:
            self.on_cell_mouse(self.cells[key]["border"], args)

    def on_preview_right(self, sender, args):
        if self.inline_box is not None and self.is_within(
                args.OriginalSource, self.inline_box):
            return          # the in-place text box has its own menu
        key = self.cell_key_from(args.OriginalSource)
        if key is not None:
            self.on_cell_right(self.cells[key]["border"], args)

    def on_preview_move(self, sender, args):
        key = self.cell_key_from(args.OriginalSource)
        if key != self.hover_key:
            old = self.cells.get(self.hover_key) if self.hover_key else None
            if old is not None:
                self.on_cell_leave(old["border"], None)
            self.hover_key = key
            if key is not None:
                self.on_cell_enter(self.cells[key]["border"], None)
        if key is not None and key in self.cells:
            self.on_cell_move(self.cells[key]["border"], args)

    def on_preview_leave(self, sender, args):
        old = self.cells.get(self.hover_key) if self.hover_key else None
        if old is not None:
            self.on_cell_leave(old["border"], None)
        self.hover_key = None

    def on_cell_enter(self, sender, args):
        if self.drag_mode and Mouse.LeftButton != MouseButtonState.Pressed:
            self.cancel_drag()              # button released outside
        if self.drag_mode == "select":
            self.extend_to(sender.Tag)      # drag to select a range
            return
        if self.drag_mode == "move":
            self.drag_target = sender.Tag
            self.show_drop_preview()
            return
        info = self.cells.get(sender.Tag)
        if info is not None and not info.get("shaded") \
                and sender.Tag not in self.painted:
            sender.Background = brush("#F1F5F9")    # hover on plain cells

    def on_cell_leave(self, sender, args):
        if self.drag_mode == "move":
            return                          # keep the green drop preview
        info = self.cells.get(sender.Tag)
        if info is not None:
            sender.Background = info["painted"]

    def on_cell_move(self, sender, args):
        """Move cursor on the blue frame of a single selected cell."""
        if self.drag_mode is not None or self.sel is None:
            return
        info = self.cells.get(sender.Tag)
        if info is None or info is not self.cells.get(self.sel) \
                or self.sel_end is not None:
            return
        sender.Cursor = (Cursors.SizeAll if self.near_edge(sender, args)
                         else Cursors.Hand)

    @staticmethod
    def near_edge(border, args):
        point = args.GetPosition(border)
        width, height = border.ActualWidth, border.ActualHeight
        zone = max(3.0, min(7.0, width / 4.0, height / 4.0))
        return (point.X < zone or point.Y < zone
                or point.X > width - zone or point.Y > height - zone)

    def on_cell_mouse(self, sender, args):
        shift = (Keyboard.Modifiers & ModifierKeys.Shift) == \
            ModifierKeys.Shift
        if args.ClickCount == 2 and not shift:
            self.drag_mode = None
            self.select(sender.Tag)
            self.sv_preview.Focus()
            self.start_inline()
            args.Handled = True
            return
        if shift and self.sel is not None:
            self.extend_to(sender.Tag)
        else:
            keys = self.selection_cells()
            movable = sender.Tag in keys and (
                len(keys) > 1
                or (sender.Tag == self.sel and self.near_edge(sender, args)))
            if movable:
                # pressed inside the selection: dragging will MOVE it
                self.drag_mode = "move"
                self.drag_origin = sender.Tag
                self.drag_target = None
                self.drag_source = list(keys)
            else:
                self.select(sender.Tag)
                self.drag_mode = "select"
        self.sv_preview.Focus()
        args.Handled = True

    def on_mouse_up(self, sender, args):
        mode, self.drag_mode = self.drag_mode, None
        Mouse.OverrideCursor = None
        if mode != "move":
            return
        self.clear_drop_preview()
        target = self.drag_target
        if target is None or target == self.drag_origin:
            # a plain click inside a selection selects just that cell
            if len(self.drag_source) > 1:
                self.select(self.drag_origin)
            else:
                self.paint_selection()
            return
        copy = (Keyboard.Modifiers & ModifierKeys.Control) == \
            ModifierKeys.Control
        self.finish_move(target, copy)

    def cancel_drag(self, message=None):
        was_moving = self.drag_mode == "move"
        self.drag_mode = None
        Mouse.OverrideCursor = None
        if was_moving:
            self.clear_drop_preview()
            self.set_status(message or "Move cancelled.")

    def clear_drop_preview(self):
        for key in self.preview_keys:
            info = self.cells.get(key)
            if info is not None:
                info["border"].Background = info["painted"]
        self.preview_keys = []

    def drop_cells(self, target):
        """[(source key, destination row, destination col)] for a drop on
        target, plus how many cells do not fit there."""
        origin = self.drag_origin
        d_row, d_col = target[1] - origin[1], target[2] - origin[2]
        name = target[0]
        fits, skipped = [], 0
        for key in self.drag_source:
            row, col = key[1] + d_row, key[2] + d_col
            info = self.cells.get((name, row, col))
            if (info is None or (info["row"], info["col"]) != (row, col)
                    or not info["editable"]):
                skipped += 1        # outside the section / inside a merge
                continue
            fits.append((key, row, col))
        return fits, skipped

    def show_drop_preview(self):
        self.clear_drop_preview()
        target = self.drag_target
        if target is None or target == self.drag_origin:
            return
        Mouse.OverrideCursor = Cursors.SizeAll
        fits, skipped = self.drop_cells(target)
        for _, row, col in fits:
            key = (target[0], row, col)
            self.cells[key]["border"].Background = brush("#BBF7D0")
            self.preview_keys.append(key)
        info = self.cells[target]
        message = (u"Let go to move {} cell{} to {} {}{}  \u00B7  hold Ctrl "
                   u"to copy  \u00B7  Esc cancels".format(
                       len(fits), "" if len(fits) == 1 else "s", target[0],
                       column_letter(target[2] - info["col0"]),
                       target[1] - info["row0"] + 1))
        if skipped:
            message += u"  \u00B7  {} will not fit".format(skipped)
        self.set_status(message, "warn" if skipped else "info")

    def finish_move(self, target, copy):
        fits, skipped = self.drop_cells(target)
        if not fits:
            self.paint_selection()
            self.set_status("The cells do not fit there.", "warn")
            return
        source_name, target_name = self.drag_origin[0], target[0]
        if not all(self.cells[key]["editable"] for key in self.drag_source):
            copy = True     # view-only cells cannot be cleared
        template_section = safe(lambda: self.template.GetTableData()
                                .GetSectionData(section_type(source_name)))
        # plain-value copies taken BEFORE anything changes
        moves = [(row, col, self.cell_payload(self.cells[key],
                                              template_section))
                 for key, row, col in fits]
        destination = set((target_name, row, col) for row, col, _ in moves)
        to_clear = [] if copy else [
            key for key in self.drag_source if key not in destination]
        failed = [0]
        reset_format = dict((option, (False, None))
                            for option, _, _ in STYLE_FIELDS)

        def mutate(data):
            source = self.section_of(data, source_name)
            target_section = (source if target_name == source_name
                              else self.section_of(data, target_name))
            for _, row, col in to_clear:
                try:
                    source.SetCellType(row, col, DB.CellType.Text)
                except Exception:
                    pass
                source.SetCellText(row, col, "")
                try:
                    write_style_values(source, row, col, reset_format)
                except Exception:
                    pass
            for row, col, payload in moves:
                try:
                    self.write_payload(target_section, row, col, payload,
                                       "all")
                except Exception:
                    failed[0] += 1

        info = self.cells[target]
        where = u"{} {}{}".format(target_name,
                                  column_letter(target[2] - info["col0"]),
                                  target[1] - info["row0"] + 1)
        label = u"{} {} cell{} to {}".format(
            "Copy" if copy else "Move", len(moves),
            "" if len(moves) == 1 else "s", where)
        top = min(row for row, _, _ in moves)
        left = min(col for _, col, _ in moves)
        touched = list(to_clear) + [(target_name, row, col)
                                    for row, col, _ in moves]
        if not self.edit_table(label, mutate,
                               keep_selection=(target_name, top, left),
                               cells=touched):
            return
        bottom = max(row for row, _, _ in moves)
        right = max(col for _, col, _ in moves)
        self.sel = (target_name, top, left)
        self.sel_end = None if (bottom, right) == (top, left) else (
            bottom, right)
        self.paint_selection()
        self.refresh_inspector()
        if skipped or failed[0]:
            self.set_status(
                u"\u2714 {} - {} cell{} did not fit (outside the section, "
                u"inside a merged cell, or a parameter that does not belong "
                u"there).".format(label, skipped + failed[0],
                                  "" if skipped + failed[0] == 1 else "s"),
                "warn")

    def on_cell_right(self, sender, args):
        if sender.Tag not in set(self.selection_cells()):
            self.select(sender.Tag)
        self.sv_preview.Focus()
        self.cell_menu.PlacementTarget = sender
        self.cell_menu.IsOpen = True
        args.Handled = True

    def build_context_menu(self):
        menu = ContextMenu()
        entries = [
            ("Copy", "Ctrl+C", self.on_copy),
            ("Cut", "Ctrl+X", self.on_cut),
            ("Paste", "Ctrl+V", self.on_paste),
            ("Paste content only", "Ctrl+Shift+V", self.on_paste_content),
            ("Paste format only", "", self.on_paste_format),
            None,
            ("Clear contents", "Del", self.on_clear_cell),
            ("Merge selected cells", "", self.on_merge_selection),
            None,
            ("Select whole row", "", self.on_select_row),
            ("Select whole column", "", self.on_select_column),
            ("Select whole section", "Ctrl+A", self.on_select_section),
        ]
        for entry in entries:
            if entry is None:
                menu.Items.Add(Separator())
                continue
            item = MenuItem()
            item.Header = entry[0]
            item.InputGestureText = entry[1]
            item.Click += entry[2]
            menu.Items.Add(item)
        self.cell_menu = menu

    # range selection ----------------------------------------------------
    def selection_cells(self):
        """Anchor keys of every cell in the selected rectangle."""
        if self.sel is None:
            return []
        name, row, col = self.sel
        end_row, end_col = self.sel_end or (row, col)
        found, seen = [], set()
        for r in range(min(row, end_row), max(row, end_row) + 1):
            for c in range(min(col, end_col), max(col, end_col) + 1):
                info = self.cells.get((name, r, c))
                if info is None:
                    continue
                anchor = (info["section"], info["row"], info["col"])
                if anchor not in seen:
                    seen.add(anchor)
                    found.append(anchor)
        return found

    def selection_bounds(self, keys):
        """(top, left, bottom, right) covering the keys, merges included."""
        top = min(k[1] for k in keys)
        left = min(k[2] for k in keys)
        bottom = max(k[1] + Grid.GetRowSpan(self.cells[k]["border"]) - 1
                     for k in keys)
        right = max(k[2] + Grid.GetColumnSpan(self.cells[k]["border"]) - 1
                    for k in keys)
        return top, left, bottom, right

    def extend_to(self, key):
        if (self.sel is None or key not in self.cells
                or key[0] != self.sel[0]):
            return      # a range stays inside one section
        end = (key[1], key[2])
        self.sel_end = None if end == (self.sel[1], self.sel[2]) else end
        self.paint_selection()
        self.refresh_inspector()

    def on_select_section(self, sender, args):
        self.select_section()

    def on_select_row(self, sender, args):
        self.select_line(whole_row=True)

    def on_select_column(self, sender, args):
        self.select_line(whole_row=False)

    def select_line(self, whole_row):
        if self.sel is None:
            return
        name, row, col = self.sel
        for section_name, rows, cols in self.layout:
            if section_name != name:
                continue
            if whole_row:
                start, end = self.cells.get((name, row, cols[0])), \
                    (row, cols[-1])
            else:
                start, end = self.cells.get((name, rows[0], col)), \
                    (rows[-1], col)
            if start is None:
                return
            self.sel = (name, start["row"], start["col"])
            self.sel_end = None if end == self.sel[1:] else end
            self.paint_selection()
            self.refresh_inspector()
            return

    def select_section(self):
        if self.sel is None:
            return
        for name, rows, cols in self.layout:
            if name == self.sel[0]:
                info = self.cells.get((name, rows[0], cols[0]))
                if info is None:
                    return
                self.sel = (name, info["row"], info["col"])
                self.sel_end = (rows[-1], cols[-1])
                self.paint_selection()
                self.refresh_inspector()
                return

    # copy / paste -------------------------------------------------------
    def on_copy(self, sender, args):
        self.copy_selection()

    def on_cut(self, sender, args):
        self.copy_selection(cut=True)

    def on_paste(self, sender, args):
        self.paste("all")

    def on_paste_content(self, sender, args):
        self.paste("content")

    def on_paste_format(self, sender, args):
        self.paste("style")

    def cell_payload(self, info, template_section):
        """Plain-value copy of one cell (no Revit objects kept)."""
        row, col, name = info["row"], info["col"], info["section"]
        if info["live"]:
            display = info["shown"]
        elif info["param"]:
            display = u"[{}]".format(info["param_label"])
        else:
            display = info["raw"]
        payload = {"kind": "text", "text": display, "display": display,
                   "style": read_style_values(info["style"]),
                   "param_id": None, "category_id": None,
                   "param_label": info["param_label"]}
        if info["editable"] and template_section is not None:
            # copy what the TEMPLATE holds (parameter, not its live value)
            payload["style"] = read_style_values(safe(
                lambda: template_section.GetTableCellStyle(row, col))) \
                or payload["style"]
            calc = calculated_value(template_section, row, col)
            if calc is not None:
                label = calculated_name(calc) or u"formula"
                payload.update({
                    "kind": "calc", "calc": calc, "calc_name": label,
                    "display": u"[fx {}]".format(label),
                    "source": (element_id_value(self.template.Id), name,
                               row, col)})
            elif info["param"]:
                param_id = safe(lambda: template_section.GetCellParamId(
                    row, col)) or info["param_id"]
                category_id = safe(lambda: template_section.GetCellCategoryId(
                    row, col))
                if category_id is None or element_id_value(category_id) == -1:
                    category_id = DB.ElementId(
                        DB.BuiltInCategory.OST_ElectricalCircuit
                        if name == "Body" else
                        DB.BuiltInCategory.OST_ElectricalEquipment)
                payload.update({"kind": "param", "param_id": param_id,
                                "category_id": category_id})
            else:
                payload["text"] = info["raw"]
        return payload

    def copy_selection(self, cut=False):
        if not self.require_cell(editable=cut):
            return
        keys = self.selection_cells()
        name = self.sel[0]
        top, left, bottom, right = self.selection_bounds(keys)
        template_section = safe(lambda: self.template.GetTableData()
                                .GetSectionData(section_type(name)))
        cells = {}
        grid = [[u"" for _ in range(right - left + 1)]
                for _ in range(bottom - top + 1)]
        for key in keys:
            payload = self.cell_payload(self.cells[key], template_section)
            cells[(key[1] - top, key[2] - left)] = payload
            grid[key[1] - top][key[2] - left] = payload["display"] or u""
        text = u"\r\n".join(u"\t".join(line) for line in grid)
        if text.strip():
            try:
                Clipboard.SetText(text)     # for Excel / Notepad too
            except Exception:
                pass
        # Remember what the Windows clipboard holds now: if it changes later
        # (copied elsewhere), Ctrl+V pastes that text instead.
        self.clip = {"cells": cells, "rows": bottom - top + 1,
                     "cols": right - left + 1, "section": name,
                     "text": self.clipboard_text(), "external": False}
        info = self.cells[self.sel]
        area = u"{}{}".format(column_letter(left - info["col0"]),
                              top - info["row0"] + 1)
        if len(keys) > 1:
            area += u":{}{}".format(column_letter(right - info["col0"]),
                                    bottom - info["row0"] + 1)
        count = u"{} cell{}".format(len(keys), "" if len(keys) == 1 else "s")
        self.lbl_clip.Text = u"Clipboard: {} from {} {}".format(
            count, name, area)
        if cut:
            self.clear_selection(u"Cut {}".format(count))
        else:
            self.set_status(u"Copied {} - select a cell and press Ctrl+V."
                            .format(count), "ok")
        self.sv_preview.Focus()

    @staticmethod
    def clipboard_text():
        try:
            if Clipboard.ContainsText():
                return Clipboard.GetText()
        except Exception:
            pass
        return None

    def read_clipboard(self):
        text = self.clipboard_text()
        if self.clip is not None and (text is None
                                      or text == self.clip["text"]):
            return self.clip
        if text:
            return parse_clipboard_text(text)
        return self.clip

    def fresh_calculated(self, payload):
        """The copied formula, read again from its template (objects read
        earlier can be invalid after edits); the copy taken at Ctrl+C time
        when the source cell has changed since (Cut)."""
        key, name, row, col = payload["source"]
        for template in self.templates:
            if element_id_value(template.Id) == key:
                data = safe(lambda: template.GetTableData().GetSectionData(
                    section_type(name)))
                fresh = calculated_value(data, row, col) if data else None
                if fresh is not None:
                    return fresh
        kept = payload.get("calc")
        if kept is not None and safe(lambda: kept.IsValidObject, True):
            return kept
        raise Exception(u"the copied calculated value is no longer there")

    def write_payload(self, section, row, col, payload, mode):
        if mode in ("all", "content"):
            if payload["kind"] == "calc":
                write_calculated(section, row, col,
                                 self.fresh_calculated(payload))
            elif payload["kind"] == "param" and payload["param_id"] is not None:
                section.SetCellParamIdAndCategoryId(
                    row, col, payload["param_id"], payload["category_id"])
            else:
                try:
                    section.SetCellType(row, col, DB.CellType.Text)
                except Exception:
                    pass
                section.SetCellText(row, col, payload["text"] or "")
        if mode in ("all", "style") and payload.get("style"):
            write_style_values(section, row, col, payload["style"])

    def paste(self, mode="all"):
        if not self.require_cell():
            return
        clip = self.read_clipboard()
        if not clip or not clip["cells"]:
            self.set_status("Nothing to paste - copy cells first (Ctrl+C).",
                            "warn")
            return
        if mode == "style" and clip.get("external"):
            self.set_status("Text copied outside the editor has no format "
                            "to paste.", "warn")
            return
        name = self.sel[0]
        keys = self.selection_cells()
        top, left, _, _ = self.selection_bounds(keys)
        single = clip["rows"] == 1 and clip["cols"] == 1
        targets, skipped = [], [0]
        if single and len(keys) > 1:
            # one copied cell fills every selected cell
            payload = list(clip["cells"].values())[0]
            targets = [(k[1], k[2], payload) for k in keys
                       if self.cells[k]["editable"]]
        else:
            for (d_row, d_col), payload in sorted(clip["cells"].items()):
                row, col = top + d_row, left + d_col
                info = self.cells.get((name, row, col))
                if (info is None or (info["row"], info["col"]) != (row, col)
                        or not info["editable"]):
                    skipped[0] += 1     # outside the section / merged
                    continue
                targets.append((row, col, payload))
        if not targets:
            self.set_status("The copied cells do not fit here.", "warn")
            return

        def mutate(data):
            section = self.section_of(data, name)
            for row, col, payload in targets:
                try:
                    self.write_payload(section, row, col, payload, mode)
                except Exception:
                    skipped[0] += 1     # e.g. parameter not valid here
        label = {"all": "Paste", "content": "Paste content",
                 "style": "Paste format"}[mode]
        label += u" ({} cell{})".format(len(targets),
                                        "" if len(targets) == 1 else "s")
        if not self.edit_table(label, mutate, keep_selection=self.sel,
                               cells=[(name, row, col)
                                      for row, col, _ in targets]):
            return
        if not (single and len(keys) > 1):
            # select what was pasted
            end = (top + clip["rows"] - 1, left + clip["cols"] - 1)
            for section_name, rows, cols in self.layout:
                if section_name == name:
                    end = (min(end[0], rows[-1]), min(end[1], cols[-1]))
            anchor = self.cells.get((name, top, left))
            if anchor is not None:
                self.sel = (name, anchor["row"], anchor["col"])
            self.sel_end = end if end != (top, left) else None
            self.paint_selection()
            self.refresh_inspector()
        if skipped[0]:
            self.set_status(
                u"\u2714 {} - {} cell{} skipped (outside the section, inside "
                u"a merged cell, or a parameter that does not belong in the "
                u"{}).".format(label, skipped[0],
                               "" if skipped[0] == 1 else "s", name), "warn")

    # copy cells to other templates ------------------------------------
    def on_copy_to_templates(self, sender, args):
        """Selected cells (formulas, parameters, text, format, merges) ->
        the same place in other templates, one undoable edit each."""
        if not self.require_cell():
            return
        name = self.sel[0]
        seen, keys = set(), []
        for key in self.selection_cells():
            info = self.cells[key]
            anchor = (info["row"], info["col"])
            if info["editable"] and anchor not in seen:
                seen.add(anchor)
                keys.append(key)
        if not keys:
            return
        source_section = self.template.GetTableData().GetSectionData(
            section_type(name))
        cells = []
        for key in keys:
            info = self.cells[key]
            cells.append((info["row"], info["col"],
                          self.cell_payload(info, source_section),
                          merged_area(source_section, info["row"],
                                      info["col"])))
        self.copy_to_templates([(name, source_section, cells)],
                               u"{} cell{} ({})".format(
                                   len(keys), "" if len(keys) == 1 else "s",
                                   name))

    def on_copy_whole_template(self, sender, args):
        """This template's table := another template's table. Copying single
        formula cells brings only their name and type (Revit keeps the
        formula text per template); the whole table may bring the text
        too, as Revit's own Duplicate does."""
        key = element_id_value(self.template.Id)
        choices = {}
        for template in self.templates:
            if element_id_value(template.Id) != key:
                choices[u"{}   \u00B7  {}".format(
                    template.Name, template_kind(template))] = template
        if not choices:
            self.set_status("There are no other panel schedule templates in "
                            "this model.", "warn")
            return
        picked = forms.SelectFromList.show(
            sorted(choices), button_name="Use this template",
            title=u"Copy the whole template into \u201C{}\u201D from"
            .format(self.template.Name), multiselect=False)
        source = choices.get(picked) if picked else None
        if source is None:
            return
        choice = forms.alert(
            u"Replace everything in \u201C{}\u201D with \u201C{}\u201D?"
            .format(self.template.Name, source.Name),
            sub_msg=u"All cells, formulas, rows, columns, sizes and template "
                    u"options become the same as in \u201C{}\u201D. "
                    u"\u201C{}\u201D keeps its name and its panel schedules. "
                    u"Undo (or Discard) brings it back.".format(
                        source.Name, self.template.Name),
            title=TITLE, ok=False, options=["Replace", "Cancel"])
        if choice != "Replace":
            return
        target = self.template
        self.sel, self.sel_end = None, None
        ok = self.do_edit(u"Whole template copied from \u201C{}\u201D".format(
            source.Name), lambda: target.SetTableData(source.GetTableData()))
        self.render()
        safe(self.build_options)
        if ok:
            forms.alert(
                u"\u201C{}\u201D now has the table of \u201C{}\u201D."
                .format(target.Name, source.Name),
                sub_msg=u"Please check ONE formula: Apply to Revit & Close, "
                        u"then Manage > Panel Schedule Templates > Edit, open "
                        u"\u201C{}\u201D and open a calculated value. If its "
                        u"formula is filled in, this is the way to share "
                        u"formulas: copy the whole template, then change what "
                        u"is different (titles, parameters) in the editor."
                        .format(target.Name), title=TITLE)

    def on_copy_all_formulas(self, sender, args):
        """EVERY calculated value of this template (all sections), with or
        without the label left of it -> other templates."""
        data = self.template.GetTableData()
        found = []                      # (name, section, row, col)
        for name in SECTION_NAMES:
            section = safe(lambda: data.GetSectionData(section_type(name)))
            if section is None:
                continue
            for row, col in section_anchors(section):
                if is_calculated(section, row, col):
                    found.append((name, section, row, col))
        if not found:
            forms.alert(u"\u201C{}\u201D has no calculated values "
                        u"(formulas).".format(self.template.Name),
                        sub_msg=u"Pick the template that has them in the "
                        u"Template list, then try again.", title=TITLE)
            return
        names = u", ".join(sorted(set(
            calculated_name(calculated_value(sec, r, c)) or u"formula"
            for _, sec, r, c in found)))
        choice = forms.alert(
            u"{} calculated value(s) found in \u201C{}\u201D.".format(
                len(found), self.template.Name),
            sub_msg=names, title=TITLE, ok=False,
            options=["Formulas + their labels", "Formulas only", "Cancel"])
        if choice not in ("Formulas + their labels", "Formulas only"):
            return
        groups = {}
        for name, section, row, col in found:
            places = [(row, col)]
            if choice == "Formulas + their labels" and col > \
                    section.FirstColumnNumber:
                left = merged_area(section, row, col - 1)[:2]
                if not is_calculated(section, *left) and "Parameter" not in \
                        str(safe(lambda: section.GetCellType(*left), "")) \
                        and (safe(lambda: section.GetCellText(*left), "")
                             or "").strip():
                    places.insert(0, left)
            for r, c in places:
                info = {"section": name, "row": r, "col": c, "live": False,
                        "editable": True, "param": False, "param_id": None,
                        "param_label": None, "style": None,
                        "raw": safe(lambda: section.GetCellText(r, c), "")
                        or u"", "shown": u""}
                cells = groups.setdefault(name, (section, []))[1]
                if (r, c) not in [(x[0], x[1]) for x in cells]:
                    cells.append((r, c, self.cell_payload(info, section),
                                  merged_area(section, r, c)))
        self.copy_to_templates(
            [(name, sec, cells) for name, (sec, cells) in groups.items()],
            u"{} formula(s){}".format(len(found), u" + labels" if choice ==
                                      "Formulas + their labels" else u""))

    def copy_to_templates(self, groups, what):
        """Ask which templates, copy the cells into each, report."""
        source_key = element_id_value(self.template.Id)
        choices = {}
        for template in self.templates:
            if element_id_value(template.Id) != source_key:
                choices[u"{}   \u00B7  {}".format(
                    template.Name, template_kind(template))] = template
        if not choices:
            self.set_status("There are no other panel schedule templates in "
                            "this model.", "warn")
            return
        picked = forms.SelectFromList.show(
            [forms.TemplateListItem(label) for label in sorted(choices)],
            title=u"Copy {} from \u201C{}\u201D to".format(
                what, self.template.Name),
            button_name="Copy cells", multiselect=True)
        if not picked:
            return
        formulas = len([c for _, _, cells in groups for c in cells
                        if c[2]["kind"] == "calc"])
        lines, total, formulas_done, skipped = [], 0, 0, 0
        for label in picked:
            target = choices.get(label)
            if target is None:
                continue
            result = self.copy_cells_into(target, groups)
            total += result["copied"]
            formulas_done += result["formulas"]
            skipped += result["skipped"]
            if result["error"]:
                lines.append(u"\u2716 {}: not copied - {}".format(
                    target.Name, result["error"]))
            else:
                text = u"\u2714 {}: {} cell(s) copied".format(
                    target.Name, result["copied"])
                if result["skipped"]:
                    text += u", {} skipped:".format(result["skipped"])
                lines.append(text)
            for reason in result["reasons"][:12]:
                lines.append(u"      " + reason)
            if len(result["reasons"]) > 12:
                lines.append(u"      ... and {} more".format(
                    len(result["reasons"]) - 12))
        if formulas_done:
            lines += [u"", u"\u26A0 FORMULAS: Revit copies a calculated "
                      u"value's name, discipline and type, but NOT its formula "
                      u"text - in the other templates the formula is EMPTY. "
                      u"Type the formula there (Manage > Panel Schedule "
                      u"Templates > Edit > the cell > Calculated Value), or use "
                      u"\u201CCopy whole template from...\u201D, which copies "
                      u"the whole table like Revit's Duplicate."]
        self.update_footer()
        self.temp_dirty = set(self.temp_views.keys())
        self.real_fresh = set()
        bad = [line for line in lines if line.startswith(u"\u2716")]
        done = [line for line in lines if line.startswith(u"\u2714")]
        summary = u"{} cell(s){} copied to {} template(s).".format(
            total, u" incl. {} calculated value(s)".format(formulas_done)
            if formulas else u"", len(done))
        if skipped:
            summary += u" {} cell(s) skipped - see the reasons.".format(
                skipped)
        self.set_status(summary, "warn" if bad or skipped else "ok")
        print(u"Copy to other templates (v{}): {}".format(VERSION, summary))
        for line in lines:
            print(line)
        forms.alert(summary, sub_msg=(
                    u"Calculated values arrive with an EMPTY formula (Revit "
                    u"keeps the formula text per template) - see the details. "
                    if formulas_done else u"") + u"Each template is one step "
                    u"in the change log (Undo removes it). Apply to Revit & "
                    u"Close saves them and updates their panel schedules.",
                    expanded=u"\n".join(lines), title=TITLE,
                    warn_icon=bool(bad or skipped))

    def copy_cells_into(self, target, groups):
        """groups: [(section name, source section, [(row, col, payload,
        merged area)])] -> the same places in the target template."""
        result = {"copied": 0, "skipped": 0, "error": None, "reasons": [],
                  "formulas": 0}
        count = sum(len(cells) for _, _, cells in groups)

        def skip(name, source_section, row, col, payload, reason):
            result["skipped"] += 1
            address = u"{} {}{}".format(
                name, column_letter(col - source_section.FirstColumnNumber),
                row - source_section.FirstRowNumber + 1)
            what = (u" (fx {})".format(payload.get("calc_name"))
                    if payload["kind"] == "calc" else u"")
            result["reasons"].append(u"{}{}: {}".format(address, what,
                                                        reason))

        def action():
            result["copied"] = result["skipped"] = result["formulas"] = 0
            result["reasons"] = []
            data = target.GetTableData()
            for name, source_section, cells in groups:
                section = safe(lambda: data.GetSectionData(section_type(name)))
                if section is None:
                    for row, col, payload, _ in cells:
                        skip(name, source_section, row, col, payload,
                             u"this template has no {} section".format(name))
                    continue
                copy_section(name, section, source_section, cells)
            if not result["copied"]:
                raise Exception(u"nothing could be copied - reasons below")
            target.SetTableData(data)

        def copy_section(name, section, source_section, cells):
            for row, col, payload, area in cells:
                place = section_cell(section, source_section, row, col)
                if place is None:
                    outside = section_cell(section, source_section, row, col,
                                           anchor=False) is None
                    skip(name, source_section, row, col, payload,
                         u"this template's {} is smaller there".format(name)
                         if outside else u"inside a merged cell there")
                    continue
                t_row, t_col = place
                try:
                    if area[:2] != area[2:]:        # merged in the source
                        end = section_cell(section, source_section, area[2],
                                           area[3], anchor=False)
                        if end is not None and merged_area(
                                section, t_row, t_col) != (t_row, t_col) + end:
                            try:
                                merge_area(section, t_row, t_col, *end)
                            except Exception:
                                pass
                    self.write_payload(section, t_row, t_col, payload, "all")
                    result["copied"] += 1
                    if payload["kind"] == "calc":
                        result["formulas"] += 1
                except Exception as error:
                    skip(name, source_section, row, col, payload,
                         u"{}".format(error))
        try:
            entry = self.session.edit(u"Copy {} cell(s) from \u201C{}\u201D "
                                      u"to \u201C{}\u201D".format(
                                          count, self.template.Name,
                                          target.Name), target, action)
            self.add_log(entry)
        except Exception as error:
            result["error"] = u"{}".format(error)
        return result

    def on_merge_selection(self, sender, args):
        if not self.require_cell():
            return
        keys = self.selection_cells()
        if len(keys) < 2:
            self.set_status("Select two or more cells first (Shift+click or "
                            "drag).", "warn")
            return
        name = self.sel[0]
        top, left, bottom, right = self.selection_bounds(keys)

        def mutate(data):
            merge_area(self.section_of(data, name), top, left, bottom, right)
        self.sel_end = None
        self.edit_table("Merge {} cells".format(len(keys)), mutate,
                        keep_selection=(name, top, left))

    def select(self, key):
        if key not in self.cells:
            return
        info = self.cells[key]
        self.sel_end = None
        self.sel = (info["section"], info["row"], info["col"])
        self.paint_selection()
        self.refresh_inspector()
        try:
            info["border"].BringIntoView()
        except Exception:
            pass

    def move_selection(self, d_row, d_col, extend=False):
        if self.sel is None:
            self.sel = self.first_cell()
            self.select(self.sel)
            return
        if extend:
            name = self.sel[0]
            for section_name, rows, cols in self.layout:
                if section_name == name:
                    row, col = self.sel_end or (self.sel[1], self.sel[2])
                    row = max(rows[0], min(rows[-1], row + d_row))
                    col = max(cols[0], min(cols[-1], col + d_col))
                    self.extend_to((name, row, col))
                    target = self.cells.get((name, row, col))
                    if target is not None:
                        safe(lambda: target["border"].BringIntoView())
            return
        name, row, col = self.sel
        info = self.cells[self.sel]
        names = [entry[0] for entry in self.layout]
        index = names.index(name)
        rows, cols = self.layout[index][1], self.layout[index][2]
        # step past the far edge of a merged cell
        span = info["border"]
        if d_col > 0:
            col += Grid.GetColumnSpan(span) - 1
        if d_row > 0:
            row += Grid.GetRowSpan(span) - 1
        row += d_row
        col = max(cols[0], min(cols[-1], col + d_col))
        if row > rows[-1] and index + 1 < len(self.layout):
            name, rows, cols = self.layout[index + 1]
            row, col = rows[0], max(cols[0], min(cols[-1], col))
        elif row < rows[0] and index > 0:
            name, rows, cols = self.layout[index - 1]
            row, col = rows[-1], max(cols[0], min(cols[-1], col))
        row = max(rows[0], min(rows[-1], row))
        self.select((name, row, col))

    # inspector (left side) --------------------------------------------
    def refresh_inspector(self):
        info = self.cells.get(self.sel) if self.sel else None
        self.loading = True
        self.suppress_ac = True
        try:
            if info is None:
                self.lbl_cell_loc.Text = "none"
                self.lbl_cell_kind.Text = "Click a cell in the schedule."
                self.tb_cell.Text = ""
                for toggle in (self.tg_bold, self.tg_italic,
                               self.tg_underline, self.tg_left,
                               self.tg_center, self.tg_right):
                    toggle.IsChecked = False
                if self.line_styles:
                    self.lbl_borders.Text = ""
                return
            self.lbl_cell_loc.Text = u"{}  \u00B7  {}{}".format(
                info["section"], column_letter(info["col"] - info["col0"]),
                info["row"] - info["row0"] + 1)
            keys = self.selection_cells()
            if len(keys) > 1:
                top, left, bottom, right = self.selection_bounds(keys)
                self.lbl_cell_loc.Text = u"{}  \u00B7  {}{}:{}{}  ({} cells)" \
                    .format(info["section"],
                            column_letter(left - info["col0"]),
                            top - info["row0"] + 1,
                            column_letter(right - info["col0"]),
                            bottom - info["row0"] + 1, len(keys))
            if info["param"]:
                kind = u"Parameter: {}".format(info["param_label"])
                if info["live"] and info["shown"]:
                    kind += u"   \u2192  {}".format(info["shown"])
                self.tb_cell.Text = ""
            else:
                kind = "Text" if info["raw"] else "Empty cell"
                self.tb_cell.Text = info["raw"]
            if not info["editable"]:
                kind += "   (view only in this source)"
            self.lbl_cell_kind.Text = kind
            look = info["look"]
            self.tg_bold.IsChecked = look["bold"]
            self.tg_italic.IsChecked = look["italic"]
            self.tg_underline.IsChecked = look["underline"]
            self.tg_left.IsChecked = look["align"] == "Left"
            self.tg_center.IsChecked = look["align"] == "Center"
            self.tg_right.IsChecked = look["align"] == "Right"
            self.sw_fill.Background = (rgb_brush(look["background"])
                                       if look["background"]
                                       else brush("#FFFFFF"))
            self.sw_text.Background = (rgb_brush(look["text"])
                                       if look["text"] else brush("#000000"))
            if self.line_styles:
                self.lbl_borders.Text = self.border_summary(info)
            self.tb_width.Text = "{:.1f}".format(info["width_mm"])
            self.tb_height.Text = "{:.1f}".format(info["height_mm"])
        finally:
            self.ph_cell.Visibility = (System.Windows.Visibility.Collapsed
                                       if self.tb_cell.Text else
                                       System.Windows.Visibility.Visible)
            self.loading = False
            self.suppress_ac = False

    # ------------------------------------------------- inline editing
    def start_inline(self, initial=None):
        if not self.require_cell():
            return
        info = self.cells[self.sel]
        box = TextBox()
        box.Text = initial if initial is not None else (
            "" if info["param"] else info["raw"])
        box.BorderThickness = Thickness(0)
        box.Padding = Thickness(2, 0, 2, 0)
        box.Background = brush("#FFFFFF")
        box.FontSize = 11
        box.PreviewKeyDown += self.on_inline_key
        box.TextChanged += self.on_inline_changed
        box.LostKeyboardFocus += self.on_inline_lost
        info["border"].Child = box
        self.inline_box = box
        self.inline_key = self.sel
        self.inline_done = False
        box.Focus()
        if initial is None:
            box.SelectAll()
        else:
            box.CaretIndex = len(box.Text)
        self.show_ac(box, box.Text)

    def end_inline(self, commit):
        box = self.inline_box
        if box is None or self.inline_done:
            return
        self.inline_done = True
        self.ac_popup.IsOpen = False
        text = box.Text
        self.inline_box = None
        count = self.render_count
        if commit:
            self.apply_text(text)
        if self.render_count == count:
            # unchanged text: just close the box
            self.close_inline_cell(getattr(self, "inline_key", None), box)
        self.sv_preview.Focus()

    def on_inline_key(self, sender, args):
        if self.ac_key(args):
            return
        if args.Key == Key.Enter:
            self.end_inline(True)
            args.Handled = True
        elif args.Key == Key.Escape:
            self.end_inline(False)
            args.Handled = True

    def on_inline_changed(self, sender, args):
        if not self.inline_done:
            self.show_ac(sender, sender.Text)

    def on_inline_lost(self, sender, args):
        if self.inline_box is sender and not self.inline_done:
            self.end_inline(True)

    # ---------------------------------------------- inspector text box
    def on_cell_text_changed(self, sender, args):
        self.ph_cell.Visibility = (System.Windows.Visibility.Collapsed
                                   if self.tb_cell.Text else
                                   System.Windows.Visibility.Visible)
        if not self.suppress_ac and not self.loading:
            self.show_ac(self.tb_cell, self.tb_cell.Text)

    def on_cell_text_focus(self, sender, args):
        if not self.suppress_ac:
            self.show_ac(self.tb_cell, self.tb_cell.Text)

    def on_cell_text_key(self, sender, args):
        if self.ac_key(args):
            return
        if args.Key == Key.Enter:
            self.ac_popup.IsOpen = False
            self.apply_text(self.tb_cell.Text)
            args.Handled = True

    def on_suggest_for_cell(self, sender, args):
        if not self.require_cell():
            return
        self.tb_cell.Focus()
        self.show_ac(self.tb_cell, "", force=True)

    # ------------------------------------------------------ AUTO-SUGGEST
    def section_parameters(self):
        if self.sel and self.sel[0] == "Body":
            return self.parameters["circuit"]
        return self.parameters["equipment"]

    def context_words(self):
        """Words of the label left of / above the selected cell."""
        if self.sel is None:
            return [], ""
        name, row, col = self.sel
        keys = [(name, row, col - 1), (name, row - 1, col)]
        for section_name, rows, _ in self.layout:
            if name == "Body" and section_name == "Header" and rows:
                keys.append(("Header", rows[-1], col))  # column title
        for key in keys:
            info = self.cells.get(key)
            if info is None:
                continue
            text = info["param_label"] if info["param"] else info["raw"]
            if text and not info["param"]:
                words = [w for w in re.split(r"[\s:/()]+", text.lower()) if w]
                return words, text
        return [], ""

    def context_suggestions(self):
        words, label = self.context_words()
        phrases = []
        for word in words:
            phrases.extend(CONTEXT_SYNONYMS.get(word, [word]))
        scored = []
        for name, parameter_id in self.section_parameters():
            lower = name.lower()
            hits = sum(1 for phrase in phrases if phrase in lower)
            if hits:
                scored.append((-hits, len(name), name, parameter_id))
        scored.sort()
        return [("param", name, parameter_id, [])
                for _, _, name, parameter_id in scored[:MAX_SUGGESTIONS]], \
            label

    def show_ac(self, target, text, force=False):
        if (self.cb_autosuggest.IsChecked != True and not force) \
                or self.sel is None or not self.sel_editable():
            self.ac_popup.IsOpen = False
            return
        query = (text or "").strip()
        items = []
        if query:
            items.append(("text", query, None, []))
            scored = []
            for name, parameter_id in self.section_parameters():
                score = match_score(query, name)
                if score is not None:
                    scored.append((score[0], 0, name, ("param", name,
                                                       parameter_id,
                                                       score[1])))
            for label in LABEL_LIBRARY:
                score = match_score(query, label)
                if score is not None and label.lower() != query.lower():
                    scored.append((score[0], 1, label, ("label", label, None,
                                                        score[1])))
            scored.sort(key=lambda s: (s[0], s[1], s[2].lower()))
            items += [s[3] for s in scored[:MAX_SUGGESTIONS]]
            self.ac_header.Text = ("Parameters and labels" if len(items) > 1
                                   else "Press Enter to use this text")
        else:
            items, label = self.context_suggestions()
            self.ac_header.Text = (u"Suggested for \u201C{}\u201D".format(
                label) if label else "")
            if not items:
                self.ac_popup.IsOpen = False
                return
        self.ac_target = target
        self.ac_list.Items.Clear()
        for item in items:
            self.ac_list.Items.Add(self.ac_item(item))
        self.ac_list.SelectedIndex = 0
        self.ac_popup.PlacementTarget = target
        self.ac_popup.IsOpen = True

    def ac_item(self, entry):
        kind, text, _, positions = entry
        grid = Grid()
        for width in (GridLength(26), GridLength(1, GridUnitType.Star)):
            column = ColumnDefinition()
            column.Width = width
            grid.ColumnDefinitions.Add(column)
        badge = Border()
        badge.Width = 18
        badge.Height = 18
        badge.CornerRadius = CornerRadius(4)
        badge_text = TextBlock()
        badge_text.FontSize = 10
        badge_text.FontWeight = FontWeights.Bold
        badge_text.HorizontalAlignment = HorizontalAlignment.Center
        badge_text.VerticalAlignment = VerticalAlignment.Center
        if kind == "param":
            badge.Background = brush("#DBEAFE")
            badge_text.Text = "P"
            badge_text.Foreground = brush("#1D4ED8")
        elif kind == "label":
            badge.Background = brush("#F1F5F9")
            badge_text.Text = "T"
            badge_text.Foreground = brush("#475569")
        else:
            badge.Background = brush("#DCFCE7")
            badge_text.Text = u"\u21B5"
            badge_text.Foreground = brush("#15803D")
        badge.Child = badge_text
        grid.Children.Add(badge)
        if kind == "text":
            block = TextBlock()
            block.Inlines.Add(Run(u"Use text  "))
            quoted = Run(u"\u201C{}\u201D".format(text))
            quoted.FontWeight = FontWeights.SemiBold
            block.Inlines.Add(quoted)
        else:
            block = highlighted_text_block(text, positions)
        block.VerticalAlignment = VerticalAlignment.Center
        Grid.SetColumn(block, 1)
        grid.Children.Add(block)
        item = ListBoxItem()
        item.Content = grid
        item.Tag = entry
        item.Focusable = False
        item.Padding = Thickness(4, 4, 8, 4)
        return item

    def ac_key(self, args):
        """Keyboard in a text box while the popup is open. True = handled."""
        if not self.ac_popup.IsOpen:
            return False
        count = self.ac_list.Items.Count
        if args.Key == Key.Down and count:
            self.ac_list.SelectedIndex = min(count - 1,
                                             self.ac_list.SelectedIndex + 1)
            self.ac_list.ScrollIntoView(self.ac_list.SelectedItem)
        elif args.Key == Key.Up and count:
            self.ac_list.SelectedIndex = max(0,
                                             self.ac_list.SelectedIndex - 1)
            self.ac_list.ScrollIntoView(self.ac_list.SelectedItem)
        elif args.Key in (Key.Enter, Key.Tab) and count:
            self.ac_accept(self.ac_list.SelectedItem)
        elif args.Key == Key.Escape:
            self.ac_popup.IsOpen = False
        else:
            return False
        args.Handled = True
        return True

    def on_ac_mouse(self, sender, args):
        item = ItemsControl.ContainerFromElement(self.ac_list,
                                                 args.OriginalSource)
        if item is not None:
            args.Handled = True
            self.ac_accept(item)

    def ac_accept(self, item):
        if item is None:
            return
        kind, text, parameter_id, _ = item.Tag
        self.ac_popup.IsOpen = False
        was_inline = self.inline_box is not None
        if was_inline:
            self.inline_done = True
            self.inline_box = None
        count = self.render_count
        if kind == "param":
            self.apply_parameter(parameter_id, text)
        else:
            self.apply_text(text)
        if was_inline and self.render_count == count:
            self.render()
        self.sv_preview.Focus()

    def on_autosuggest_click(self, sender, args):
        if self.cb_autosuggest.IsChecked != True:
            self.ac_popup.IsOpen = False

    # -------------------------------------------------------------- misc
    def on_zoom_changed(self, sender, args):
        try:
            value = self.sl_zoom.Value
            self.sp_preview.LayoutTransform = ScaleTransform(value, value)
            self.lbl_zoom.Text = "{:.0f} %".format(self.sl_zoom.Value * 100)
        except Exception:
            pass        # fires once while the window is still loading

    def on_preview_wheel(self, sender, args):
        if Keyboard.Modifiers & ModifierKeys.Control:
            step = 0.1 if args.Delta > 0 else -0.1
            self.sl_zoom.Value = max(0.5, min(2.5, self.sl_zoom.Value + step))
            args.Handled = True

    def on_refresh(self, sender, args):
        self.temp_dirty = set(self.temp_views.keys())
        self.real_fresh = set()
        self.render()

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
        # A preview schedule created after that edit is rolled back with it.
        for key, view in list(self.temp_views.items()):
            if not safe(lambda: view.IsValidObject, False):
                del self.temp_views[key]
        self.temp_dirty = set(self.temp_views.keys())
        self.collect_panels()           # undone "apply template" changes
        self.real_fresh = set()         # which schedules use which template
        target = None
        for template in self.templates:
            if element_id_value(template.Id) == entry["template_key"]:
                target = template
        if target is not None and target is not self.template:
            self.cb_template.SelectedIndex = self.templates.index(target)
        else:
            self.loading = True
            self.tb_name.Text = self.template.Name
            self.loading = False
            self.build_options()
            self.show_usage()
            self.fill_sources()
        index = self.templates.index(self.template)
        self.loading = True
        self.cb_template.Items[index] = u"{}   \u00B7  {}".format(
            self.template.Name, template_kind(self.template))
        self.cb_template.SelectedIndex = index
        self.loading = False
        self.update_footer()
        self.set_status(u"\u21B6 Undone: " + entry["label"], "ok")

    def on_window_key(self, sender, args):
        ctrl = (Keyboard.Modifiers & ModifierKeys.Control) == \
            ModifierKeys.Control
        focused = Keyboard.FocusedElement
        in_text = isinstance(focused, TextBox)
        key = args.Key
        if ctrl and key == Key.S:
            self.on_apply(None, None)
            args.Handled = True
            return
        if key == Key.Escape and self.drag_mode == "move":
            self.cancel_drag()
            args.Handled = True
            return
        if key == Key.Escape and not in_text:
            if self.ac_popup.IsOpen or self.palette_popup.IsOpen:
                self.ac_popup.IsOpen = False
                self.palette_popup.IsOpen = False
            else:
                self.Close()
            args.Handled = True
            return
        if in_text:
            return
        if ctrl and key == Key.Z:
            self.undo_last()
            args.Handled = True
            return
        if not self.sv_preview.IsKeyboardFocusWithin:
            return      # arrows etc. keep working in lists and combos
        shift = (Keyboard.Modifiers & ModifierKeys.Shift) == \
            ModifierKeys.Shift
        handled = True
        if ctrl and key == Key.C:
            self.copy_selection()
        elif ctrl and key == Key.X:
            self.copy_selection(cut=True)
        elif ctrl and key == Key.V:
            self.paste("content" if shift else "all")
        elif ctrl and key == Key.A:
            self.select_section()
        elif ctrl and key == Key.B:
            self.toggle_style("bold")
        elif ctrl and key == Key.I:
            self.toggle_style("italic")
        elif ctrl and key == Key.U:
            self.toggle_style("underline")
        elif key == Key.Up:
            self.move_selection(-1, 0, shift)
        elif key == Key.Down:
            self.move_selection(1, 0, shift)
        elif key == Key.Left:
            self.move_selection(0, -1, shift)
        elif key == Key.Right:
            self.move_selection(0, 1, shift)
        elif key in (Key.F2, Key.Enter):
            self.start_inline()
        elif key in (Key.Delete, Key.Back):
            self.clear_selection()
        else:
            handled = False
        args.Handled = handled

    def on_text_input(self, sender, args):
        """Typing on a selected cell starts editing it in place, like a
        spreadsheet."""
        if (not self.sv_preview.IsKeyboardFocusWithin
                or isinstance(Keyboard.FocusedElement, TextBox)
                or not args.Text):
            return
        if (Keyboard.Modifiers & ModifierKeys.Control) == \
                ModifierKeys.Control:
            return
        if args.Text.isspace() or ord(args.Text[0]) < 32:
            return
        if self.sel is not None and self.sel_editable():
            self.start_inline(initial=args.Text)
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
            # NOT a Yes / No question: "Yes" used to mean "discard", and
            # pressing it threw every change away.
            choice = forms.alert(
                u"You have {} change(s) that are not in Revit yet.".format(
                    len(self.session.history)),
                sub_msg=u"Apply keeps them in the template and updates the "
                        u"panel schedules. Discard throws them away.",
                title=TITLE, ok=False,
                options=["Apply changes to Revit", "Discard all changes",
                         "Keep editing"])
            if choice == "Apply changes to Revit":
                self.commit_name()
                self.applied = True
            elif choice != "Discard all changes":
                args.Cancel = True
                return
        before = {}
        if self.applied and not self.session.closed:
            for key in set(e["template_key"] for e in self.session.history):
                for template in self.templates:
                    if element_id_value(template.Id) == key:
                        before[key] = (template, safe(
                            lambda: template_signature(template)))
        try:
            self.session.finish(
                keep=self.applied,
                update_views=bool(self.cb_update_views.IsChecked))
        except Exception as error:
            forms.alert("Could not finish the edit session:\n{}".format(
                error), title=TITLE, warn_icon=True)
        # did the templates really keep what the editor showed?
        self.save_check = []
        self.shaded = {}                # template name -> shaded cells
        for key, (template, signature) in before.items():
            after = safe(lambda: template_signature(template))
            self.shaded[safe(lambda: template.Name, "?")] = shaded_cells(
                after)
            if signature is None or after is None:
                changed = None
            else:
                changed = len([cell for cell in set(signature) | set(after)
                               if signature.get(cell) != after.get(cell)])
            self.save_check.append((safe(lambda: template.Name, "?"),
                                    changed))


# =============================================================================
# Settings (remembered between runs)
# =============================================================================
def load_settings():
    settings = {"autosuggest": True, "last_template": "",
                "update_views": True}
    try:
        config = script.get_config()
        settings["autosuggest"] = config.get_option("autosuggest",
                                                    "1") == "1"
        settings["update_views"] = config.get_option("update_views",
                                                     "1") == "1"
        settings["last_template"] = config.get_option("last_template", "")
    except Exception:
        pass
    return settings


def save_settings(form):
    try:
        config = script.get_config()
        config.autosuggest = "1" if form.cb_autosuggest.IsChecked else "0"
        config.update_views = "1" if form.cb_update_views.IsChecked else "0"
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
        forms.alert("Open a project (not a family) to edit panel schedule "
                    "templates.", title=TITLE, exitscript=True)
    templates = sorted(
        DB.FilteredElementCollector(doc).OfClass(PanelScheduleTemplate),
        key=lambda t: (template_kind(t), t.Name.lower()))
    if not templates:
        forms.alert("This project has no panel schedule templates.\n\n"
                    "Load or create one (Manage > Panel Schedule Templates) "
                    "and run the tool again.", title=TITLE, exitscript=True)
    form = PanelScheduleEditor(templates, load_settings())
    form.ShowDialog()
    save_settings(form)
    count = len(form.session.history)
    if form.applied and count:
        names = sorted(set(e["template_name"] for e in form.session.history))
        print("{} change(s) applied to: {}  (one Ctrl+Z in Revit undoes "
              "them all)".format(count, ", ".join(names)))
    if count:
        show_apply_report(form, count)


def apply_report_lines(form, count):
    """What happened on close: template saved? schedules updated?"""
    session = form.session
    if not form.applied:
        return False, [u"{} change(s) were DISCARDED - nothing was changed "
                       u"in Revit.".format(count)]
    lines, problem = [u"TEMPLATE"], False
    for name, changed in form.save_check:
        if changed is None:
            lines.append(u"\u2022 \u201C{}\u201D: saved (could not be "
                         u"double-checked)".format(name))
        elif changed:
            problem = True
            lines.append(u"\u2716 \u201C{}\u201D: {} cell(s) are different "
                         u"after saving - Revit did not keep the changes"
                         .format(name, changed))
        else:
            lines.append(u"\u2714 \u201C{}\u201D: saved - it looks exactly "
                         u"as in the editor".format(name))
    lines.append(u"")
    lines.append(u"PANEL SCHEDULES")
    names = [name for name, _ in form.save_check]
    if not session.update_requested:
        lines.append(u"\u2022 Not updated: \u201CUpdate panel schedules on "
                     u"Apply\u201D was switched off. Run the editor again and "
                     u"press \u201CUpdate panel schedules now\u201D.")
    elif not session.report:
        problem = True
        lines.append(u"\u2716 No panel schedule uses {}, so no panel "
                     u"schedule could change.".format(u", ".join(
                         u"\u201C{}\u201D".format(n) for n in names)))
        used = safe(lambda: templates_in_use(doc), {})
        if used:
            lines.append(u"   The panel schedules in this model use: " +
                         u", ".join(u"{} ({})".format(n, c) for n, c in
                                    sorted(used.items())))
            lines.append(u"   Edit one of those templates, or open the "
                         u"editor and use \u201CApply to other schedules..."
                         u"\u201D to switch the panels to your template.")
    else:
        lines += schedule_report(session.report, form.line_style_lookup, 8)
        if [r for r in session.report if r["error"] or r["diffs"]]:
            problem = True
    lines += shading_notes(getattr(form, "shaded", {}))
    return problem, lines


def shading_notes(shaded):
    """Report lines about cell shading: how many cells are shaded, and the
    dark canvas warning when Revit hides it on screen."""
    lines = []
    if not any(shaded.values()):
        return lines
    lines.append(u"")
    lines.append(u"SHADING")
    for name, count in sorted(shaded.items()):
        if count:
            lines.append(u"\u2022 \u201C{}\u201D: {} shaded cell(s) saved "
                         u"in the template".format(name, count))
    if canvas_theme() == "Dark":
        lines.append(u"\u26A0 " + DARK_CANVAS_NOTE)
    return lines


def show_apply_report(form, count):
    problem, lines = apply_report_lines(form, count)
    print(u"Panel Schedule Template Editor v{}".format(VERSION))
    for line in lines:
        print(line)
    if not form.applied:
        return
    schedules = [r for r in (form.session.report or []) if not r["error"]]
    summary = (u"Something did not reach the panel schedules - see the "
               u"details." if problem else
               u"Applied. {} panel schedule(s) updated.".format(
                   len(schedules)))
    sub_msg = u"Show details lists the template and every panel schedule."
    if any(getattr(form, "shaded", {}).values()) and \
            canvas_theme() == "Dark":
        sub_msg = DARK_CANVAS_NOTE + u"\n\n" + sub_msg
    forms.alert(summary, sub_msg=sub_msg, expanded=u"\n".join(lines),
                title=TITLE, warn_icon=problem)


main()

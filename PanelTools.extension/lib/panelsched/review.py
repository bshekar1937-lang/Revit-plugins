# -*- coding: utf-8 -*-
# =============================================================================
# MDB REVIEW FIXES
# -----------------------------------------------------------------------------
# Applies the review comments of the MDB panel schedule mark-up in one go.
#
#   PART 1 - TEMPLATES (switchboard / MDB templates you pick)
#     * Panel Location   -> becomes the panel's Location parameter
#                           (filled automatically by part 2)
#     * Voltage (V)      -> "400/230 V"                      (VOLTAGE_TEXT)
#     * IP Rating        -> "IP41"                           (IP_RATING_TEXT)
#     * Fault Rating     -> struck out: label + value cleared (FAULT_RATING)
#     * SP/TP            -> "TP/SP"                          (POLES_HEADING)
#     * ACB/MCCB/ISOLATOR OR RATING AMPS -> "BREAKER RATING (A)"
#     * Size (mm²)       -> "Phase Cable Size (mm²)" / "ECC Cable Size (mm²)"
#     * INCOMER rows     -> No. of runs ... ECC size merged into one cell
#                           showing the busbar rating (the value used next
#                           to "Busbar Rating")
#     * Text alignment   -> headings and values centred (H + V), double
#                           spaces removed ("Y-PH   (kW)" -> "Y-PH (kW)").
#     * Same text size   -> every heading gets the same font, size and bold
#                           (R-PH / Y-PH / B-PH / TOTAL no longer differ),
#                           every value the same font and size; panel
#                           information labels bold, values left as they are
#     * INCOMING title   -> above the incomer table, looks like OUTGOING
#     * Cable sizes      -> "95" instead of "95.00 mm" (heading says mm²)
#
#   PART 2 - SCHEDULES (panel schedules you pick, i.e. the real data)
#     * Panel Location   -> filled from the room / space the panel stands in
#                           (this model, MEP spaces or linked models)
#     * SPARE and SPACE  -> no cable size, no runs / cores, no cable type,
#                           no fault duty, no load (spare load set to 0,
#                           text parameters set to SPARE_SPACE_TEXT).
#                           SPACE rows also lose the breaker rating.
#     * Fault duty kA    -> empty cells (e.g. PFC / AHF feeders) get the
#                           value the other circuits of that panel use.
#
# Cells are found by their heading text, not by position, so the script
# works on every template that uses these headings. Everything it changed
# and everything it could not find is listed at the end.
# One undoable step per part (Ctrl+Z). Revit 2024, pyRevit (IronPython or
# CPython engine).
# =============================================================================

# ---------------------------------------------------------------- SETTINGS ---
VOLTAGE_TEXT = u"400/230 V"         # u"" = leave the voltage cell alone
IP_RATING_TEXT = u"IP41"            # u"" = leave alone
FAULT_RATING = u"clear"             # u"clear" | u"keep" | text, e.g. u"50 kA"
POLES_HEADING = u"TP/SP"
BREAKER_HEADING = u"BREAKER RATING (A)"
PHASE_CABLE_HEADING = u"PHASE CABLE SIZE (mm²)"
ECC_CABLE_HEADING = u"ECC CABLE SIZE (mm²)"
INCOMER_BUSBAR_PREFIX = u"BUSBAR "  # text in front of the busbar rating
CENTER_TEXT = True                  # centre headings and values
HEADING_CASE = u"upper"             # u"upper" = CIRCUIT NO., PANEL TAG NO.
                                    # u"title" = Circuit No.   u"keep" = as is
                                    # (headings, titles, INCOMER and panel
                                    # information labels)
                                    # (kW, kVA, kA, mm\u00b2, TP/SP, ECC, ELCB ...
                                    # always keep their own spelling)
SAME_SIZE_TEXT = True               # one font + size for all headings (bold)
                                    # and values - ONE size for the whole
                                    # table (the size most values use)
INCOMING_TITLE = u"INCOMING"        # title above the incomer table, styled
                                    # like OUTGOING (u"" = no title)
CABLE_SIZE_PLAIN = True             # cable sizes as "95", not "95.00 mm"

REAPPLY_TO_SCHEDULES = True         # existing schedules keep their own copy of
                                    # the template - re-apply the fixed
                                    # template so they show the changes
                                    # (cell edits made in a schedule itself
                                    # are replaced by the template)

# Colours (hex). COLOURS = False leaves all colours as they are.
# Blue headings; value cells keep the shading your template already has
# (tan / grey input columns); yellow only for key values.
COLOURS = True
HEADING_FILL = u"#DCE8F6"    # headings, INCOMING / OUTGOING, footer labels
HEADING_TEXT = u"#1F3864"
WHITE = u"#FFFFFF"
VALUE_TEXT = u"#000000"
LABEL_FILL = HEADING_FILL    # panel info labels, INCOMER labels (same blue)
LABEL_TEXT = u"#1F3864"
INCOMER_FILL = WHITE         # unshaded incomer values
HIGHLIGHT_FILL = u"#FFF6D9"  # key values: BUSBAR cells, TCL, total diversified
HIGHLIGHT_TEXT = u"#5C4400"
KEEP_TEMPLATE_SHADING = True # value cells already shaded in the template
                             # (tan, grey ...) keep their colour
FOOTER_SAME_LINES = True     # footer total block gets the line style most
                             # of the table uses ("check the line type")
MARK_MANUAL = False          # True = cells you type in turn MANUAL_FILL
MANUAL_FILL = u"#EEF7E9"     # (unless the template already shades them)
CABLE_GROUP = CABLE_SUB = HEADING_FILL
CABLE_TEXT = HEADING_TEXT
LOAD_GROUP = LOAD_SUB = HEADING_FILL
LOAD_TEXT = VALUE_TEXT       # kW / kVA values
METER_GROUP = METER_SUB = HEADING_FILL
METER_TEXT = HEADING_TEXT

LOCATION_FORMAT = u"{name}"         # also {number}, {level}: u"{name} - {number}"
OVERWRITE_LOCATION = False          # True = replace locations already typed
SPARE_SPACE_TEXT = u"-"             # shown in text cells of spare/space rows
SET_SPARE_LOAD_TO_ZERO = True
FAULT_DUTY_DEFAULT = u""            # used when no circuit of a panel has one
# ------------------------------------------------------------------------------

import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import PanelScheduleTemplate, PanelScheduleView
from pyrevit import forms, revit, script

doc = revit.doc
output = script.get_output()
VERSION = u"2026-12-05 v3 (one heading colour)"
TITLE = "MDB Review Fixes"


def bind():
    global doc, output
    doc = revit.doc
    output = script.get_output()


SECTIONS = [("Header", DB.SectionType.Header),
            ("Body", DB.SectionType.Body),
            ("Summary", DB.SectionType.Summary),
            ("Footer", DB.SectionType.Footer)]

# Labels of the panel information block (left and right of the header).
INFO_LABELS = ("paneltagno", "paneltag", "panelname", "panellocation",
               "location", "fedfrom", "suppliedfrom", "voltage", "voltagev",
               "spdtypeatincomer", "spdtype", "busbarrating", "faultrating",
               "iprating", "noofways", "ways")

# Headings of the columns emptied on SPARE / SPACE rows.
SPARE_COLUMNS = ("noofruns", "noofcores", "sizemm", "cabletype",
                 "faultduty", "elcb", "rphkw", "yphkw", "bphkw",
                 "totalkw", "totalkva")
SPACE_ONLY_COLUMNS = ("breaker", "mccb", "isolato")
# Headings written the same way everywhere (key = letters/digits only).
CANONICAL_HEADINGS = {
    "rphkw": u"R-PH (kW)", "yphkw": u"Y-PH (kW)", "bphkw": u"B-PH (kW)",
    "totalkw": u"Total (kW)", "totalkva": u"Total (kVA)",
    "noofruns": u"No of Runs", "noofcores": u"No of Cores",
    "faultdutyka": u"Fault Duty kA", "elcbreq": u"ELCB Req.",
    "cabletype": u"Cable Type", "circuitno": u"Circuit No.",
}

# Words that keep their own spelling when headings are re-cased.
KEEP_WORDS = dict((w.lower(), w) for w in (
    u"kW", u"kVA", u"kA", u"kWh", u"kVAR", u"mm", u"mm\u00b2", u"TP", u"SP",
    u"ECC", u"ELCB", u"ACB", u"MCCB", u"MCB", u"RCD", u"RCBO", u"PH", u"1PH",
    u"3PH", u"LV", u"HV", u"CT", u"SMDB", u"DB", u"MDB", u"MCC", u"TCL",
    u"IP", u"SPD", u"PFC", u"AHF", u"R", u"Y", u"B", u"A", u"V", u"No"))
UNIT_WORDS = dict((w.lower(), w) for w in (     # kept in capitals mode
    u"kW", u"kVA", u"kA", u"kWh", u"kVAR", u"mm", u"mm\u00b2"))
SMALL_WORDS = (u"of", u"in", u"and", u"or", u"at", u"to", u"for")
SECTION_TITLES = ("incoming", "outgoing")
FOOTER_LABELS = ("totalconnectedload", "demandfactor", "maximumdemandload",
                 "overalldiversityfactor", "diversityfactor",
                 "totaldiversifiedload")
KEY_FOOTER_LABELS = ("totalconnectedload", "totaldiversifiedload")
# Fills written by earlier versions of this script - reset to white, they
# are not your template's own shading.
OLD_SCRIPT_FILLS = set(c.upper() for c in (
    "#1F3864", "#D6DCE4", "#F2F5FA", "#FFF2CC", "#7F4F00", "#A66A00",
    "#375623", "#548235", "#3A3A3A", "#595959", "#DDEBF7", "#F7FAFD",
    "#FCE4D6", "#FDF0E8", "#E2EFDA", "#EFF6EA", "#E7E6E6", "#EEF5FC",
    "#F8F8F8", "#FBFDFF", "#FFF9E6", "#FEF2EB", "#FFF8F4", "#F1F8ED",
    "#F8FCF5", "#FAFAFA", "#E9F1FA", "#F4F8FC", "#EEF7E9"))
LOAD_PARAMS = ("RBS_ELEC_APPARENT_LOAD", "RBS_ELEC_APPARENT_LOAD_PHASEA",
               "RBS_ELEC_APPARENT_LOAD_PHASEB", "RBS_ELEC_APPARENT_LOAD_PHASEC")


# =============================================================================
# Helpers
# =============================================================================
def norm(text):
    """'Panel Location.' -> 'panellocation' (letters and digits only)."""
    return re.sub(r"[^a-z0-9]", u"", (text or u"").lower())


def id_value(element_id):
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def is_valid(element_id):
    return element_id is not None and \
        element_id != DB.ElementId.InvalidElementId


def element_name(element):
    try:
        return element.Name
    except Exception:
        return DB.Element.Name.GetValue(element)


def rows(section):
    return range(section.FirstRowNumber, section.LastRowNumber + 1)


def cols(section):
    return range(section.FirstColumnNumber, section.LastColumnNumber + 1)


def merged_area(section, r, c):
    try:
        m = section.GetMergedCell(r, c)
        return m.Top, m.Left, m.Bottom, m.Right
    except Exception:
        return r, c, r, c


def is_child(section, r, c):
    top, left, _, _ = merged_area(section, r, c)
    return top != r or left != c


def text_of(section, r, c):
    try:
        if section.GetCellType(r, c) == DB.CellType.Text:
            return section.GetCellText(r, c) or u""
    except Exception:
        pass
    return u""


def set_text(section, r, c, text):
    try:
        section.SetCellType(r, c, DB.CellType.Text)
    except Exception:
        pass
    if text:
        section.SetCellText(r, c, text)
    else:
        section.ClearCell(r, c)


def text_cells(data):
    """[(section name, section, row, col, text)] of every text cell."""
    found = []
    for name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        for r in rows(section):
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                text = text_of(section, r, c)
                if text.strip():
                    found.append((name, section, r, c, text))
    return found


def value_cell(section, r, c):
    """The cell right of a label (after the label's merged area)."""
    _, _, _, right = merged_area(section, r, c)
    if right + 1 > section.LastColumnNumber:
        return None
    top, left, _, _ = merged_area(section, r, right + 1)
    return top, left


def find_labels(cells, keys):
    return [cell for cell in cells if norm(cell[4]) in keys]


def equipment_category():
    return DB.ElementId(DB.BuiltInCategory.OST_ElectricalEquipment)


def set_builtin_param(section, r, c, bip):
    pid = DB.ElementId(bip)
    candidates = []
    try:
        candidates.append(section.GetCellCategoryId(r, c))
    except Exception:
        pass
    candidates.append(equipment_category())
    for cid in candidates:
        if not is_valid(cid):
            continue
        try:
            if section.IsAcceptableParamIdAndCategoryId(r, pid, cid):
                section.SetCellParamIdAndCategoryId(r, c, pid, cid)
                return True
        except Exception:
            pass
    return False


def snapshot(section, r, c):
    """Content of a cell, to copy it elsewhere."""
    cell_type = section.GetCellType(r, c)
    if cell_type == DB.CellType.CombinedParameter:
        return ("combined", list(section.GetCellCombinedParameters(r, c)))
    if cell_type in (DB.CellType.Parameter, DB.CellType.Inherited):
        pid = section.GetCellParamId(r, c)
        if is_valid(pid):
            return ("param", (pid, section.GetCellCategoryId(r, c)))
    return ("text", section.GetCellText(r, c) or u"")


def write_snapshot(section, r, c, snap, prefix=u""):
    from System.Collections.Generic import List
    kind, value = snap
    if kind == "text":
        set_text(section, r, c, (prefix + value).strip())
        return True
    if kind == "param" and not prefix:
        pid, cid = value
        for category in (cid, equipment_category()):
            try:
                if is_valid(category) and section.IsAcceptableParamIdAndCategoryId(
                        r, pid, category):
                    section.SetCellParamIdAndCategoryId(r, c, pid, category)
                    return True
            except Exception:
                pass
        return False
    if kind == "param":
        pid, cid = value
        part = DB.TableCellCombinedParameterData.Create()
        part.ParamId = pid
        part.CategoryId = cid if is_valid(cid) else equipment_category()
        part.Prefix = prefix
        part.Suffix = u""
        part.Separator = u""
        part.SampleValue = u""
        parts = [part]
    else:
        parts = []
        for index, old in enumerate(value):
            part = DB.TableCellCombinedParameterData.Create()
            part.ParamId = old.ParamId
            part.CategoryId = old.CategoryId
            part.Prefix = (prefix if index == 0 else u"") + (old.Prefix or u"")
            part.Suffix = old.Suffix or u""
            part.Separator = old.Separator or u""
            part.SampleValue = old.SampleValue or u""
            parts.append(part)
    items = List[DB.TableCellCombinedParameterData]()
    for part in parts:
        items.Add(part)
    try:
        section.SetCellType(r, c, DB.CellType.CombinedParameter)
    except Exception:
        pass
    section.SetCellCombinedParameters(r, c, items)
    return True


def center(section, r, c):
    try:
        if not section.AllowOverrideCellStyle(r, c):
            return False
    except Exception:
        pass
    style = section.GetTableCellStyle(r, c)
    options = style.GetCellStyleOverrideOptions()
    style.FontHorizontalAlignment = DB.HorizontalAlignmentStyle.Center
    style.FontVerticalAlignment = DB.VerticalAlignmentStyle.Middle
    options.HorizontalAlignment = True
    options.VerticalAlignment = True
    style.SetCellStyleOverrideOptions(options)
    section.SetCellStyle(r, c, style)
    return True


# =============================================================================
# PART 1 - templates
# =============================================================================
def fix_template(template, log, problems):
    name = element_name(template)
    data = template.GetTableData()

    def note(text):
        log.append(u"{}: {}".format(name, text))

    def missing(text):
        problems.append(u"{}: {}".format(name, text))

    cells = text_cells(data)

    # ---- panel information block ------------------------------------------
    def label_value(keys, what, quiet=False):
        labels = find_labels(cells, keys)
        if not labels and not quiet:
            missing(u"no '{}' label found".format(what))
        result = []
        for _, section, r, c, _ in labels:
            target = value_cell(section, r, c)
            if target is None:
                missing(u"nothing right of '{}'".format(what))
                continue
            result.append((section, r, c, target[0], target[1]))
        return result

    for section, _, _, r, c in label_value(("panellocation",),
                                           "Panel Location"):
        if set_builtin_param(section, r, c,
                             DB.BuiltInParameter.RBS_ELEC_PANEL_LOCATION_PARAM):
            note(u"Panel Location -> Location parameter")
        else:
            missing(u"Revit did not accept the Location parameter")

    if VOLTAGE_TEXT:
        for section, _, _, r, c in label_value(("voltage", "voltagev"),
                                               "Voltage"):
            set_text(section, r, c, VOLTAGE_TEXT)
            note(u"Voltage -> " + VOLTAGE_TEXT)

    if IP_RATING_TEXT:
        for section, _, _, r, c in label_value(("iprating",), "IP Rating"):
            set_text(section, r, c, IP_RATING_TEXT)
            note(u"IP Rating -> " + IP_RATING_TEXT)

    if FAULT_RATING and FAULT_RATING.lower() != u"keep":
        for section, lr, lc, r, c in label_value(("faultrating",),
                                                 "Fault Rating", quiet=True):
            if FAULT_RATING.lower() == u"clear":
                set_text(section, lr, lc, u"")
                set_text(section, r, c, u"")
                note(u"Fault Rating row cleared")
            else:
                set_text(section, r, c, FAULT_RATING)
                note(u"Fault Rating -> " + FAULT_RATING)

    # ---- headings ----------------------------------------------------------
    for _, section, r, c, text in cells:
        key = norm(text)
        if key in ("sptp", "tpsp") and text != POLES_HEADING:
            set_text(section, r, c, POLES_HEADING)
            note(u"'{}' -> '{}'".format(text, POLES_HEADING))
        elif ("mccb" in key or "isolato" in key) and text != BREAKER_HEADING:
            set_text(section, r, c, BREAKER_HEADING)
            note(u"'{}' -> '{}'".format(text.replace(u"\n", u" "),
                                         BREAKER_HEADING))

    size_cells = {}
    for _, section, r, c, text in cells:
        if "sizemm" in norm(text):
            size_cells.setdefault((id(section), r), []).append(
                (c, section, text))
    for (_, row), group in size_cells.items():
        group.sort(key=lambda item: item[0])
        for (c, section, text), new in zip(
                group, (PHASE_CABLE_HEADING, ECC_CABLE_HEADING)):
            if text != new:
                set_text(section, row, c, new)
                note(u"'{}' -> '{}'".format(text.replace(u"\n", u" "), new))

    # tidy double spaces ("Y-PH   (kW)"), same wording everywhere
    for name_, section, r, c, text in text_cells(data):
        tidy = u" ".join(re.sub(u"[ \t]{2,}", u" ", line).strip()
                         for line in text.split(u"\n")).strip()
        if norm(tidy) in CANONICAL_HEADINGS:
            tidy = recase(CANONICAL_HEADINGS[norm(tidy)])
        if tidy != text:
            section.SetCellText(r, c, tidy)
            if norm(tidy) in CANONICAL_HEADINGS:
                note(u"'{}' -> '{}'".format(text.replace(u"\n", u" "), tidy))
    cells = text_cells(data)

    # ---- INCOMING title (like OUTGOING) ----------------------------------
    if INCOMING_TITLE and add_incoming_title(data, cells, note, missing):
        cells = text_cells(data)
    apply_case(data, note)
    cells = text_cells(data)

    # ---- incomer rows: merge runs ... ECC size, show busbar rating --------
    busbar = None
    for _, section, r, c, _ in find_labels(cells, ("busbarrating",)):
        target = value_cell(section, r, c)
        if target:
            busbar = snapshot(section, target[0], target[1])
            break
    incomers = [cell for cell in cells if norm(cell[4]).startswith("incomer")]
    if incomers and busbar is None:
        missing(u"no 'Busbar Rating' value to show in the incomer rows")
    for _, section, r, c, text in incomers if busbar else []:
        runs = [cell for cell in cells if cell[1] is section and cell[2] < r
                and norm(cell[4]) == "noofruns"]
        sizes = [cell for cell in cells if cell[1] is section and cell[2] < r
                 and "sizemm" in norm(cell[4])]
        if not runs or not sizes:
            missing(u"'{}': 'No of Runs' / 'Size (mm²)' headings not found "
                    u"above it in the same section".format(text.strip()))
            continue
        left = max(runs, key=lambda cell: cell[2])[3]
        last = max(cell[2] for cell in sizes)
        right_cell = max([cell for cell in sizes if cell[2] == last],
                         key=lambda cell: cell[3])
        right = merged_area(section, right_cell[2], right_cell[3])[3]
        if right <= left:
            continue
        if merged_area(section, r, left) != (r, left, r, right):
            for col in range(left, right + 1):
                try:
                    section.ClearCell(r, col)
                except Exception:
                    pass
            section.MergeCells(DB.TableMergedCell(r, left, r, right))
        if write_snapshot(section, r, left, busbar, INCOMER_BUSBAR_PREFIX):
            center(section, r, left)
            note(u"'{}': columns {}-{} merged, shows busbar rating".format(
                text.strip(), left, right))
        else:
            missing(u"'{}': busbar rating could not be placed".format(
                text.strip()))

    # ---- alignment, same font / size ------------------------------------
    restyle(data, note)
    if COLOURS:
        colour(data, note, template)
    if CABLE_SIZE_PLAIN:
        plain_cable_sizes(data, note)

    template.SetTableData(data)


def recase(text):
    """'CIRCUIT NO.' -> 'Circuit No.', keeping kW, kVA, TP/SP, ECC ..."""
    if HEADING_CASE == u"keep":
        return text
    if HEADING_CASE == u"upper":
        parts = re.split(u"([^\\s/()\\-&:.,]+)", text)
        return u"".join(
            UNIT_WORDS.get(w.lower(), w.upper()) if i % 2 else w
            for i, w in enumerate(parts))
    parts = re.split(u"([^\\s/()\\-&:.,]+)", text)
    first = True
    for index, word in enumerate(parts):
        if index % 2 == 0:
            continue
        low = word.lower()
        if low in KEEP_WORDS:
            parts[index] = KEEP_WORDS[low]
        elif low in SMALL_WORDS and not first:
            parts[index] = low
        else:
            parts[index] = word[:1].upper() + word[1:].lower()
        first = False
    return u"".join(parts)


def apply_case(data, note):
    count = 0
    for section_name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        for r in rows(section):
            kind = row_kind(section, r)
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                text = text_of(section, r, c)
                key = norm(text)
                if not text.strip():
                    continue
                if kind in ("heading", "title") or (
                        kind == "info" and key in INFO_LABELS) or key.startswith(
                        "incomer") or any(
                        key.startswith(k) for k in FOOTER_LABELS):
                    new = recase(text)
                    if new != text:
                        section.SetCellText(r, c, new)
                        count += 1
    if count:
        note(u"{} heading(s) written in {} case".format(count, HEADING_CASE))


def row_kind(section, r):
    """'info', 'title', 'heading', 'value' or 'empty'."""
    texts, has_param = [], False
    for c in cols(section):
        if is_child(section, r, c):
            continue
        try:
            cell_type = section.GetCellType(r, c)
        except Exception:
            continue
        if cell_type == DB.CellType.Text:
            text = norm(section.GetCellText(r, c))
            if text:
                texts.append(text)
        elif cell_type in (DB.CellType.Parameter, DB.CellType.Inherited,
                           DB.CellType.CombinedParameter,
                           DB.CellType.CalculatedValue):
            has_param = True
    if any(t in INFO_LABELS for t in texts):
        return "info"
    if has_param or any(t.startswith("incomer") for t in texts):
        return "value"
    if len(texts) == 1 and texts[0] in SECTION_TITLES:
        return "title"
    return "heading" if texts else "empty"


def most_common(values):
    counts = {}
    for value in values:
        if value is not None:
            counts[value] = counts.get(value, 0) + 1
    return max(counts, key=counts.get) if counts else None


def style_cell(section, r, c, font=None, size=None, bold=None, align=True):
    try:
        if not section.AllowOverrideCellStyle(r, c):
            return False
    except Exception:
        pass
    style = section.GetTableCellStyle(r, c)
    options = style.GetCellStyleOverrideOptions()
    if font:
        style.FontName = font
        options.Font = True
    if size:
        style.TextSize = size
        options.FontSize = True
    if bold is not None:
        style.IsFontBold = bold
        options.Bold = True
    if align:
        style.FontHorizontalAlignment = DB.HorizontalAlignmentStyle.Center
        style.FontVerticalAlignment = DB.VerticalAlignmentStyle.Middle
        options.HorizontalAlignment = True
        options.VerticalAlignment = True
    style.SetCellStyleOverrideOptions(options)
    section.SetCellStyle(r, c, style)
    return True


def restyle(data, note):
    """Headings: one font / size, bold, centred. Values: one font / size,
    centred. Info block: labels bold, nothing else changed."""
    groups = {"heading": [], "value": [], "info": [], "title": []}
    for _, section_type in SECTIONS[:2]:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        for r in rows(section):
            kind = row_kind(section, r)
            if kind not in groups:
                continue
            for c in cols(section):
                if not is_child(section, r, c):
                    groups[kind].append((section, r, c))

    def look(cells, with_text_only):
        fonts, sizes = [], []
        for section, r, c in cells:
            if with_text_only and not text_of(section, r, c).strip():
                continue
            try:
                style = section.GetTableCellStyle(r, c)
                fonts.append(style.FontName)
                sizes.append(round(style.TextSize, 9))
            except Exception:
                pass
        return most_common(fonts), most_common(sizes)

    same = SAME_SIZE_TEXT
    vfont, vsize = look(groups["value"], False) if same else (None, None)
    hfont, hsize = look(groups["heading"], True) if same else (None, None)
    font, size = vfont or hfont, vsize or hsize     # one size everywhere
    vfont, vsize = font, size
    count = 0
    for section, r, c in groups["heading"]:
        try:
            if style_cell(section, r, c, font, size, True if same else None,
                          CENTER_TEXT):
                count += 1
        except Exception:
            pass
    for section, r, c in groups["value"]:
        label = norm(text_of(section, r, c)).startswith("incomer")
        try:
            if label:
                style_cell(section, r, c, vfont, vsize, True, False)
            elif style_cell(section, r, c, vfont, vsize,
                            False if same else None, CENTER_TEXT):
                count += 1
        except Exception:
            pass
    for section, r, c in groups["info"]:
        label = norm(text_of(section, r, c)) in INFO_LABELS
        try:
            style_cell(section, r, c, font, size, True if label else None,
                       align=False)
        except Exception:
            pass
    for section, r, c in groups["title"]:
        try:
            style_cell(section, r, c, font, size, True, CENTER_TEXT)
        except Exception:
            pass
    note(u"{} heading / value cells given the same font, size and "
         u"centred".format(count))


def to_color(text):
    text = text.lstrip(u"#")
    return DB.Color(int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))


def paint(section, r, c, fill=None, text=None, bold=None, line=None):
    try:
        if not section.AllowOverrideCellStyle(r, c):
            return False
    except Exception:
        pass
    style = section.GetTableCellStyle(r, c)
    options = style.GetCellStyleOverrideOptions()
    if fill:
        style.BackgroundColor = to_color(fill)
        options.BackgroundColor = True
    if text:
        style.TextColor = to_color(text)
        options.FontColor = True
    if bold is not None:
        style.IsFontBold = bold
        options.Bold = True
    if line is not None:
        for side in ("Top", "Bottom", "Left", "Right"):
            try:
                setattr(style, "Border{}LineStyle".format(side), line)
                setattr(options, "Border{}LineStyle".format(side), True)
            except Exception:
                pass
        try:
            options.BorderLineStyle = True     # master switch - sides need it
        except Exception:
            pass
    style.SetCellStyleOverrideOptions(options)
    section.SetCellStyle(r, c, style)
    return True


def fill_hex(section, r, c):
    """'#RRGGBB' of the cell's own fill, None when it has none. Revit
    reports unfilled cells as black - treated as no fill."""
    try:
        color = section.GetTableCellStyle(r, c).BackgroundColor
        if color is None or (hasattr(color, "IsValid") and not color.IsValid):
            return None
        value = u"#{:02X}{:02X}{:02X}".format(color.Red, color.Green,
                                               color.Blue)
    except Exception:
        return None
    return None if value in (u"#000000", u"#FFFFFF") else value


def value_look(section, r, c, default_fill, text=None, manual=False):
    """(fill, text) for a value cell: own template shading is kept, fills
    from earlier versions of this script go back to white."""
    own = fill_hex(section, r, c)
    if own is not None and own not in OLD_SCRIPT_FILLS and \
            KEEP_TEMPLATE_SHADING:
        return None, text or VALUE_TEXT
    if manual:
        return MANUAL_FILL, text or VALUE_TEXT
    return default_fill, text or VALUE_TEXT


def common_line_style(data):
    """Line style most borders of the circuit table use."""
    body = data.GetSectionData(DB.SectionType.Body)
    counts, by_value = {}, {}
    if body is None or body.NumberOfRows == 0:
        return None
    for r in rows(body):
        for c in cols(body):
            try:
                style = body.GetTableCellStyle(r, c)
            except Exception:
                continue
            for side in ("Top", "Bottom", "Left", "Right"):
                try:
                    line = getattr(style, "Border{}LineStyle".format(side))
                except Exception:
                    continue
                if not is_valid(line):
                    continue
                key = id_value(line)
                counts[key] = counts.get(key, 0) + 1
                by_value[key] = line
    if not counts:
        return None
    return by_value[max(counts, key=counts.get)]


CABLE_GROUP_KEYS = ("busbarcablesize", "eccsize", "cablesize")
CABLE_SUB_KEYS = ("noofruns", "noofcores", "phasecablesizemm",
                  "ecccablesizemm", "sizemm")
LOAD_GROUP_KEYS = ("connectedload",)
LOAD_SUB_KEYS = ("rphkw", "yphkw", "bphkw", "totalkw", "totalkva")
METER_GROUP_KEYS = ("proposedtype",)
METER_SUB_KEYS = ("1ph", "3ph", "lvhvct")


def heading_colour(key):
    """(fill, text colour) of a heading cell."""
    if key in LOAD_SUB_KEYS:
        return LOAD_SUB, HEADING_TEXT
    if key in METER_SUB_KEYS:
        return METER_SUB, METER_TEXT
    if key in CABLE_SUB_KEYS or "sizemm" in key:
        return CABLE_SUB, CABLE_TEXT
    if any(key.startswith(k) for k in METER_GROUP_KEYS):
        return METER_GROUP, METER_TEXT
    if key in LOAD_GROUP_KEYS:
        return LOAD_GROUP, HEADING_TEXT
    if key in CABLE_GROUP_KEYS:
        return CABLE_GROUP, CABLE_TEXT
    return HEADING_FILL, HEADING_TEXT


def load_columns(section):
    """Columns under R-PH ... TOTAL (kVA) headings in this section."""
    found = set()
    for r in rows(section):
        for c in cols(section):
            if is_child(section, r, c):
                continue
            if norm(text_of(section, r, c)) in LOAD_SUB_KEYS:
                _, left, _, right = merged_area(section, r, c)
                found.update(range(left, right + 1))
    return found


# Built-in parameters Revit lets you edit but that are not typed per panel
# (names, numbers, location filled by part 2) - never marked as manual.
NOT_MANUAL = []
for _name in ("RBS_ELEC_PANEL_NAME", "RBS_ELEC_PANEL_LOCATION_PARAM",
              "RBS_ELEC_CIRCUIT_NUMBER", "RBS_ELEC_NUMBER_OF_POLES",
              "RBS_ELEC_VOLTAGE", "RBS_ELEC_PANEL_SUPPLY_FROM_PARAM",
              "RBS_ELEC_PANEL_FEED_PARAM"):
    try:
        NOT_MANUAL.append(int(getattr(DB.BuiltInParameter, _name)))
    except Exception:
        pass
EDITABLE_BUILTINS = []
for _name in ("RBS_ELEC_CIRCUIT_NAME", "RBS_ELEC_CIRCUIT_RATING_PARAM",
              "RBS_ELEC_CIRCUIT_NOTES_PARAM", "RBS_ELEC_CIRCUIT_FRAME_PARAM",
              "RBS_ELEC_PANEL_MCB_RATING_PARAM", "ALL_MODEL_INSTANCE_COMMENTS"):
    try:
        EDITABLE_BUILTINS.append(int(getattr(DB.BuiltInParameter, _name)))
    except Exception:
        pass


class ManualCheck(object):
    """Tells whether a cell shows a parameter you type in yourself: asked
    from a real panel / circuit that uses the template (parameter not
    read-only), else guessed (shared / project parameters are typed)."""

    def __init__(self, template):
        self.panel, self.circuit, self.cache = None, None, {}
        if template is None:
            return
        try:
            for view in DB.FilteredElementCollector(doc).OfClass(
                    PanelScheduleView):
                if view.IsPanelScheduleTemplate() or \
                        id_value(view.GetTemplate()) != id_value(template.Id):
                    continue
                panel = doc.GetElement(view.GetPanel())
                if panel is None:
                    continue
                self.panel = panel
                for circuit in panel.MEPModel.GetAssignedElectricalSystems():
                    self.circuit = circuit
                    break
                if self.circuit is not None:
                    break
        except Exception:
            pass

    def ids(self, section, r, c):
        try:
            cell_type = section.GetCellType(r, c)
            if cell_type == DB.CellType.CombinedParameter:
                return [id_value(p.ParamId)
                        for p in section.GetCellCombinedParameters(r, c)]
            if cell_type in (DB.CellType.Parameter, DB.CellType.Inherited):
                pid = section.GetCellParamId(r, c)
                if is_valid(pid):
                    return [id_value(pid)]
        except Exception:
            pass
        return []

    def one(self, body, value):
        key = (body, value)
        if key in self.cache:
            return self.cache[key]
        result = None
        if value in NOT_MANUAL:
            result = False
        else:
            element = self.circuit if body else self.panel
            if element is not None:
                try:
                    for parameter in element.Parameters:
                        if id_value(parameter.Id) == value:
                            result = not parameter.IsReadOnly
                            break
                except Exception:
                    pass
            if result is None:
                result = value > 0 or value in EDITABLE_BUILTINS
        self.cache[key] = result
        return result

    def __call__(self, section_name, section, r, c):
        if not MARK_MANUAL:
            return False
        return any(self.one(section_name == "Body", value)
                   for value in self.ids(section, r, c))


def colour(data, note, template=None):
    count, headings, refused, last_error = 0, 0, 0, None
    manual = ManualCheck(template)
    line = common_line_style(data) if FOOTER_SAME_LINES else None
    body_load = columns_for(body_columns_by_heading(data), LOAD_SUB_KEYS)
    for section_name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        own_load = load_columns(section) if section_name != "Body" \
            else body_load
        for r in rows(section):
            kind = row_kind(section, r)
            texts = [norm(text_of(section, r, c)) for c in cols(section)]
            total_row = any(t.startswith(k) for t in texts
                            for k in FOOTER_LABELS)
            incomer = any(t.startswith("incomer") for t in texts)
            value_after, is_key = None, False
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                key = norm(text_of(section, r, c))
                fill, text, bold = None, None, None
                border = None
                if total_row:
                    if any(key.startswith(k) for k in FOOTER_LABELS):
                        fill, text, bold = HEADING_FILL, HEADING_TEXT, True
                        value_after = merged_area(section, r, c)[3] + 1
                        is_key = any(key.startswith(k)
                                     for k in KEY_FOOTER_LABELS)
                        border = line
                    elif value_after is not None and c == value_after:
                        if is_key:
                            fill, text = HIGHLIGHT_FILL, HIGHLIGHT_TEXT
                        else:
                            fill, text = value_look(section, r, c, WHITE)
                        bold, border = True, line
                    else:
                        continue
                elif kind == "heading":
                    fill, text = heading_colour(key)
                    bold = True
                elif kind == "title":
                    fill, text, bold = HEADING_FILL, HEADING_TEXT, True
                elif kind == "info":
                    if key in INFO_LABELS:
                        fill, text = LABEL_FILL, LABEL_TEXT
                    else:
                        fill, text = value_look(
                            section, r, c, WHITE,
                            manual=manual(section_name, section, r, c))
                elif incomer:
                    if key.startswith("incomer"):
                        fill, text = LABEL_FILL, LABEL_TEXT
                    elif merged_area(section, r, c)[3] > c and \
                            section.GetCellType(r, c) == \
                            DB.CellType.CombinedParameter:
                        fill, text, bold = HIGHLIGHT_FILL, HIGHLIGHT_TEXT, True
                    else:
                        fill, text = value_look(
                            section, r, c, INCOMER_FILL,
                            LOAD_TEXT if c in own_load else None,
                            manual=c not in own_load and
                            manual(section_name, section, r, c))
                elif kind == "value":
                    if c in own_load:
                        fill, text = value_look(section, r, c, WHITE,
                                                LOAD_TEXT)
                    elif merged_area(section, r, c)[3] > c and \
                            section.GetCellType(r, c) == \
                            DB.CellType.CombinedParameter and \
                            section_name != "Body":
                        fill, text, bold = HIGHLIGHT_FILL, HIGHLIGHT_TEXT, True
                    else:
                        fill, text = value_look(
                            section, r, c, WHITE,
                            manual=manual(section_name, section, r, c))
                else:
                    continue
                try:
                    if paint(section, r, c, fill, text, bold, border):
                        count += 1
                        if kind == "heading":
                            headings += 1
                    else:
                        refused += 1
                except Exception as error:
                    refused += 1
                    last_error = error
    note(u"{} cell(s) coloured, {} of them headings in {}".format(
        count, headings, HEADING_FILL))
    if refused:
        note(u"{} cell(s) could not be coloured - Revit does not allow a "
             u"style change there{}".format(
                 refused, u" ({})".format(last_error) if last_error else u""))


def add_incoming_title(data, cells, note, missing):
    if any(norm(cell[4]) == norm(INCOMING_TITLE) for cell in cells):
        return False
    incomers = [cell for cell in cells if norm(cell[4]).startswith("incomer")]
    if not incomers:
        return False
    _, section, first, _, _ = min(incomers, key=lambda cell: cell[2])
    heads = [cell for cell in cells if cell[1] is section and cell[2] < first
             and norm(cell[4]) == "circuitno"]
    if not heads:
        missing(u"INCOMING title: no 'CIRCUIT NO.' heading above the "
                u"incomers")
        return False
    head = max(heads, key=lambda cell: cell[2])
    top = merged_area(section, head[2], head[3])[0]
    target = top - 1
    usable = target >= section.FirstRowNumber and \
        row_kind(section, target) == "empty" and all(
            merged_area(section, target, c)[0] == target ==
            merged_area(section, target, c)[2] for c in cols(section))
    if not usable:
        try:
            if not section.CanInsertRow(top):
                raise ValueError("Revit does not allow a row here")
            section.InsertRow(top)
            target = top
        except Exception as error:
            missing(u"INCOMING title: could not add a row - {}".format(error))
            return False
    first_col, last_col = section.FirstColumnNumber, section.LastColumnNumber
    for c in cols(section):
        try:
            section.ClearCell(target, c)
        except Exception:
            pass
    try:
        section.MergeCells(DB.TableMergedCell(target, first_col, target,
                                              last_col))
    except Exception:
        pass
    set_text(section, target, first_col, INCOMING_TITLE)
    outgoing = [cell for cell in cells if norm(cell[4]) == "outgoing"]
    try:
        if outgoing:
            style = outgoing[0][1].GetTableCellStyle(outgoing[0][2],
                                                     outgoing[0][3])
            section.SetCellStyle(target, first_col, style)
        else:
            style_cell(section, target, first_col, bold=True)
    except Exception:
        pass
    note(u"'{}' title added above the incomer table".format(INCOMING_TITLE))
    return True


def cell_spec(section, r, c):
    """Data type (spec) of the parameter in a cell, when Revit tells it."""
    try:
        element = doc.GetElement(section.GetCellParamId(r, c))
        return element.GetDefinition().GetDataType()
    except Exception:
        return None


def plain_cable_sizes(data, note):
    """Phase / ECC cable size cells show the number only ('95')."""
    body = data.GetSectionData(DB.SectionType.Body)
    if body is None or body.NumberOfRows == 0:
        return
    columns = columns_for(body_columns_by_heading(data), ("sizemm",))
    targets = []
    for r in rows(body):
        for c in sorted(columns):
            try:
                if body.GetCellType(r, c) in (DB.CellType.Parameter,
                                              DB.CellType.Inherited):
                    targets.append((body, r, c))
            except Exception:
                pass
    count = 0
    for section, r, c in targets:
        try:
            if not section.IsCellFormattable(r, c):
                continue
            options = section.GetCellFormatOptions(r, c, doc)
            unit = None
            try:
                unit = options.GetUnitTypeId()
            except Exception:
                pass
            candidates = [unit] if unit is not None and \
                not unit.Empty() else []
            candidates += [DB.UnitTypeId.SquareMillimeters,
                           DB.UnitTypeId.Millimeters]
            spec = cell_spec(section, r, c)
            if spec is not None:
                fitting = []
                for candidate in candidates:
                    try:
                        if DB.UnitUtils.IsValidUnit(spec, candidate):
                            fitting.append(candidate)
                    except Exception:
                        pass
                candidates = fitting
            for candidate in candidates:
                try:
                    options = section.GetCellFormatOptions(r, c, doc)
                    options.UseDefault = False
                    options.SetUnitTypeId(candidate)
                    options.Accuracy = 0.1        # 2.5 stays 2.5
                    try:
                        options.SuppressTrailingZeros = True   # 95 not 95.0
                    except Exception:
                        pass
                    options.SetSymbolTypeId(DB.ForgeTypeId())
                    section.SetCellFormatOptions(r, c, options)
                    count += 1
                    break
                except Exception:
                    continue
        except Exception:
            pass
    if count:
        note(u"{} cable size cell(s) show the number only".format(count))
    elif targets:
        note(u"cable size cells are text - typed values are shown as typed")


def run_templates():
    templates = sorted(
        DB.FilteredElementCollector(doc).OfClass(PanelScheduleTemplate),
        key=lambda t: (str(t.GetPanelScheduleType()) != "Switchboard",
                       element_name(t).lower()))
    if not templates:
        forms.alert("No panel schedule templates in this project.",
                    title=TITLE)
        return

    class Item(object):
        def __init__(self, template):
            self.template = template
            self.display = u"[{}]  {}".format(
                str(template.GetPanelScheduleType()), element_name(template))

    chosen = forms.SelectFromList.show(
        [Item(t) for t in templates], name_attr="display", multiselect=True,
        title="Templates to fix (switchboard / MDB templates first)",
        button_name="Fix templates", width=650, height=550)
    if not chosen:
        return
    log, problems = [], []
    transaction = DB.Transaction(doc, "MDB review fixes - templates")
    transaction.Start()
    try:
        for item in chosen:
            try:
                fix_template(item.template, log, problems)
            except Exception as error:
                problems.append(u"{}: failed - {}".format(
                    element_name(item.template), error))
        reapplied = reapply_templates(
            [item.template for item in chosen], log, problems) \
            if REAPPLY_TO_SCHEDULES else 0
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    report(u"Templates fixed: {}".format(len(chosen)), log, problems)
    forms.alert(
        u"Version " + VERSION + u"\n\n"
        u"{} template(s) fixed, {} panel schedule(s) updated from them.\n\n"
        u"{} change(s), {} item(s) to check - see the output window."
        .format(len(chosen), reapplied, len(log), len(problems)),
        title=TITLE)


def reapply_templates(templates, log, problems):
    """Existing panel schedules hold their own copy of the template:
    assign the fixed template again so they show the changes."""
    ids = set(id_value(t.Id) for t in templates)
    try:
        doc.Regenerate()
    except Exception:
        pass
    count = 0
    for view in DB.FilteredElementCollector(doc).OfClass(PanelScheduleView):
        try:
            if view.IsPanelScheduleTemplate():
                continue
            template_id = view.GetTemplate()
            if id_value(template_id) not in ids:
                continue
            view.GenerateInstanceFromTemplate(template_id)
            count += 1
        except Exception as error:
            problems.append(u"{}: could not update from its template - {}"
                            .format(element_name(view), error))
    log.append(u"{} panel schedule(s) updated from the fixed template(s)"
               .format(count))
    if not count:
        problems.append(u"no panel schedule uses the fixed template(s) - "
                        u"assign them with Schedule Manager")
    return count


# =============================================================================
# PART 2 - schedules (data)
# =============================================================================
def column_x_ranges(section):
    edges, x = {}, 0.0
    for c in cols(section):
        width = section.GetColumnWidth(c)
        edges[c] = (x, x + width)
        x += width
    return edges


def body_columns_by_heading(data):
    """heading key -> [body column] found from the heading text, wherever
    it is (Body itself, or Header matched by horizontal position)."""
    body = data.GetSectionData(DB.SectionType.Body)
    body_x = column_x_ranges(body)
    result = {}
    for section_name, section, r, c, text in text_cells(data):
        key = norm(text)
        if section_name == "Body":
            top, left, bottom, right = merged_area(section, r, c)
            columns = list(range(left, right + 1))
        elif section_name == "Header":
            x_ranges = column_x_ranges(section)
            _, left, _, right = merged_area(section, r, c)
            x0, x1 = x_ranges[left][0], x_ranges[right][1]
            columns = [bc for bc, (b0, b1) in body_x.items()
                       if (b0 + b1) / 2.0 > x0 and (b0 + b1) / 2.0 < x1]
        else:
            continue
        result.setdefault(key, set()).update(columns)
    return result


def columns_for(headings, keys):
    found = set()
    for key, columns in headings.items():
        if any(k in key for k in keys):
            found.update(columns)
    return found


def is_empty(parameter):
    if parameter is None:
        return False
    if not parameter.HasValue:
        return True
    if parameter.StorageType == DB.StorageType.String:
        return not (parameter.AsString() or u"").strip()
    return False


def value_text(parameter):
    if parameter.StorageType == DB.StorageType.String:
        return parameter.AsString() or u""
    return parameter.AsValueString() or u""


def column_parameter_ids(body, columns, circuit_rows):
    """Parameter ids shown in the given body columns."""
    ids = set()
    for r in circuit_rows[:3]:
        for c in columns:
            try:
                cell_type = body.GetCellType(r, c)
                if cell_type == DB.CellType.CombinedParameter:
                    for part in body.GetCellCombinedParameters(r, c):
                        ids.add(id_value(part.ParamId))
                else:
                    pid = body.GetCellParamId(r, c)
                    if is_valid(pid):
                        ids.add(id_value(pid))
            except Exception:
                pass
    return ids


def parameters_by_id(element, ids):
    return [p for p in element.Parameters if id_value(p.Id) in ids]


def clear_parameter(parameter):
    if parameter.IsReadOnly:
        return False
    if parameter.StorageType == DB.StorageType.String:
        if (parameter.AsString() or u"") == SPARE_SPACE_TEXT:
            return False
        return parameter.Set(SPARE_SPACE_TEXT)
    if not parameter.HasValue:
        return False
    try:
        return parameter.ClearValue()
    except Exception:
        return False


def search_points(panel):
    """Points around the panel. A wall-hosted panel's insertion point is
    often inside the wall, just outside the room - so also look in front
    of / behind it, around it and at its level."""
    bases = []
    try:
        bases.append(panel.Location.Point)
    except Exception:
        pass
    try:
        box = panel.get_BoundingBox(None)
        bases.append((box.Min + box.Max) * 0.5)
    except Exception:
        pass
    if not bases:
        return []
    directions = []
    try:
        facing = panel.FacingOrientation
        directions += [facing, facing.Negate()]
    except Exception:
        pass
    directions += [DB.XYZ(1, 0, 0), DB.XYZ(-1, 0, 0),
                   DB.XYZ(0, 1, 0), DB.XYZ(0, -1, 0)]
    heights = []
    try:
        level = doc.GetElement(panel.LevelId)
        heights.append(level.Elevation + 1.0)
    except Exception:
        pass
    points = []
    for base in bases:
        zs = [base.Z, base.Z + 1.0] + heights
        for z in zs:
            centre = DB.XYZ(base.X, base.Y, z)
            points.append(centre)
            for distance in (0.5, 1.0, 2.0):       # feet
                for direction in directions:
                    points.append(centre + direction * distance)
    return points


def find_room(panel):
    """Room or space the panel stands in (this model, then linked models)."""
    for attr in ("Space", "Room"):
        try:
            found = getattr(panel, attr)
            if found is not None:
                return found
        except Exception:
            pass
    points = search_points(panel)
    phases = []
    try:
        phases.append(doc.GetElement(panel.CreatedPhaseId))
    except Exception:
        pass
    for p in points:
        for getter in ("GetSpaceAtPoint", "GetRoomAtPoint"):
            for phase in [None] + phases:
                try:
                    method = getattr(doc, getter)
                    found = method(p) if phase is None else method(p, phase)
                    if found is not None:
                        return found
                except Exception:
                    pass
    for link in DB.FilteredElementCollector(doc).OfClass(DB.RevitLinkInstance):
        link_doc = link.GetLinkDocument()
        if link_doc is None:
            continue
        inverse = link.GetTotalTransform().Inverse
        link_phases = [None]
        try:
            link_phases += list(link_doc.Phases)[::-1]   # newest first
        except Exception:
            pass
        for p in points:
            local = inverse.OfPoint(p)
            for phase in link_phases:
                try:
                    found = link_doc.GetRoomAtPoint(local) if phase is None \
                        else link_doc.GetRoomAtPoint(local, phase)
                    if found is not None:
                        return found
                except Exception:
                    pass
    return None


def link_summary():
    loaded, unloaded = 0, 0
    for link in DB.FilteredElementCollector(doc).OfClass(DB.RevitLinkInstance):
        if link.GetLinkDocument() is None:
            unloaded += 1
        else:
            loaded += 1
    return loaded, unloaded


def room_text(room):
    def param(bip):
        try:
            value = room.get_Parameter(bip)
            return value.AsString() or u"" if value else u""
        except Exception:
            return u""
    name = param(DB.BuiltInParameter.ROOM_NAME)
    number = param(DB.BuiltInParameter.ROOM_NUMBER)
    level = u""
    try:
        level = room.Level.Name if room.Level else u""
    except Exception:
        pass
    if not name:
        name = element_name(room)
    return LOCATION_FORMAT.format(name=name, number=number,
                                  level=level).strip(u" -")


def fix_schedule(view, log, problems):
    label = element_name(view)
    panel = doc.GetElement(view.GetPanel())
    count = 0

    # ---- location ----------------------------------------------------------
    if panel is not None:
        location = panel.get_Parameter(
            DB.BuiltInParameter.RBS_ELEC_PANEL_LOCATION_PARAM)
        if location is not None and not location.IsReadOnly and \
                (OVERWRITE_LOCATION or is_empty(location)):
            room = find_room(panel)
            if room is None:
                loaded, unloaded = link_summary()
                problems.append(
                    u"{}: no room / space found at the panel - location left "
                    u"empty (searched this model and {} loaded linked "
                    u"model(s){}). Check the panel is inside a room in the "
                    u"architectural model, or type the location in the "
                    u"panel's Location parameter".format(
                        label, loaded,
                        u", {} link(s) NOT loaded - load them".format(unloaded)
                        if unloaded else u""))
            else:
                text = room_text(room)
                if text and text != (location.AsString() or u""):
                    location.Set(text)
                    log.append(u"{}: Location = {}".format(label, text))

    # ---- circuit rows ------------------------------------------------------
    template = doc.GetElement(view.GetTemplate())
    data = view.GetTableData()
    body = data.GetSectionData(DB.SectionType.Body)
    if body is None or body.NumberOfRows == 0:
        return
    headings = body_columns_by_heading(
        template.GetTableData() if template is not None else data)
    spare_cols = columns_for(headings, SPARE_COLUMNS)
    space_cols = spare_cols | columns_for(headings, SPACE_ONLY_COLUMNS)
    fault_cols = columns_for(headings, ("faultduty",))

    circuit_rows = [r for r in rows(body)
                    if any(_safe(view.GetCircuitIdByCell, r, c)
                           for c in cols(body))]
    spare_ids = column_parameter_ids(body, sorted(spare_cols), circuit_rows)
    space_ids = column_parameter_ids(body, sorted(space_cols), circuit_rows)
    fault_ids = column_parameter_ids(body, sorted(fault_cols), circuit_rows)

    seen, normal, stuck = set(), [], set()
    if not spare_ids:
        problems.append(u"{}: no parameters found under the cable / load "
                        u"headings - spare and space rows not changed"
                        .format(label))
    load_ids = []
    for name in LOAD_PARAMS:
        try:
            load_ids.append(DB.ElementId(getattr(DB.BuiltInParameter, name)))
        except Exception:
            pass
    for r in rows(body):
        for c in cols(body):
            spare = _safe(view.IsSpare, r, c)
            space = _safe(view.IsSpace, r, c)
            circuit = _safe(view.GetCircuitByCell, r, c)
            key = id_value(circuit.Id) if circuit is not None else (r, c)
            if key in seen or (circuit is None and not (spare or space)):
                continue
            seen.add(key)
            if spare and SET_SPARE_LOAD_TO_ZERO:
                for load_id in load_ids:
                    try:
                        if view.GetSpareLoadValue(r, c, load_id) > 0:
                            view.SetSpareLoadValue(r, c, load_id, 0.0)
                            count += 1
                    except Exception:
                        pass
            if circuit is None:
                continue
            if spare or space:
                for parameter in parameters_by_id(
                        circuit, space_ids if space else spare_ids):
                    try:
                        if clear_parameter(parameter):
                            count += 1
                        elif not is_empty(parameter) and value_text(
                                parameter) != SPARE_SPACE_TEXT:
                            stuck.add(parameter.Definition.Name + (
                                u" (read-only)" if parameter.IsReadOnly
                                else u""))
                    except Exception:
                        pass
            else:
                normal.append(circuit)

    # ---- fault duty --------------------------------------------------------
    if fault_ids and normal:
        values = {}
        for circuit in normal:
            for parameter in parameters_by_id(circuit, fault_ids):
                if not is_empty(parameter):
                    text = value_text(parameter)
                    values[text] = values.get(text, 0) + 1
        common = max(values, key=values.get) if values else FAULT_DUTY_DEFAULT
        if common:
            for circuit in normal:
                for parameter in parameters_by_id(circuit, fault_ids):
                    if is_empty(parameter) and not parameter.IsReadOnly:
                        try:
                            ok = parameter.Set(common) \
                                if parameter.StorageType == DB.StorageType.String \
                                else parameter.SetValueString(common)
                            if ok:
                                count += 1
                        except Exception:
                            pass
    elif not fault_cols:
        problems.append(u"{}: no 'FAULT DUTY' heading found".format(label))
    if stuck:
        problems.append(u"{}: could not clear on spare / space rows: {}"
                        .format(label, u", ".join(sorted(stuck))))
    log.append(u"{}: {} spare/space/fault-duty value(s) changed".format(
        label, count))


def _safe(method, *args):
    try:
        return method(*args)
    except Exception:
        return None


def run_schedules():
    views = [v for v in DB.FilteredElementCollector(doc).OfClass(
        PanelScheduleView) if not v.IsPanelScheduleTemplate()]
    if not views:
        forms.alert("No panel schedules in this project.", title=TITLE)
        return
    views.sort(key=lambda v: element_name(v).lower())

    class Item(object):
        def __init__(self, view):
            self.view = view
            template = doc.GetElement(view.GetTemplate())
            self.display = u"{}   ({})".format(
                element_name(view),
                element_name(template) if template else u"no template")

    chosen = forms.SelectFromList.show(
        [Item(v) for v in views], name_attr="display", multiselect=True,
        title="Panel schedules to fix", button_name="Fix schedules",
        width=650, height=550)
    if not chosen:
        return
    log, problems = [], []
    transaction = DB.Transaction(doc, "MDB review fixes - schedules")
    transaction.Start()
    try:
        for item in chosen:
            try:
                fix_schedule(item.view, log, problems)
            except Exception as error:
                problems.append(u"{}: failed - {}".format(
                    element_name(item.view), error))
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    report(u"Schedules fixed: {}".format(len(chosen)), log, problems)
    forms.alert(u"{} panel schedule(s) processed, {} item(s) to check - see "
                u"the output window.".format(len(chosen), len(problems)),
                title=TITLE)


# =============================================================================
def report(title, log, problems):
    output.print_md(u"## " + title)
    output.print_md(u"*Script version: {}*".format(VERSION))
    for line in log:
        output.print_md(u"- " + line)
    if problems:
        output.print_md(u"### Not done / check these")
        for line in problems:
            output.print_md(u"- " + line)


OPT_TEMPLATES = "1. Fix templates (headings, location, voltage, IP, incomer busbar, alignment)"
OPT_SCHEDULES = "2. Fix schedules (spare / space rows, fault duty, panel location)"
OPT_BOTH = "3. Both"


def show_menu():
    bind()
    choice = forms.CommandSwitchWindow.show(
        [OPT_TEMPLATES, OPT_SCHEDULES, OPT_BOTH], message=TITLE)
    if choice in (OPT_TEMPLATES, OPT_BOTH):
        run_templates()
    if choice in (OPT_SCHEDULES, OPT_BOTH):
        run_schedules()

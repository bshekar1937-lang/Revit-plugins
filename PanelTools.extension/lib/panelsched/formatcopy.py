# -*- coding: utf-8 -*-
# =============================================================================
# COPY FORMAT - make DB / SMDB / other panel schedules look like your MDB one
# -----------------------------------------------------------------------------
# Copies ONLY the look of the cells from one panel schedule template (or
# panel schedule) to many others:
#     font, text size, bold / italic / underline   (Font)
#     text colour and cell fill                     (Colours)
#     horizontal / vertical alignment               (Alignment)
#     cell border line styles                       (Borders)
# Parameters, combined parameters, calculated values (formulas) and merged
# cells stay exactly as they are in each target. Column widths and row
# heights change only with "Fit text" (on by default), which stops labels
# wrapping - see FIT_* below. Label / heading texts change only with
# "CAPITAL letters" (on by default; units like kW, kVA, mm kept - CAPS_KEEP).
#
# The tables do not need the same layout - every target cell finds its
# matching source cell, best match first:
#   1. text cells (headings, labels)  -> source cell with the same text
#   2. parameter cells                -> source cell with the same parameter
#   3. values in the panel info block -> source cell right of the same label
#   4. circuit table cells            -> source column with the same heading
#   5. anything else                  -> the look most cells of that kind
#                                        have in the source (heading row,
#                                        value row, text or parameter cell,
#                                        per section)
# The source's own settings are copied as they are: where the source cell
# has no fill (or no own font...), the target cell's override is removed so
# it looks the same too.
#
# Targets can be templates and / or panel schedules. Schedules made from a
# template keep their own copy of it, so you can format the schedules that
# use the chosen templates as well (formatting only - nothing regenerated,
# circuit data and cell edits stay). One undoable step (Ctrl+Z).
# JR STANDARD gives the ticked templates the approved JR look directly -
# apply it to every MDB / SMDB / DB / lighting template in one go:
#   title rows (project name / code, board name), INCOMING / OUTGOING /
#   LOAD SUMMARY                      white, bold black, 16 pt titles,
#                                     thick black lines above and below
#   column headings + labels          pale blue #EAF1FA, bold black
#   values and circuit rows           white, black (load name left)
#   key totals (busbar, phase totals, TCL, MDL, TDL)
#                                     pale amber #FFF7DD, bold
#   lines                             thick black outline, thin inside
#   Arial 7 pt (title rows 16 pt bold, 14 mm high, pale blue)
# Colours and font are set in JR_* below.
# UNITS sets the number format of the load cells per board type (e.g. kW /
# kVA for MDB / SMDB, W / VA for DB / LDB) - project units stay. See
# MODE_UNITS below.
# COLUMN PARAMETERS makes shared parameters with the same settings as one
# you use (e.g. JAC_EL_LS_CableType) for template columns such as BREAKER
# RATING, NO OF RUNS, NO OF CORES, PHASE / ECC CABLE SIZE and links them - see
# MODE_PARAMS below.
# ELS RATING (DB / LDB / PDB / EDB only) writes one value, e.g. 30 mA, into the ELS
# Rating parameter of every circuit (and spare) of the ticked DB / LDB / PDB / EDB panel
# schedules - so the whole ELS RATING column shows it. See MODE_ELS below.
# Same Revit project only (Transfer Project Standards > Panel Schedule
# Templates brings a template into another project first).
# Revit 2024, pyRevit (IronPython or CPython engine).
# =============================================================================

import difflib
import math
import re
import traceback

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import PanelScheduleTemplate, PanelScheduleView
from pyrevit import forms, revit, script

VERSION = u"2026-12-17 v59 (Cable Data v2.5: rows cross-checked - panel tag, circuit no., poles, breaker, loads +/- 1 kW; close names 90 %)"
TITLE = u"Copy Format"
doc = revit.doc
output = script.get_output()

SECTIONS = [("Header", DB.SectionType.Header),
            ("Body", DB.SectionType.Body),
            ("Summary", DB.SectionType.Summary),
            ("Footer", DB.SectionType.Footer)]

# (override flag, TableCellStyle property) per group
GROUPS = {
    u"Font": [("Font", "FontName"), ("FontSize", "TextSize"),
              ("Bold", "IsFontBold"), ("Italics", "IsFontItalic"),
              ("Underline", "IsFontUnderline")],
    u"Colours": [("FontColor", "TextColor"),
                 ("BackgroundColor", "BackgroundColor")],
    u"Alignment": [("HorizontalAlignment", "FontHorizontalAlignment"),
                   ("VerticalAlignment", "FontVerticalAlignment")],
    u"Borders": [("BorderTopLineStyle", "BorderTopLineStyle"),
                 ("BorderBottomLineStyle", "BorderBottomLineStyle"),
                 ("BorderLeftLineStyle", "BorderLeftLineStyle"),
                 ("BorderRightLineStyle", "BorderRightLineStyle")],
}
GROUP_ORDER = [u"Font", u"Colours", u"Alignment", u"Borders"]
ALSO_SCHEDULES = u"Also the panel schedules that use the chosen templates"
REAPPLY = u"Re-apply the template to its schedules afterwards (like Revit's " \
          u"template change - circuit data stays, cell edits made in a " \
          u"schedule are lost)"
OPTIONS = {"reapply": False, "brown": False}
KEPT = []                  # (table, cells Revit did not keep) per save
PARAM_TYPES = ("Parameter", "Inherited", "CombinedParameter",
               "CalculatedValue")


# ---- JR standard (simple, approved 2026-12-06) -------------------------------
# Black text on white, one pale blue for headings and labels, pale amber for
# key totals only, thick black lines round the table and its title / section
# rows, thin grey lines inside. Arial 7 pt, title rows 16 pt bold, 14 mm high, pale blue.
JR_FONT = u"Arial"
JR_TEXT_PT = 7.0
JR_TITLE_PT = 16.0        # title rows (Project Name / Code, board name)
MDB_TITLE_ROW_MM = 14.0   # height of the two title rows
JR_HEAD = u"#EAF1FA"       # column headings + labels
JR_WHITE = u"#FFFFFF"
JR_BLACK = u"#000000"
JR_KEY_FILL = u"#FFF7DD"   # key totals: busbar, phase totals, TCL, MDL, TDL
JR_KEY_TEXT = u"#000000"
JR_INPUT_FILL = u"#E4D5BC"  # "with colour": values typed in by hand
JR_INPUT_WORDS = (u"faultduty", u"elcb", u"cabletype", u"1ph", u"3ph",
                  u"lvhvct", u"remark", u"kwhmeter")   # column headings
JR_INPUT_PARAMS = (u"shortcircuit", u"faultduty", u"elcb", u"cabletype",
                   u"remark", u"1ph", u"3ph", u"lvhvct")  # parameter names
JR_INPUT_INFO = (u"location", u"panellocation", u"spdtypeatincomer",
                 u"spdtype", u"faultrating")           # panel info labels
JR_KEYS = (u"tcl", u"mdl", u"tdl", u"busbar", u"perphase")   # SAME_MEANING
JR_THIN_LINES = (u"Thin Lines", u"<Thin Lines>")          # inside lines
JR_HEAVY_LINES = (u"Wide Lines", u"Medium Lines",         # outline, titles
                  u"<Wide Lines>", u"<Medium Lines>")
JR_TITLES = ("incoming", "outgoing", "outgoingcircuits", "incomingcircuits",
             "loadsummary", "panelschedule", "distributionboard",
             "maindistributionboard", "loadschedule")
JR_INFO_LABELS = ("paneltagno", "paneltag", "panelname", "panellocation",
                  "location", "fedfrom", "suppliedfrom", "voltage",
                  "voltagev", "spdtypeatincomer", "spdtype", "busbarrating",
                  "faultrating", "iprating", "noofways", "ways", "phase",
                  "phases", "wires", "mains", "mainsrating", "enclosure",
                  "mounting", "frequency", "earthing")
JR_KEY_LABELS = ("totalconnectedload", "totaldiversifiedload",
                 "maximumdemandload", "busbar")
JR_LEFT_COLUMNS = ("loadname", "description", "loaddescription",
                   "circuitdescription", "feeder",
                   "feedername", "servicedescription")
# CAPITAL letters for labels and headings (static text cells only - never
# parameters or circuit rows). Words written exactly like these stay as
# they are, so units keep their meaning:
CAPS_SWITCH = u"CAPITAL letters for labels and headings (units like kW, " \
              u"kVA, mm stay as written)"
CAPS_KEEP = ("kW", "kVA", "kVAr", "kWh", "kA", "mA", "mm", "mm2", "sqmm",
             "Hz", "kV", "mV")
MODE_JR = u"JR standard  (black on white, pale blue headings, amber key " \
          u"totals)"
MODE_COPY = u"Copy the look of a template or schedule to others  (MDB -> " \
            u"DB / SMDB ...)"


def border_override(options):
    """Turn on Revit's master 'border line style' override of a cell.
    The four side overrides are ignored without it - lines set then do
    not show and the cell's old lines disappear."""
    try:
        options.BorderLineStyle = True
    except Exception:
        pass


def bind():
    global doc, output
    doc = revit.doc
    output = script.get_output()


# =============================================================================
# Table helpers
# =============================================================================
def norm(text):
    return re.sub(r"[^a-z0-9]", u"", (text or u"").lower())


def id_value(element_id):
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def element_name(element):
    """Name of any element as text. FamilyInstance.Name (panels) can only
    be set, so IronPython gives a descriptor - read it the other way."""
    if element is None:
        return u""
    try:
        name = element.Name
        if isinstance(name, basestring_types):
            return name
    except Exception:
        pass
    try:
        name = DB.Element.Name.GetValue(element)
        if isinstance(name, basestring_types):
            return name
    except Exception:
        pass
    return u""


try:
    basestring_types = (basestring,)      # IronPython 2.7
except NameError:
    basestring_types = (str,)             # CPython 3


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


def cell_type(section, r, c):
    try:
        return u"{}".format(section.GetCellType(r, c))
    except Exception:
        return u""


def text_of(section, r, c):
    if cell_type(section, r, c) == u"Text":
        try:
            return section.GetCellText(r, c) or u""
        except Exception:
            pass
    return u""


def param_key(section, r, c):
    try:
        pid = section.GetCellParamId(r, c)
        if pid is not None and pid != DB.ElementId.InvalidElementId:
            return id_value(pid)
    except Exception:
        pass
    return None


def cell_class(section, r, c):
    kind = cell_type(section, r, c)
    if kind == u"Text":
        return u"text" if text_of(section, r, c).strip() else u"blank"
    if kind in PARAM_TYPES:
        return u"param"
    return u"blank"


def row_kind(section, r):
    """'heading' (only text), 'value' (has parameter cells) or 'empty'."""
    has_text = has_param = False
    for c in cols(section):
        if is_child(section, r, c):
            continue
        kind = cell_class(section, r, c)
        has_text = has_text or kind == u"text"
        has_param = has_param or kind == u"param"
    return u"value" if has_param else (u"heading" if has_text else u"empty")


def label_left(section, r, c):
    """Text of the nearest text cell left of (r, c) in the same row."""
    left = merged_area(section, r, c)[1]
    for cc in range(left - 1, section.FirstColumnNumber - 1, -1):
        if is_child(section, r, cc):
            continue
        text = norm(text_of(section, r, cc))
        if text:
            return text
        if cell_class(section, r, cc) == u"param":
            return None
    return None


def column_x_ranges(section):
    edges, x = {}, 0.0
    for c in cols(section):
        width = section.GetColumnWidth(c)
        edges[c] = (x, x + width)
        x += width
    return edges


def body_headings(data):
    """body column -> heading key (from Body text cells or the Header cell
    above it, matched by horizontal position). Lowest heading wins."""
    body = data.GetSectionData(DB.SectionType.Body)
    if body is None or body.NumberOfRows == 0:
        return {}
    body_x = column_x_ranges(body)
    found = {}
    for name, section_type in SECTIONS[:2]:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        x_ranges = column_x_ranges(section)
        for r in rows(section):
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                key = norm(text_of(section, r, c))
                if not key:
                    continue
                _, left, _, right = merged_area(section, r, c)
                if name == "Body":
                    columns = range(left, right + 1)
                else:
                    x0, x1 = x_ranges[left][0], x_ranges[right][1]
                    columns = [bc for bc, (b0, b1) in body_x.items()
                               if x0 < (b0 + b1) / 2.0 < x1]
                for bc in columns:
                    found[bc] = key         # later (lower) rows overwrite
    return found


# Labels that mean the same thing in different wording, so they get the
# same colours: (key, words that must all be in the label - letters and
# digits only, lower case). First match wins.
SAME_MEANING = [
    (u"tdl", (u"diversifiedload",)),
    (u"odf", (u"diversityfactor",)),
    (u"mdl", (u"maximumdemand",)), (u"mdl", (u"maxdemand",)),
    (u"mdl", (u"mdl",)),
    (u"perphase", (u"loadperphase",)),
    (u"tcl", (u"connectedload", u"total")), (u"tcl", (u"tcl",)),
    (u"df", (u"demandfactor",)),
    (u"busbar", (u"busbar",)), (u"spd", (u"spd",)),
    (u"fedfrom", (u"fedfrom",)), (u"fedfrom", (u"suppliedfrom",)),
    (u"ways", (u"ways",)), (u"ip", (u"iprating",)), (u"ip", (u"ingress",)),
    (u"voltage", (u"voltage",)), (u"tag", (u"tagno",)),
]
CLOSE_TEXT = 0.8           # 0..1 - how alike two labels must be otherwise


def meaning(text):
    for key, words in SAME_MEANING:
        if all(w in text for w in words):
            return key
    return None


def find_alike(table, name, text):
    """Style for text from {(section, text): style}: same text, same
    meaning, then the closest text (CLOSE_TEXT) - same section first."""
    if not text:
        return None
    for scope in (name, u"*"):
        style = table.get((scope, text))
        if style is not None:
            return style
    key = meaning(text)
    if key:
        for scope in (name, u"*"):
            for (where, other), style in table.items():
                if where == scope and meaning(other) == key:
                    return style
    best, best_style = CLOSE_TEXT, None
    for (where, other), style in table.items():
        if where != name:
            continue
        ratio = difflib.SequenceMatcher(None, text, other).ratio()
        if ratio >= best:
            best, best_style = ratio, style
    return best_style


# =============================================================================
# Source: every look worth copying, indexed several ways
# =============================================================================
def signature(style):
    parts = []
    for group in GROUP_ORDER:
        for _, prop in GROUPS[group]:
            try:
                value = getattr(style, prop)
                if hasattr(value, "Red"):
                    value = (value.Red, value.Green, value.Blue)
                elif hasattr(value, "IntegerValue") or hasattr(value, "Value"):
                    value = id_value(value)
                parts.append(u"{}".format(value))
            except Exception:
                parts.append(u"?")
    return u"|".join(parts)


class Source(object):
    def __init__(self, data):
        self.by_text = {}       # (section, text) and ("*", text) -> style
        self.by_param = {}      # (section, param id) and ("*", id) -> style
        self.by_label = {}      # (section, label left of it) -> style
        self.by_heading = {}    # body heading key -> [style per row parity]
        self.roles = {}         # (section, row kind, cell class) -> counts
        self.looks = {}         # signature -> style
        headings = body_headings(data)
        for name, section_type in SECTIONS:
            section = data.GetSectionData(section_type)
            if section is None or section.NumberOfRows == 0:
                continue
            first_row = section.FirstRowNumber
            for r in rows(section):
                kind = row_kind(section, r)
                for c in cols(section):
                    if is_child(section, r, c):
                        continue
                    try:
                        style = section.GetTableCellStyle(r, c)
                    except Exception:
                        continue
                    sig = signature(style)
                    self.looks.setdefault(sig, style)
                    klass = cell_class(section, r, c)
                    for key in ((name, kind, klass), (name, u"*", klass),
                                (u"*", u"*", klass)):
                        counts = self.roles.setdefault(key, {})
                        counts[sig] = counts.get(sig, 0) + 1
                    text = norm(text_of(section, r, c))
                    if text:
                        self.by_text.setdefault((name, text), style)
                        self.by_text.setdefault((u"*", text), style)
                    pid = param_key(section, r, c)
                    if pid is not None:
                        self.by_param.setdefault((name, pid), style)
                        self.by_param.setdefault((u"*", pid), style)
                    if klass == u"param":
                        label = label_left(section, r, c)
                        if label:
                            self.by_label.setdefault((name, label), style)
                            self.by_label.setdefault((u"*", label), style)
                    if name == "Body" and klass != u"text" and \
                            c in headings:
                        looks = self.by_heading.setdefault(headings[c], [])
                        if len(looks) < 2 and r - first_row == len(looks):
                            looks.append(style)

    def role_style(self, name, kind, klass):
        for key in ((name, kind, klass), (name, u"*", klass),
                    (u"*", u"*", klass)):
            counts = self.roles.get(key)
            if counts:
                return self.looks[max(counts, key=counts.get)]
        return None


def match(source, name, section, r, c, kind, headings):
    """(style, how) for one target cell, or (None, None)."""
    klass = cell_class(section, r, c)
    text = norm(text_of(section, r, c))
    if text:
        style = find_alike(source.by_text, name, text)
        if style is not None:
            return style, u"text"
    pid = param_key(section, r, c)
    if pid is not None:
        style = source.by_param.get((name, pid))
        if style is not None and name != "Body":
            return style, u"parameter"
    if klass == u"param" and name != "Body":
        label = label_left(section, r, c)
        style = find_alike(source.by_label, name, label)
        if style is not None:
            return style, u"label"
    if name == "Body" and klass != u"text" and c in headings:
        looks = source.by_heading.get(headings[c])
        if looks:
            parity = (r - section.FirstRowNumber) % 2
            return looks[parity % len(looks)], u"column"
    if pid is not None:
        style = source.by_param.get((u"*", pid))
        if style is not None:
            return style, u"parameter"
    style = source.role_style(name, kind, klass)
    return (style, u"kind") if style is not None else (None, None)


def copy_style(source_style, section, r, c, groups):
    try:
        if not section.AllowOverrideCellStyle(r, c):
            return False
    except Exception:
        pass
    target = section.GetTableCellStyle(r, c)
    src_options = source_style.GetCellStyleOverrideOptions()
    options = target.GetCellStyleOverrideOptions()
    for group in groups:
        for flag, prop in GROUPS[group]:
            try:
                on = bool(getattr(src_options, flag))
                if on:
                    setattr(target, prop, getattr(source_style, prop))
                setattr(options, flag, on)
            except Exception:
                pass
    if u"Borders" in groups:
        try:
            master = bool(src_options.BorderLineStyle)
        except Exception:
            master = False
        if master:              # source lines come from the master switch
            for _, prop in GROUPS[u"Borders"]:
                try:
                    setattr(target, prop, getattr(source_style, prop))
                    setattr(options, prop, True)
                except Exception:
                    pass
        if master or any(getattr(options, flag, False)
                         for flag, _ in GROUPS[u"Borders"]):
            border_override(options)
    target.SetCellStyleOverrideOptions(options)
    section.SetCellStyle(r, c, target)
    return True


def format_table(source, data, groups):
    """Apply the source look to every cell of one table. -> counts"""
    counts = {u"text": 0, u"parameter": 0, u"label": 0, u"column": 0,
              u"kind": 0, u"locked": 0, u"no match": 0}
    headings = body_headings(data)
    for name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        for r in rows(section):
            kind = row_kind(section, r)
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                style, how = match(source, name, section, r, c, kind,
                                   headings)
                if style is None:
                    counts[u"no match"] += 1
                    continue
                try:
                    if copy_style(style, section, r, c, groups):
                        counts[how] += 1
                    else:
                        counts[u"locked"] += 1
                except Exception:
                    counts[u"locked"] += 1
    return counts


# =============================================================================
# JR standard look
# =============================================================================
def to_color(text):
    text = text.lstrip(u"#")
    return DB.Color(int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))


def common_size(data):
    """Text size most value cells use (one size for the whole table)."""
    counts = {}
    for _, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        for r in rows(section):
            for c in cols(section):
                if is_child(section, r, c) or \
                        cell_class(section, r, c) == u"blank":
                    continue
                try:
                    size = round(section.GetTableCellStyle(r, c).TextSize, 9)
                except Exception:
                    continue
                counts[size] = counts.get(size, 0) + 1
    return max(counts, key=counts.get) if counts else None


def common_line(data):
    counts, looks = {}, {}
    for _, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        for r in rows(section):
            for c in cols(section):
                try:
                    line = section.GetTableCellStyle(r, c).BorderBottomLineStyle
                    key = id_value(line)
                except Exception:
                    continue
                if key is None or key == -1:
                    continue
                counts[key] = counts.get(key, 0) + 1
                looks[key] = line
    return looks[max(counts, key=counts.get)] if counts else None


def is_title(name, section, r, c, kind, text):
    """A JR title cell: a known title word, or a wide merged cell on the
    first row of the header."""
    if not text:
        return False
    if text in JR_TITLES:
        return True
    if name != "Header" or kind != u"heading" or \
            r != section.FirstRowNumber:
        return False
    area = merged_area(section, r, c)
    width = section.LastColumnNumber - section.FirstColumnNumber
    return area[3] - area[1] >= max(2, width // 2)


def title_row(section, r):
    """A header row with at most two filled cells, one of them spanning
    at least a third of the table (e.g. <Project Name> | <Project Code>)."""
    width = section.LastColumnNumber - section.FirstColumnNumber + 1
    filled, widest = 0, 0
    for c in cols(section):
        if is_child(section, r, c) or cell_class(section, r, c) == u"blank":
            continue
        top, left, bottom, right = merged_area(section, r, c)
        filled += 1
        widest = max(widest, right - left + 1)
    return 0 < filled <= 2 and widest * 3 >= width and width >= 3


def jr_look(name, section, r, c, kind, headings, left_cols):
    """{property: value} of the JR look for one cell, or None."""
    klass = cell_class(section, r, c)
    text = norm(text_of(section, r, c))
    plain = dict(fill=JR_WHITE, text=JR_BLACK, bold=False)
    # title rows: header rows of one or two wide cells (project name /
    # project code / board name)
    if name == "Header" and klass != u"blank" and title_row(section, r):
        _, left, _, right = merged_area(section, r, c)
        if klass == u"text" or (left == section.FirstColumnNumber and
                                right == section.LastColumnNumber):
            align = u"Center"
        elif right == section.LastColumnNumber and \
                left > section.FirstColumnNumber:
            align = u"Right"                       # e.g. <Project Code>
        else:
            align = u"Left"
        return dict(plain, fill=JR_HEAD, bold=True, h=align, title=True,
                    heavy=(u"Top", u"Bottom"))       # pale blue, approved
    if text in JR_TITLES or is_title(name, section, r, c, kind, text):
        return dict(plain, bold=True, h=u"Center", band=True,
                    heavy=(u"Top", u"Bottom"))
    key = meaning(label_left(section, r, c) or u"") \
        if klass == u"param" else None
    if key in JR_KEYS and name != "Body":
        return dict(fill=JR_KEY_FILL, text=JR_KEY_TEXT, bold=True,
                    h=u"Center")
    if name in ("Summary", "Footer") and klass == u"text" and \
            text_of(section, r, c).strip().startswith(u"*"):
        return dict(plain, bold=True, h=u"Center")      # note row
    if name in ("Summary", "Footer"):
        if klass == u"text" and kind == u"heading":
            return dict(fill=JR_HEAD, text=JR_BLACK, bold=True, h=u"Center")
        if klass == u"text":
            return dict(fill=JR_HEAD, text=JR_BLACK, bold=True, h=u"Left")
        if klass == u"param":
            return dict(plain, h=u"Center")
        return dict(plain)
    if klass == u"text" and kind == u"value" and name == "Body":
        return dict(plain, h=u"Left" if headings.get(c) in left_cols
                    else u"Center")              # text in a circuit row
    in_table = name == "Header" and bool(heading_above(section, r, c))
    if klass == u"text" and kind == u"value" and in_table and \
            not norm(text_of(section, r, c)):
        return dict(plain, h=u"Center")          # '-' in the incomer row
    if klass == u"text" and kind == u"value":     # panel info labels
        return dict(fill=JR_HEAD, text=JR_BLACK, bold=True, h=u"Left")
    if kind == u"heading":
        return dict(fill=JR_HEAD, text=JR_BLACK, bold=True, h=u"Center")
    if klass == u"param":
        if name == "Body":
            return dict(plain, h=u"Left" if headings.get(c) in left_cols
                        else u"Center")
        if in_table:                              # e.g. the incomer row
            return dict(plain, h=u"Left" if heading_above(section, r, c)
                        in left_cols else u"Center")
        return dict(plain, h=u"Left")
    return dict(plain)


def line_styles():
    """Line style name -> line SUBCATEGORY id. Panel schedule cell borders
    are stored by Revit as the line style's subcategory id (e.g. -2000042
    for <Thin Lines>) - NOT the GraphicsStyle id the API help mentions;
    a GraphicsStyle id is kept but never drawn (confirmed with the line
    report, 2026-12-13)."""
    result = {}
    try:
        lines = DB.Category.GetCategory(doc, DB.BuiltInCategory.OST_Lines)
        result[lines.Name] = lines.Id
        for sub in lines.SubCategories:
            try:
                result[sub.Name] = sub.Id
            except Exception:
                pass
    except Exception:
        pass
    return result


_GS_IDS = []                # cache: GraphicsStyle id values (not drawn)


def graphics_style_ids():
    """Id values of the line GraphicsStyles - borders stored with these
    (by earlier versions of the scripts) are not drawn by Revit."""
    if not _GS_IDS:
        values = set()
        try:
            lines = DB.Category.GetCategory(doc,
                                            DB.BuiltInCategory.OST_Lines)
            for sub in [lines] + list(lines.SubCategories):
                for gtype in (DB.GraphicsStyleType.Projection,
                              DB.GraphicsStyleType.Cut):
                    try:
                        values.add(id_value(sub.GetGraphicsStyle(gtype).Id))
                    except Exception:
                        pass
        except Exception:
            pass
        _GS_IDS.append(values)
    return _GS_IDS[0]


def md_safe(text):
    """Text for the output window: <Thin Lines> would vanish as HTML."""
    return (text or u"").replace(u"<", u"&lt;").replace(u">", u"&gt;")


def jr_lines(data):
    """(thin, heavy) border line styles."""
    styles = line_styles()
    thin = next((styles[n] for n in JR_THIN_LINES if n in styles), None) \
        or common_line(data)
    heavy = next((styles[n] for n in JR_HEAVY_LINES if n in styles), None) \
        or thin
    return thin, heavy


def size_in_units(points, data):
    """Text size in the unit the table uses (points, or feet)."""
    sample = common_size(data)
    return points / PT_PER_FT if sample is not None and 0 < sample < 0.5 \
        else points


def apply_look(section, r, c, look, groups, sizes, lines):
    try:
        if not section.AllowOverrideCellStyle(r, c):
            return False
    except Exception:
        pass
    style = section.GetTableCellStyle(r, c)
    options = style.GetCellStyleOverrideOptions()
    if u"Font" in groups:
        style.FontName = JR_FONT
        options.Font = True
        style.IsFontBold = bool(look.get("bold"))
        options.Bold = True
        style.IsFontItalic = False
        options.Italics = True
        style.IsFontUnderline = False
        options.Underline = True
        style.TextSize = sizes[1] if look.get("title") else sizes[0]
        options.FontSize = True
    if u"Colours" in groups:
        if look.get("fill"):
            style.BackgroundColor = to_color(look["fill"])
            options.BackgroundColor = True
        if look.get("text"):
            style.TextColor = to_color(look["text"])
            options.FontColor = True
    if u"Alignment" in groups and look.get("h"):
        style.FontHorizontalAlignment = getattr(
            DB.HorizontalAlignmentStyle, look["h"])
        style.FontVerticalAlignment = DB.VerticalAlignmentStyle.Middle
        options.HorizontalAlignment = True
        options.VerticalAlignment = True
    thin, heavy = lines
    if u"Borders" in groups and thin is not None:
        for side in ("Top", "Bottom", "Left", "Right"):
            try:
                setattr(style, "Border{}LineStyle".format(side),
                        heavy if side in look.get("heavy", ()) else thin)
                setattr(options, "Border{}LineStyle".format(side), True)
            except Exception:
                pass
        border_override(options)
    style.SetCellStyleOverrideOptions(options)
    section.SetCellStyle(r, c, style)
    return True


def heading_above(section, r, c):
    """Lowest heading text above (r, c) in the same column - title and
    band rows (INCOMING / OUTGOING) do not count."""
    for rr in range(r - 1, section.FirstRowNumber - 1, -1):
        if row_kind(section, rr) != u"heading" or title_row(section, rr):
            continue
        top, left, _, _ = merged_area(section, rr, c)
        text = norm(text_of(section, top, left))
        if text:
            return text
    return u""


def is_tan(section, r, c):
    """The cell is shaded tan / brown already (the old input columns)."""
    try:
        style = section.GetTableCellStyle(r, c)
        if not style.GetCellStyleOverrideOptions().BackgroundColor:
            return False
        color = style.BackgroundColor
        red, green, blue = int(color.Red), int(color.Green), int(color.Blue)
    except Exception:
        return False
    return red >= 150 and red > green > blue and red - blue >= 20 and \
        not (red > 240 and green > 230)        # not the pale amber / yellow


def is_input(name, section, r, c, kind, headings):
    """A value cell people type in by hand (brown in 'with colour')."""
    if name not in ("Header", "Body") or kind == u"heading":
        return False
    klass = cell_class(section, r, c)
    if klass == u"text" and name == "Header" and \
            (norm(text_of(section, r, c)) or
             not heading_above(section, r, c)):
        return False                 # header text = labels
    if is_tan(section, r, c):
        return True
    if name == "Header" and klass == u"param" and \
            (label_left(section, r, c) or u"") in JR_INPUT_INFO:
        return True
    keys = [headings.get(c, u"")] if name == "Body" else \
        [heading_above(section, r, c)]
    if name == "Body":
        keys.append(heading_above(section, r, c))
        keys.extend(HEADER_COLUMN_HEADINGS.get(c, ()))
    if any(any(w in key for w in JR_INPUT_WORDS) for key in keys if key):
        return True
    if klass == u"param" and param_key(section, r, c) is not None:
        pname = norm(param_name(section.GetCellParamId(r, c)))
        return any(w in pname for w in JR_INPUT_PARAMS)
    return False


HEADER_COLUMN_HEADINGS = {}    # column number -> header headings (jr_table)


def header_column_headings(data):
    """column number -> headings in that header column, when header and
    body have the same number of columns."""
    out = {}
    header = data.GetSectionData(DB.SectionType.Header)
    body = data.GetSectionData(DB.SectionType.Body)
    if header is None or body is None or header.NumberOfRows == 0 or \
            len(cols(header)) != len(cols(body)):
        return out
    for r in rows(header):
        if row_kind(header, r) != u"heading" or title_row(header, r):
            continue
        for c in cols(header):
            top, left, _, right = merged_area(header, r, c)
            text = norm(text_of(header, top, left))
            if text and left == right:
                out.setdefault(c, []).append(text)
    return out


def jr_table(data, groups):
    """Give one table the JR standard look. -> counts"""
    counts = {u"title": 0, u"heading": 0, u"label": 0, u"value": 0,
              u"total": 0, u"locked": 0, u"no match": 0}
    sizes = (size_in_units(JR_TEXT_PT, data),
             size_in_units(JR_TITLE_PT, data))
    lines = jr_lines(data)
    headings = body_headings(data)
    HEADER_COLUMN_HEADINGS.clear()
    HEADER_COLUMN_HEADINGS.update(header_column_headings(data))
    left_cols = set(JR_LEFT_COLUMNS)
    present = [(n, t) for n, t in SECTIONS
               if data.GetSectionData(t) is not None and
               data.GetSectionData(t).NumberOfRows > 0]
    for index, (name, section_type) in enumerate(present):
        section = data.GetSectionData(section_type)
        for r in rows(section):
            kind = row_kind(section, r)
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                look = jr_look(name, section, r, c, kind, headings,
                               left_cols)
                if look is None:
                    counts[u"no match"] += 1
                    continue
                if OPTIONS.get("brown") and look.get("fill") in (
                        None, JR_WHITE) and not look.get("title") and \
                        not look.get("band") and \
                        is_input(name, section, r, c, kind, headings):
                    look["fill"] = JR_INPUT_FILL
                    counts[u"brown"] = counts.get(u"brown", 0) + 1
                # thick outline round the whole table
                top, left, bottom, right = merged_area(section, r, c)
                heavy = set(look.get("heavy", ()))
                if left == section.FirstColumnNumber:
                    heavy.add(u"Left")
                if right == section.LastColumnNumber:
                    heavy.add(u"Right")
                if index == 0 and top == section.FirstRowNumber:
                    heavy.add(u"Top")
                if index == len(present) - 1 and \
                        bottom == section.LastRowNumber:
                    heavy.add(u"Bottom")
                look["heavy"] = heavy
                try:
                    if not apply_look(section, r, c, look, groups, sizes,
                                      lines):
                        counts[u"locked"] += 1
                        continue
                except Exception:
                    counts[u"locked"] += 1
                    continue
                if look.get("title") or look.get("band"):
                    counts[u"title"] += 1
                elif look.get("fill") == JR_KEY_FILL or \
                        name in ("Summary", "Footer"):
                    counts[u"total"] += 1
                elif look.get("h") == u"Left" and look.get("fill") == JR_HEAD:
                    counts[u"label"] += 1
                elif look.get("fill") == JR_HEAD:
                    counts[u"heading"] += 1
                else:
                    counts[u"value"] += 1
    return counts


# =============================================================================
# MDB layout (approved JR MDB standard, 2026-12-06)
# -----------------------------------------------------------------------------
# Builds the structure of the approved MDB image into an MDB template:
#   * title rows      <Project Name> | <Project Code>
#                     MAIN DISTRIBUTION BOARD SCHEDULE - <Panel Name>
#   * standard labels TOTAL LOAD PER PHASE (kW), TOTAL CONNECTED LOAD (TCL)
#                     IN kVA, DEMAND FACTOR, MAXIMUM DEMAND LOAD (MDL) IN
#                     kVA, OVERALL DIVERSITY FACTOR, TOTAL DIVERSIFIED LOAD
#                     (TDL) IN kVA (labels with a value next to them)
#   * LOAD SUMMARY    title row above the load summary
#   * note row        * TCL SHALL INCLUDE ... at the bottom
# Rows that are already there are left alone; nothing is removed, values and
# formulas stay. Formulas that do not exist cannot be made by a script
# (Revit API) - they are listed so you can add them once in Revit.
# =============================================================================
MODE_MDB = u"MDB layout  (title rows, LOAD SUMMARY, TCL / DF / MDL / ODF / " \
           u"TDL labels, note row) + JR standard look"
MDB_TITLE = u"MAIN DISTRIBUTION BOARD SCHEDULE - "
MDB_SUMMARY_TITLE = u"LOAD SUMMARY"
MDB_NOTE = u"* TCL SHALL INCLUDE ALL LOADS PROPOSED TO BE INSTALLED " \
           u"INCLUDING STANDBY, SPARE AND FUTURE LOAD PROVISIONS."
MDB_LABELS = {          # SAME_MEANING key -> standard label
    u"tcl": u"TOTAL CONNECTED LOAD (TCL) IN kVA",
    u"df": u"DEMAND FACTOR",
    u"mdl": u"MAXIMUM DEMAND LOAD (MDL) IN kVA",
    u"odf": u"OVERALL DIVERSITY FACTOR",
    u"tdl": u"TOTAL DIVERSIFIED LOAD (TDL) IN kVA",
    u"perphase": u"TOTAL LOAD PER PHASE (kW)"}
MDB_KEY_ORDER = (u"tcl", u"df", u"mdl", u"odf", u"tdl")
MDB_KEY_NAMES = {u"tcl": u"TCL", u"df": u"Demand factor", u"mdl": u"MDL",
                 u"odf": u"Overall diversity factor", u"tdl": u"TDL"}


def value_right(section, r, c):
    """True when the next filled cell right of (r, c) holds a value
    (parameter / formula). ':' cells in between are skipped."""
    right = merged_area(section, r, c)[3]
    for cc in range(right + 1, section.LastColumnNumber + 1):
        if is_child(section, r, cc):
            continue
        klass = cell_class(section, r, cc)
        if klass == u"param":
            return True
        if klass == u"text" and norm(text_of(section, r, cc)):
            return False
    return False


def find_param(data, names):
    """(param id, category id) of the first parameter cell in the table
    whose parameter name (letters / digits) is one of names."""
    for _, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        for r in rows(section):
            for c in cols(section):
                if cell_type(section, r, c) not in (u"Parameter",
                                                    u"Inherited"):
                    continue
                pid = param_key(section, r, c)
                if pid is None:
                    continue
                pid = section.GetCellParamId(r, c)
                if norm(param_name(pid)) in names:
                    return pid, section.GetCellCategoryId(r, c)
    return None


def builtin_param(param, category):
    return (DB.ElementId(getattr(DB.BuiltInParameter, param)),
            DB.ElementId(getattr(DB.BuiltInCategory, category)))


def merge_row(section, r, left, right):
    if right > left:
        section.MergeCells(DB.TableMergedCell(r, left, r, right))


def title_height(data):
    return MDB_TITLE_ROW_MM / 304.8


def row_texts(section, r):
    return [norm(text_of(section, r, c)) for c in cols(section)
            if not is_child(section, r, c)]


def mdb_titles(data, done, missing):
    section = data.GetSectionData(DB.SectionType.Header)
    if section is None or section.NumberOfColumns == 0:
        missing.append(u"no header section - title rows not added")
        return
    first, last = section.FirstColumnNumber, section.LastColumnNumber
    top = section.FirstRowNumber
    project_row, has_title = None, False
    project_ids = set()
    for param in ("PROJECT_NAME", "PROJECT_NUMBER"):
        try:
            project_ids.add(id_value(builtin_param(
                param, "OST_ProjectInformation")[0]))
        except Exception:
            pass
    if section.NumberOfRows > 0:
        for r in range(top, min(section.LastRowNumber, top + 3) + 1):
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                kind = cell_type(section, r, c)
                text = norm(text_of(section, r, c))
                if u"schedule" in text or u"distributionboard" in text or \
                        (kind == u"CombinedParameter" and
                         title_row(section, r)):
                    has_title = True
                key = param_key(section, r, c)
                if kind in (u"Parameter", u"Inherited") and \
                        project_row is None and key is not None and \
                        (key in project_ids or norm(param_name(
                            section.GetCellParamId(r, c)))
                         .startswith(u"project")):
                    project_row = r
    if not has_title:
        r = project_row + 1 if project_row is not None else top
        section.InsertRow(r)
        panel = find_param(data, (u"panelname",)) or \
            builtin_param("RBS_ELEC_PANEL_NAME", "OST_ElectricalEquipment")
        try:
            from System.Collections.Generic import List
            parts = List[DB.TableCellCombinedParameterData]()
            part = DB.TableCellCombinedParameterData.Create()
            part.ParamId, part.CategoryId = panel
            part.Prefix = MDB_TITLE
            part.Separator = part.Suffix = part.SampleValue = u""
            parts.Add(part)
            try:
                section.SetCellType(r, first, DB.CellType.CombinedParameter)
            except Exception:
                pass
            section.SetCellCombinedParameters(r, first, parts)
            done.append(u"title row 'MAIN DISTRIBUTION BOARD SCHEDULE - "
                        u"<Panel Name>' added")
        except Exception:
            section.SetCellText(r, first, MDB_TITLE.rstrip(u" -"))
            done.append(u"title row 'MAIN DISTRIBUTION BOARD SCHEDULE' added "
                        u"(panel name could not be joined to it)")
        merge_row(section, r, first, last)
        section.SetRowHeight(r, title_height(data))
    if project_row is None:
        section.InsertRow(top)
        name = find_param(data, (u"projectname",)) or \
            builtin_param("PROJECT_NAME", "OST_ProjectInformation")
        code = find_param(data, (u"projectcode", u"projectnumber")) or \
            builtin_param("PROJECT_NUMBER", "OST_ProjectInformation")
        half = first + (last - first + 1) // 2
        try:
            section.SetCellParamIdAndCategoryId(top, first, name[0], name[1])
            section.SetCellParamIdAndCategoryId(top, half, code[0], code[1])
            merge_row(section, top, first, half - 1)
            merge_row(section, top, half, last)
            section.SetRowHeight(top, title_height(data))
            done.append(u"title row <Project Name> | <Project Code> added")
        except Exception as error:
            section.RemoveRow(top)
            missing.append(u"<Project Name> / <Project Code> row could not "
                           u"be added ({})".format(error))
    for r in range(top, min(section.LastRowNumber, top + 1) + 1):
        if title_row(section, r):
            try:
                section.SetRowHeight(r, title_height(data))
            except Exception:
                pass


def mdb_labels(data, done, missing):
    found = set()
    for name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0 or name == "Body":
            continue
        for r in rows(section):
            for c in cols(section):
                if is_child(section, r, c) or \
                        cell_type(section, r, c) != u"Text":
                    continue
                raw = text_of(section, r, c).strip()
                key = meaning(norm(raw))
                if key not in MDB_LABELS or not value_right(section, r, c):
                    continue
                found.add(key)
                new = MDB_LABELS[key]
                low = norm(raw)
                if u"kva" in norm(new) and u"kva" not in low and \
                        u"kw" in low:
                    new = new.replace(u"kVA", u"kW")
                if name == "Header" and key != u"perphase":
                    continue        # header info is left as it is
                if raw != new:
                    section.SetCellText(r, c, new)
                    done.append(u"label '{}' -> '{}'".format(raw, new))
    for key in MDB_KEY_ORDER:
        if key not in found and not any(MDB_KEY_NAMES[key] + u" row" in m
                                        for m in missing):
            missing.append(u"{} not found (a label with its value next to "
                           u"it) - add the calculated value once in Revit's "
                           u"template editor, a script cannot create "
                           u"formulas".format(MDB_KEY_NAMES[key]))
    return found


def has_text(data, word, names=("Summary", "Footer")):
    for name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if name not in names or section is None:
            continue
        for r in rows(section):
            if any(word in t for t in row_texts(section, r)):
                return True
    return False


def insert_text_row(section, r, text):
    if section.NumberOfRows > 0 and hasattr(section, "CanInsertRow") and \
            not section.CanInsertRow(r):
        raise ValueError(u"Revit does not allow a row there")
    section.InsertRow(r)
    first, last = section.FirstColumnNumber, section.LastColumnNumber
    section.SetCellText(r, first, text)
    merge_row(section, r, first, last)


MDB_SUMMARY_HEADINGS = (u"LOAD CLASSIFICATION", u"CONNECTED LOAD (W)",
                        u"DEMAND FACTOR", u"ESTIMATED DEMAND (W)")


def mdb_summary_repair(data, done, missing):
    """Undo the LOAD SUMMARY row v12-v16 put on top of Revit's load summary
    (Revit then lost the column headings) and put the headings back."""
    summary = data.GetSectionData(DB.SectionType.Summary)
    if summary is None or summary.NumberOfRows < 2:
        return
    top = summary.FirstRowNumber
    texts = [t for t in row_texts(summary, top) if t]
    if texts != [u"loadsummary"]:
        return
    summary.RemoveRow(top)
    done.append(u"LOAD SUMMARY row removed from the top of the load summary "
                u"(it made Revit lose the column headings)")
    top = summary.FirstRowNumber
    cells = [c for c in cols(summary) if not is_child(summary, top, c)]
    if any(norm(text_of(summary, top, c)) for c in cells) or \
            any(cell_class(summary, top, c) == u"param" for c in cells):
        return
    for c, heading in zip(cells, MDB_SUMMARY_HEADINGS):
        summary.SetCellText(top, c, heading)
    done.append(u"load summary column headings put back")


def mdb_summary_title(data, done, missing):
    """LOAD SUMMARY title - only when there is no Revit load summary
    section: a row on top of it makes Revit drop its column headings."""
    if has_text(data, u"loadsummary"):
        return
    summary = data.GetSectionData(DB.SectionType.Summary)
    footer = data.GetSectionData(DB.SectionType.Footer)
    if summary is not None and summary.NumberOfRows > 0:
        return
    if footer is not None and footer.NumberOfColumns > 0:
        section, where, r = footer, u"footer", footer.FirstRowNumber
        for rr in rows(footer):          # above the TCL / DF ... block
            if any(meaning(t) in MDB_KEY_ORDER
                   for t in row_texts(footer, rr) if t):
                r = rr
                break
    else:
        missing.append(u"no summary / footer section for 'LOAD SUMMARY'")
        return
    try:
        insert_text_row(section, r, MDB_SUMMARY_TITLE)
        done.append(u"'LOAD SUMMARY' title row added ({})".format(where))
    except Exception as error:
        missing.append(u"'LOAD SUMMARY' row could not be added ({})"
                       .format(error))


def mdb_note(data, done, missing):
    if has_text(data, u"shallinclude",
                ("Header", "Body", "Summary", "Footer")):
        return
    try:
        footer = ready_footer(data, done)
    except Exception as error:
        missing.append(u"no footer for the note row ({})".format(error))
        return
    r = footer.LastRowNumber + 1 if footer.NumberOfRows > 0 \
        else footer.FirstRowNumber
    try:
        insert_text_row(footer, r, MDB_NOTE)
        done.append(u"note row added at the bottom")
    except Exception as error:
        missing.append(u"note row could not be added ({})".format(error))


# Value of each key total: Revit's own panel parameters first, then a
# project parameter with one of these names (letters / digits only).
MDB_BUILTIN = {
    u"tcl": ("RBS_ELEC_PANEL_TOTALLOAD_PARAM",),
    u"df": ("RBS_ELEC_PANEL_TOTAL_DEMAND_FACTOR_PARAM",),
    u"mdl": ("RBS_ELEC_PANEL_TOTALESTLOAD_PARAM",)}
MDB_PARAM_NAMES = {
    u"tcl": (u"tcl", u"tclkva", u"totalconnectedload", u"totalconnected"),
    u"df": (u"demandfactor", u"df", u"totaldemandfactor"),
    u"mdl": (u"mdl", u"mdlkva", u"maximumdemandload", u"maxdemandload",
             u"totalestimateddemand"),
    u"odf": (u"odf", u"overalldiversityfactor", u"diversityfactor"),
    u"tdl": (u"tdl", u"tdlkva", u"totaldiversifiedload")}
MDB_SPLIT = (0.5, 0.8)    # footer: blank | label | value (part of width)


def project_param(names):
    """(id, category) of a project / shared parameter named like names."""
    try:
        for element in DB.FilteredElementCollector(doc).OfClass(
                DB.ParameterElement):
            if norm(element_name(element)) in names:
                return element.Id, DB.ElementId(
                    DB.BuiltInCategory.OST_ElectricalEquipment)
    except Exception:
        pass
    return None


def key_value_param(data, key):
    found = find_param(data, MDB_PARAM_NAMES[key])
    if found:
        return found
    for name in MDB_BUILTIN.get(key, ()):
        try:
            return builtin_param(name, "OST_ElectricalEquipment")
        except Exception:
            pass
    return project_param(MDB_PARAM_NAMES[key])


def present_keys(data):
    found = set()
    for name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0 or name == "Body":
            continue
        for r in rows(section):
            for c in cols(section):
                if is_child(section, r, c) or \
                        cell_type(section, r, c) != u"Text":
                    continue
                text = norm(text_of(section, r, c))
                key = meaning(text)
                standard = name == "Footer" and key in MDB_LABELS and \
                    text in (
                    norm(MDB_LABELS[key]),
                    norm(MDB_LABELS[key].replace(u"kVA", u"kW")))
                if key and (standard or value_right(section, r, c)):
                    found.add(key)
    return found


def body_width(data):
    body = data.GetSectionData(DB.SectionType.Body)
    try:
        return sum(body.GetColumnWidth(c) for c in cols(body)) or 0.6
    except Exception:
        return 0.6


def ready_footer(data, done):
    """Footer section with room for blank | label | value."""
    footer = data.GetSectionData(DB.SectionType.Footer)
    if footer is None:
        raise ValueError(u"no footer section")
    if footer.NumberOfRows == 0 and footer.NumberOfColumns < 3:
        while footer.NumberOfColumns < 3:
            footer.InsertColumn(footer.NumberOfColumns and
                                footer.LastColumnNumber + 1 or 0)
        total, first = body_width(data), footer.FirstColumnNumber
        for k, part in enumerate((MDB_SPLIT[0], MDB_SPLIT[1] - MDB_SPLIT[0],
                                  1 - MDB_SPLIT[1])):
            footer.SetColumnWidth(first + k, total * part)
        done.append(u"footer columns set up")
    return footer


def footer_split(footer):
    """(label column, value column) by width, at MDB_SPLIT."""
    first, last = footer.FirstColumnNumber, footer.LastColumnNumber
    total = sum(footer.GetColumnWidth(c) for c in cols(footer)) or 1.0
    x, label, value = 0.0, None, None
    for c in cols(footer):
        if label is None and x >= total * MDB_SPLIT[0] - 1e-9:
            label = c
        if value is None and x >= total * MDB_SPLIT[1] - 1e-9:
            value = c
        x += footer.GetColumnWidth(c)
    label = first if label is None else label
    value = last if value is None else max(value, label + 1)
    return label, min(value, last)


def mdb_totals(data, done, missing):
    """Add the TCL / DF / MDL / ODF / TDL rows the template does not have
    (in the footer, right part, like the approved image)."""
    have = present_keys(data)
    want = [k for k in MDB_KEY_ORDER if k not in have]
    if not want:
        return
    footer = ready_footer(data, done)
    label_col, value_col = footer_split(footer)
    first, last = footer.FirstColumnNumber, footer.LastColumnNumber
    r = footer.FirstRowNumber          # after the totals already there
    for rr in rows(footer):
        if any(meaning(t) in MDB_KEY_ORDER for t in row_texts(footer, rr)
               if t):
            r = rr + 1
    for key in want:
        footer.InsertRow(r)
        if value_col <= label_col:
            label_col, value_col = first, last
        footer.SetCellText(r, label_col, MDB_LABELS[key])
        merge_row(footer, r, label_col, value_col - 1)
        if label_col > first:
            merge_row(footer, r, first, label_col - 1)
        param = key_value_param(data, key)
        if param is not None:
            try:
                footer.SetCellParamIdAndCategoryId(r, value_col, param[0],
                                                   param[1])
            except Exception as error:
                param = None
                missing.append(u"{}: value cell not filled ({})".format(
                    MDB_KEY_NAMES[key], error))
        merge_row(footer, r, value_col, last)
        if param is None:
            footer.SetCellText(r, value_col, u"-")
            missing.append(u"{} row added without a value - put your {} "
                           u"parameter or calculated value in its value "
                           u"cell once in Revit's template editor".format(
                               MDB_KEY_NAMES[key], MDB_KEY_NAMES[key]))
        done.append(u"{} row added".format(MDB_KEY_NAMES[key]))
        r += 1


def mdb_layout(data):
    """Give one MDB template the approved structure. -> (done, missing)"""
    done, missing = [], []
    for step in (mdb_summary_repair, mdb_titles, mdb_totals, mdb_labels,
                 mdb_summary_title, mdb_note):
        try:
            step(data, done, missing)
        except Exception as error:
            missing.append(u"{}: {}".format(step.__name__, error))
    return done, missing


# =============================================================================
# Capital letters
# =============================================================================
def to_caps(text):
    return re.sub(u"[A-Za-z]+", lambda m: m.group(0) if m.group(0) in
                  CAPS_KEEP else m.group(0).upper(), text)


def space_table(data):
    """'Y-PH   (kW)' -> 'Y-PH (kW)': one space between words in labels and
    headings. -> number of cells changed"""
    changed = 0
    for name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        for r in rows(section):
            for c in cols(section):
                if is_child(section, r, c) or \
                        cell_type(section, r, c) != u"Text":
                    continue
                text = text_of(section, r, c)
                new = u"\n".join(re.sub(u"[ \t\u00a0]+", u" ", line).strip()
                                 for line in text.split(u"\n"))
                if new != text:
                    try:
                        section.SetCellText(r, c, new)
                        changed += 1
                    except Exception:
                        pass
    return changed


def caps_table(data):
    """Labels / headings in capitals. -> number of cells changed"""
    changed = 0
    for name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        for r in rows(section):
            if name == "Body" and row_kind(section, r) != u"heading":
                continue                   # circuit rows: never
            for c in cols(section):
                if is_child(section, r, c) or \
                        cell_type(section, r, c) != u"Text":
                    continue
                text = text_of(section, r, c)
                new = to_caps(text)
                if new != text:
                    try:
                        section.SetCellText(r, c, new)
                        changed += 1
                    except Exception:
                        pass
    return changed


# =============================================================================
# Fit text - labels that wrap onto a second line
# =============================================================================
# Each text cell (label / heading) is measured in its own font and size.
# One that is too wide for its cell is fixed in this order:
#   1. wider cell   - width is borrowed from columns of the same section that
#                     have room to spare (e.g. a ':' column or a wide value
#                     column); the table keeps its total width. Not in the
#                     header, so header and circuit columns stay lined up.
#   2. smaller text - only if FIT_MIN_RATIO (80 %) of the size is enough
#   3. taller row   - room for the wrapped lines, so text no longer runs
#                     over the cell lines (not for circuit rows)
# Value columns keep FIT_PARAM_KEEP (85 %) of their width, as their values
# are not known in a template.
FIT_SWITCH = u"Fit text - no wrapped / cut labels (wider cells, else " \
             u"slightly smaller text or taller rows)"
MODE_FIT = u"Fit text only  (labels that wrap onto 2 lines or run over the " \
           u"cell lines)"
FIT_MIN_RATIO = 0.8     # smallest text when shrinking to fit
FIT_MIN_WORD_RATIO = 0.6  # smallest text so that whole words still fit
FIT_PAD_PT = 5.0        # space left + right inside a cell (points)
FIT_PAD_V_PT = 3.0      # space top + bottom inside a cell (points)
FIT_LINE = 1.2          # line height / text size
FIT_SPARE = 1.06        # safety margin on the measured text width
FIT_PARAM_KEEP = 0.85   # value columns keep at least this part of their width
FIT_MIN_COL_PT = 6.0
FIT_PARAM_SAMPLE = u"00000.00"
PT_PER_FT = 864.0       # 12 in x 72 pt

# Arial widths (1/1000 em) when .NET text measuring is not available
_EM = dict(zip(u"ABCDEFGHIJKLMNOPQRSTUVWXYZ",
               [667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556,
                833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667,
                667, 611]))
_EM.update(zip(u"abcdefghijklmnopqrstuvwxyz",
               [556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222,
                833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500,
                500, 500]))
_EM.update({u" ": 278, u".": 278, u",": 278, u":": 278, u";": 278,
            u"(": 333, u")": 333, u"-": 333, u"/": 278, u"%": 889,
            u"&": 667, u"#": 556, u"'": 191, u"\"": 355})
_GFX = []
_FONTS = {}


def _graphics():
    if not _GFX:
        try:
            import clr
            clr.AddReference("System.Drawing")
            from System.Drawing import Bitmap, Graphics, GraphicsUnit
            g = Graphics.FromImage(Bitmap(1, 1))
            g.PageUnit = GraphicsUnit.Point
            _GFX.append(g)
        except Exception:
            _GFX.append(None)
    return _GFX[0]


def text_width_pt(text, font, size, bold):
    """Width of one line of text in points."""
    if not text:
        return 0.0
    g = _graphics()
    if g is not None:
        try:
            from System.Drawing import Font, FontStyle, GraphicsUnit, \
                StringFormat
            key = (font, size, bold)
            if key not in _FONTS:
                _FONTS[key] = Font(font or u"Arial", float(size),
                                   FontStyle.Bold if bold
                                   else FontStyle.Regular, GraphicsUnit.Point)
            return float(g.MeasureString(text, _FONTS[key], 100000,
                                         StringFormat.GenericTypographic)
                         .Width)
        except Exception:
            pass
    em = sum(_EM.get(ch, 556) for ch in text) / 1000.0
    return em * size * (1.08 if bold else 1.0)


def size_pt(style):
    """Text size in points (TextSize may be points or feet)."""
    try:
        size = float(style.TextSize)
    except Exception:
        return 8.0
    if size <= 0:
        return 8.0
    return size * PT_PER_FT if size < 0.5 else size


class FitCell(object):
    def __init__(self, section, r, c, view_text):
        self.r = r
        self.top, self.left, self.bottom, self.right = \
            merged_area(section, r, c)
        self.kind = cell_class(section, r, c)
        self.text = text_of(section, r, c) if self.kind == u"text" else \
            (view_text or u"")
        try:
            style = section.GetTableCellStyle(r, c)
            self.font, self.bold = style.FontName, bool(style.IsFontBold)
            self.size = size_pt(style)
        except Exception:
            self.font, self.bold, self.size = JR_FONT, False, 8.0
        self.need = self.width_for(self.size)

    def width_for(self, size):
        if self.kind == u"blank":
            return 0.0
        texts = self.text.split(u"\n") if self.text.strip() else []
        if self.kind == u"param":
            texts.append(FIT_PARAM_SAMPLE)
        widest = max([text_width_pt(t.strip(), self.font, size, self.bold)
                      for t in texts] or [0.0])
        return widest * FIT_SPARE + FIT_PAD_PT

    def lines(self, width, size):
        """Lines Revit needs; a word wider than the cell is broken inside
        the word (e.g. 'BREAK ER'), so it takes several lines."""
        inner = max(1.0, width - FIT_PAD_PT)

        def wide(text):
            return text_width_pt(text, self.font, size, self.bold) * \
                FIT_SPARE

        count = 0
        for line in self.text.split(u"\n"):
            current, n = u"", 1
            for word in line.split():
                if current and wide(current + u" " + word) > inner:
                    n += 1
                    current = u""
                word_w = wide(word)
                if word_w > inner:
                    n += int(math.ceil(word_w / inner)) - 1
                    current = word
                else:
                    current = (current + u" " + word).strip()
            count += n
        return max(1, count)

    def longest_word(self, size):
        return max([text_width_pt(w, self.font, size, self.bold)
                    for w in self.text.split()] or [0.0])


def fit_cells(section, section_type, view):
    def shown(r, c):
        if view is None:
            return u""
        try:
            return view.GetCellText(section_type, r, c) or u""
        except Exception:
            return u""
    return [FitCell(section, r, c, shown(r, c))
            for r in rows(section) for c in cols(section)
            if not is_child(section, r, c)]


def _avail(cell, table):
    return sum(table[c] for c in range(cell.left, cell.right + 1))


def fit_widen(sections, cells, widths, counts):
    """Wider cells for texts that do not fit, width borrowed from columns
    with room to spare. `sections` share one column grid (e.g. an SMDB
    header whose headings sit over the circuit columns, and the body), so
    they get the same new widths and stay lined up."""
    start = dict(widths)

    def reserve(cell):
        if cell.kind == u"param":
            return max(cell.need, FIT_PARAM_KEEP * _avail(cell, start))
        return cell.need

    def short(cell):
        return cell.kind == u"text" and cell.need > _avail(cell, widths) + 0.05

    for cell in sorted([x for x in cells if short(x)],
                       key=lambda x: _avail(x, widths) - x.need):
        receiver = cell.left

        def capacity(d):
            room = widths[d] - FIT_MIN_COL_PT
            for other in cells:
                if other.left <= d <= other.right and \
                        not other.left <= receiver <= other.right:
                    room = min(room, _avail(other, widths) - reserve(other))
            return max(0.0, room)

        deficit = cell.need - _avail(cell, widths)
        if deficit <= 0.05:            # fits now (an earlier cell)
            continue
        rooms = [(d, capacity(d)) for d in sorted(widths)
                 if not cell.left <= d <= cell.right]
        spare = sum(room for _, room in rooms)
        if spare <= 0.05:
            continue
        part = min(1.0, deficit / spare)
        for d, room in rooms:
            widths[d] -= room * part
            widths[receiver] += room * part
    changed = [c for c in widths if abs(widths[c] - start[c]) > 0.05]
    try:
        for section in sections:
            for c in changed:
                section.SetColumnWidth(c, widths[c] / PT_PER_FT)
        widened = [x for x in cells if x.kind == u"text" and
                   x.need > _avail(x, start) + 0.05]
        counts[u"wider"] += len([x for x in widened if not short(x)])
    except Exception:
        for section in sections:
            for c in changed:
                try:
                    section.SetColumnWidth(c, start[c] / PT_PER_FT)
                except Exception:
                    pass
        widths.update(start)
        counts[u"failed"] += 1


def fit_rows(section, name, cells, widths, counts):
    """Smaller text, then taller rows, for texts that still do not fit."""
    for cell in cells:
        if cell.kind != u"text":
            continue
        size = cell.size
        width = _avail(cell, widths)
        if cell.need > width + 0.05:
            ratio = (width - FIT_PAD_PT) / max(0.1, cell.need - FIT_PAD_PT)
            if ratio >= FIT_MIN_RATIO and set_size(section, cell, ratio):
                counts[u"smaller"] += 1
                continue
            # it will wrap: at least every whole word must fit, or Revit
            # breaks inside words ('BREAK ER', 'RUN S')
            inner = width - FIT_PAD_PT
            word = cell.longest_word(size) * FIT_SPARE
            if word > inner > 0:
                ratio = inner / word
                if ratio >= FIT_MIN_WORD_RATIO and \
                        set_size(section, cell, ratio):
                    counts[u"smaller"] += 1
                    size = cell.size * ratio
        lines = cell.lines(width, size)
        need_h = lines * size * FIT_LINE + FIT_PAD_V_PT
        try:
            heights = [section.GetRowHeight(r) * PT_PER_FT
                       for r in range(cell.top, cell.bottom + 1)]
        except Exception:
            continue
        have = sum(heights)
        # one line: only when clearly cut (estimates are not exact)
        if have >= need_h or (lines == 1 and have >= need_h * 0.9):
            continue
        if name == "Body" and row_kind(section, cell.top) != u"heading":
            counts[u"wraps"] += 1          # circuit rows: leave the height
            continue
        try:
            section.SetRowHeight(cell.bottom, (heights[-1] + need_h - have)
                                 / PT_PER_FT)
            counts[u"taller"] += 1
        except Exception:
            counts[u"wraps"] += 1


def same_grid(a, b):
    """Two sections with the same columns (count and start). Widths may
    differ (earlier runs widened one of them) - fit_table lines them up."""
    try:
        return a.NumberOfColumns == b.NumberOfColumns and \
            a.FirstColumnNumber == b.FirstColumnNumber
    except Exception:
        return False


def shared_widths(sections):
    """One width per column for sections lined up: the wider of the two,
    scaled back to the body's total width."""
    first = sections[0]
    widths = dict((c, max(s.GetColumnWidth(c) for s in sections) *
                   PT_PER_FT) for c in cols(first))
    body_total = sum(sections[-1].GetColumnWidth(c) for c in cols(first)) \
        * PT_PER_FT
    total = sum(widths.values()) or 1.0
    return dict((c, w * body_total / total) for c, w in widths.items())


def fit_section(section, name, section_type, view, counts):
    """One section on its own (kept for callers that fit one section)."""
    cells = fit_cells(section, section_type, view)
    widths = dict((c, section.GetColumnWidth(c) * PT_PER_FT)
                  for c in cols(section))
    if name != "Header":
        fit_widen([section], cells, widths, counts)
    fit_rows(section, name, cells, widths, counts)


def set_size(section, cell, ratio):
    try:
        if not section.AllowOverrideCellStyle(cell.top, cell.left):
            return False
    except Exception:
        pass
    try:
        style = section.GetTableCellStyle(cell.top, cell.left)
        options = style.GetCellStyleOverrideOptions()
        size = float(style.TextSize)
        if size >= 0.5:                      # points: whole / half sizes
            new = int(size * ratio * 2) / 2.0
        else:
            new = size * ratio * 0.98
        if new <= 0:
            return False
        style.TextSize = new
        options.FontSize = True
        style.SetCellStyleOverrideOptions(options)
        section.SetCellStyle(cell.top, cell.left, style)
        return True
    except Exception:
        return False


def fit_table(element, data):
    """Fit the texts of one template / schedule. -> counts"""
    counts = {u"wider": 0, u"smaller": 0, u"taller": 0, u"wraps": 0,
              u"failed": 0}
    view = None
    try:
        if not element.IsPanelScheduleTemplate():
            view = element
    except Exception:
        pass
    present = []
    for name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is not None and section.NumberOfRows > 0:
            present.append((name, section_type, section))
    body = [x for x in present if x[0] == "Body"]
    # a header on the same column grid as the body (SMDB / MDB headings
    # over the circuit columns) is widened together with the body
    linked = [x for x in present if x[0] in ("Header", "Body") and body and
              same_grid(x[2], body[0][2])]
    if len(linked) < 2:
        linked = []
    groups = ([linked] if linked else []) + \
        [[x] for x in present if x not in linked]
    for group in groups:
        first = group[0][2]
        if group is linked:
            widths = shared_widths([x[2] for x in group])
            for _, _, section in group:      # line them up again
                for c, w in widths.items():
                    try:
                        section.SetColumnWidth(c, w / PT_PER_FT)
                    except Exception:
                        pass
        else:
            widths = dict((c, first.GetColumnWidth(c) * PT_PER_FT)
                          for c in cols(first))
        cells = dict((name, fit_cells(section, section_type, view))
                     for name, section_type, section in group)
        if group is linked or group[0][0] != "Header":
            fit_widen([x[2] for x in group],
                      [cell for name, _, _ in group for cell in cells[name]],
                      widths, counts)
        for name, _, section in group:
            fit_rows(section, name, cells[name], widths, counts)
    return counts


def print_fit(fits):
    if not fits:
        return
    output.print_md(u"### Fit text")
    output.print_table(
        [[label, f[u"wider"], f[u"smaller"], f[u"taller"],
          f[u"wraps"] + f[u"failed"]] for label, f in fits],
        columns=[u"Table", u"Wider cells", u"Smaller text", u"Taller rows",
                 u"Still wraps"])
    output.print_md(u"*Still wraps* = circuit-row labels or cells Revit "
                    u"would not resize - widen those columns by hand.")


# =============================================================================
# Copy top rows - e.g. <Project Name> / <Project Code> title rows of the MDB
# =============================================================================
# Chosen header rows of a source template are added at the top of each
# target's header: texts, parameters (with their category), combined
# parameters, merged cells and the cell look (fill, font, borders). Target
# columns differ, so each source cell goes to the target columns at the same
# position across the table width. Text size can be set for the new rows
# (ROWS_TEXT_SIZE, asked each time; blank = as in the source) - row heights
# follow the size. Targets that already have the same rows at the top are
# skipped, so running it twice does no harm.
MODE_ROWS = u"Copy top rows to other templates  (<Project Name>, <Project " \
            u"Code> ... from the MDB to DB / SMDB)"
ROWS_TEXT_SIZE = u"7"


def param_name(param_id):
    value = id_value(param_id)
    try:
        if value < 0:
            import System
            return DB.LabelUtils.GetLabelFor(
                System.Enum.ToObject(DB.BuiltInParameter, value))
        return element_name(doc.GetElement(param_id))
    except Exception:
        return u"parameter"


def cell_content(section, r, c):
    item = {"kind": cell_type(section, r, c), "text": u"", "param": None,
            "cat": None, "combined": None, "enum": None}
    try:
        item["enum"] = section.GetCellType(r, c)
    except Exception:
        pass
    if item["kind"] == u"Text":
        item["text"] = text_of(section, r, c)
    elif item["kind"] in PARAM_TYPES:
        try:
            item["param"] = section.GetCellParamId(r, c)
            item["cat"] = section.GetCellCategoryId(r, c)
        except Exception:
            pass
        if item["kind"] == u"CombinedParameter":
            try:
                item["combined"] = section.GetCellCombinedParameters(r, c)
            except Exception:
                pass
    return item


def describe(item):
    if item["kind"] == u"Text":
        return item["text"].strip()
    if item["kind"] == u"CombinedParameter":
        return u"<combined parameter>"
    if item["param"] is not None:
        return u"<{}>".format(param_name(item["param"]))
    return u""


def row_signature(section, r):
    sig = []
    for c in cols(section):
        if is_child(section, r, c):
            continue
        item = cell_content(section, r, c)
        if item["kind"] == u"Text" and norm(item["text"]):
            sig.append(u"t:" + norm(item["text"]))
        elif item["param"] is not None:
            sig.append(u"p:{}".format(id_value(item["param"])))
    return tuple(sorted(sig))


def edges(section):
    x, out = 0.0, [0.0]
    for c in cols(section):
        x += section.GetColumnWidth(c)
        out.append(x)
    total = out[-1] or 1.0
    return [e / total for e in out]


def nearest(values, x):
    return min(range(len(values)), key=lambda i: abs(values[i] - x))


class SourceRows(object):
    """Chosen header rows of the source, ready to place anywhere."""

    def __init__(self, section, chosen):
        self.chosen = sorted(chosen)
        self.edges = edges(section)
        first = section.FirstColumnNumber
        self.heights, self.cells = [], []
        new = dict((r, k) for k, r in enumerate(self.chosen))
        for k, r in enumerate(self.chosen):
            try:
                self.heights.append(section.GetRowHeight(r))
            except Exception:
                self.heights.append(None)
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                top, left, bottom, right = merged_area(section, r, c)
                last = k                  # rows down, while still chosen
                while last + 1 < len(self.chosen) and \
                        self.chosen[last + 1] == self.chosen[last] + 1 and \
                        self.chosen[last + 1] <= bottom:
                    last += 1
                item = cell_content(section, r, c)
                try:
                    style = section.GetTableCellStyle(r, c)
                except Exception:
                    style = None
                self.cells.append(dict(
                    row=k, rows=last - k + 1, item=item, style=style,
                    x0=self.edges[left - first],
                    x1=self.edges[right + 1 - first],
                    size=size_pt(style) if style is not None else None))
        self.sizes = {}
        for cell in self.cells:
            if cell["size"]:
                k = cell["row"]
                self.sizes[k] = max(self.sizes.get(k, 0), cell["size"])
        self.signatures = None

    def place(self, data, size_text):
        """Insert the rows at the top of data's header. -> (added, skipped)"""
        section = data.GetSectionData(DB.SectionType.Header)
        if section is None:
            raise Exception(u"no header section")
        top = section.FirstRowNumber
        if section.NumberOfRows > 0:
            have = set(row_signature(section, r) for r in
                       range(top, min(section.LastRowNumber,
                                      top + len(self.chosen) + 2) + 1))
            if all(s in have for s in self.signatures if s):
                return None, 0
        sample = None
        for _, section_type in SECTIONS:
            other = data.GetSectionData(section_type)
            if other is not None and other.NumberOfRows > 0:
                try:
                    sample = float(other.GetTableCellStyle(
                        other.FirstRowNumber, other.FirstColumnNumber)
                        .TextSize)
                    break
                except Exception:
                    pass
        for _ in self.chosen:
            section.InsertRow(top)
        target_edges = edges(section)
        first = section.FirstColumnNumber
        count = len(target_edges) - 1
        taken, skipped = set(), 0
        order = sorted(self.cells, key=lambda x: (
            x["item"]["kind"] not in PARAM_TYPES and
            not norm(x["item"]["text"]), x["x0"]))
        for cell in order:
            t0 = nearest(target_edges, cell["x0"])
            t1 = nearest(target_edges, cell["x1"])
            if t1 <= t0:
                t1 = min(count, t0 + 1)
                t0 = t1 - 1
            r0 = top + cell["row"]
            area = set((r, c) for r in range(r0, r0 + cell["rows"])
                       for c in range(first + t0, first + t1))
            if area & taken:
                if describe(cell["item"]):
                    skipped += 1
                continue
            taken |= area
            put_cell(section, r0, first + t0, cell["item"])
            style_cell(section, r0, first + t0, cell, size_text, sample)
            if cell["rows"] > 1 or t1 - t0 > 1:
                try:
                    section.MergeCells(DB.TableMergedCell(
                        r0, first + t0, r0 + cell["rows"] - 1, first + t1 - 1))
                except Exception:
                    pass
        for k, height in enumerate(self.heights):
            if height is None:
                continue
            want = height
            new_size = text_size_pt(size_text)
            if new_size and self.sizes.get(k):
                want = max(height * new_size / self.sizes[k],
                           (new_size * FIT_LINE + FIT_PAD_V_PT) / PT_PER_FT)
            try:
                section.SetRowHeight(top + k, want)
            except Exception:
                pass
        return len(self.chosen), skipped


def text_size_pt(size_text):
    try:
        size = float(size_text)
        return size if size > 0 else None
    except Exception:
        return None


def put_cell(section, r, c, item):
    if item["enum"] is not None:
        try:
            section.SetCellType(r, c, item["enum"])
        except Exception:
            pass
    if item["kind"] == u"Text":
        if item["text"]:
            section.SetCellText(r, c, item["text"])
    elif item["kind"] == u"CombinedParameter" and item["combined"]:
        section.SetCellCombinedParameters(r, c, item["combined"])
    elif item["param"] is not None:
        section.SetCellParamIdAndCategoryId(r, c, item["param"], item["cat"])


def style_cell(section, r, c, cell, size_text, sample):
    style = cell["style"]
    if style is None:
        return
    new_size = text_size_pt(size_text)
    if new_size:
        try:
            options = style.GetCellStyleOverrideOptions()
            # same unit as the target uses (points, or feet if tiny)
            style.TextSize = new_size / PT_PER_FT \
                if sample is not None and 0 < sample < 0.5 else new_size
            options.FontSize = True
            style.SetCellStyleOverrideOptions(options)
        except Exception:
            pass
    try:
        section.SetCellStyle(r, c, style)
    except Exception:
        pass


def run_rows():
    items = all_items()
    if not items:
        forms.alert(u"No panel schedule templates in this project.",
                    title=TITLE)
        return
    items.sort(key=lambda i: (not i.is_template,
                              u"switchboard" not in i.display.lower() and
                              u"mdb" not in i.display.lower(),
                              i.display.lower()))
    picked = forms.SelectFromList.show(
        items, name_attr="display", multiselect=False,
        title=u"1/4  SOURCE - the template with the rows to copy (MDB)",
        button_name=u"Next", width=760, height=600)
    if not picked:
        return
    source_item = picked[0] if isinstance(picked, list) else picked
    header = source_item.element.GetTableData().GetSectionData(
        DB.SectionType.Header)
    if header is None or header.NumberOfRows == 0:
        forms.alert(u"That template has no header rows.", title=TITLE)
        return
    choices = []
    for r in rows(header):
        texts = [describe(cell_content(header, r, c)) for c in cols(header)
                 if not is_child(header, r, c)]
        texts = [t for t in texts if t]
        if texts:
            choices.append(RowChoice(r, u"Row {}:   {}".format(
                r - header.FirstRowNumber + 1, u"  |  ".join(texts)[:150])))
    rows_picked = forms.SelectFromList.show(
        choices, name_attr="display", multiselect=True,
        title=u"2/4  Tick the rows to copy (e.g. the first two: Project "
              u"Name, Project Code)", button_name=u"Next",
        width=900, height=500)
    if not rows_picked:
        return
    if not isinstance(rows_picked, list):
        rows_picked = [rows_picked]
    targets = forms.SelectFromList.show(
        [i for i in items if i.element.Id != source_item.element.Id],
        name_attr="display", multiselect=True,
        title=u"3/4  TARGETS - templates to get these rows at the top "
              u"(DB, SMDB ...)", button_name=u"Next", width=760, height=600)
    if not targets:
        return
    if not isinstance(targets, list):
        targets = [targets]
    config = script.get_config()
    size_text = forms.ask_for_string(
        default=config.get_option("rows_text_size", ROWS_TEXT_SIZE),
        prompt=u"4/4  Text size for the new rows (blank = same as in the "
               u"source).\nShading, font, bold and borders are copied as "
               u"they are.", title=TITLE)
    if size_text is None:
        return
    size_text = size_text.strip()
    if size_text and text_size_pt(size_text) is None:
        forms.alert(u"'{}' is not a text size.".format(size_text),
                    title=TITLE)
        return
    config.rows_text_size = size_text
    OPTIONS["reapply"] = bool(forms.alert(
        u"Also re-apply the template to the schedules that use it, so they "
        u"get the new rows too?\n\n(Like Revit's template change - circuit "
        u"data stays, cell edits made in a schedule are lost.)",
        title=TITLE, yes=True, no=True))
    script.save_config()
    source = SourceRows(header, [x.row for x in rows_picked])
    source.signatures = [row_signature(header, r) for r in source.chosen]
    results, problems = [], []
    transaction = DB.Transaction(doc, u"Copy format: top rows from " +
                                 element_name(source_item.element))
    transaction.Start()
    try:
        for target in targets:
            try:
                data = get_table(target.element)
                added, skipped = source.place(data, size_text)
                if added is not None:
                    save_table(target.display, target.element, data,
                               problems)
                results.append((target.display,
                                u"already there" if added is None
                                else u"{} row(s) added".format(added),
                                skipped))
            except Exception as error:
                problems.append(u"{}: failed - {}".format(target.display,
                                                          error))
        regen = reapply_step(items, targets, problems)
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    report_saved(regen)
    output.print_md(u"## Copy Format - top rows - " + VERSION)
    output.print_md(u"Source: **{}**  \nRows: {}  \nText size: {}".format(
        source_item.display, u", ".join(x.display for x in rows_picked),
        size_text or u"as in the source"))
    output.print_table([[t, a, s] for t, a, s in results],
                       columns=[u"Target", u"Result",
                                u"Cells with no room (fewer columns)"])
    if problems:
        output.print_md(u"### Not done")
        for line in problems:
            output.print_md(u"- " + line)
    forms.alert(u"Top rows copied to {} template(s).\n\nSchedules made from "
                u"them keep their own copy - to update a schedule, pick "
                u"it as a target too, or reapply the template to it.\n\nOne "
                u"undo step (Ctrl+Z).".format(
                    len([r for r in results if r[1] != u"already there"])),
                title=TITLE)


class RowChoice(object):
    def __init__(self, row, display):
        self.row = row
        self.display = display


# =============================================================================
# Tidy text - one size / font / bold / alignment per kind of cell
# =============================================================================
# Cells are grouped by kind: section (header, circuit table, load summary,
# footer), heading row or value row, and label text / value / ':' . Every
# cell of a kind gets the font, text size, bold and horizontal alignment
# most cells of that kind already have, and middle vertical alignment - so
# e.g. all footer totals labels (TOTAL CONNECTED LOAD, DEMAND FACTOR ...)
# end up the same. Colours and borders are not changed. Title rows (big
# merged first row, INCOMING / OUTGOING) keep their own size.
MODE_TIDY = u"Tidy text  (same size / font / alignment for all labels of a " \
            u"kind - e.g. footer totals in different sizes)"


def tidy_kind(name, section, r, c, kind):
    klass = cell_class(section, r, c)
    if klass == u"blank":
        return None
    if klass == u"text":
        text = text_of(section, r, c)
        if is_title(name, section, r, c, kind, norm(text)):
            return None
        if not norm(text):
            klass = u"mark"                # ':' '-' and the like
    return (name, kind, klass)


def _mode(values):
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return max(counts, key=counts.get) if counts else None


def tidy_table(data):
    """-> number of cells changed"""
    kinds = {}
    for name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        for r in rows(section):
            row = row_kind(section, r)
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                key = tidy_kind(name, section, r, c, row)
                if key is None:
                    continue
                try:
                    style = section.GetTableCellStyle(r, c)
                except Exception:
                    continue
                kinds.setdefault(key, []).append((section, r, c, style))
    changed = 0
    for key, cells in kinds.items():
        if len(cells) < 2:
            continue
        font = _mode([s.FontName for _, _, _, s in cells])
        size = _mode([round(s.TextSize, 9) for _, _, _, s in cells])
        bold = _mode([bool(s.IsFontBold) for _, _, _, s in cells])
        align = _mode([u"{}".format(s.FontHorizontalAlignment)
                       for _, _, _, s in cells])
        for section, r, c, style in cells:
            same = style.FontName == font and \
                round(style.TextSize, 9) == size and \
                bool(style.IsFontBold) == bold and \
                u"{}".format(style.FontHorizontalAlignment) == align and \
                u"{}".format(style.FontVerticalAlignment) == u"Middle"
            if same:
                continue
            try:
                if not section.AllowOverrideCellStyle(r, c):
                    continue
            except Exception:
                pass
            try:
                options = style.GetCellStyleOverrideOptions()
                style.FontName = font
                style.TextSize = size
                style.IsFontBold = bold
                options.Font = options.FontSize = options.Bold = True
                try:
                    style.FontHorizontalAlignment = getattr(
                        DB.HorizontalAlignmentStyle, align)
                    options.HorizontalAlignment = True
                except Exception:
                    pass
                style.FontVerticalAlignment = DB.VerticalAlignmentStyle.Middle
                options.VerticalAlignment = True
                style.SetCellStyleOverrideOptions(options)
                section.SetCellStyle(r, c, style)
                changed += 1
            except Exception:
                pass
    return changed


def run_tidy():
    items = all_items()
    if not items:
        forms.alert(u"No panel schedule templates in this project.",
                    title=TITLE)
        return
    targets = forms.SelectFromList.show(
        items, name_attr="display", multiselect=True,
        title=u"Tidy text - tick the templates / schedules", button_name=
        u"Next", width=760, height=600)
    if not targets:
        return
    if not isinstance(targets, list):
        targets = [targets]
    config = script.get_config()
    switches = {
        CAPS_SWITCH: bool(config.get_option("capitals", True)),
        FIT_SWITCH: bool(config.get_option("fit_text", True)),
        ALSO_SCHEDULES: bool(config.get_option("also_schedules", True)),
        REAPPLY: bool(config.get_option("reapply", False))}
    result = forms.CommandSwitchWindow.show(
        [u"Tidy text"], switches=switches,
        message=u"Same font, size, bold and alignment for every cell of a "
                u"kind. Parameters and formulas are never changed:")
    if not result:
        return
    choice, values = result if isinstance(result, tuple) else (result,
                                                               switches)
    if not choice:
        return
    caps, fit = bool(values.get(CAPS_SWITCH)), bool(values.get(FIT_SWITCH))
    also = bool(values.get(ALSO_SCHEDULES))
    config.capitals, config.fit_text, config.also_schedules = caps, fit, also
    OPTIONS["reapply"] = config.reapply = bool(values.get(REAPPLY))
    script.save_config()
    tidied, fits, problems, caps_done = [], [], [], [0]
    transaction = DB.Transaction(doc, u"Copy format: tidy text")
    transaction.Start()
    try:
        for label, element in with_schedules(items, targets, also):
            data = get_table(element)
            try:
                tidied.append((label, tidy_table(data)))
            except Exception as error:
                problems.append(u"{}: failed - {}".format(label, error))
            if caps:
                caps_step(label, data, caps_done, problems)
            if fit:
                fit_step(label, element, data, fits, problems)
            save_table(label, element, data, problems)
        regen = reapply_step(items, targets, problems)
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    report_saved(regen)
    output.print_md(u"## Copy Format - tidy text - " + VERSION)
    output.print_table([[t, n] for t, n in tidied],
                       columns=[u"Table", u"Cells made the same"])
    if caps:
        output.print_md(u"Capitals: {} text(s)".format(caps_done[0]))
    print_fit(fits)
    if problems:
        output.print_md(u"### Not done")
        for line in problems:
            output.print_md(u"- " + line)
    forms.alert(u"{} cell(s) tidied in {} table(s).\n\nOne undo step "
                u"(Ctrl+Z). Details in the output window.".format(
                    sum(n for _, n in tidied), len(tidied)), title=TITLE)


# =============================================================================
# Fix lines - every cell gets its border lines (missing ones only by
# default), thick outline round the whole table. Merged cells get the lines
# on all the cells along their edges, so Revit draws them the full length.
# Nothing else changes (text, fills, formulas, widths).
# =============================================================================
MODE_LINES = u"Fix lines  (add missing cell border lines, thick outline)"
LINE_SIDES = ("Top", "Bottom", "Left", "Right")
LINES_AUTO = u"Auto"
LINES_LOCKED = [0]          # cells Revit does not let the script change
LINES_USED = [u"", u""]     # names of the inside / outline styles used
_PROJECT_LINE = []          # cache: most used border line in all templates


def project_common_line():
    """Most used cell border line style of all templates / schedules."""
    if _PROJECT_LINE:
        return _PROJECT_LINE[0]
    counts, looks = {}, {}
    views = list(DB.FilteredElementCollector(doc).OfClass(
        PanelScheduleTemplate)) + list(DB.FilteredElementCollector(doc)
                                       .OfClass(PanelScheduleView))
    for view in views:
        try:
            line = common_line(view.GetTableData())
        except Exception:
            line = None
        if line is not None:
            counts[id_value(line)] = counts.get(id_value(line), 0) + 1
            looks[id_value(line)] = line
    _PROJECT_LINE.append(looks[max(counts, key=counts.get)]
                         if counts else None)
    return _PROJECT_LINE[0]


# ---- learning Revit's own line setting + line report -----------------------
def make_id(value):
    try:
        from System import Int64
        return DB.ElementId(Int64(value))
    except Exception:
        return DB.ElementId(int(value))


_LEARNED = []               # cache: (id, kind, name, master) or None


def line_catalog():
    """line style name -> {'projection': id, 'cut': id, 'subcategory': id}
    (id values) - the three ids Revit could store for one line style."""
    out = {}
    try:
        lines = DB.Category.GetCategory(doc, DB.BuiltInCategory.OST_Lines)
        subs = [lines] + list(lines.SubCategories)
    except Exception:
        subs = []
    for sub in subs:
        ids = {}
        for kind, gtype in ((u"projection", DB.GraphicsStyleType.Projection),
                            (u"cut", DB.GraphicsStyleType.Cut)):
            try:
                ids[kind] = id_value(sub.GetGraphicsStyle(gtype).Id)
            except Exception:
                pass
        try:
            ids[u"subcategory"] = id_value(sub.Id)
        except Exception:
            pass
        out[sub.Name] = ids
    return out


def describe_line(value, catalog):
    """-> (name, kind) of a stored border id value"""
    for name, ids in catalog.items():
        for kind, v in ids.items():
            if v == value:
                return name, kind
    return u"unknown id {}".format(value), u"unknown"


def border_signatures(data):
    """{(id value, side override, master override): cell sides}"""
    counts = {}
    for name, section_type in present_sections(data):
        section = data.GetSectionData(section_type)
        for r in rows(section):
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                try:
                    style = section.GetTableCellStyle(r, c)
                    options = style.GetCellStyleOverrideOptions()
                except Exception:
                    continue
                try:
                    master = bool(options.BorderLineStyle)
                except Exception:
                    master = None
                for side in LINE_SIDES:
                    try:
                        value = id_value(getattr(
                            style, "Border{}LineStyle".format(side)))
                        flag = bool(getattr(
                            options, "Border{}LineStyle".format(side)))
                    except Exception:
                        continue
                    key = (value, flag, master)
                    counts[key] = counts.get(key, 0) + 1
    return counts


def written_by_script(key):
    """Signatures earlier versions of this script wrote (not Revit's)."""
    value, flag, master = key
    return flag and master is False


def learned_line():
    """Revit's own line setting, learned from the templates / schedules of
    this project: the most used valid border that Revit (not this script)
    wrote. -> (id value, kind, name, master) or None"""
    if _LEARNED:
        return _LEARNED[0]
    catalog = line_catalog()
    known = set(v for ids in catalog.values() for v in ids.values())
    counts = {}
    views = list(DB.FilteredElementCollector(doc).OfClass(
        PanelScheduleTemplate)) + list(DB.FilteredElementCollector(doc)
                                       .OfClass(PanelScheduleView))
    for view in views:
        try:
            signatures = border_signatures(view.GetTableData())
        except Exception:
            continue
        for key, n in signatures.items():
            value, flag, master = key
            if value is None or value == -1 or value not in known or \
                    written_by_script(key):
                continue
            name, kind = describe_line(value, catalog)
            if u"invisible" in norm(name) or u"hidden" in norm(name):
                continue
            if kind != u"subcategory":
                continue            # GraphicsStyle ids are never drawn
            # set by hand in Revit (override on) counts most
            weight = 3 if (flag and master) else (2 if flag else 1)
            k = (value, kind, name, bool(master))
            counts[k] = counts.get(k, 0) + n * weight
    _LEARNED.append(max(counts, key=counts.get) if counts else None)
    return _LEARNED[0]


def same_kind(value, kind, catalog):
    """The id of the same line style in the kind Revit uses."""
    if kind in (None, u"unknown"):
        return value
    name, _ = describe_line(value, catalog)
    return catalog.get(name, {}).get(kind, value)


def print_line_report(label, element, catalog=None):
    catalog = catalog or line_catalog()
    try:
        signatures = border_signatures(element.GetTableData())
    except Exception as error:
        output.print_md(u"Line report {}: {}".format(label, error))
        return
    rows_out = []
    for key, n in sorted(signatures.items(), key=lambda kv: -kv[1])[:10]:
        value, flag, master = key
        name, kind = (u"no line", u"-") if value in (None, -1) \
            else describe_line(value, catalog)
        rows_out.append([md_safe(name), kind, value,
                         u"yes" if flag else u"no",
                         {True: u"yes", False: u"no"}.get(master, u"?"), n])
    output.print_md(u"**Line report - {}**".format(label))
    output.print_table(rows_out, columns=[
        u"Line style", u"Stored as", u"Id", u"Side override",
        u"Master override", u"Cell sides"])


def print_line_overview(targets):
    """Report of the first target and of the line Revit uses elsewhere."""
    catalog = line_catalog()
    learned = learned_line()
    output.print_md(u"### Lines used")
    output.print_md(u"Learned from your templates (Revit's own setting): " + (
        u"**{}** stored as {} (id {}, master override {})".format(
            md_safe(learned[2]), learned[1], learned[0],
            u"on" if learned[3] else u"off") if learned else
        u"**none found** - set the borders of ONE cell by hand in Revit "
        u"(Edit Template > select a cell > Borders > Thin Lines on all "
        u"sides), then run Fix lines again: it copies that setting."))
    for item in targets[:1]:
        print_line_report(item.display, item.element, catalog)
    names = [n for n in catalog if any(w in norm(n) for w in
                                       (u"thin", u"wide", u"medium"))]
    output.print_table(
        [[md_safe(n), catalog[n].get(u"projection"), catalog[n].get(u"cut"),
          catalog[n].get(u"subcategory")] for n in sorted(names)],
        columns=[u"Line style", u"Projection id", u"Cut id",
                 u"Subcategory id"])


def pick_lines(data, thin_name=LINES_AUTO, heavy_name=LINES_AUTO):
    """(thin, heavy) line style ids: the chosen names, else Thin / Wide
    Lines by name, else any style called thin / wide / medium, else the
    line this table or the project already uses, else the plain Lines."""
    styles = line_styles()
    lower = dict((norm(k), v) for k, v in styles.items())

    def by_name(name):
        return styles.get(name) if name and name != LINES_AUTO else None

    def guess(names, words):
        found = next((styles[n] for n in names if n in styles), None)
        if found is None:
            found = next((v for k, v in sorted(lower.items())
                          if any(w in k for w in words) and
                          u"invisible" not in k), None)
        return found
    learned = learned_line()
    catalog = line_catalog()
    kind = learned[1] if learned else u"subcategory"

    def as_revit(element_id):
        """Same line style, stored the way Revit stores it here."""
        if element_id is None:
            return None
        value = same_kind(id_value(element_id), kind, catalog)
        return make_id(value) if value != id_value(element_id) \
            else element_id
    if (not thin_name or thin_name == LINES_AUTO) and learned:
        thin = make_id(learned[0])
        heavy = as_revit(by_name(heavy_name) or guess(
            JR_HEAVY_LINES, (u"wide", u"medium", u"thick"))) or thin
        return thin, heavy
    thin = as_revit(by_name(thin_name)) or as_revit(guess(
        JR_THIN_LINES, (u"thin",))) or \
        as_revit(common_line(data)) or as_revit(project_common_line()) or \
        lower.get(u"lines") or next((v for k, v in sorted(lower.items())
                                     if u"invisible" not in k and
                                     u"hidden" not in k), None)
    heavy = as_revit(by_name(heavy_name) or guess(
        JR_HEAVY_LINES, (u"wide", u"medium", u"thick"))) or thin
    return thin, heavy


def line_style_names():
    return sorted(k for k in line_styles()
                  if u"invisible" not in norm(k))


def line_names():
    """Stored border id value (projection / cut style or subcategory) ->
    line style name"""
    out = {}
    for name, ids in line_catalog().items():
        for value in ids.values():
            out[value] = name
    return out


def has_line(style, side, names):
    """The cell side shows a line: a valid, visible line style (set on the
    cell or the template's default line). A side override WITHOUT Revit's
    master border override (written by earlier versions) is not drawn -
    counted as missing so Fix lines repairs it."""
    try:
        options = style.GetCellStyleOverrideOptions()
        if getattr(options, "Border{}LineStyle".format(side)) and \
                not options.BorderLineStyle:
            return False
    except Exception:
        pass
    try:
        line = getattr(style, "Border{}LineStyle".format(side))
    except Exception:
        return False
    if line is None or line == DB.ElementId.InvalidElementId or \
            id_value(line) == -1:
        return False
    if id_value(line) in graphics_style_ids():
        return False                # stored the wrong way - not drawn
    return u"invisible" not in norm(names.get(id_value(line), u""))


def is_heavy(style, side, names):
    try:
        line = getattr(style, "Border{}LineStyle".format(side))
        return names.get(id_value(line), u"") in JR_HEAVY_LINES
    except Exception:
        return False


def present_sections(data):
    return [(n, t) for n, t in SECTIONS
            if data.GetSectionData(t) is not None and
            data.GetSectionData(t).NumberOfRows > 0]


def outer_sides(section, index, count, area):
    """Sides of a (merged) cell on the outline of the whole table."""
    top, left, bottom, right = area
    out = set()
    if left == section.FirstColumnNumber:
        out.add(u"Left")
    if right == section.LastColumnNumber:
        out.add(u"Right")
    if index == 0 and top == section.FirstRowNumber:
        out.add(u"Top")
    if index == count - 1 and bottom == section.LastRowNumber:
        out.add(u"Bottom")
    return out


def edge_cells(area):
    """(r, c, sides) of every cell along the edges of a merged area. The
    first (top-left) cell gets all four sides: Revit draws a merged cell's
    outline from it (the right / bottom line was missing otherwise)."""
    top, left, bottom, right = area
    for r in range(top, bottom + 1):
        for c in range(left, right + 1):
            if (r, c) == (top, left):
                yield r, c, list(LINE_SIDES)
                continue
            sides = []
            if r == top:
                sides.append(u"Top")
            if r == bottom:
                sides.append(u"Bottom")
            if c == left:
                sides.append(u"Left")
            if c == right:
                sides.append(u"Right")
            if sides:
                yield r, c, sides


def missing_lines(data, names=None):
    """Number of cell sides without a line (master cells only)."""
    names = names if names is not None else line_names()
    count = 0
    for name, section_type in present_sections(data):
        section = data.GetSectionData(section_type)
        for r in rows(section):
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                try:
                    style = section.GetTableCellStyle(r, c)
                except Exception:
                    continue
                count += sum(1 for side in LINE_SIDES
                             if not has_line(style, side, names))
    return count


def template_views(template):
    """Revit's own 'Edit Template' views of a template (live tables)."""
    out = []
    for view in DB.FilteredElementCollector(doc).OfClass(PanelScheduleView):
        try:
            if view.IsPanelScheduleTemplate() and \
                    id_value(view.GetTemplate()) == id_value(template.Id):
                out.append(view)
        except Exception:
            pass
    return out


def lines_verify(element, s, out, problems, label):
    """Read the saved table back. Lines Revit did not keep are written
    again straight into the template's live edit view (when Revit has one),
    then counted once more."""
    try:
        doc.Regenerate()
    except Exception:
        pass
    try:
        before = missing_lines(get_table(element) if not is_template(element)
                               else element.GetTableData())
    except Exception as error:
        problems.append(u"{}: could not read the lines back - {}".format(
            label, error))
        return
    out[u"lines after"] = before
    if not before or not is_template(element):
        return
    views = template_views(element)
    for view in views:
        try:
            lines_table(LiveTable(view), s.lines_missing_only,
                        s.lines_outline, s.lines_thin, s.lines_heavy)
        except Exception as error:
            problems.append(u"{}: live edit view - {}".format(label, error))
    try:
        doc.Regenerate()
        out[u"lines after"] = missing_lines(element.GetTableData())
    except Exception:
        pass
    if out[u"lines after"]:
        problems.append(
            u"{}: Revit did not keep {} of the lines in the template "
            u"(live edit view {}). Open the template once with Manage > "
            u"Panel Schedule Templates > Edit Template, close it, and run Fix "
            u"lines again.".format(label, out[u"lines after"],
                                   u"used" if views else u"not found"))


def lines_table(data, missing_only=True, outline=True,
                thin_name=LINES_AUTO, heavy_name=LINES_AUTO):
    """Add the border lines. -> number of cell sides set
    Only the Border*LineStyle values and their override flags are written;
    every other setting of the cell is read and saved back unchanged."""
    thin, heavy = pick_lines(data, thin_name, heavy_name)
    if thin is None:
        raise Exception(u"no line style found for cell borders - pick one "
                        u"under 'Inside lines' (styles in this project: {})"
                        .format(u", ".join(line_style_names()) or u"none"))
    names = line_names()
    catalog = line_catalog()
    LINES_USED[0] = u"{} [{}]".format(*describe_line(id_value(thin), catalog))
    LINES_USED[1] = u"{} [{}]".format(*describe_line(id_value(heavy),
                                                     catalog))
    present = present_sections(data)
    done = 0
    for index, (name, section_type) in enumerate(present):
        section = data.GetSectionData(section_type)
        for r0 in rows(section):
            for c0 in cols(section):
                if is_child(section, r0, c0):
                    continue
                area = merged_area(section, r0, c0)
                outer = outer_sides(section, index, len(present), area) \
                    if outline else set()
                for r, c, sides in edge_cells(area):
                    try:
                        if not section.AllowOverrideCellStyle(r, c):
                            if (r, c) == (r0, c0):
                                LINES_LOCKED[0] += 1
                            continue
                    except Exception:
                        pass
                    try:
                        style = section.GetTableCellStyle(r, c)
                        options = style.GetCellStyleOverrideOptions()
                    except Exception:
                        continue
                    changed = 0
                    for side in sides:
                        want = heavy if side in outer else thin
                        there = has_line(style, side, names)
                        if missing_only and there and not (
                                side in outer and
                                not is_heavy(style, side, names)):
                            continue           # keep the line that is there
                        if there and is_heavy(style, side, names) and \
                                side not in outer:
                            continue           # keep thick title lines
                        try:
                            setattr(style, "Border{}LineStyle".format(side),
                                    want)
                            setattr(options,
                                    "Border{}LineStyle".format(side), True)
                            changed += 1
                        except Exception:
                            pass
                    if not changed:
                        continue
                    border_override(options)
                    try:
                        style.SetCellStyleOverrideOptions(options)
                        section.SetCellStyle(r, c, style)
                        if (r, c) == (r0, c0):
                            done += changed
                    except Exception:
                        pass
    return done


# =============================================================================
# Shading - one fill colour for the marked areas, every other cell white
# -----------------------------------------------------------------------------
# Shaded (each can be switched off):
#   header      the whole Header section: title rows, panel info, INCOMING
#               table, OUTGOING title and the circuit column headings (and
#               heading rows of the circuit table, if a template has them)
#   totals      TCL / DF / MDL / ODF / TDL / TOTAL LOAD PER PHASE block and
#               the '* TCL SHALL INCLUDE ...' note row (Summary / Footer rows
#               above the LOAD CLASSIFICATION heading, or rows with those
#               labels)
#   load summary heading row (LOAD CLASSIFICATION | CONNECTED LOAD ...) -
#               off by default
# Everything else (circuit rows, load summary rows) white - the tan / brown
# input shading goes too. ONLY the cell fill changes: text, fonts, lines,
# formulas and sizes stay.
# =============================================================================
MODE_SHADE = u"Shading  (header + totals block in one colour, rest white)"
SHADE_PRESETS = [u"Light grey  #D9D9D9", u"Pale grey  #F2F2F2",
                 u"Pale blue (JR)  #EAF1FA", u"Pale amber  #FFF7DD",
                 u"Tan  #E4D5BC"]
SHADE_DEFAULT = SHADE_PRESETS[0]
SPARE_PRESETS = [u"Pale yellow  #FFF2CC", u"Pale grey  #F2F2F2",
                 u"Light grey  #D9D9D9", u"Pale blue  #EAF1FA",
                 u"Pale amber  #FFF7DD"]
SPARE_DEFAULT = SPARE_PRESETS[0]
SHADE_TOTAL_KEYS = (u"tcl", u"df", u"mdl", u"odf", u"tdl", u"perphase")


def parse_hex(text):
    """'Light grey  #D9D9D9' / 'd9d9d9' -> u'#D9D9D9', else None"""
    found = re.search(r"#?([0-9A-Fa-f]{6})\s*$", (text or u"").strip())
    return u"#" + found.group(1).upper() if found else None


def row_raw_texts(section, r):
    return [text_of(section, r, c) for c in cols(section)
            if not is_child(section, r, c) and
            cell_class(section, r, c) == u"text"]


def is_lc_heading(section, r):
    return any(u"loadclassification" in norm(t)
               for t in row_raw_texts(section, r))


def is_totals_row(section, r):
    for text in row_raw_texts(section, r):
        if text.strip().startswith(u"*") or \
                meaning(norm(text)) in SHADE_TOTAL_KEYS:
            return True
    return False


def shade_plan(name, section, s):
    """row -> 'shade' or 'rest' for one section"""
    plan = {}
    all_rows = list(rows(section))
    if name == "Header":
        for r in all_rows:
            plan[r] = u"shade" if s.shade_header else u"rest"
        return plan
    if name == "Body":
        for r in all_rows:
            plan[r] = u"shade" if (s.shade_header and
                                   row_kind(section, r) == u"heading") \
                else u"rest"
        return plan
    lc = next((r for r in all_rows if is_lc_heading(section, r)), None)
    for r in all_rows:
        if lc is not None and r == lc:
            plan[r] = u"shade" if s.shade_lc else u"rest"
        elif lc is not None and r < lc:
            plan[r] = u"shade" if s.shade_totals else u"rest"
        elif lc is None and is_totals_row(section, r):
            plan[r] = u"shade" if s.shade_totals else u"rest"
        else:
            plan[r] = u"rest"
    return plan


def values_snapshot(data, view=None):
    """Every cell's content - text, parameter, formula / combined parameter
    and, for a placed schedule, the value shown - to prove Shading changed
    no value."""
    out = {}
    for name, section_type in present_sections(data):
        section = data.GetSectionData(section_type)
        for r in rows(section):
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                item = cell_content(section, r, c)
                shown = u""
                if view is not None:
                    try:
                        shown = view.GetCellText(section_type, r, c) or u""
                    except Exception:
                        pass
                out[(name, r, c)] = (
                    item["kind"], item["text"],
                    id_value(item["param"]) if item["param"] else None,
                    id_value(item["cat"]) if item["cat"] else None, shown)
    return out


def values_changed(before, after):
    return sum(1 for key, value in before.items()
               if after.get(key) != value)


def set_fill(section, r, c, color):
    """Cell fill only. -> False when Revit locks the cell"""
    try:
        if not section.AllowOverrideCellStyle(r, c):
            return False
    except Exception:
        pass
    style = section.GetTableCellStyle(r, c)
    options = style.GetCellStyleOverrideOptions()
    style.BackgroundColor = color
    options.BackgroundColor = True
    style.SetCellStyleOverrideOptions(options)
    section.SetCellStyle(r, c, style)
    return True


def row_spare_kind(view, section, r):
    """'spare' / 'space' when the circuit row of a placed schedule is a
    spare or a space, else None."""
    for c in cols(section):
        try:
            if view.IsSpace(r, c):
                return u"space"
            if view.IsSpare(r, c):
                return u"spare"
        except Exception:
            pass
        try:
            circuit = view.GetCircuitByCell(r, c)
            if circuit is not None:
                kind = u"{}".format(circuit.CircuitType)
                if kind in (u"Spare", u"Space"):
                    return kind.lower()
                return None
        except Exception:
            pass
    return None


def shade_table(data, s):
    """-> {'shaded': n, 'white': n, 'spare': n, 'locked': n}"""
    fill = to_color(parse_hex(s.shade_color) or u"#D9D9D9")
    spare_fill = to_color(parse_hex(s.shade_spare_color) or u"#FFF2CC")
    white = to_color(JR_WHITE)
    view = getattr(data, "view", None)          # placed schedule (in place)
    spares = view is not None and (s.shade_spares or s.shade_spaces)
    counts = {u"shaded": 0, u"white": 0, u"spare": 0, u"locked": 0}
    for name, section_type in present_sections(data):
        section = data.GetSectionData(section_type)
        plan = shade_plan(name, section, s)
        for r in rows(section):
            if plan.get(r) == u"shade":
                color, key = fill, u"shaded"
            else:
                kind = row_spare_kind(view, section, r) \
                    if spares and name == "Body" else None
                if (kind == u"spare" and s.shade_spares) or \
                        (kind == u"space" and s.shade_spaces):
                    color, key = spare_fill, u"spare"
                elif s.shade_white_rest:
                    color, key = white, u"white"
                else:
                    continue
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                try:
                    ok = set_fill(section, r, c, color)
                except Exception:
                    ok = False
                counts[key if ok else u"locked"] += 1
    return counts


def run_shade_menu():
    """Step-by-step Shading (when the window cannot open)."""
    items = [i for i in all_items() if i.is_template]
    chosen = forms.SelectFromList.show(
        [i.display for i in items], multiselect=True, button_name=u"Next",
        title=u"Templates to shade")
    if not chosen:
        return
    color = forms.ask_for_string(
        default=script.get_config().get_option("shade_color", SHADE_DEFAULT),
        prompt=u"Fill colour for the header and totals block (#RRGGBB):",
        title=TITLE)
    if not parse_hex(color):
        return
    s = Settings()
    s.mode = u"shade"
    s.shade_color = color
    done = apply_settings(all_items(), [i for i in items
                                        if i.display in chosen], s)
    forms.alert(u"{} table(s) shaded. One undo step (Ctrl+Z).".format(done),
                title=TITLE)


# =============================================================================
# Units - number format of the load cells per board type
# -----------------------------------------------------------------------------
# Project units stay as they are (e.g. kW). Each ticked template / schedule
# gets its own number format on its load cells - "Format Unit" with "Use
# project settings" unticked, done for you:
#   MDB / SMDB boards           e.g. kW / kVA, 2 decimals
#   DB / LDB / PDB / EDB boards e.g. W / VA, no decimals
# Board type: from the template / panel name (MDB, SMDB, DB, LDB ...), else
# from the panels whose schedules use the template, else the template type
# (switchboard = MDB / SMDB, branch panel = DB). Shown in [ ] in the list.
# Load cells: parameters with power (W / kW) or apparent load (VA / kVA)
# values - True Load, Apparent Load, phase loads, TCL / TDL, your own kVA
# parameters ... Text, parameters, lines, colours and the values themselves
# stay; only how the number is shown changes (36 W <-> 0.036 kW).
# Combined-parameter cells always use the project units (Revit has no
# format for them) - the report lists them.
# =============================================================================
MODE_UNITS = u"Units  (kW / kVA for MDB / SMDB, W / VA for DB / LDB - " \
             u"number format only)"
UNIT_CHOICES = [  # key, label, (k prefix, decimals)
    (u"leave", u"Leave as is", None),
    (u"project", u"Project units (as Manage > Project Units)", None),
    (u"kw2", u"kW / kVA - 2 decimals  (12.35)", (True, 0.01)),
    (u"kw3", u"kW / kVA - 3 decimals  (0.036)", (True, 0.001)),
    (u"kw1", u"kW / kVA - 1 decimal  (12.3)", (True, 0.1)),
    (u"w0", u"W / VA - no decimals  (36)", (False, 1.0)),
]
UNIT_SYMBOLS = [(u"keep", u"As now"),
                (u"hide", u"None - the heading says kW / kVA"),
                (u"show", u"Show  (12.35 kW)")]
UNIT_DEFAULTS = {u"big": u"kw2", u"small": u"w0", u"other": u"leave"}
UNIT_KIND_TAGS = {u"big": u"MDB / SMDB", u"small": u"DB / LDB / PDB"}
UNIT_SPECS = {u"power": (u"ElectricalPower", u"Wattage"),
              u"apparent": (u"ApparentPower",)}
UNIT_IDS = {u"power": (u"Watts", u"Kilowatts", u"Megawatts"),
            u"apparent": (u"VoltAmperes", u"KilovoltAmperes",
                          u"MegavoltAmperes")}
UNIT_SYMBOL_TEXT = {(u"power", True): u"kW", (u"power", False): u"W",
                    (u"apparent", True): u"kVA", (u"apparent", False): u"VA"}
UNIT_BUILTINS = {   # when Revit does not tell a cell's data type
    u"power": (u"RBS_ELEC_TRUE_LOAD", u"RBS_ELEC_TRUE_LOAD_PHASEA",
               u"RBS_ELEC_TRUE_LOAD_PHASEB", u"RBS_ELEC_TRUE_LOAD_PHASEC"),
    u"apparent": (u"RBS_ELEC_APPARENT_LOAD", u"RBS_ELEC_APPARENT_LOAD_PHASEA",
                  u"RBS_ELEC_APPARENT_LOAD_PHASEB",
                  u"RBS_ELEC_APPARENT_LOAD_PHASEC",
                  u"RBS_ELEC_PANEL_TOTALLOAD_PARAM",
                  u"RBS_ELEC_PANEL_TOTALESTLOAD_PARAM",
                  u"RBS_ELEC_PANEL_BRANCH_CIRCUIT_APPARENT_LOAD_PHASEA",
                  u"RBS_ELEC_PANEL_BRANCH_CIRCUIT_APPARENT_LOAD_PHASEB",
                  u"RBS_ELEC_PANEL_BRANCH_CIRCUIT_APPARENT_LOAD_PHASEC")}
UNIT_BIG_RE = re.compile(r"(^|[^A-Z])[A-Z]{0,2}M(DB|SB|CC)")
_UNIT_KINDS = {}            # cache: element id -> (kind, how)
_TEMPLATE_USERS = {}        # cache: template id -> [schedule views]


def unit_choice(key):
    for choice in UNIT_CHOICES:
        if choice[0] == key:
            return choice
    return UNIT_CHOICES[0]


def type_key(type_id):
    """ForgeTypeId -> 'autodesk.spec.aec.electrical:apparentpower' (no
    version), '' when empty."""
    try:
        text = type_id.TypeId or u""
    except Exception:
        return u""
    return re.sub(r"-[0-9.]+$", u"", text).lower()


def _keys(names, holder):
    out = set()
    for name in names:
        value = getattr(holder, name, None)
        if value is not None:
            out.add(type_key(value))
    out.discard(u"")
    return out


def family_of(type_id, table, holder):
    key = type_key(type_id) if type_id is not None else u""
    if not key:
        return None
    for family, names in table.items():
        if key in _keys(names, holder):
            return family
    return None


def builtin_family(param_value):
    for family, names in UNIT_BUILTINS.items():
        for name in names:
            bip = getattr(DB.BuiltInParameter, name, None)
            if bip is None:
                continue
            try:
                number = int(bip)
            except Exception:
                try:
                    number = int(bip.value__)
                except Exception:
                    continue
            if number == param_value:
                return family
    return None


def unit_family(section, r, c):
    """'power' (W / kW), 'apparent' (VA / kVA), 'combined' (a combined
    parameter - always project units) or None for any other cell."""
    kind = cell_type(section, r, c)
    if kind == u"CombinedParameter":
        return u"combined"
    if kind not in (u"Parameter", u"Inherited"):
        return None
    try:
        family = family_of(section.GetCellSpec(r, c), UNIT_SPECS,
                           DB.SpecTypeId)
        if family:
            return family
    except Exception:
        pass
    pid = param_key(section, r, c)
    if pid is None:
        return None
    try:
        definition = doc.GetElement(section.GetCellParamId(r, c))
        family = family_of(definition.GetDefinition().GetDataType(),
                           UNIT_SPECS, DB.SpecTypeId)
        if family:
            return family
    except Exception:
        pass
    family = builtin_family(pid)
    if family:
        return family
    try:
        options = section.GetCellFormatOptions(r, c, doc)
        if not options.UseDefault:
            return family_of(options.GetUnitTypeId(), UNIT_IDS,
                             DB.UnitTypeId)
    except Exception:
        pass
    return None


def unit_spec(family):
    return getattr(DB.SpecTypeId, UNIT_SPECS[family][0])


def unit_id(family, kilo):
    return getattr(DB.UnitTypeId, UNIT_IDS[family][1 if kilo else 0])


def shows_symbol(options, family):
    """Does the cell show a unit symbol now (its own or the project's)?"""
    try:
        if options.UseDefault:
            options = doc.GetUnits().GetFormatOptions(unit_spec(family))
        symbol = options.GetSymbolTypeId()
        return symbol is not None and not symbol.Empty()
    except Exception:
        return False


def pick_symbol(options, wanted):
    """The symbol whose label is wanted ('kW'), else the first one."""
    first = None
    try:
        symbols = list(options.GetValidSymbols())
    except Exception:
        return None
    for symbol in symbols:
        try:
            if symbol is None or symbol.Empty():
                continue
        except Exception:
            continue
        try:
            label = DB.LabelUtils.GetLabelForSymbol(symbol)
        except Exception:
            label = u""
        if norm(label) == norm(wanted):
            return symbol
        if first is None:
            first = symbol
    return first


def unit_matches(options, family, key):
    """Is the cell already shown as the choice asks?"""
    choice = unit_choice(key)
    try:
        if key == u"project":
            return bool(options.UseDefault)
        if options.UseDefault or choice[2] is None:
            return False
        kilo, accuracy = choice[2]
        return type_key(options.GetUnitTypeId()) == \
            type_key(unit_id(family, kilo)) and \
            abs(options.Accuracy - accuracy) < 1e-9
    except Exception:
        return False


def set_unit(section, r, c, family, key, symbol_mode):
    """-> 'changed', 'same' or 'locked'"""
    try:
        if not section.IsCellFormattable(r, c):
            return u"locked"
    except Exception:
        pass
    options = section.GetCellFormatOptions(r, c, doc)
    had_symbol = shows_symbol(options, family)
    if key == u"project":
        if options.UseDefault:
            return u"same"
        options = DB.FormatOptions()
        options.UseDefault = True
        section.SetCellFormatOptions(r, c, options)
        return u"changed"
    kilo, accuracy = unit_choice(key)[2]
    show = had_symbol if symbol_mode == u"keep" else symbol_mode == u"show"
    if unit_matches(options, family, key) and show == had_symbol:
        return u"same"
    options.UseDefault = False
    options.SetUnitTypeId(unit_id(family, kilo))
    try:
        options.Accuracy = accuracy
    except Exception:
        pass
    symbol = pick_symbol(options, UNIT_SYMBOL_TEXT[(family, kilo)]) \
        if show else None
    try:
        options.SetSymbolTypeId(symbol if symbol is not None
                                else DB.ForgeTypeId())
    except Exception:
        pass
    section.SetCellFormatOptions(r, c, options)
    return u"changed"


def load_cells(data):
    """(section, r, c, family) of every load cell in the table"""
    out = []
    for name, section_type in present_sections(data):
        section = data.GetSectionData(section_type)
        for r in rows(section):
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                family = unit_family(section, r, c)
                if family:
                    out.append((section, r, c, family))
    return out


def units_table(data, s, kind):
    """-> {'kind', 'choice', 'changed', 'same', 'locked', 'failed',
    'combined'}"""
    key = units_key(s, kind)
    counts = {u"kind": kind, u"choice": key, u"changed": 0, u"same": 0,
              u"locked": 0, u"failed": 0, u"combined": 0}
    if key == u"leave":
        return counts
    for section, r, c, family in load_cells(data):
        if family == u"combined":
            counts[u"combined"] += 1
            continue
        try:
            result = set_unit(section, r, c, family, key, s.units_symbol)
        except Exception:
            result = u"failed"
        counts[result] += 1
    return counts


def units_check(data, key):
    """-> (cells shown as asked, load cells) - read back after saving"""
    ok = total = 0
    for section, r, c, family in load_cells(data):
        if family == u"combined":
            continue
        total += 1
        try:
            if unit_matches(section.GetCellFormatOptions(r, c, doc),
                            family, key):
                ok += 1
        except Exception:
            pass
    return ok, total


def units_key(s, kind):
    if kind == u"big":
        return s.units_big
    if kind == u"small":
        return s.units_small
    return s.units_other


def board_size(name):
    """'big' (MDB / SMDB / ESMDB / MSB / MCC ...), 'small' (DB / LDB / PDB /
    EDB ...) or None, from a template / panel / schedule name."""
    if not isinstance(name, basestring_types) or not name:
        return None
    upper = name.upper()
    if UNIT_BIG_RE.search(upper) or u"SWITCHBOARD" in upper or \
            u"MAIN DISTRIBUTION" in upper or u"SUBMAIN" in upper or \
            u"SUB MAIN" in upper or u"SUB-MAIN" in upper:
        return u"big"
    if els_kind(name):
        return u"small"
    if re.search(r"(^|[^A-Z])(LIGHTING|BRANCH)", upper):
        return u"small"
    return None


def schedule_size(view):
    names = [els_panel_name(els_panel(view)), element_name(view)]
    for name in names:
        kind = board_size(name)
        if kind:
            return kind
    return None


def template_users(template):
    """Placed schedules made from the template."""
    if not _TEMPLATE_USERS:
        _TEMPLATE_USERS[None] = []
        for view in DB.FilteredElementCollector(doc).OfClass(
                PanelScheduleView):
            try:
                if view.IsPanelScheduleTemplate():
                    continue
                key = id_value(view.GetTemplate())
            except Exception:
                continue
            _TEMPLATE_USERS.setdefault(key, []).append(view)
    return _TEMPLATE_USERS.get(id_value(template.Id), [])


def _units_kind(element):
    """-> (kind 'big' / 'small' / None, how 'name' / 'schedules' / 'mixed' /
    'type' / '')"""
    if not is_template(element):
        kind = schedule_size(element)
        if not kind:
            try:
                kind = board_size(element_name(
                    doc.GetElement(element.GetTemplate())))
            except Exception:
                kind = None
        return kind, u"name" if kind else u""
    kind = board_size(element_name(element))
    if kind:
        return kind, u"name"
    votes = {}
    for view in template_users(element):
        size = schedule_size(view)
        if size:
            votes[size] = votes.get(size, 0) + 1
    if votes:
        return max(votes, key=votes.get), \
            u"mixed" if len(votes) > 1 else u"schedules"
    try:
        kind = u"{}".format(element.GetPanelScheduleType())
    except Exception:
        kind = u""
    if u"Switchboard" in kind:
        return u"big", u"type"
    if u"Branch" in kind:
        return u"small", u"type"
    return None, u""


def units_kind(element):
    key = id_value(element.Id)
    if key not in _UNIT_KINDS:
        try:
            _UNIT_KINDS[key] = _units_kind(element)
        except Exception:
            _UNIT_KINDS[key] = (None, u"")
    return _UNIT_KINDS[key]


def units_tag(element):
    kind, how = units_kind(element)
    tag = UNIT_KIND_TAGS.get(kind, u"board type unknown")
    if how == u"type":
        tag += u" - by template type"
    elif how == u"mixed":
        tag += u" - used by MDB and DB boards"
    return tag


def units_reset():
    _UNIT_KINDS.clear()
    _TEMPLATE_USERS.clear()


def units_summary(out):
    units = out[u"units"]
    choice = unit_choice(units[u"choice"])
    kind = UNIT_KIND_TAGS.get(units[u"kind"], u"board type unknown")
    if units[u"choice"] == u"leave":
        return u"units: {} - left as is".format(kind)
    text = u"units: {} -> {}; {} load cells set{}{}".format(
        kind, choice[1].split(u"  (")[0], units[u"changed"],
        u", {} already so".format(units[u"same"]) if units[u"same"] else u"",
        u", {} locked by Revit".format(units[u"locked"])
        if units[u"locked"] else u"")
    if units.get(u"failed"):
        text += u", {} not possible (other data type)".format(
            units[u"failed"])
    if units[u"combined"]:
        text += u", {} combined-parameter cells keep the project units" \
            .format(units[u"combined"])
    after = out.get(u"units after")
    if after is not None:
        text += u"; {} of {} shown as asked after saving".format(*after)
    return text


def units_verify(element, out, problems, label):
    """Read the saved table back: are the load cells formatted as asked?"""
    units = out.get(u"units") or {}
    if units.get(u"choice", u"leave") == u"leave":
        return
    try:
        doc.Regenerate()
    except Exception:
        pass
    try:
        data = element.GetTableData() if is_template(element) \
            else get_table(element)
        out[u"units after"] = units_check(data, units[u"choice"])
    except Exception as error:
        problems.append(u"{}: units not checked - {}".format(label, error))
        return
    ok, total = out[u"units after"]
    if ok < total and not is_template(element):
        problems.append(u"{}: {} of {} load cells did not take the format in "
                        u"the placed schedule - run Units on its template "
                        u"with 'Re-apply the template' ticked".format(
                            label, total - ok, total))


def run_units_menu():
    """Step-by-step Units (when the window cannot open)."""
    units_reset()
    items = all_items()
    labels = [(u"{}   [{}]".format(i.display, units_tag(i.element)), i)
              for i in items if i.is_template]
    chosen = forms.SelectFromList.show(
        [l for l, _ in labels], multiselect=True, button_name=u"Next",
        title=u"Templates - number format of load cells")
    if not chosen:
        return
    s = Settings()
    s.mode = u"units"
    s.also = True
    names = [c[1] for c in UNIT_CHOICES]
    for attr, title in ((u"units_big", u"MDB / SMDB boards"),
                        (u"units_small", u"DB / LDB / PDB / EDB boards")):
        picked = forms.SelectFromList.show(
            names, multiselect=False, button_name=u"Next", title=title)
        if not picked:
            return
        setattr(s, attr, next(c[0] for c in UNIT_CHOICES if c[1] == picked))
    done = apply_settings(items, [i for l, i in labels if l in chosen], s)
    forms.alert(u"{} table(s) done. One undo step (Ctrl+Z). Project units "
                u"are not changed.".format(done), title=TITLE)


# =============================================================================
# Column parameters - new shared parameters for template columns
# -----------------------------------------------------------------------------
# Makes shared parameters with the SAME settings as one you already use
# (default JAC_EL_LS_CableType): data type, instance / type, "group
# parameter under", categories, values aligned / vary per group - and links
# the body cells of the template columns whose heading contains the words
# (e.g. BREAKER RATING -> JAC_EL_LS_BreakerRating, NO OF RUNS ->
# JAC_EL_LS_NoOfRuns, NO OF CORES -> JAC_EL_LS_NoOfCores, PHASE CABLE SIZE
# -> JAC_EL_LS_PhaseCableSize, ECC CABLE SIZE -> JAC_EL_LS_ECCCableSize).
# A column matches when its heading has every word. Columns not listed
# (FAULT DUTY, ELCB REQ. and all others) are not touched.
# The Column Parameters button (run_params_only) shows every column of the
# templates in a window with a preview; you pick each column's parameter.
#   1. what each matching column SHOWS now in every placed schedule is noted
#      per circuit (e.g. 65kA)
#   2. the parameter is created (in the shared parameter file group of the
#      model parameter, else group 'JR Tools'; a read-only file -> the JR
#      Tools file %APPDATA%\JR Tools\JR_Tools_Shared_Parameters.txt) and
#      bound like the model (+ Electrical Circuits, which the column needs)
#   3. the template column cells are linked to it
#   4. the template is re-applied to its schedules (optional)
#   5. the noted texts go into the new parameter - empty ones only, so
#      nothing is lost
# One undo step (the shared parameter file keeps the new definitions).
# =============================================================================
MODE_PARAMS = u"Column parameters  (shared parameters like " \
              u"JAC_EL_LS_CableType for breaker rating, runs, cores, cable " \
              u"size ... columns)"
PARAMS_MODEL = u"JAC_EL_LS_CableType"
PARAMS_ROWS = 5
PARAMS_DEFAULTS = [(u"BREAKER RATING", u"JAC_EL_LS_BreakerRating"),
                   (u"NO OF RUNS", u"JAC_EL_LS_NoOfRuns"),
                   (u"NO OF CORES", u"JAC_EL_LS_NoOfCores"),
                   (u"PHASE CABLE SIZE", u"JAC_EL_LS_PhaseCableSize"),
                   (u"ECC CABLE SIZE", u"JAC_EL_LS_ECCCableSize")]
PARAMS_CONFIG = "params_columns_v49"   # saved column list (v49 defaults)
PARAMS_BAD_CHARS = u"\\:{}[]|;<>?`~"
PARAMS_CATEGORIES = ((u"OST_ElectricalCircuit", u"Electrical Circuits"),
                     (u"OST_ElectricalEquipment", u"Electrical Equipment"))


# Which of PARAMS_CATEGORIES new / existing parameters get - all by default;
# the Cable Data window can untick Electrical Circuits or Equipment.
PARAMS_TARGETS = [name for name, _ in PARAMS_CATEGORIES]


def params_categories():
    """Electrical Circuits + Electrical Equipment (category objects) -
    those in PARAMS_TARGETS"""
    out = []
    for name, _ in PARAMS_CATEGORIES:
        if name not in PARAMS_TARGETS:
            continue
        try:
            category = doc.Settings.Categories.get_Item(
                getattr(DB.BuiltInCategory, name))
            if category is not None:
                out.append(category)
        except Exception:
            pass
    return out


def params_specs(s):
    """[(heading words, parameter name)] that are filled in"""
    return [(w.strip(), n.strip()) for w, n in s.params_specs
            if w and n and w.strip() and n.strip()]


def params_specs_text(specs):
    return u";".join(u"{}={}".format(w, n) for w, n in specs)


def params_specs_parse(text):
    out = []
    for part in (text or u"").split(u";"):
        if u"=" in part:
            words, name = part.split(u"=", 1)
            out.append((words.strip(), name.strip()))
    return out


def project_param_names():
    names = []
    iterator = doc.ParameterBindings.ForwardIterator()
    iterator.Reset()
    while iterator.MoveNext():
        try:
            names.append(iterator.Key.Name)
        except Exception:
            pass
    prefix = PARAMS_MODEL.rsplit(u"_", 1)[0].lower()
    return sorted(set(names), key=lambda n: (
        n != PARAMS_MODEL, not n.lower().startswith(prefix), n.lower()))


def shared_guid(definition):
    """GUID of a shared project parameter, else None"""
    try:
        element = doc.GetElement(definition.Id)
        return element.GuidValue
    except Exception:
        return None


def def_spec(definition):
    try:
        return definition.GetDataType()
    except Exception:
        return DB.SpecTypeId.String.Text


def def_group(definition):
    for getter in (u"GetGroupTypeId", u"ParameterGroup"):
        try:
            value = getattr(definition, getter)
            return value() if callable(value) else value
        except Exception:
            pass
    return None


def def_text(definition, binding):
    """'Text, Instance, Electrical Engineering, Electrical Circuits +
    Electrical Equipment'"""
    parts = []
    try:
        parts.append(DB.LabelUtils.GetLabelForSpec(def_spec(definition)))
    except Exception:
        pass
    parts.append(u"Instance" if isinstance(binding, DB.InstanceBinding)
                 else u"Type")
    group = def_group(definition)
    for label in (u"GetLabelForGroup", u"GetLabelFor"):
        try:
            parts.append(getattr(DB.LabelUtils, label)(group))
            break
        except Exception:
            pass
    try:
        cats = sorted(c.Name for c in binding.Categories)
        parts.append(u" + ".join(cats))
    except Exception:
        pass
    if shared_guid(definition) is not None:
        parts.append(u"shared")
    return u", ".join(parts)


def insert_binding(definition, binding, group, again=False):
    bindings = doc.ParameterBindings
    method = bindings.ReInsert if again else bindings.Insert
    if group is not None:
        try:
            if method(definition, binding, group):
                return True
        except Exception:
            pass
    try:
        return bool(method(definition, binding))
    except Exception:
        return False


def jr_shared_file():
    import io
    import os
    folder = os.path.join(os.environ.get("APPDATA") or
                          os.path.expanduser(u"~"), u"JR Tools")
    if not os.path.isdir(folder):
        os.makedirs(folder)
    path = os.path.join(folder, ELS_SHARED_FILE)
    if not os.path.isfile(path):
        with io.open(path, "w", encoding="utf-16") as f:
            f.write(u"")
    return path


def scan_shared(opened, name, model_guid):
    """-> (definition called name, its group, group holding the model)"""
    found = found_group = model_group = None
    for group in opened.Groups:
        for definition in group.Definitions:
            if found is None and definition.Name == name:
                found, found_group = definition, group
            try:
                if model_guid is not None and definition.GUID == model_guid:
                    model_group = group
            except Exception:
                pass
    return found, found_group, model_group


def new_definition(group, name, spec):
    try:
        options = DB.ExternalDefinitionCreationOptions(name, spec)
    except Exception:
        options = DB.ExternalDefinitionCreationOptions(
            name, DB.SpecTypeId.String.Text)
    try:
        options.Visible = True
    except Exception:
        pass
    return group.Definitions.Create(options)


def shared_definition_like(name, spec, model_guid, group_name=None):
    """External definition called name: found in / added to Revit's shared
    parameter file (the model's group), else the JR Tools file.
    -> (definition, file, group name, 'found in' / 'added to')"""
    import os
    app = doc.Application
    original = app.SharedParametersFilename or u""
    try:
        if original and os.path.isfile(original):
            try:
                opened = app.OpenSharedParameterFile()
            except Exception:
                opened = None
            if opened is not None:
                found, group, model_group = scan_shared(opened, name,
                                                        model_guid)
                if found is not None:
                    return found, original, group.Name, u"found in"
                try:
                    wanted = group_name or ELS_SHARED_GROUP
                    group = model_group or \
                        opened.Groups.get_Item(wanted) or \
                        opened.Groups.Create(wanted)
                    return new_definition(group, name, spec), original, \
                        group.Name, u"added to"
                except Exception:
                    pass          # read-only file - use the JR Tools file
        path = jr_shared_file()
        app.SharedParametersFilename = path
        opened = app.OpenSharedParameterFile()
        found, group, _ = scan_shared(opened, name, model_guid)
        if found is not None:
            return found, path, group.Name, u"found in"
        wanted = group_name or ELS_SHARED_GROUP
        group = opened.Groups.get_Item(wanted) or \
            opened.Groups.Create(wanted)
        return new_definition(group, name, spec), path, group.Name, \
            u"added to"
    finally:
        try:
            app.SharedParametersFilename = original
        except Exception:
            pass


def ensure_param_like(model_name, name):
    """name as a project parameter with the model's settings.
    -> (definition or None, message)"""
    model, model_binding = els_binding(model_name)
    if model is None:
        return None, u"'{}' (the parameter to copy) is not in the " \
            u"project".format(model_name)
    categories = doc.Application.Create.NewCategorySet()
    for category in model_binding.Categories:
        categories.Insert(category)
    notes = []
    for category in params_categories():
        if not categories.Contains(category):
            categories.Insert(category)
            notes.append(u"{} added".format(category.Name))
    if not isinstance(model_binding, DB.InstanceBinding):
        notes.append(u"made an instance parameter - circuit columns need "
                     u"one")
    definition, binding = els_binding(name)
    if definition is not None:
        missing = [c for c in categories
                   if not binding.Categories.Contains(c)]
        if not missing:
            return definition, u"already in the project"
        if isinstance(binding, DB.TypeBinding):
            return definition, u"already in the project as a TYPE " \
                u"parameter - categories not changed"
        for category in missing:
            binding.Categories.Insert(category)
        if insert_binding(definition, binding, def_group(definition),
                          again=True):
            return definition, u"already in the project - {} added".format(
                u", ".join(c.Name for c in missing))
        return definition, u"already in the project - could not add " \
            u"{}".format(u", ".join(c.Name for c in missing))
    external, path, group_name, how = shared_definition_like(
        name, def_spec(model), shared_guid(model))
    binding = doc.Application.Create.NewInstanceBinding(categories)
    if not insert_binding(external, binding, def_group(model)):
        return None, u"Revit did not add '{}' to the project".format(name)
    definition, binding = els_binding(name)
    try:
        if model.VariesAcrossGroups:
            definition.SetAllowVaryBetweenGroups(doc, True)
    except Exception:
        pass
    message = u"new shared parameter like {} ({}) - {} {}, group '{}'" \
        .format(model_name, def_text(definition, binding), how, path,
                group_name)
    return definition, message + (u"; " + u"; ".join(notes) if notes
                                  else u"")


def params_known_names(model_name):
    """Names with the model's prefix (JAC_EL_LS_...) in the project and in
    Revit's shared parameter file - to reuse existing ones."""
    import os
    prefix = model_name.rsplit(u"_", 1)[0] + u"_" if u"_" in model_name \
        else model_name
    names = set(n for n in project_param_names() if n.startswith(prefix))
    try:
        path = doc.Application.SharedParametersFilename or u""
        if path and os.path.isfile(path):
            opened = doc.Application.OpenSharedParameterFile()
            for group in opened.Groups:
                for definition in group.Definitions:
                    if definition.Name.startswith(prefix):
                        names.add(definition.Name)
    except Exception:
        pass
    names.discard(model_name)
    return sorted(names)


def heading_rows(data):
    """(section name, section, row) of the column heading rows right above
    the circuit rows: the Header's last text-only rows - up to a title row
    (OUTGOING ...) or a row with values (the INCOMING table) - and the
    text-only Body rows."""
    out = []
    header = data.GetSectionData(DB.SectionType.Header)
    if header is not None and header.NumberOfRows:
        for r in reversed(list(rows(header))):
            kind = row_kind(header, r)
            if kind == u"empty":
                continue
            if kind != u"heading" or title_row(header, r):
                break
            out.insert(0, (u"Header", header, r))
    body = data.GetSectionData(DB.SectionType.Body)
    if body is not None and body.NumberOfRows:
        for r in rows(body):
            if row_kind(body, r) == u"heading":
                out.append((u"Body", body, r))
    return out


def column_headings(data):
    """body column -> [(key, text)] of its headings, top to bottom (group
    heading first, e.g. PHASE CABLE then SIZE (mm2))."""
    body = data.GetSectionData(DB.SectionType.Body)
    if body is None or body.NumberOfRows == 0:
        return {}
    body_x = column_x_ranges(body)
    out = {}
    for name, section, r in heading_rows(data):
        x_ranges = column_x_ranges(section)
        for c in cols(section):
            if is_child(section, r, c):
                continue
            text = text_of(section, r, c).strip()
            key = norm(text)
            if not key:
                continue
            _, left, _, right = merged_area(section, r, c)
            if name == u"Body":
                columns = range(left, right + 1)
            else:
                x0, x1 = x_ranges[left][0], x_ranges[right][1]
                columns = [bc for bc, (b0, b1) in body_x.items()
                           if x0 < (b0 + b1) / 2.0 < x1]
            for bc in columns:
                found = out.setdefault(bc, [])
                if key not in [k for k, _ in found]:
                    found.append((key, text))
    for bc, key in body_headings(data).items():      # lowest text too
        found = out.setdefault(bc, [])
        if key not in [k for k, _ in found]:
            found.append((key, key))
    return out


def params_columns(data, words):
    """Body columns whose heading has every word (letters / digits): one
    heading cell first, else the column's headings together (PHASE CABLE +
    SIZE (mm2))."""
    keys = [norm(w) for w in re.split(r"\s+", words or u"") if norm(w)]
    if not keys:
        return []
    headings = column_headings(data)
    single = sorted(c for c, found in headings.items()
                    if any(all(k in key for k in keys) for key, _ in found))
    if single:
        return single
    return sorted(c for c, found in headings.items()
                  if all(k in u"".join(key for key, _ in found)
                         for k in keys))


def params_heading_text(data):
    """'C2: BREAKER RATING (A) | C3: FAULT DUTY KA ...' - for the report"""
    headings = column_headings(data)
    if not headings:
        return u"no column headings found above the circuit rows"
    return u" | ".join(u"C{}: {}".format(c, u" / ".join(
        text.replace(u"\n", u" ") for _, text in found))
        for c, found in sorted(headings.items()))


def params_print_headings(items):
    output.print_md(u"### Column headings found in the templates")
    output.print_table(
        [[item.display, md_safe(params_heading_text(
            item.element.GetTableData()))] for item in items[:80]],
        columns=[u"Template", u"Headings above the circuit columns"])


def params_link(data, words, pid):
    """Link the body cells of the matching columns to pid.
    -> {'columns', 'linked', 'already', 'refused'}"""
    out = {u"columns": 0, u"linked": 0, u"already": 0, u"refused": 0}
    body = data.GetSectionData(DB.SectionType.Body)
    if body is None or body.NumberOfRows == 0:
        return out
    columns = params_columns(data, words)
    out[u"columns"] = len(columns)
    category = DB.ElementId(DB.BuiltInCategory.OST_ElectricalCircuit)
    for c in columns:
        for r in rows(body):
            if is_child(body, r, c) or row_kind(body, r) == u"heading":
                continue
            if param_key(body, r, c) == id_value(pid):
                out[u"already"] += 1
                continue
            try:
                acceptable = body.IsAcceptableParamIdAndCategoryId(
                    r, pid, category)
            except Exception:
                acceptable = True
            if not acceptable:
                out[u"refused"] += 1
                continue
            try:
                body.SetCellParamIdAndCategoryId(r, c, pid, category)
                out[u"linked"] += 1
            except Exception:
                try:
                    body.SetCellType(r, c, DB.CellType.Parameter)
                    body.SetCellParamIdAndCategoryId(r, c, pid, category)
                    out[u"linked"] += 1
                except Exception:
                    out[u"refused"] += 1
    return out


# ---- <Name> cells of the circuit rows -> parameters on Electrical Circuits --
# Cells written as <JCB_LS_P1-Name>, <JCB_LS_P1-Count> ... (text that names
# a parameter, e.g. from an Excel layout), and parameter cells of project
# parameters that are not on Electrical Circuits. Each name: an existing
# project parameter gets Electrical Circuits + Electrical Equipment added
# to its categories where missing (its data type and other settings stay);
# a built-in one (e.g. <Number of Elements>) is used as it is; a missing
# one is made like the model parameter (e.g. JAC_EL_LS_CableType - Text,
# Electrical Circuits + Equipment). Then the cells are linked to it.
# Parameter cells that already work (on Electrical Circuits) are left.
# The Circuit Parameters button (run_cell_params) does just this.
PLACEHOLDER_RX = re.compile(u"^\\s*<\\s*([^<>{}\\[\\]|;:?`~\\\\\\n]+?)\\s*>\\s*$")
_BUILTIN_LABELS = {}


def circuit_param_cells(data):
    """Circuit-table cells that stand for a parameter: text <Name> or a
    parameter cell of a project parameter.
    -> [(r, c, name, param id or None, category id or None)]"""
    out = []
    body = data.GetSectionData(DB.SectionType.Body)
    if body is None or body.NumberOfRows == 0:
        return out
    for r in rows(body):
        for c in cols(body):
            if is_child(body, r, c):
                continue
            kind = cell_type(body, r, c)
            if kind == u"Text":
                match = PLACEHOLDER_RX.match(text_of(body, r, c))
                if match and match.group(1).strip():
                    out.append((r, c, match.group(1).strip(), None, None))
            elif kind == u"Parameter":
                try:
                    pid = body.GetCellParamId(r, c)
                    cid = body.GetCellCategoryId(r, c)
                except Exception:
                    continue
                if pid is None or pid == DB.ElementId.InvalidElementId or \
                        id_value(pid) < 0:
                    continue          # built-in parameters are fine
                name = element_name(doc.GetElement(pid))
                if name:
                    out.append((r, c, name, pid, cid))
    return out


def project_binding(name):
    """(definition, binding) of the project parameter called name - exact
    name first, else ignoring capitals."""
    definition, binding = els_binding(name)
    if definition is not None:
        return definition, binding
    lower = (name or u"").lower()
    iterator = doc.ParameterBindings.ForwardIterator()
    iterator.Reset()
    while iterator.MoveNext():
        try:
            if iterator.Key is not None and iterator.Key.Name.lower() == lower:
                return iterator.Key, iterator.Current
        except Exception:
            pass
    return None, None


def builtin_ids_named(name):
    """Built-in parameter ids whose label is name (e.g. Number of
    Elements)."""
    if not _BUILTIN_LABELS:
        _BUILTIN_LABELS[None] = []
        try:
            import System
            values = list(System.Enum.GetValues(DB.BuiltInParameter))
        except Exception:
            values = []
        for bip in values:
            try:
                if bip == DB.BuiltInParameter.INVALID:
                    continue
                label = DB.LabelUtils.GetLabelFor(bip)
                if label:
                    _BUILTIN_LABELS.setdefault(label.lower(), []).append(
                        DB.ElementId(bip))
            except Exception:
                pass
    return list(_BUILTIN_LABELS.get((name or u"").lower(), []))


def binding_categories(binding):
    try:
        return u" + ".join(sorted(c.Name for c in binding.Categories)) or \
            u"no category"
    except Exception:
        return u"?"


def cell_names(datas):
    """{name: {'text': cells written as <name>, 'param': parameter cells}}
    over the circuit rows of the tables."""
    out, spelled = {}, {}
    for data in datas:
        for _, _, name, pid, _ in circuit_param_cells(data):
            name = spelled.setdefault(name.lower(), name)   # one per name,
            entry = out.setdefault(name, {u"text": 0, u"param": 0})  # any caps
            entry[u"param" if pid is not None else u"text"] += 1
    return out


def name_needs_work(name, entry):
    """True for <name> text cells and for parameters not on Electrical
    Circuits; parameter cells that already work are left alone."""
    if entry.get(u"text"):
        return True
    definition, binding = project_binding(name)
    if definition is None or isinstance(binding, DB.TypeBinding):
        return True
    try:
        return not binding.Categories.Contains(els_circuit_category())
    except Exception:
        return True


def missing_categories(binding):
    """Electrical Circuits / Equipment the binding does not have yet."""
    out = []
    for category in params_categories():
        try:
            if not binding.Categories.Contains(category):
                out.append(category)
        except Exception:
            out.append(category)
    return out


def unbound_definition(name):
    """Definition of a parameter element called name that is in the
    project but bound to no category (e.g. it came in with a template)."""
    lower = (name or u"").lower()
    try:
        elements = list(DB.FilteredElementCollector(doc).OfClass(
            DB.ParameterElement))
    except Exception:
        elements = []
    for element in elements:
        try:
            definition = element.GetDefinition()
            if definition is not None and definition.Name.lower() == lower:
                return definition
        except Exception:
            pass
    return None


def cell_candidates(info):
    """Names of the <Name> cells that need doing: <Name> text cells,
    parameters not on Electrical Circuits, and project parameters in the
    circuit rows (JAC_EL_LS_..., JCB_LS_P1-Name ...) that lack Electrical
    Circuits or Electrical Equipment."""
    out = []
    for name in sorted(info, key=lambda n: n.lower()):
        work = name_needs_work(name, info[name])
        if not work:
            definition, binding = project_binding(name)
            work = definition is not None and \
                not isinstance(binding, DB.TypeBinding) and \
                bool(missing_categories(binding))
        if work:
            out.append(name)
    return out


def cell_param_state(name, act=True):
    """What Apply does for this name, read only:
    'new' (made like the model), 'add' (Electrical Circuits / Equipment
    added), 'ok' (already on both), 'kept' (working parameter cells, left
    as they are), 'type' (type parameter - not changed), 'builtin'."""
    definition, binding = project_binding(name)
    if definition is not None:
        if isinstance(binding, DB.TypeBinding):
            return u"type"
        if not act:
            return u"kept"
        return u"add" if missing_categories(binding) else u"ok"
    if unbound_definition(name) is not None:
        return u"add"
    if builtin_ids_named(name):
        return u"builtin"
    return u"new"


def ensure_circuit_param(name, model_name):
    """name usable in the circuit rows, on Electrical Circuits + Electrical
    Equipment. -> ([parameter ids], message)"""
    definition, binding = project_binding(name)
    if definition is not None:
        if isinstance(binding, DB.TypeBinding):
            return [], u"a TYPE parameter - the circuit rows need an " \
                u"instance parameter; not changed"
        missing = missing_categories(binding)
        if not missing:
            return [definition.Id], u"already on {}".format(
                binding_categories(binding))
        before = binding_categories(binding)
        for category in missing:
            binding.Categories.Insert(category)
        if insert_binding(definition, binding, def_group(definition),
                          again=True):
            return [definition.Id], u"{} added (was on {}; data type and " \
                u"settings unchanged)".format(
                    u" + ".join(c.Name for c in missing), before)
        return [], u"Revit did not add {} (on {})".format(
            u" + ".join(c.Name for c in missing), before)
    loose = unbound_definition(name)
    if loose is not None:
        categories = doc.Application.Create.NewCategorySet()
        for category in params_categories():
            categories.Insert(category)
        if insert_binding(loose, doc.Application.Create.NewInstanceBinding(
                categories), def_group(loose)):
            definition, _ = project_binding(name)
            return [(definition or loose).Id], u"was in the project " \
                u"without categories (came with a template) - now on " \
                u"Electrical Circuits + Electrical Equipment"
        return [], u"in the project without categories - Revit did not " \
            u"add Electrical Circuits + Equipment"
    builtins = builtin_ids_named(name)
    if builtins:
        return builtins, u"built-in parameter"
    if model_name and els_binding(model_name)[0] is not None:
        definition, message = ensure_param_like(model_name, name)
        return ([definition.Id] if definition is not None else []), message
    categories = doc.Application.Create.NewCategorySet()
    for category in params_categories():
        categories.Insert(category)
    external, path, group_name, how = shared_definition_like(
        name, DB.SpecTypeId.String.Text, None)
    if not insert_binding(external,
                          doc.Application.Create.NewInstanceBinding(
                              categories), None):
        return [], u"Revit did not add '{}' to the project".format(name)
    definition, binding = els_binding(name)
    if definition is None:
        return [], u"Revit did not add '{}' to the project".format(name)
    return [definition.Id], u"new shared parameter (Text, Instance, {}) - " \
        u"{} {}, group '{}'".format(binding_categories(binding), how, path,
                                    group_name)


def cells_prepare(templates, s, notes):
    """Bind the parameters the circuit cells of the templates name (inside
    the transaction): on Electrical Circuits + Electrical Equipment.
    s.params_cell_names: the names to do (None = every name that needs
    it); names in it that no template has are made too.
    -> {name: [parameter ids]}"""
    datas = []
    for item in templates:
        try:
            datas.append(item.element.GetTableData())
        except Exception:
            pass
    info = cell_names(datas)
    chosen = getattr(s, "params_cell_names", None)
    chosen_lower = set(n.lower() for n in chosen or [])
    model = s.params_model if s.params_model and \
        els_binding(s.params_model)[0] is not None else None
    ids = {}
    done = tried = 0
    names = list(info)
    known = set(n.lower() for n in names)
    names += [n for n in chosen or [] if n.lower() not in known]
    for name in sorted(names, key=lambda n: n.lower()):
        act = name.lower() in chosen_lower if chosen is not None else \
            name_needs_work(name, info[name])
        if not act:
            if chosen is None:              # automatic: only relink cells
                definition, _ = project_binding(name)   # set to another
                if definition is not None:              # category
                    ids[name] = [definition.Id]
            continue
        tried += 1
        try:
            found, message = ensure_circuit_param(name, model)
        except Exception as error:
            found, message = [], u"not possible - {}".format(error)
        if found:
            ids[name] = found
            done += 1
        notes.append(u"**<{}>**: {}".format(name, message))
    if tried:
        notes.append(u"<Name> cells: {} name(s), {} on Electrical Circuits "
                     u"+ Equipment / built-in now".format(tried, done))
    return ids


def cells_link(data, ids):
    """Link the <Name> cells (and parameter cells not set to Electrical
    Circuits) of the circuit rows. -> counts"""
    out = {u"linked": 0, u"already": 0, u"refused": 0}
    body = data.GetSectionData(DB.SectionType.Body)
    if body is None or body.NumberOfRows == 0:
        return out
    circuits = DB.ElementId(DB.BuiltInCategory.OST_ElectricalCircuit)
    by_lower = dict((n.lower(), found) for n, found in ids.items())
    for r, c, name, pid, cid in circuit_param_cells(data):
        candidates = ids.get(name) or by_lower.get(name.lower())
        if not candidates:
            continue
        if pid is not None and cid is not None and \
                cid != DB.ElementId.InvalidElementId and \
                id_value(cid) == id_value(circuits) and \
                any(id_value(p) == id_value(pid) for p in candidates):
            out[u"already"] += 1
            continue
        done = False
        for candidate in candidates:
            try:
                acceptable = body.IsAcceptableParamIdAndCategoryId(
                    r, candidate, circuits)
            except Exception:
                acceptable = True
            if not acceptable:
                continue
            try:
                body.SetCellParamIdAndCategoryId(r, c, candidate, circuits)
                done = True
            except Exception:
                try:
                    body.SetCellType(r, c, DB.CellType.Parameter)
                    body.SetCellParamIdAndCategoryId(r, c, candidate,
                                                     circuits)
                    done = True
                except Exception:
                    done = False
            if done:
                break
        out[u"linked" if done else u"refused"] += 1
    return out


CELL_STATE_TEXT = [
    (u"new", u"new shared parameter like {model} (Electrical Circuits + "
             u"Electrical Equipment)"),
    (u"add", u"in the project - Electrical Circuits / Equipment added where "
             u"missing (data type kept)"),
    (u"ok", u"already on Electrical Circuits + Equipment - cells linked"),
    (u"builtin", u"built-in parameter - cells linked"),
    (u"kept", u"parameter cells already on Electrical Circuits - left as "
              u"they are"),
    (u"type", u"TYPE parameter - not changed (circuit rows need an "
              u"instance parameter)"),
]


def cells_preview_lines(data, s):
    """Preview text for the <Name> cells of one template."""
    info = cell_names([data])
    if not info:
        return [u"<Name> cells: none in the circuit rows of this template."]
    chosen = getattr(s, "params_cell_names", None)
    chosen_lower = set(n.lower() for n in chosen or [])
    states = {}
    for name, entry in info.items():
        act = name.lower() in chosen_lower if chosen is not None else \
            name_needs_work(name, entry)
        states.setdefault(cell_param_state(name, act), []).append(name)
    model = s.params_model if s.params_model and \
        els_binding(s.params_model)[0] is not None else u"Text"
    lines = [u"<Name> cells in the circuit rows: {} cells, {} names".format(
        sum(e[u"text"] + e[u"param"] for e in info.values()), len(info))]
    for state, text in CELL_STATE_TEXT:
        names = sorted(states.get(state, []), key=lambda n: n.lower())
        if not names:
            continue
        shown = u", ".join(names[:40]) + (u", ... ({} more)".format(
            len(names) - 40) if len(names) > 40 else u"")
        lines.append(u"  {} - {}: {}".format(
            len(names), text.format(model=model), shown))
    return lines


def params_snapshot(view, specs):
    """{parameter name: {circuit id: text the column shows}}"""
    out = {}
    try:
        data = view.GetTableData()
        body = data.GetSectionData(DB.SectionType.Body)
    except Exception:
        return out
    if body is None or body.NumberOfRows == 0:
        return out
    for words, name in specs:
        values = out.setdefault(name, {})
        for c in params_columns(data, words):
            for r in rows(body):
                try:
                    text = (view.GetCellText(DB.SectionType.Body, r, c)
                            or u"").strip()
                    circuit = view.GetCircuitByCell(r, c) if text else None
                except Exception:
                    continue
                if circuit is not None:
                    values.setdefault(id_value(circuit.Id), text)
    return out


def params_fill(snapshot, definitions):
    """Noted texts into the new parameters - empty ones only.
    -> {'set', 'kept', 'skipped'}"""
    counts = {u"set": 0, u"kept": 0, u"skipped": 0}
    for name, values in snapshot.items():
        definition = definitions.get(name)
        if definition is None:
            continue
        guid = shared_guid(definition)
        for circuit_id, text in values.items():
            element = doc.GetElement(make_id(circuit_id))
            if element is None:
                continue
            param = None
            try:
                param = element.get_Parameter(guid) if guid else None
            except Exception:
                param = None
            if param is None:
                param = element.LookupParameter(name)
            if param is None or param.IsReadOnly or \
                    param.StorageType != DB.StorageType.String:
                counts[u"skipped"] += 1
                continue
            if (param.AsString() or u"").strip():
                counts[u"kept"] += 1
                continue
            try:
                param.Set(text)
                counts[u"set"] += 1
            except Exception:
                counts[u"skipped"] += 1
    return counts


def params_problem(s):
    specs = params_specs(s)
    cells = getattr(s, "params_cells", False)
    if not specs and not cells:
        return u"Fill in at least one column heading and parameter name, " \
            u"or tick the <Name> cells option."
    if specs and not s.params_model:
        return u"Pick the parameter whose settings to copy."
    if specs and els_binding(s.params_model)[0] is None:
        return u"'{}' is not a parameter of this project - pick the one " \
            u"to copy{}.".format(s.params_model, u", or clear the column "
                                 u"rows to do only the <Name> cells"
                                 if cells else u"")
    for _, name in specs:
        bad = [ch for ch in name if ch in PARAMS_BAD_CHARS]
        if bad:
            return u"'{}': Revit does not allow {} in parameter names." \
                .format(name, u" ".join(bad))
        if name == s.params_model:
            return u"The new name '{}' is the parameter being copied." \
                .format(name)
    names = [n for _, n in specs]
    if len(set(names)) < len(names):
        return u"Each column needs its own parameter name."
    return None


def params_preview(element, s):
    """What Apply would do to the template of element - read only."""
    template = element if is_template(element) else \
        doc.GetElement(element.GetTemplate())
    if template is None:
        return u"This schedule has no template."
    data = template.GetTableData()
    body = data.GetSectionData(DB.SectionType.Body)
    lines = [u"Template: {}".format(element_name(template)),
             u"Placed schedules using it: {}".format(
                 len(template_users(template))), u""]
    for words, name in params_specs(s):
        columns = params_columns(data, words)
        if not columns:
            lines.append(u"'{}' - no column with this heading: nothing "
                         u"changes".format(words))
            continue
        shows = set()
        for c in columns:
            for r in rows(body):
                if is_child(body, r, c) or row_kind(body, r) == u"heading":
                    continue
                item = cell_content(body, r, c)
                shows.add(describe(item) or u"(empty)")
        exists = els_binding(name)[0] is not None
        lines.append(u"'{}' - {} column(s), now showing {} -> {} ({})"
                     .format(words, len(columns),
                             u", ".join(sorted(shows)) or u"(empty)", name,
                             u"already in the project" if exists else
                             u"new, like " + s.params_model))
    if getattr(s, "params_cells", False):
        if params_specs(s):
            lines.append(u"")
        lines += cells_preview_lines(data, s)
        lines.append(u"The <Name> cells hold no values yet - the new / "
                     u"added parameters are empty until filled.")
    lines += [u""]
    if params_specs(s):
        lines.append(u"Values the columns show now are copied into the new "
                     u"parameters first (empty ones only)." if s.params_copy
                     else u"Values are NOT copied (option off) - the columns "
                     u"will be empty until filled.")
    lines.append(u"Schedules are re-applied from the template (text typed "
                 u"by hand in schedule cells is lost)." if s.params_reapply
                 else u"Schedules are NOT re-applied - they show the new "
                 u"columns after the next template re-apply.")
    return u"\n".join(lines)


def apply_params(items, targets, s):
    """Create / bind the parameters, link the template columns, re-apply,
    copy the values. -> number of templates changed"""
    specs = params_specs(s)
    templates = mdb_targets(items, targets)
    units_reset()
    notes, results = [], []
    changed = 0
    transaction = DB.Transaction(doc, u"Column parameters")
    transaction.Start()
    try:
        definitions = {}
        for _, name in specs:
            definition, message = ensure_param_like(s.params_model, name)
            notes.append(u"**{}**: {}".format(name, message))
            if definition is not None:
                definitions[name] = definition
        cell_ids = cells_prepare(templates, s, notes) \
            if getattr(s, "params_cells", False) else {}
        doc.Regenerate()
        live = [(w, n) for w, n in specs if n in definitions]
        for item in templates:
            template = item.element
            users = template_users(template)
            snapshots = [params_snapshot(v, live) for v in users] \
                if s.params_copy else []
            data = template.GetTableData()
            linked, parts = 0, []
            missing = False
            for words, name in live:
                found = params_link(data, words, definitions[name].Id)
                linked += found[u"linked"]
                if not found[u"columns"]:
                    parts.append(u"{}: no column".format(words))
                    missing = True
                else:
                    parts.append(u"{}: {} cells linked{}{}".format(
                        words, found[u"linked"],
                        u", {} already".format(found[u"already"])
                        if found[u"already"] else u"",
                        u", {} refused by Revit".format(found[u"refused"])
                        if found[u"refused"] else u""))
            if missing:
                try:
                    notes.append(u"{} - headings found: {}".format(
                        item.display, params_heading_text(data)))
                except Exception:
                    pass
            if cell_ids:
                found = cells_link(data, cell_ids)
                linked += found[u"linked"]
                if found[u"linked"] or found[u"already"] or \
                        found[u"refused"]:
                    parts.append(u"<Name> cells: {} linked{}{}".format(
                        found[u"linked"],
                        u", {} already".format(found[u"already"])
                        if found[u"already"] else u"",
                        u", {} refused by Revit".format(found[u"refused"])
                        if found[u"refused"] else u""))
            if linked:
                template.SetTableData(data)
                changed += 1
            reapplied = 0
            if linked and s.params_reapply:
                for view in users:
                    try:
                        view.GenerateInstanceFromTemplate(template.Id)
                        reapplied += 1
                    except Exception as error:
                        notes.append(u"{}: not re-applied - {}".format(
                            element_name(view), error))
            doc.Regenerate()
            copied = {u"set": 0, u"kept": 0, u"skipped": 0}
            for snapshot in snapshots:
                for key, value in params_fill(snapshot,
                                              definitions).items():
                    copied[key] += value
            results.append((item.display, u"; ".join(parts),
                            u"{} of {}".format(reapplied, len(users))
                            if s.params_reapply else u"off",
                            u"{} copied{}{}".format(
                                copied[u"set"],
                                u", {} had a value".format(copied[u"kept"])
                                if copied[u"kept"] else u"",
                                u", {} not possible".format(
                                    copied[u"skipped"])
                                if copied[u"skipped"] else u"")
                            if s.params_copy else u"off"))
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    output.print_md(u"## Copy Format - column parameters like {} - {}"
                    .format(s.params_model or u"(none)", VERSION))
    for line in notes:
        output.print_md(u"- " + md_safe(line))
    if results:
        output.print_table([list(r) for r in results],
                           columns=[u"Template", u"Columns", u"Schedules "
                                    u"re-applied", u"Values copied"])
    output.print_md(u"One undo step (Ctrl+Z) for the project. New "
                    u"definitions stay in the shared parameter file.")
    return changed


def run_params_lists():
    """Column Parameters in plain lists (when the window cannot open) -
    one run:
      - the five schedule columns BREAKER RATING, NO OF RUNS, NO OF CORES,
        PHASE CABLE SIZE, ECC CABLE SIZE -> JAC_EL_LS_BreakerRating ...
        (linked by column heading, values copied first);
      - the P1..P8 NAME / COUNT / LOAD parameters JCB_LS_P1-Name ...
        JCB_LS_P8-Load and any other cells written as <Name> in the
        circuit rows (linked cell by cell);
    all as shared parameters like JAC_EL_LS_CableType on Electrical
    Circuits + Electrical Equipment, the ticked templates re-applied.
    FAULT DUTY, ELCB and every other column are not touched."""
    title = u"Column Parameters"
    bind()
    s = Settings()
    s.mode = u"params"
    s.params_model = PARAMS_MODEL
    s.params_specs = list(PARAMS_DEFAULTS)
    s.params_copy = s.params_reapply = True
    s.params_cells = True
    trouble = params_problem(s)
    if trouble:
        forms.alert(trouble, title=title)
        return
    units_reset()
    specs = params_specs(s)
    items = all_items()
    found_rows, report = [], []
    every, spelled = {}, {}
    for item in items:
        if not item.is_template:
            continue
        try:
            data = item.element.GetTableData()
            found = [w for w, _ in specs if params_columns(data, w)]
            info = cell_names([data])
        except Exception:
            found, info = [], {}
        cells = cell_candidates(info)
        for name in info:
            every.setdefault(spelled.setdefault(name.lower(), name), True)
        found_rows.append((item, found, cells))
        report.append([item.display, u", ".join(found) or u"-",
                       u"{} names, {} to do".format(len(info), len(cells))
                       if info else u"-"])
    # the cell parameters: the 24 JCB_LS_P1..P8 ones + other <Name> cells
    cell_names_todo = list(CELL_DEFAULT_NAMES)
    known = set(n.lower() for n in cell_names_todo)
    for _, _, cells in found_rows:
        for name in cells:
            if name.lower() not in known:
                known.add(name.lower())
                cell_names_todo.append(name)
    cell_names_todo = [n for n in cell_names_todo
                       if cell_param_state(n) not in (u"type", u"builtin")
                       or n.lower() in set(c.lower() for _, _, cs in
                                           found_rows for c in cs)]
    s.params_cell_names = cell_names_todo
    output.print_md(u"### Column Parameters - what each template has")
    output.print_table(report, columns=[u"Template", u"Columns found",
                                        u"<Name> cells in the circuit rows"])
    found_rows.sort(key=lambda x: (-(len(x[1]) + (1 if x[2] else 0)),
                                   x[0].display.lower()))
    plain = [n for n in cell_names_todo
             if cell_param_state(n) != u"builtin"]
    builtin = [n for n in cell_names_todo
               if cell_param_state(n) == u"builtin"]
    names = u"\n".join(u"   {}  ->  {}".format(w, n) for w, n in specs)
    names += u"\n   <Name> cells  ->  {} parameter(s): {}{}".format(
        len(plain), u", ".join(plain[:6]),
        u" ... {}".format(plain[-1]) if len(plain) > 6 else u"")
    if builtin:
        names += u"\n   built-in, only linked: " + u", ".join(builtin)
    only = u"Add the parameters to Electrical Circuits and Electrical " \
        u"Equipment now ({} settings), without changing any template?" \
        u"\n\n{}".format(PARAMS_MODEL, names)
    targets = []
    if not any(found or cells for _, found, cells in found_rows):
        if not forms.alert(u"No template has a column headed BREAKER RATING / "
                           u"NO OF RUNS / NO OF CORES / PHASE CABLE SIZE / "
                           u"ECC CABLE SIZE or cells written as <Name> - the "
                           u"output window lists what each template has."
                           u"\n\n" + only, title=title, yes=True, no=True):
            return
    else:
        labels = []
        for item, found, cells in found_rows:
            parts = []
            if found:
                parts.append(u"{} of {} columns{}".format(
                    len(found), len(specs), u" ({})".format(u", ".join(found))
                    if len(found) < len(specs) else u""))
            if cells:
                parts.append(u"{} <Name> cell parameter(s)".format(
                    len(cells)))
            labels.append(u"{}   - {}".format(item.display, u"; ".join(parts)
                                              or u"nothing to link"))
        try:
            listed = [forms.TemplateListItem(label,
                                             checked=bool(found or cells))
                      for label, (_, found, cells) in zip(labels,
                                                          found_rows)]
        except Exception:
            listed = labels
        chosen = forms.SelectFromList.show(
            listed, multiselect=True, button_name=u"Next",
            title=u"Templates - columns / <Name> cells found (the "
                  u"parameters are added to Electrical Circuits + Equipment "
                  u"either way)", width=900, height=650)
        if chosen is None:
            return
        chosen = set(chosen)
        targets = [item for (item, _, _), label in zip(found_rows, labels)
                   if label in chosen]
        if not targets:
            if not forms.alert(u"No template ticked.\n\n" + only,
                               title=title, yes=True, no=True):
                return
        elif not forms.alert((
                u"Shared parameters with the same settings as {}, on "
                u"Electrical Circuits + Electrical Equipment:\n\n{}\n\n"
                u"linked to these columns / cells in {} template(s).\n\nWhat "
                u"the five columns show now is copied into their new "
                u"parameters first (empty ones only), then the templates are "
                u"re-applied to their schedules - text typed by hand into "
                u"schedule cells is lost. FAULT DUTY, ELCB and all other "
                u"columns are not touched.\n\nContinue?").format(
                    PARAMS_MODEL, names, len(targets)),
                title=title, yes=True, no=True):
            return
    try:
        done = apply_params(items, targets, s)
    except Exception as error:
        output.print_md(u"### Column Parameters stopped with an error")
        output.print_code(traceback.format_exc())
        forms.alert(u"Stopped with an error - nothing was changed:\n\n{}"
                    .format(error), title=title)
        return
    forms.alert(u"Parameters added to Electrical Circuits + Equipment; {} "
                u"template(s) changed. Details in the output window. One "
                u"undo step (Ctrl+Z).".format(done), title=title)


CELL_TITLE = u"Circuit Parameters"
# made when no template has <Name> cells yet (as in the ESDP template)
CELL_DEFAULT_NAMES = [u"JCB_LS_P{}-{}".format(n, w) for n in range(1, 9)
                      for w in (u"Name", u"Count", u"Load")]


def cell_choice_text(name, like):
    state = cell_param_state(name)
    if state == u"add":
        _, binding = project_binding(name)
        return u"in the project - {} added".format(u" + ".join(
            c.Name for c in missing_categories(binding)))
    return {u"new": u"new shared parameter like " + like,
            u"ok": u"already on Electrical Circuits + Equipment - cells "
                   u"linked",
            u"builtin": u"built-in parameter - cells linked",
            u"type": u"TYPE parameter - cannot be used in circuit rows"}.get(
                state, state)


def cell_info_of(templates):
    """<Name> cells of the circuit rows of the templates, read once.
    -> ({name: {'text', 'param'}}, {name: [templates]})"""
    info, where, spelled = {}, {}, {}
    for item in templates:
        try:
            found = cell_names([item.element.GetTableData()])
        except Exception:
            found = {}
        for name, entry in found.items():
            name = spelled.setdefault(name.lower(), name)
            total = info.setdefault(name, {u"text": 0, u"param": 0})
            total[u"text"] += entry[u"text"]
            total[u"param"] += entry[u"param"]
            if item not in where.setdefault(name, []):
                where[name].append(item)
    return info, where


def cell_param_plan_from(info, where):
    """<Name> cell parameters (JCB_LS_P1-Name ...) that still need work on
    the ticked categories (PARAMS_TARGETS). -> (names, where). No such
    cells in any template -> the 24 names JCB_LS_P1-Name ...
    JCB_LS_P8-Load that are not on them yet."""
    names = []
    for name in sorted(info, key=lambda n: n.lower()):
        work = name_needs_work(name, info[name])
        if not work and CELL_FAMILY_RX.search(name):
            definition, binding = project_binding(name)
            work = definition is not None and \
                not isinstance(binding, DB.TypeBinding) and \
                bool(missing_categories(binding))
        if work and cell_param_state(name) != u"type":
            names.append(name)
    if not info:
        names = [n for n in CELL_DEFAULT_NAMES
                 if cell_param_state(n) in (u"new", u"add")]
    return names, where


def run_cell_params():
    """Circuit Parameters button: shared parameters for the <Name> cells
    of the circuit rows (e.g. <JCB_LS_P1-Name> ... <JCB_LS_P8-Load>) with
    the settings of JAC_EL_LS_CableType, on Electrical Circuits +
    Electrical Equipment - like Column Parameters / Cable Data did for
    JAC_EL_LS_CableType. The cells are linked and the schedules re-applied.
    One undo step."""
    title = CELL_TITLE
    bind()
    units_reset()
    items = all_items()
    templates = [i for i in items if i.is_template]
    info, where, spelled = {}, {}, {}
    for item in templates:
        try:
            found = cell_names([item.element.GetTableData()])
        except Exception:
            found = {}
        for name, entry in found.items():
            name = spelled.setdefault(name.lower(), name)
            total = info.setdefault(name, {u"text": 0, u"param": 0})
            total[u"text"] += entry[u"text"]
            total[u"param"] += entry[u"param"]
            if item not in where.setdefault(name, []):
                where[name].append(item)
    model_ok = els_binding(PARAMS_MODEL)[0] is not None
    like = PARAMS_MODEL if model_ok else u"Text (no {} in this project)" \
        .format(PARAMS_MODEL)
    candidates = cell_candidates(info)
    if not candidates:
        defaults = [n for n in CELL_DEFAULT_NAMES
                    if cell_param_state(n) in (u"new", u"add")]
        head = u"All <Name> cells in the circuit rows of the templates " \
            u"already work." if info else u"No template has cells written " \
            u"as <Name> in its circuit rows."
        if not defaults:
            forms.alert(head + u"\n\n{} ... {} are already on Electrical "
                        u"Circuits + Electrical Equipment.".format(
                            CELL_DEFAULT_NAMES[0], CELL_DEFAULT_NAMES[-1]),
                        title=title)
            return
        if not forms.alert(head + u"\n\nMake the {} parameters {} ... {} "
                           u"anyway (like {}, on Electrical Circuits + "
                           u"Electrical Equipment)?".format(
                               len(defaults), defaults[0], defaults[-1],
                               like), title=title, yes=True, no=True):
            return
        candidates = defaults
    labels, states = [], {}
    for name in candidates:
        count = len(where.get(name, []))
        states[name] = cell_param_state(name)
        labels.append(u"{}   -   {}{}".format(
            name, cell_choice_text(name, like),
            u"   ({} template{})".format(count, u"" if count == 1 else u"s")
            if count else u""))
    try:
        listed = [forms.TemplateListItem(label,
                                         checked=states[name] != u"type")
                  for name, label in zip(candidates, labels)]
    except Exception:
        listed = labels
    chosen = forms.SelectFromList.show(
        listed, multiselect=True, button_name=u"Next",
        title=u"Parameters for Electrical Circuits + Electrical Equipment "
              u"({} - settings like {})".format(len(labels), like),
        width=900, height=650)
    if not chosen:
        return
    chosen = set(chosen)
    names = [n for n, label in zip(candidates, labels) if label in chosen]
    if not names:
        return
    targets = [t for t in templates
               if any(t in where.get(n, []) for n in names)]
    params = [n for n in names if states.get(n) not in (u"builtin", u"type")]
    builtins = [n for n in names if states.get(n) == u"builtin"]
    shown = u", ".join(params[:30]) + (u", ..." if len(params) > 30
                                       else u"")
    if builtins:
        shown += u"\n\nBuilt-in, only linked: " + u", ".join(builtins)
    if not forms.alert(
            u"{} parameter(s) on Electrical Circuits + Electrical Equipment, "
            u"settings like {}:\n\n{}\n\n{}One undo step (Ctrl+Z). "
            u"Continue?".format(
                len(params), like, shown,
                u"The <Name> cells are linked in {} template(s) and the "
                u"templates are re-applied to their schedules (text typed by "
                u"hand into schedule cells is lost).\n\n".format(
                    len(targets)) if targets else u""),
            title=title, yes=True, no=True):
        return
    s = Settings()
    s.mode = u"params"
    s.params_model = PARAMS_MODEL if model_ok else u""
    s.params_specs = []
    s.params_cells = True
    s.params_cell_names = names
    s.params_copy = False
    s.params_reapply = True
    try:
        done = apply_params(items, targets, s)
    except Exception as error:
        output.print_md(u"### Circuit Parameters stopped with an error")
        output.print_code(traceback.format_exc())
        forms.alert(u"Stopped with an error - nothing was changed:\n\n{}"
                    .format(error), title=title)
        return
    forms.alert(u"{} parameter(s) on Electrical Circuits + Electrical "
                u"Equipment; {} template(s) changed. Details in the output "
                u"window. One undo step (Ctrl+Z).".format(len(params), done),
                title=title)


# ---- Column Parameters window: you pick the parameter of each column -------
MARK_COLUMN = (255, 222, 140)      # amber: the cell gets the parameter
MARK_FOCUS = (196, 220, 255)       # blue: the column you are choosing for
MARK_SAME = (208, 238, 208)        # green: already that parameter
LEAVE_TEXT = u"(leave as it is)"
# heading words -> parameter, first match wins (ECC before cable size);
# offices write the same column many ways (NO. CABLES = NO OF RUNS ...)
COLUMN_SYNONYMS = [
    (u"JAC_EL_LS_ECCCableSize", [u"ECC CABLE SIZE", u"ECC SIZE", u"ECC"]),
    (u"JAC_EL_LS_PhaseCableSize", [u"PHASE CABLE SIZE", u"WIRE SIZE",
                                   u"CABLE SIZE", u"PHASE SIZE"]),
    (u"JAC_EL_LS_NoOfRuns", [u"NO OF RUNS", u"RUNS", u"NO OF CABLES",
                             u"NO CABLES"]),
    (u"JAC_EL_LS_NoOfCores", [u"NO OF CORES", u"CORES"]),
    (u"JAC_EL_LS_BreakerRating", [u"BREAKER RATING", u"BREAKER"]),
]
MORE_NAMES = [u"JAC_EL_LS_ShortCircuitRating", u"JAC_EL_LS_ELCB",
              u"JAC_EL_LS_CableType"]


def row_kinds(body):
    return dict((r, row_kind(body, r)) for r in rows(body))


def column_rows(body, c, kinds):
    """Rows of body column c a column parameter goes into: the circuit
    rows (and <Name> cells in rows of only text)."""
    out = []
    for r in rows(body):
        if is_child(body, r, c):
            continue
        if kinds.get(r) == u"heading" and not PLACEHOLDER_RX.match(
                text_of(body, r, c)):
            continue
        out.append(r)
    return out


def cell_category(section, r, c):
    try:
        cid = section.GetCellCategoryId(r, c)
        if cid is not None and cid != DB.ElementId.InvalidElementId:
            return id_value(cid)
    except Exception:
        pass
    return None


def heading_guess(data):
    """{body column: parameter} from the headings (COLUMN_SYNONYMS)"""
    out = {}
    for name, spellings in COLUMN_SYNONYMS:
        for words in spellings:
            try:
                found = params_columns(data, words)
            except Exception:
                found = []
            for c in found:
                out.setdefault(c, name)
    return out


def template_columns(data):
    """Body columns of a template: [{'col', 'number', 'heading', 'now',
    'auto'}]. auto = the parameter its cells already name (<Name> text or
    a project parameter), else the one its heading suggests, else None."""
    body = data.GetSectionData(DB.SectionType.Body)
    if body is None or body.NumberOfRows == 0:
        return []
    try:
        headings = column_headings(data)
    except Exception:
        headings = {}
    known = set(n.lower() for n in [n for _, n in PARAMS_DEFAULTS] +
                MORE_NAMES + list(CELL_DEFAULT_NAMES))
    votes = {}
    for _, c, name, pid, _ in circuit_param_cells(data):
        if pid is not None and name.lower() not in known:
            continue       # other parameters: only when you pick them
        count = votes.setdefault(c, {})
        count[name] = count.get(name, 0) + 1
    auto = dict((c, sorted(count, key=lambda n: (-count[n], n.lower()))[0])
                for c, count in votes.items())
    for c, name in heading_guess(data).items():
        auto.setdefault(c, name)
    kinds = row_kinds(body)
    header = data.GetSectionData(DB.SectionType.Header)
    try:
        head_cells = header_column_cells(data)
    except Exception:
        head_cells = {}
    out = []
    for c in cols(body):
        cells = column_rows(body, c, kinds)
        if not cells:
            continue
        head_now = u" | ".join(
            shown_text(header, DB.SectionType.Header, r, hc, None).strip()
            or u"(empty)" for r, hc in head_cells.get(c, []))
        now = u""
        for r in cells:
            now = shown_text(body, DB.SectionType.Body, r, c, None).strip()
            if now:
                break
        heading = u" / ".join(text.replace(u"\n", u" ").strip()
                              for _, text in headings.get(c, []))
        out.append({u"col": c, u"number": c - body.FirstColumnNumber + 1,
                    u"heading": heading, u"now": now, u"auto": auto.get(c),
                    u"header": head_now})
    return out


def header_cell_ok(header, r, c):
    """A header cell a column parameter may go into: a parameter /
    formula cell, a <Name> text, or a blank / '-' text - not a label
    like INCOMER :"""
    kind = cell_type(header, r, c)
    if kind in PARAM_TYPES:
        return True
    if kind != u"Text":
        return False
    text = text_of(header, r, c).strip()
    if PLACEHOLDER_RX.match(text):
        return True
    return not re.search(u"[A-Za-z0-9]", text)


def header_value_row(header, r):
    if row_kind(header, r) == u"value":
        return True
    return any(PLACEHOLDER_RX.match(text_of(header, r, c))
               for c in cols(header) if not is_child(header, r, c))


def header_column_cells(data):
    """{body column: [(r, c)]} - the Header cells in the rows under the
    column headings (the INCOMER row ...), each one under one circuit
    table column by position. Rows above the headings (Panel Tag No.,
    Busbar Rating ...) and from the next title row (OUTGOING) on are
    left as they are."""
    out = {}
    header = data.GetSectionData(DB.SectionType.Header)
    body = data.GetSectionData(DB.SectionType.Body)
    if header is None or body is None or header.NumberOfRows == 0 or \
            body.NumberOfRows == 0:
        return out
    body_x = column_x_ranges(body)
    head_x = column_x_ranges(header)
    try:
        headings = column_headings(data)
    except Exception:
        headings = {}
    keys = dict((bc, set(k for k, _ in found))
                for bc, found in headings.items())
    if not keys:
        return out

    def under(r, c):
        _, left, _, right = merged_area(header, r, c)
        x0, x1 = head_x[left][0], head_x[right][1]
        inside = [bc for bc, (b0, b1) in body_x.items()
                  if x0 - 1e-6 <= (b0 + b1) / 2.0 <= x1 + 1e-6]
        if len(inside) == 1:
            return inside[0]
        if inside:
            return None                 # spans more than one column
        middle = (x0 + x1) / 2.0
        for bc, (b0, b1) in body_x.items():
            if b0 <= middle < b1:
                return bc
        return None

    start = None                        # first header row of headings
    for r in rows(header):              # that are the column headings
        if row_kind(header, r) != u"heading" or title_row(header, r):
            continue
        found = 0
        for c in cols(header):
            if is_child(header, r, c):
                continue
            key = norm(text_of(header, r, c))
            bc = under(r, c) if key else None
            if bc is not None and key in keys.get(bc, ()):
                found += 1
        if found >= 2:
            start = r
            break
    if start is None:
        return out
    for r in rows(header):
        if r <= start:
            continue
        if title_row(header, r):
            break
        if not header_value_row(header, r):
            continue
        for c in cols(header):
            if is_child(header, r, c) or not header_cell_ok(header, r, c):
                continue
            bc = under(r, c)
            if bc is not None:
                out.setdefault(bc, []).append((r, c))
    return out


def equipment_category():
    return DB.ElementId(DB.BuiltInCategory.OST_ElectricalEquipment)


def header_same(header, r, c, ids):
    """The header cell already shows that parameter of the panel."""
    if not ids or param_key(header, r, c) not in ids:
        return False
    category = cell_category(header, r, c)
    return category is None or category == id_value(equipment_category())


def name_ids(name):
    """Ids the cells of name hold when linked (project or built-in)."""
    definition, _ = project_binding(name)
    if definition is not None:
        return [id_value(definition.Id)]
    return [id_value(i) for i in builtin_ids_named(name)]


def column_marks(data, mapping, focus=None, body_on=True, header_on=True):
    """{(section, r, c): (fill, text, tooltip)} of the chosen columns -
    circuit rows (body_on, Electrical Circuits) and / or the header
    row(s) under the column headings (header_on, Electrical Equipment)."""
    marks = {}
    body = data.GetSectionData(DB.SectionType.Body)
    if body is None or body.NumberOfRows == 0:
        return marks
    header = data.GetSectionData(DB.SectionType.Header)
    try:
        head_cells = header_column_cells(data) if header_on else {}
    except Exception:
        head_cells = {}
    kinds = row_kinds(body) if body_on else {}
    circuits = id_value(DB.ElementId(DB.BuiltInCategory.OST_ElectricalCircuit))
    first = body.FirstColumnNumber
    for c, name in mapping.items():
        if not name:
            continue
        ids = name_ids(name)
        for r in (column_rows(body, c, kinds) if body_on else []):
            now = shown_text(body, DB.SectionType.Body, r, c, None)
            same = bool(ids) and param_key(body, r, c) in ids and \
                cell_category(body, r, c) == circuits
            marks[(u"Body", r, c)] = (
                MARK_SAME if same else MARK_COLUMN, u"<{}>".format(name),
                u"Column {}\nNow: {}\nAfter: <{}>{}".format(
                    c - first + 1, now or u"(empty)", name,
                    u"  (already)" if same else u""))
        for r, hc in head_cells.get(c, []):
            now = shown_text(header, DB.SectionType.Header, r, hc, None)
            same = header_same(header, r, hc, ids)
            marks[(u"Header", r, hc)] = (
                MARK_SAME if same else MARK_COLUMN, u"<{}>".format(name),
                u"Header - column {} (the panel's value)\nNow: {}\n"
                u"After: <{}>{}".format(
                    c - first + 1, now or u"(empty)", name,
                    u"  (already)" if same else u""))
    if focus is not None:
        for r in (column_rows(body, focus, kinds) if body_on else []):
            key = (u"Body", r, focus)
            if key in marks:
                marks[key] = (MARK_FOCUS,) + tuple(marks[key][1:])
            else:
                marks[key] = (MARK_FOCUS, None, u"Column {} - not changed"
                              .format(focus - first + 1))
        for r, hc in head_cells.get(focus, []):
            key = (u"Header", r, hc)
            if key in marks:
                marks[key] = (MARK_FOCUS,) + tuple(marks[key][1:])
            else:
                marks[key] = (MARK_FOCUS, None, u"Header - column {} - not "
                              u"changed".format(focus - first + 1))
    return marks


def circuit_param_names():
    """Instance project parameters on Electrical Circuits."""
    out = []
    try:
        circuits = els_circuit_category()
        iterator = doc.ParameterBindings.ForwardIterator()
        iterator.Reset()
        while iterator.MoveNext():
            try:
                if isinstance(iterator.Current, DB.InstanceBinding) and \
                        iterator.Current.Categories.Contains(circuits):
                    out.append(iterator.Key.Name)
            except Exception:
                pass
    except Exception:
        pass
    return out


def columns_plan(items):
    """Every template with its columns and the parameter found for each,
    read only. -> {'templates': [...], 'names': [...], 'like': text}"""
    model_ok = els_binding(PARAMS_MODEL)[0] is not None
    like = PARAMS_MODEL if model_ok else u"Text"
    templates, found = [], []
    for item in items:
        if not item.is_template:
            continue
        try:
            data = item.element.GetTableData()
            columns = template_columns(data)
            mapping = dict((col[u"col"], col[u"auto"]) for col in columns
                           if col[u"auto"])
            changes = sum(1 for m in column_marks(data, mapping).values()
                          if m[0] != MARK_SAME)
        except Exception:
            columns, mapping, changes = [], {}, 0
        found += list(mapping.values())
        templates.append({u"item": item, u"columns": columns,
                          u"map": mapping, u"changes": changes})
    names, seen = [], set()
    for name in [n for _, n in PARAMS_DEFAULTS] + MORE_NAMES + \
            list(CELL_DEFAULT_NAMES) + sorted(
                found + circuit_param_names(), key=lambda n: n.lower()):
        if name and name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    return {u"templates": templates, u"names": names, u"like": like}


def name_state_text(name, like):
    if not name:
        return u"not changed"
    bad = [ch for ch in name if ch in PARAMS_BAD_CHARS]
    if bad:
        return u"Revit does not allow {} in parameter names".format(
            u" ".join(bad))
    return cell_choice_text(name, like)


def column_snapshot(view, live, body_on=True, header_on=True):
    """{parameter name: {circuit id / panel id: text the column shows}} of
    a placed schedule (circuit rows + the header row under the column
    headings, which shows the panel) - <Name> texts are skipped."""
    out = {}
    try:
        data = view.GetTableData()
        body = data.GetSectionData(DB.SectionType.Body)
    except Exception:
        return out
    try:
        panel_id = id_value(view.GetPanel())
        head_cells = header_column_cells(data) if header_on else {}
    except Exception:
        panel_id, head_cells = None, {}
    if panel_id is not None and panel_id > 0:
        for c, name in live:
            for r, hc in head_cells.get(c, []):
                try:
                    text = (view.GetCellText(DB.SectionType.Header, r, hc)
                            or u"").strip()
                except Exception:
                    continue
                if text and not PLACEHOLDER_RX.match(text) and \
                        re.search(u"[A-Za-z0-9]", text):
                    out.setdefault(name, {}).setdefault(panel_id, text)
    if not body_on or body is None or body.NumberOfRows == 0:
        return out
    for c, name in live:
        values = out.setdefault(name, {})
        for r in rows(body):
            try:
                text = (view.GetCellText(DB.SectionType.Body, r, c)
                        or u"").strip()
                if not text or PLACEHOLDER_RX.match(text):
                    continue
                circuit = view.GetCircuitByCell(r, c)
            except Exception:
                continue
            if circuit is not None:
                values.setdefault(id_value(circuit.Id), text)
    return out


def link_cell(section, r, c, candidates, category):
    """One cell -> the first acceptable parameter id. -> True / False"""
    for candidate in candidates:
        try:
            acceptable = section.IsAcceptableParamIdAndCategoryId(
                r, candidate, category)
        except Exception:
            acceptable = True
        if not acceptable:
            continue
        try:
            section.SetCellParamIdAndCategoryId(r, c, candidate, category)
            return True
        except Exception:
            try:
                section.SetCellType(r, c, DB.CellType.Parameter)
                section.SetCellParamIdAndCategoryId(r, c, candidate,
                                                    category)
                return True
            except Exception:
                pass
    return False


def link_column(data, c, candidates, head_cells=None, body_on=True):
    """Body column c -> the first acceptable parameter id; the header
    cells under it (head_cells, from header_column_cells) too, on
    Electrical Equipment (they show the panel).
    -> {'linked', 'already', 'refused', 'header', 'header already',
    'header refused'}"""
    out = {u"linked": 0, u"already": 0, u"refused": 0, u"header": 0,
           u"header already": 0, u"header refused": 0}
    body = data.GetSectionData(DB.SectionType.Body)
    if body is None or body.NumberOfRows == 0:
        return out
    header = data.GetSectionData(DB.SectionType.Header)
    wanted_ids = [id_value(p) for p in candidates]
    for r, hc in (head_cells or {}).get(c, []) if header is not None \
            else []:
        if header_same(header, r, hc, wanted_ids):
            out[u"header already"] += 1
        elif link_cell(header, r, hc, candidates, equipment_category()):
            out[u"header"] += 1
            out[u"linked"] += 1
        else:
            out[u"header refused"] += 1
    if not body_on:
        return out
    circuits = DB.ElementId(DB.BuiltInCategory.OST_ElectricalCircuit)
    wanted = [id_value(p) for p in candidates]
    kinds = row_kinds(body)
    for r in column_rows(body, c, kinds):
        if param_key(body, r, c) in wanted and \
                cell_category(body, r, c) == id_value(circuits):
            out[u"already"] += 1
            continue
        done = False
        for candidate in candidates:
            try:
                acceptable = body.IsAcceptableParamIdAndCategoryId(
                    r, candidate, circuits)
            except Exception:
                acceptable = True
            if not acceptable:
                continue
            try:
                body.SetCellParamIdAndCategoryId(r, c, candidate, circuits)
                done = True
            except Exception:
                try:
                    body.SetCellType(r, c, DB.CellType.Parameter)
                    body.SetCellParamIdAndCategoryId(r, c, candidate,
                                                     circuits)
                    done = True
                except Exception:
                    done = False
            if done:
                break
        out[u"linked" if done else u"refused"] += 1
    return out


def kept_count(template, c, candidates, head_cells=None, body_on=True):
    """Cells of column c (and its header cells) that hold one of
    candidates - read back from the saved template (what Revit really
    kept)."""
    try:
        data = template.GetTableData()
        body = data.GetSectionData(DB.SectionType.Body)
        header = data.GetSectionData(DB.SectionType.Header)
    except Exception:
        return None
    wanted = [id_value(p) for p in candidates]
    kinds = row_kinds(body)
    kept = sum(1 for r in column_rows(body, c, kinds)
               if param_key(body, r, c) in wanted) if body_on else 0
    if header is not None:
        kept += sum(1 for r, hc in (head_cells or {}).get(c, [])
                    if param_key(header, r, hc) in wanted)
    return kept


def apply_columns(choice):
    """Make / bind the parameters, link the chosen columns, re-apply, copy
    the values. -> (templates changed, cells linked, parameters ready)"""
    jobs = []
    for item, mapping in choice[u"jobs"]:
        mapping = dict((c, n) for c, n in mapping.items() if n)
        if mapping:
            jobs.append((item, mapping))
    names, seen = [], set()
    extra = [n for _, n in PARAMS_DEFAULTS] + list(CELL_DEFAULT_NAMES) \
        if choice.get(u"extra") else []
    for name in [n for _, m in jobs for _, n in sorted(m.items())] + extra:
        if name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    model = PARAMS_MODEL if els_binding(PARAMS_MODEL)[0] is not None \
        else None
    units_reset()
    notes, results = [], []
    changed = total = 0
    ids = {}
    transaction = DB.Transaction(doc, u"Column parameters")
    transaction.Start()
    try:
        for name in names:
            try:
                found, message = ensure_circuit_param(name, model)
            except Exception as error:
                found, message = [], u"not possible - {}".format(error)
            if found:
                ids[name.lower()] = found
            notes.append(u"**{}**: {}".format(name, message))
        doc.Regenerate()
        for item, mapping in jobs:
            template = item.element
            users = template_users(template)
            data = template.GetTableData()
            body = data.GetSectionData(DB.SectionType.Body)
            if body is None:
                continue
            first = body.FirstColumnNumber
            live = [(c, n) for c, n in sorted(mapping.items())
                    if n.lower() in ids]
            body_on = choice.get(u"body", True)
            header_on = choice.get(u"header", True)
            snapshots = [column_snapshot(v, live, body_on, header_on)
                         for v in users] \
                if choice.get(u"copy") else []
            try:
                head_cells = header_column_cells(data) if header_on else {}
            except Exception:
                head_cells = {}
            linked = 0
            counts = []
            for c, name in sorted(mapping.items()):
                found = ids.get(name.lower())
                if not found:
                    results.append((item.display, u"{}".format(
                        c - first + 1), name, u"parameter not available - "
                        u"see the notes", u""))
                    continue
                got = link_column(data, c, found, head_cells, body_on)
                linked += got[u"linked"]
                counts.append((c, name, found, got))
            if linked:
                template.SetTableData(data)
                changed += 1
            for c, name, found, got in counts:
                kept = kept_count(template, c, found, head_cells,
                                  body_on) \
                    if got[u"linked"] else None
                total += got[u"linked"]
                results.append((
                    item.display, u"{}".format(c - first + 1), name,
                    u"{} linked{}{}{}".format(
                        got[u"linked"],
                        u", {} already".format(got[u"already"] +
                                               got[u"header already"])
                        if got[u"already"] + got[u"header already"]
                        else u"",
                        u", {} refused by Revit".format(
                            got[u"refused"] + got[u"header refused"])
                        if got[u"refused"] + got[u"header refused"]
                        else u"",
                        u" (header: {} linked to the panel)".format(
                            got[u"header"]) if got[u"header"] else u""),
                    u"" if kept is None else u"{} of {}".format(
                        kept, got[u"linked"] + got[u"already"] +
                        got[u"header already"])))
            if linked and choice.get(u"reapply"):
                for view in users:
                    try:
                        view.GenerateInstanceFromTemplate(template.Id)
                    except Exception as error:
                        notes.append(u"{}: not re-applied - {}".format(
                            element_name(view), error))
            doc.Regenerate()
            if snapshots:
                definitions = {}
                for _, name in live:
                    definition, _ = project_binding(name)
                    if definition is not None:
                        definitions[name] = definition
                copied = {u"set": 0, u"kept": 0, u"skipped": 0}
                for snapshot in snapshots:
                    for key, value in params_fill(snapshot,
                                                  definitions).items():
                        copied[key] += value
                notes.append(u"{}: values copied into the parameters - {} "
                             u"set, {} had a value, {} not possible".format(
                                 item.display, copied[u"set"],
                                 copied[u"kept"], copied[u"skipped"]))
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    output.print_md(u"## Column Parameters - {}".format(VERSION))
    for line in notes:
        output.print_md(u"- " + md_safe(line))
    if results:
        output.print_table([list(r) for r in results],
                           columns=[u"Template", u"Column", u"Parameter",
                                    u"Cells", u"In the saved template"])
    output.print_md(u"Parameters like {}, on Electrical Circuits + "
                    u"Electrical Equipment. One undo step (Ctrl+Z)."
                    .format(model or u"Text"))
    return changed, total, len(ids)


CP_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="JR Tools - Column Parameters" Width="1520" Height="900"
        MinWidth="1100" MinHeight="620" WindowStartupLocation="CenterScreen"
        ShowInTaskbar="False" ResizeMode="CanResizeWithGrip"
        Background="#F4F7FB" FontFamily="Segoe UI" FontSize="12.5"
        Foreground="#22324D">
  <Window.Resources>
    <Style x:Key="Card" TargetType="Border">
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#C9D6E8"/>
      <Setter Property="BorderThickness" Value="1"/>
      <Setter Property="CornerRadius" Value="6"/>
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
      <Setter Property="Margin" Value="0,0,6,4"/>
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
      <Setter Property="VerticalContentAlignment" Value="Top"/>
    </Style>
  </Window.Resources>
  <DockPanel>
    <Border DockPanel.Dock="Top" Background="#1F3864" Padding="16,10">
      <DockPanel>
        <TextBlock x:Name="version_text" DockPanel.Dock="Right"
                   Foreground="#C9D6E8" VerticalAlignment="Center"/>
        <TextBlock Text="JR Tools  |  Column Parameters" Foreground="White"
                   FontSize="17" FontWeight="Bold"/>
      </DockPanel>
    </Border>
    <Border DockPanel.Dock="Bottom" Background="White" BorderBrush="#C9D6E8"
            BorderThickness="0,1,0,0" Padding="14,10">
      <DockPanel>
        <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
          <Button Content="Close" Click="close_click" IsCancel="True" Margin="0,0,6,0"/>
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
        <ColumnDefinition Width="290"/>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="430"/>
      </Grid.ColumnDefinitions>
      <Border Grid.Column="0" Style="{StaticResource Card}" Margin="0,0,10,0">
        <DockPanel>
          <Border DockPanel.Dock="Top" Style="{StaticResource CardHead}"><StackPanel Orientation="Horizontal">
            <Border Style="{StaticResource Num}"><TextBlock Text="1" Style="{StaticResource NumText}"/></Border>
            <TextBlock Text="Templates to change" Style="{StaticResource HeadText}"/>
          </StackPanel></Border>
          <TextBlock DockPanel.Dock="Top" Style="{StaticResource Note}" Margin="10,8,10,4"
                     Text="Ticked: templates where a column gets a new parameter. Click a template to see it and choose its columns."/>
          <ScrollViewer VerticalScrollBarVisibility="Auto" Margin="0,0,0,8">
            <StackPanel x:Name="templates_panel" Margin="10,0,10,0"/>
          </ScrollViewer>
        </DockPanel>
      </Border>
      <Border Grid.Column="1" Style="{StaticResource Card}" Margin="0,0,10,0">
        <DockPanel>
          <Border DockPanel.Dock="Top" Style="{StaticResource CardHead}">
            <DockPanel>
              <ComboBox x:Name="preview_box" DockPanel.Dock="Right" Width="320"
                        SelectionChanged="preview_changed"/>
              <StackPanel Orientation="Horizontal">
                <Border Style="{StaticResource Num}"><TextBlock Text="2" Style="{StaticResource NumText}"/></Border>
                <TextBlock Text="Preview of the template" Style="{StaticResource HeadText}"/>
              </StackPanel>
            </DockPanel>
          </Border>
          <StackPanel DockPanel.Dock="Top" Orientation="Horizontal" Margin="10,8,10,0">
            <Border Background="#FFDE8C" Width="14" Height="14" Margin="0,0,4,0"/>
            <TextBlock Text="cell gets the parameter you picked" Margin="0,0,14,0"/>
            <Border Background="#D0EED0" Width="14" Height="14" Margin="0,0,4,0"/>
            <TextBlock Text="already that parameter" Margin="0,0,14,0"/>
            <Border Background="#C4DCFF" Width="14" Height="14" Margin="0,0,4,0"/>
            <TextBlock Text="the column you are choosing for"/>
          </StackPanel>
          <TextBlock x:Name="preview_note" DockPanel.Dock="Top" Style="{StaticResource Note}" Margin="10,4,10,4"/>
          <ScrollViewer HorizontalScrollBarVisibility="Auto" VerticalScrollBarVisibility="Auto" Margin="10,0,10,10">
            <ContentControl x:Name="preview_host"/>
          </ScrollViewer>
        </DockPanel>
      </Border>
      <Border Grid.Column="2" Style="{StaticResource Card}">
        <DockPanel>
          <Border DockPanel.Dock="Top" Style="{StaticResource CardHead}"><StackPanel Orientation="Horizontal">
            <Border Style="{StaticResource Num}"><TextBlock Text="3" Style="{StaticResource NumText}"/></Border>
            <TextBlock Text="Columns - pick the parameter for each" Style="{StaticResource HeadText}"/>
          </StackPanel></Border>
          <StackPanel DockPanel.Dock="Bottom" Margin="10,6,10,10">
            <TextBlock Text="Link the picked parameter in:" FontWeight="SemiBold" Margin="0,0,0,2"/>
            <CheckBox x:Name="opt_body" Click="changed">
              <TextBlock TextWrapping="Wrap" Text="Circuit rows - Electrical Circuits (each circuit's value)"/>
            </CheckBox>
            <CheckBox x:Name="opt_header" Click="changed" Margin="0,0,0,6">
              <TextBlock TextWrapping="Wrap" Text="Header - INCOMER row under the column headings - Electrical Equipment (the panel's value)"/>
            </CheckBox>
            <CheckBox x:Name="opt_copy" Click="changed">
              <TextBlock TextWrapping="Wrap" Text="Copy what the columns show now (40 A, 4C, 6.00 mm ...) into the new parameters - empty ones only"/>
            </CheckBox>
            <CheckBox x:Name="opt_reapply" Click="changed">
              <TextBlock TextWrapping="Wrap" Text="Re-apply the templates to their schedules (text typed by hand into schedule cells is lost)"/>
            </CheckBox>
            <CheckBox x:Name="opt_extra" Click="changed">
              <TextBlock TextWrapping="Wrap" Text="Also add the five JAC_EL_LS and the 24 JCB_LS_P1..P8 parameters to Electrical Circuits + Equipment where no column uses them"/>
            </CheckBox>
          </StackPanel>
          <WrapPanel DockPanel.Dock="Top" Margin="10,8,10,0">
            <Button Content="As found" Click="auto_click"
                    ToolTip="The parameters the cells / headings suggest"/>
            <Button Content="Leave all" Click="leave_click"/>
            <Button Content="Same in the ticked templates" Click="same_click"
                    ToolTip="Copy these choices to the ticked templates that have the same heading in the same column"/>
          </WrapPanel>
          <TextBlock x:Name="columns_note" DockPanel.Dock="Top" Style="{StaticResource Note}" Margin="10,2,10,4"/>
          <ScrollViewer VerticalScrollBarVisibility="Auto">
            <StackPanel x:Name="columns_panel" Margin="10,0,10,0"/>
          </ScrollViewer>
        </DockPanel>
      </Border>
    </Grid>
  </DockPanel>
</Window>
"""


class ColumnParamsWindow(forms.WPFWindow):
    def __init__(self, plan):
        self._ready = False
        forms.WPFWindow.__init__(self, CP_XAML, literal_string=True)
        from System.Windows import TextWrapping, Thickness
        from System.Windows.Controls import CheckBox, TextBlock
        self.version_text.Text = VERSION
        self.plan = plan
        self.result = None
        self.focus_col = None
        self.states = {}
        self.combos = []
        self.template_checks = []
        for entry in plan[u"templates"]:
            check = CheckBox()
            label = TextBlock()
            label.TextWrapping = TextWrapping.Wrap
            check.Content = label
            check.IsChecked = entry[u"changes"] > 0
            check.Margin = Thickness(0, 3, 0, 3)
            check.Click += self.template_clicked
            self.template_checks.append((check, entry, label))
            self.templates_panel.Children.Add(check)
        self.preview_box.ItemsSource = [e[u"item"].display
                                        for e in plan[u"templates"]]
        start = [k for k, e in enumerate(plan[u"templates"])
                 if e[u"changes"]]
        self.preview_box.SelectedIndex = start[0] if start else (
            0 if plan[u"templates"] else -1)
        self.opt_copy.IsChecked = True
        self.opt_reapply.IsChecked = True
        self.opt_extra.IsChecked = False
        self.opt_body.IsChecked = True
        self.opt_header.IsChecked = True
        self.build_columns()
        self._ready = True
        self.refresh()

    # ---- helpers -----------------------------------------------------------
    def entry(self):
        index = self.preview_box.SelectedIndex
        entries = self.plan[u"templates"]
        return entries[index] if 0 <= index < len(entries) else None

    def state_text(self, name):
        key = (name or u"").lower()
        if key not in self.states:
            try:
                self.states[key] = name_state_text(name, self.plan[u"like"])
            except Exception:
                self.states[key] = u""
        return self.states[key]

    def build_columns(self):
        from System.Windows import FontWeights, TextWrapping, Thickness
        from System.Windows.Controls import ComboBox, StackPanel, TextBlock
        self.columns_panel.Children.Clear()
        self.combos = []
        self.focus_col = None
        entry = self.entry()
        if entry is None:
            self.columns_note.Text = u"No panel schedule template in this " \
                u"project."
            return
        if not entry[u"columns"]:
            self.columns_note.Text = u"No circuit table columns found in " \
                u"this template."
            return
        self.columns_note.Text = (
            u"{}: {} columns. Pick a parameter, type a new name (made like "
            u"{}), or {}. Click a list to see its column in blue.".format(
                element_name(entry[u"item"].element),
                len(entry[u"columns"]), self.plan[u"like"], LEAVE_TEXT))
        choices = [LEAVE_TEXT] + list(self.plan[u"names"])
        for col in entry[u"columns"]:
            block = StackPanel()
            block.Margin = Thickness(0, 4, 0, 8)
            head = TextBlock()
            head.Text = u"Column {}   {}".format(
                col[u"number"], col[u"heading"] or u"(no heading)")
            head.FontWeight = FontWeights.SemiBold
            head.TextWrapping = TextWrapping.Wrap
            now = TextBlock()
            now.Text = u"now: {}{}".format(
                col[u"now"] or u"(empty)",
                u"   |   header: {}".format(col[u"header"])
                if col.get(u"header") else u"")
            now.FontSize = 11
            now.Foreground = wpf_brush((91, 107, 132))
            now.TextWrapping = TextWrapping.Wrap
            combo = ComboBox()
            combo.IsEditable = True
            combo.ItemsSource = choices
            combo.Margin = Thickness(0, 2, 0, 0)
            chosen = entry[u"map"].get(col[u"col"])
            if chosen and chosen in choices:
                combo.SelectedItem = chosen
            elif chosen:
                combo.Text = chosen
            else:
                combo.SelectedIndex = 0
            state = TextBlock()
            state.FontSize = 11
            state.TextWrapping = TextWrapping.Wrap
            state.Text = self.state_text(chosen) if chosen else u""
            combo.SelectionChanged += self.combo_changed
            combo.LostFocus += self.combo_typed
            combo.GotFocus += self.combo_focus
            for child in (head, now, combo, state):
                block.Children.Add(child)
            self.columns_panel.Children.Add(block)
            self.combos.append((combo, col, state))

    def find(self, sender):
        for combo, col, state in self.combos:
            if combo is sender:
                return combo, col, state
        return None, None, None

    def set_choice(self, col, state, value):
        entry = self.entry()
        if entry is None:
            return
        value = (value or u"").strip()
        if not value or value == LEAVE_TEXT:
            entry[u"map"].pop(col[u"col"], None)
            state.Text = u""
        else:
            entry[u"map"][col[u"col"]] = value
            state.Text = self.state_text(value)
        if self._ready:
            self.refresh()

    def chosen_jobs(self):
        return [(e[u"item"], dict(e[u"map"])) for check, e, _ in
                self.template_checks if check.IsChecked]

    def refresh(self):
        entry = self.entry()
        if entry is not None:
            data = entry[u"item"].element.GetTableData()
            marks = column_marks(data, entry[u"map"], self.focus_col,
                                 bool(self.opt_body.IsChecked),
                                 bool(self.opt_header.IsChecked))
            changing = [k for k, m in marks.items()
                        if m[0] == MARK_COLUMN or (
                            m[0] == MARK_FOCUS and m[1])]
            change = len(changing)
            in_header = len([k for k in changing if k[0] == u"Header"])
            self.preview_host.Content = draw_table(data, None, marks)
            ticked = any(check.IsChecked for check, e, _ in
                         self.template_checks if e is entry)
            self.preview_note.Text = (
                u"{} cell(s) of {} get a new parameter ({} in the header)"
                u"{}. Point at a coloured cell to see what it shows now "
                u"and after.".format(
                    change, element_name(entry[u"item"].element), in_header,
                    u"" if ticked else
                    u" - but this template is NOT ticked, so it stays as "
                    u"it is"))
        else:
            self.preview_host.Content = message_block(
                u"No template to preview.")
            self.preview_note.Text = u""
        for check, e, label in self.template_checks:
            count = len([n for n in e[u"map"].values() if n])
            label.Text = u"{}   ({} column{})".format(
                element_name(e[u"item"].element), count,
                u"" if count == 1 else u"s")
        jobs = self.chosen_jobs()
        columns = sum(len([n for n in m.values() if n]) for _, m in jobs)
        self.apply_button.Content = u"Apply ({} column{} in {} " \
            u"template{})".format(columns, u"" if columns == 1 else u"s",
                                  len(jobs), u"" if len(jobs) == 1 else u"s")
        where = bool(self.opt_body.IsChecked) or \
            bool(self.opt_header.IsChecked)
        self.apply_button.IsEnabled = (columns > 0 and where) or \
            bool(self.opt_extra.IsChecked)

    # ---- events ------------------------------------------------------------
    def combo_changed(self, sender, args):
        combo, col, state = self.find(sender)
        if combo is None or not self._ready:
            return
        item = combo.SelectedItem
        if item is not None:
            self.set_choice(col, state, item)

    def combo_typed(self, sender, args):
        combo, col, state = self.find(sender)
        if combo is None or not self._ready:
            return
        current = self.entry()[u"map"].get(col[u"col"]) or LEAVE_TEXT
        text = (combo.Text or u"").strip()
        if text != current:
            self.set_choice(col, state, text)

    def combo_focus(self, sender, args):
        combo, col, state = self.find(sender)
        if combo is None or not self._ready or \
                self.focus_col == col[u"col"]:
            return
        self.focus_col = col[u"col"]
        self.refresh()

    def changed(self, sender, args):
        if self._ready:
            self.refresh()

    def preview_changed(self, sender, args):
        if self._ready:
            self._ready = False
            self.build_columns()
            self._ready = True
            self.refresh()

    def template_clicked(self, sender, args):
        for k, (check, _, _) in enumerate(self.template_checks):
            if check is sender and self.preview_box.SelectedIndex != k:
                self._ready = False
                self.preview_box.SelectedIndex = k
                self.build_columns()
                self._ready = True
        self.changed(sender, args)

    def rebuild(self, message):
        self._ready = False
        self.build_columns()
        self._ready = True
        self.refresh()
        self.status_text.Text = message

    def auto_click(self, sender, args):
        entry = self.entry()
        if entry is not None:
            entry[u"map"] = dict((col[u"col"], col[u"auto"])
                                 for col in entry[u"columns"] if col[u"auto"])
            self.rebuild(u"Columns set back to what was found.")

    def leave_click(self, sender, args):
        entry = self.entry()
        if entry is not None:
            entry[u"map"] = {}
            self.rebuild(u"All columns of this template left as they are.")

    def same_click(self, sender, args):
        source = self.entry()
        if source is None:
            return
        heads = dict((col[u"col"], norm(col[u"heading"]))
                     for col in source[u"columns"])
        templates = 0
        for check, entry, _ in self.template_checks:
            if entry is source or not check.IsChecked:
                continue
            other = dict((col[u"col"], norm(col[u"heading"]))
                         for col in entry[u"columns"])
            same = [c for c, key in heads.items()
                    if key and other.get(c) == key]
            for c in same:
                if source[u"map"].get(c):
                    entry[u"map"][c] = source[u"map"][c]
                else:
                    entry[u"map"].pop(c, None)
            templates += 1 if same else 0
        self.refresh()
        self.status_text.Text = u"Choices copied to {} ticked template(s) " \
            u"(columns with the same heading in the same place).".format(
                templates)

    def apply_click(self, sender, args):
        jobs = self.chosen_jobs()
        for _, mapping in jobs:
            for name in mapping.values():
                bad = [ch for ch in name or u"" if ch in PARAMS_BAD_CHARS]
                if bad:
                    self.status_text.Text = u"'{}': Revit does not allow {} " \
                        u"in parameter names.".format(name, u" ".join(bad))
                    return
        body_on = bool(self.opt_body.IsChecked)
        header_on = bool(self.opt_header.IsChecked)
        if not body_on and not header_on:
            if not self.opt_extra.IsChecked:
                self.status_text.Text = u"Tick Circuit rows and / or " \
                    u"Header to say where the parameters go."
                return
            jobs = []
        if not any(m for _, m in jobs) and not self.opt_extra.IsChecked:
            return
        self.result = {u"jobs": jobs,
                       u"extra": bool(self.opt_extra.IsChecked),
                       u"copy": bool(self.opt_copy.IsChecked),
                       u"reapply": bool(self.opt_reapply.IsChecked),
                       u"body": body_on, u"header": header_on}
        self.Close()

    def close_click(self, sender, args):
        self.Close()


def run_params_only():
    """Column Parameters button: a window with every template, a preview
    of it and its circuit table columns; for each column you pick the
    parameter (found from its cells / heading: NO. CABLES -> NoOfRuns,
    WIRE SIZE -> PhaseCableSize, <JCB_LS_P1-Name> ...), or type a new
    name. Apply makes them shared parameters like JAC_EL_LS_CableType on
    Electrical Circuits + Electrical Equipment and links the columns.
    Plain lists if the window cannot open."""
    title = u"Column Parameters"
    bind()
    units_reset()
    items = all_items()
    try:
        plan = columns_plan(items)
        window = ColumnParamsWindow(plan)
    except Exception:
        output.print_md(u"Column Parameters window could not open - using "
                        u"the lists instead.")
        output.print_code(traceback.format_exc())
        run_params_lists()
        return
    window.ShowDialog()
    choice = window.result
    if not choice:
        return
    try:
        changed, cells, ready = apply_columns(choice)
    except Exception as error:
        output.print_md(u"### Column Parameters stopped with an error")
        output.print_code(traceback.format_exc())
        forms.alert(u"Stopped with an error - nothing was changed:\n\n{}"
                    .format(error), title=title)
        return
    forms.alert(u"{} parameter(s) on Electrical Circuits + Electrical "
                u"Equipment; {} cell(s) linked in {} template(s). The "
                u"output window shows each column and what the saved "
                u"template kept. One undo step (Ctrl+Z).".format(
                    ready, cells, changed), title=title)


def run_params_menu():
    """Step-by-step Column parameters (when the window cannot open)."""
    config = script.get_config()
    s = Settings()
    s.mode = u"params"
    s.params_model = config.get_option("params_model", PARAMS_MODEL)
    s.params_specs = params_specs_parse(config.get_option(
        PARAMS_CONFIG, params_specs_text(PARAMS_DEFAULTS))) or \
        list(PARAMS_DEFAULTS)
    s.params_cells = bool(config.get_option("params_cells", True))
    trouble = params_problem(s)
    if trouble:
        forms.alert(trouble, title=TITLE)
        return
    items = all_items()
    templates = [i for i in items if i.is_template]
    chosen = forms.SelectFromList.show(
        [i.display for i in templates], multiselect=True,
        button_name=u"Add parameters",
        title=u"Templates - {} like {}".format(
            u", ".join(n for _, n in params_specs(s)), s.params_model))
    if not chosen:
        return
    done = apply_params(items, [i for i in templates if i.display in chosen],
                        s)
    forms.alert(u"{} template(s) changed. Details in the output window."
                .format(done), title=TITLE)


# =============================================================================
# Cable data from Excel - the Cable sheet into the circuit parameters
# -----------------------------------------------------------------------------
# Reads a workbook (.xlsx / .xlsm, or .csv) with a CIRCUIT/FEEDER NO. column
# and cable columns, finds every Revit circuit whose Load Name is that
# feeder (BB-C1-05, MCC-C1-B01-02 ...) and writes the values into the
# circuit parameters that the panel schedule columns show:
#     PHASE CABLE SIZE  -> JAC_EL_LS_PhaseCableSize
#     ECC CABLE SIZE    -> JAC_EL_LS_ECCCableSize
#     CABLE TYPE        -> JAC_EL_LS_CableType
#     NO OF RUNS        -> JAC_EL_LS_NoOfRuns
#     NO OF CORES       -> JAC_EL_LS_NoOfCores    (when the sheet has it)
#     BREAKER RATING    -> JAC_EL_LS_BreakerRating
# Excel headings are matched by their words (case, spaces, (mm2) ignored);
# load names ignoring case, spaces and dashes. Empty Excel cells never clear
# a Revit value. Missing parameters can be added (same settings as
# JAC_EL_LS_CableType, Electrical Circuits + Equipment). Read with plain zip
# + XML - Excel itself is not needed. One undo step.
# =============================================================================
CABLE_COLUMNS = [(u"PHASE CABLE SIZE", u"JAC_EL_LS_PhaseCableSize"),
                 (u"ECC CABLE SIZE", u"JAC_EL_LS_ECCCableSize"),
                 (u"CABLE TYPE", u"JAC_EL_LS_CableType"),
                 (u"NO OF RUNS", u"JAC_EL_LS_NoOfRuns"),
                 (u"NO OF CORES", u"JAC_EL_LS_NoOfCores"),
                 (u"BREAKER RATING", u"JAC_EL_LS_BreakerRating")]
CABLE_KEYS = ((u"circuit", u"feeder"), (u"feeder", u"no"),
              (u"circuit", u"no"), (u"load", u"name"))
CABLE_SKIP_NAMES = (u"SPARE", u"SPACE", u"")
# INCOMER rows of the Excel table: the board's own cable (its header).
CABLE_INCOMER_WORDS = (u"incom",)            # INCOMER, INCOMING, MAIN INCOMER
CABLE_INCOMER_KEYS = (u"ic", u"mains")       # whole cell only: I/C, MAINS
CABLE_OUTGOING_WORDS = (u"outgo",)           # OUTGOING title row
CABLE_FROM_WORDS = (u"from", u"fedby", u"suppliedby", u"source")
CABLE_TITLE = u"Cable Data from Excel"
_XL_CELL = re.compile(r'<c\b([^>]*?)(?:/>|>(.*?)</c>)', re.S)
_XL_ATTR = re.compile(r'([\w:]+)="([^"]*)"')
_XL_TEXT = re.compile(r'<t\b[^>]*>(.*?)</t>', re.S)


def _xl_chr(code):
    try:
        return unichr(code)          # IronPython 2.7
    except NameError:
        return chr(code)


def _xl_unescape(text):
    text = re.sub(u"&#x([0-9a-fA-F]+);",
                  lambda m: _xl_chr(int(m.group(1), 16)), text)
    text = re.sub(u"&#([0-9]+);", lambda m: _xl_chr(int(m.group(1))), text)
    return (text.replace(u"&lt;", u"<").replace(u"&gt;", u">")
            .replace(u"&quot;", u'"').replace(u"&apos;", u"'")
            .replace(u"&amp;", u"&"))


def _xl_col(letters):
    index = 0
    for ch in letters.upper():
        index = index * 26 + (ord(ch) - 64)
    return index


def _xl_text(archive, name):
    """UTF-8 text of a file in the workbook. IronPython gives the raw bytes
    as text, so decode always (else a degree sign comes out as two odd
    characters)."""
    data = archive.read(name)
    try:
        return data.decode("utf-8")
    except (UnicodeError, AttributeError):
        return data


def _xl_cells(xml, shared):
    """{(row, col): text} of one worksheet (1-based)"""
    cells = {}
    for match in _XL_CELL.finditer(xml):
        attrs = dict(_XL_ATTR.findall(match.group(1)))
        ref = attrs.get("r")
        if not ref:
            continue
        letters = re.match(r"[A-Z]+", ref).group(0)
        r, c = int(ref[len(letters):]), _xl_col(letters)
        body = match.group(2) or u""
        kind = attrs.get("t", "n")
        if kind == "inlineStr":
            value = u"".join(_xl_unescape(t) for t in _XL_TEXT.findall(body))
        else:
            v = re.search(r"<v>(.*?)</v>", body, re.S)
            value = _xl_unescape(v.group(1)) if v else u""
            if kind == "s" and value:
                value = shared[int(value)]
            elif kind in ("n", "") and value:
                try:
                    number = float(value)
                    value = (u"{}".format(int(number))
                             if number == int(number)
                             else u"{}".format(round(number, 6)))
                except ValueError:
                    pass
            elif kind == "b":
                value = u"TRUE" if value == u"1" else u"FALSE"
        cells[(r, c)] = value
    return cells


def read_workbook(path):
    """{sheet name: {(row, col): text}} - .xlsx / .xlsm (zip + XML, no
    Excel needed) or .csv (one sheet)."""
    import io
    import os
    import zipfile
    if path.lower().endswith(u".csv"):
        import csv
        with io.open(path, "r", encoding="utf-8-sig") as f:
            text = f.read()
        dialect = csv.excel
        if text.count(u";") > text.count(u","):
            class _Semi(csv.excel):
                delimiter = ";"
            dialect = _Semi
        cells = {}
        for r, line in enumerate(csv.reader(text.splitlines(), dialect), 1):
            for c, value in enumerate(line, 1):
                cells[(r, c)] = value
        return {os.path.splitext(os.path.basename(path))[0]: cells}
    archive = zipfile.ZipFile(path, "r")
    try:
        names = archive.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in re.findall(r"<si>(.*?)</si>",
                                 _xl_text(archive, "xl/sharedStrings.xml"),
                                 re.S):
                shared.append(u"".join(_xl_unescape(t)
                                       for t in _XL_TEXT.findall(si)))
        workbook = _xl_text(archive, "xl/workbook.xml")
        rels = _xl_text(archive, "xl/_rels/workbook.xml.rels")
        targets = {}
        for m in re.finditer(r"<Relationship\b([^>]*)/?>", rels):
            attrs = dict(_XL_ATTR.findall(m.group(1)))
            if "Id" in attrs and "Target" in attrs:
                targets[attrs["Id"]] = attrs["Target"]
        sheets = {}
        for m in re.finditer(r"<sheet\b([^>]*)/>", workbook):
            attrs = dict(_XL_ATTR.findall(m.group(1)))
            rid = attrs.get("r:id") or next(
                (v for k, v in attrs.items() if k.endswith("id") and
                 v.startswith("rId")), None)
            if rid not in targets:
                continue
            target = targets[rid].lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            if target not in names:
                continue
            sheets[_xl_unescape(attrs.get("name", target))] = _xl_cells(
                _xl_text(archive, target), shared)
    finally:
        archive.close()
    return sheets


def cable_words_match(words, heading_key):
    keys = [norm(w) for w in re.split(r"\s+", words) if norm(w)]
    return bool(keys) and all(k in heading_key for k in keys)


# Columns read only to check the match (never written):
# (heading word sets - any one set, all its words in the heading, key)
CABLE_CHECK_COLUMNS = [
    (((u"circuit", u"no"), (u"way", u"no"), (u"cct", u"no")), u"circuit"),
    (((u"sptp",), (u"tpsp",), (u"pole",), (u"spdptp",)), u"poles"),
    (((u"rph",), (u"rphase",), (u"redphase",), (u"l1",)), u"r"),
    (((u"yph",), (u"yphase",), (u"yellowphase",), (u"l2",)), u"y"),
    (((u"bph",), (u"bphase",), (u"bluephase",), (u"l3",)), u"b"),
    (((u"tcl", u"kva"), (u"total", u"kva"), (u"connected", u"kva"),
      (u"apparent",)), u"kva"),
    (((u"tcl",), (u"total", u"kw"), (u"connected", u"kw"), (u"total",),
      (u"trueload",)), u"kw"),
]
# label cells of the board info rows above a table (value: next cell)
CABLE_INFO_LABELS = (
    ((u"paneltag",), (u"panelname",), (u"boardtag",), (u"boardname",),
     (u"dbtag",), (u"dbname",), (u"tagno",)), u"panel")
CABLE_FED_LABELS = (((u"fedfrom",), (u"suppliedfrom",), (u"feedfrom",)),
                    u"fed")


def cable_any_words(sets, key):
    return any(all(w in key for w in words) for words in sets)


def cable_heading_map(cells, row_cols, r):
    """Row r as the heading row of a feeder table (headings may go on in
    the next 2 rows: CABLE SIZE over NO OF RUNS / PHASE CABLE SIZE ...)
    -> dict(key_col, columns, checks, unused, last) or None"""
    heads = dict((c, (cells.get((r, c)) or u"").strip())
                 for c in row_cols.get(r, []))
    heads = dict((c, v) for c, v in heads.items() if v)
    key_col = None
    for words in CABLE_KEYS:          # CIRCUIT/FEEDER before CIRCUIT NO.
        for c in sorted(heads):
            if all(w in norm(heads[c]) for w in words):
                key_col = c
                break
        if key_col is not None:
            break
    if key_col is None:
        return None
    last = r

    def heading_like(text):
        key = norm(text)
        return key and (
            any(cable_words_match(w, key) for w, _ in CABLE_COLUMNS) or
            any(cable_any_words(sets, key)
                for sets, _ in CABLE_CHECK_COLUMNS) or
            key in (u"cablesize", u"eccsize", u"connectedload", u"kw",
                    u"kva", u"mm2", u"a"))

    for rr in (r + 1, r + 2):         # sub-heading rows
        if (cells.get((rr, key_col)) or u"").strip():
            break
        texts = [(cells.get((rr, c)) or u"") for c in row_cols.get(rr, [])]
        texts = [t for t in texts if t.strip()]
        if texts and any(heading_like(t) for t in texts) and \
                not cable_incomer_row(u"", texts):
            last = rr
        else:
            break
    stacks = {}
    for rr in range(r, last + 1):
        for c in row_cols.get(rr, []):
            text = (cells.get((rr, c)) or u"").strip()
            if text:
                stacks.setdefault(c, []).append(text)
    columns, checks, used, unused = [], [], set(), []
    for c in sorted(stacks):
        if c == key_col:
            continue
        done = False
        for text in reversed(stacks[c]):      # the lowest heading first
            key = norm(text)
            for words, name in CABLE_COLUMNS:
                if name not in used and cable_words_match(words, key):
                    columns.append((c, text, name))
                    used.add(name)
                    done = True
                    break
            if done:
                break
            for sets, name in CABLE_CHECK_COLUMNS:
                if name not in used and cable_any_words(sets, key):
                    checks.append((c, text, name))
                    used.add(name)
                    done = True
                    break
            if done:
                break
        if not done:
            unused.append(u" / ".join(stacks[c]))
    if u"JAC_EL_LS_PhaseCableSize" not in used:   # a lone CABLE SIZE column
        for c in sorted(stacks):
            if len(stacks[c]) == 1 and norm(stacks[c][0]).startswith(
                    u"cablesize") and c not in [x[0] for x in columns]:
                columns.append((c, stacks[c][0], u"JAC_EL_LS_PhaseCableSize"))
                unused = [u for u in unused if u != stacks[c][0]]
                break
    if not columns:
        return None
    return {u"key_col": key_col, u"key_text": heads[key_col],
            u"columns": columns, u"checks": checks, u"unused": unused,
            u"last": last}


def cable_info_value(cells, row_cols, rr, label_sets):
    """'Panel Tag No. | SMDB-A1-G01-KIT1' -> 'SMDB-A1-G01-KIT1' or None"""
    cols = sorted(row_cols.get(rr, []))
    for i, c in enumerate(cols):
        key = norm(cells.get((rr, c)))
        if not key or len(key) > 24 or not cable_any_words(label_sets, key):
            continue
        text = (cells.get((rr, c)) or u"").strip()
        if u":" in text and text.split(u":", 1)[1].strip():
            return text.split(u":", 1)[1].strip()
        for c2 in cols[i + 1:]:
            value = (cells.get((rr, c2)) or u"").strip()
            if value:
                return value
    return None


def cable_table(cells):
    """The feeder table(s) of one sheet -> dict or None:
    {'header_row', 'key_col', 'key_text', 'columns': [(col, heading,
    parameter)], 'checks': [(col, heading, key)], 'rows': [(excel row,
    feeder, {parameter: value})], 'info': {excel row: {'panel', 'fed',
    'circuit', 'poles', 'r', 'y', 'b', 'kw', 'kva'}}, 'incomers': [...],
    'unused': [headings not used], 'panels': [panel tags]}
    A heading row repeated lower down (an OUTGOING table under the INCOMER
    one, the next board) starts again with its own columns. Panel Tag No.
    / Fed From rows give the board of the rows below them."""
    if not cells:
        return None
    max_row = max(r for r, _ in cells)
    row_cols = {}
    for (r2, c2) in cells:
        row_cols.setdefault(r2, []).append(c2)
    first = None
    data_rows, empty, incomers, info = [], 0, [], {}
    all_columns, all_checks, unused, panels = [], [], [], []
    seen_cols = set()
    current = None
    panel = fed = None
    titles = []
    incoming = False                 # under an INCOMING title row
    rr = 0
    while rr < max_row:
        rr += 1
        found = cable_info_value(cells, row_cols, rr, CABLE_INFO_LABELS[0])
        if found:
            panel, fed, incoming = found, None, False
            if found not in panels:
                panels.append(found)
        found = cable_info_value(cells, row_cols, rr, CABLE_FED_LABELS[0])
        if found:
            fed = found
        heading = cable_heading_map(cells, row_cols, rr)
        if heading is not None:
            current = heading
            if first is None:
                first = (rr, heading)
            for col in heading[u"columns"]:
                if col[2] not in seen_cols:
                    seen_cols.add(col[2])
                    all_columns.append(col)
            for col in heading[u"checks"]:
                if (u"check", col[2]) not in seen_cols:
                    seen_cols.add((u"check", col[2]))
                    all_checks.append(col)
            for text in heading[u"unused"]:
                if text not in unused:
                    unused.append(text)
            rr = heading[u"last"]
            continue
        if current is None:
            text = u" ".join((cells.get((rr, c)) or u"").strip()
                             for c in sorted(row_cols.get(rr, [])))
            if text.strip():
                titles.append(text.strip())
            continue
        key_col = current[u"key_col"]
        value_cols = set(c for c, _, _ in current[u"columns"])
        check_cols = set(c for c, _, _ in current[u"checks"])
        feeder = (cells.get((rr, key_col)) or u"").strip()
        texts = [(cells.get((rr, c)) or u"").strip()
                 for c in sorted(row_cols.get(rr, []))
                 if c not in value_cols and c not in check_cols]
        texts = [t for t in texts if t]
        values = {}
        for c, _, name in current[u"columns"]:
            value = (cells.get((rr, c)) or u"").replace(
                u"\r\n", u" ").replace(u"\n", u" ").strip()
            if value and norm(value):        # '-' / '--' = nothing
                values[name] = value
        facts = {u"panel": panel, u"fed": fed}
        for c, _, name in current[u"checks"]:
            value = (cells.get((rr, c)) or u"").strip()
            if value:
                facts[name] = value
        marked = cable_incomer_row(feeder, texts + [
            facts.get(u"circuit") or u""])
        if not values:
            if marked:
                incoming = True          # INCOMING title row
            elif any(w in norm(t) for t in texts
                     for w in CABLE_OUTGOING_WORDS):
                incoming = False
            if texts:
                titles.append(u" ".join(texts))
            if feeder and not marked:
                empty += 1       # sub-title, spare or feeder without data
            continue
        if marked or incoming:
            incomers.append({u"row": rr, u"feeder": feeder,
                             u"texts": texts, u"titles": list(titles),
                             u"values": values, u"info": facts,
                             u"at": len(data_rows)})
            incoming = False     # one incomer per INCOMING title
            titles = []
            continue
        if not feeder or feeder.strip().upper() in CABLE_SKIP_NAMES:
            if feeder:
                empty += 1
            continue
        titles = []
        info[rr] = facts
        data_rows.append((rr, feeder, values))
    if first is None:
        return None
    return {u"header_row": first[0], u"key_col": first[1][u"key_col"],
            u"key_text": first[1][u"key_text"], u"columns": all_columns,
            u"checks": all_checks, u"rows": data_rows, u"info": info,
            u"unused": unused, u"empty": empty, u"incomers": incomers,
            u"panels": panels}


def cable_incomer_row(feeder, texts):
    """True when the row is an INCOMER / INCOMING row: the feeder cell
    says so, or (feeder cell empty) another text cell does, or another
    cell is just INCOMER / MAIN INCOMER (not 'Incoming water pump' next to
    a feeder name)."""
    key = norm(feeder)
    if key in CABLE_INCOMER_KEYS or any(w in key
                                        for w in CABLE_INCOMER_WORDS):
        return True
    for text in texts:
        other = norm(text)
        if not any(w in other for w in CABLE_INCOMER_WORDS):
            continue
        if not key or re.sub(u"^main", u"", other) in (
                u"incomer", u"incoming", u"incomers", u"incomersupply",
                u"incomingsupply", u"incomingfeeder", u"incomercable"):
            return True
    return False


def boards_by_name():
    """{load key of the Panel Name: [board]} of all Electrical Equipment"""
    out = {}
    for board in DB.FilteredElementCollector(doc).OfCategory(
            DB.BuiltInCategory.OST_ElectricalEquipment) \
            .WhereElementIsNotElementType():
        key = load_key(els_panel_name(board))
        if key:
            out.setdefault(key, []).append(board)
    return out


def cable_name_hint(text, boards):
    """Board named in a text: 'INCOMER DB-01' / 'DB-01' -> [board]; texts
    saying where it is fed FROM are not used."""
    key = norm(text)
    if not key or any(w in key for w in CABLE_FROM_WORDS):
        return []
    plain = re.sub(r"(?i)\b(main|incomer|incoming|incomers|supply|i/c|"
                   r"panel|board|to|for|of|name|tag|no)\b[\s:.\-]*", u" ",
                   text)
    for candidate in (text, plain):
        found = boards.get(load_key(candidate))
        if found:
            return found
    return []


CABLE_SIMILAR = 0.90       # close Load Name: 90 % alike or more
CABLE_LOAD_TOL = 1.0       # loads match within +/- 1 kW (kVA)
CABLE_POLES = {u"sp": 1, u"spn": 1, u"1p": 1, u"1pn": 1, u"dp": 2,
               u"2p": 2, u"tp": 3, u"tpn": 3, u"3p": 3, u"3pn": 3,
               u"4p": 3, u"fp": 3}
CABLE_WRITE = u"Write"
CABLE_CHECK = u"Write - check"
CABLE_CLOSE = u"Close match"
CABLE_MISSING = u"Not found"
CABLE_TWICE = u"Listed twice"
CABLE_INCOMER = u"Incomer -> board"
CABLE_WRITES = (CABLE_WRITE, CABLE_CHECK, CABLE_CLOSE, CABLE_TWICE,
                CABLE_INCOMER)


def cable_num(text):
    """'40 A' -> 40.0, '10.00 mm' -> 10.0, '' / '-' -> None"""
    match = re.search(r"-?[0-9]+(?:[.,][0-9]+)?", text or u"")
    if not match:
        return None
    try:
        return float(match.group(0).replace(u",", u"."))
    except ValueError:
        return None


def cable_kw(value):
    """Revit internal power -> kW (kVA)"""
    if value is None:
        return None
    try:
        return DB.UnitUtils.ConvertFromInternalUnits(
            value, DB.UnitTypeId.Watts) / 1000.0
    except Exception:
        pass
    try:
        return DB.UnitUtils.ConvertFromInternalUnits(
            value, DB.DisplayUnitType.DUT_WATTS) / 1000.0
    except Exception:
        return value / 10.763910416709722 / 1000.0


def cable_ratio(a, b):
    """How alike two load keys are (0..1); names with other numbers
    (KIT1 / KIT2, DB-01 / DB-10) are never close."""
    if not a or not b:
        return 0.0
    if re.findall(u"[0-9]+", a) != re.findall(u"[0-9]+", b):
        return min(difflib.SequenceMatcher(None, a, b).quick_ratio(),
                   CABLE_SIMILAR - 0.01)
    matcher = difflib.SequenceMatcher(None, a, b)
    if matcher.real_quick_ratio() < CABLE_SIMILAR or \
            matcher.quick_ratio() < CABLE_SIMILAR:
        return matcher.quick_ratio() * 0.5
    return matcher.ratio()


class CableMatch(object):
    """The Revit circuits and boards, and how an Excel row is matched to
    them: Load Name, else a close name (90 %) / the same panel and circuit
    no. / the circuit feeding the board of that name - always cross-checked
    with the panel tag, circuit no., poles, breaker and loads (+/- 1 kW)."""

    def __init__(self, fuzzy=True):
        self.fuzzy = fuzzy
        self.circuits = circuits_by_load_name()
        self.boards = boards_by_name()
        self.all = [(system, key) for key, systems in self.circuits.items()
                    for system in systems]
        self._facts = {}
        self._feeding = None
        self._cache = {}

    def get(self, key, default=None):       # old dict use: exact names
        return self.circuits.get(key, default)

    def __contains__(self, key):
        return key in self.circuits

    def feeding(self):
        """{board key: [circuits feeding it]}"""
        if self._feeding is None:
            self._feeding = {}
            for system, _ in self.all:
                for key in self.facts(system)[u"feeds"]:
                    self._feeding.setdefault(key, []).append(system)
        return self._feeding

    def facts(self, system):
        key = id_value(system.Id)
        if key in self._facts:
            return self._facts[key]

        def get(name):
            try:
                return getattr(system, name)
            except Exception:
                return None
        base = get(u"BaseEquipment")
        panel = els_panel_name(base) if base is not None else (
            get(u"PanelName") or u"")
        facts = {u"name": get(u"LoadName") or u"", u"panel": panel,
                 u"panel_key": load_key(panel),
                 u"number": get(u"CircuitNumber") or u"",
                 u"poles": get(u"PolesNumber"), u"rating": get(u"Rating"),
                 u"feeds": [load_key(els_panel_name(b))
                            for b in fed_equipment(system)]}
        for out, prop in ((u"r", u"TrueLoadPhaseA"),
                          (u"y", u"TrueLoadPhaseB"),
                          (u"b", u"TrueLoadPhaseC"), (u"kw", u"TrueLoad"),
                          (u"ra", u"ApparentLoadPhaseA"),
                          (u"ya", u"ApparentLoadPhaseB"),
                          (u"ba", u"ApparentLoadPhaseC"),
                          (u"kva", u"ApparentLoad")):
            facts[out] = cable_kw(get(prop))
        self._facts[key] = facts
        return facts

    def checks(self, system, info, values, feeder_key=None):
        """[(what, True / False, text)] - only what the Excel row has"""
        facts = self.facts(system)
        out = []
        panel = (info or {}).get(u"panel")
        if panel:
            ok = facts[u"panel_key"] == load_key(panel) or cable_ratio(
                facts[u"panel_key"], load_key(panel)) >= CABLE_SIMILAR
            out.append((u"panel", ok, u"panel {}{}".format(
                facts[u"panel"] or u"?",
                u"" if ok else u" (Excel {})".format(panel))))
        if feeder_key and feeder_key in self.boards:
            ok = feeder_key in facts[u"feeds"]
            out.append((u"feeds", ok, u"feeds {}".format(
                u", ".join(facts[u"feeds"]) or u"no board") + (
                u"" if ok else u" (Excel: the board {})".format(
                    feeder_key))))
        number = (info or {}).get(u"circuit")
        if number and facts[u"number"]:
            ok = norm(number) == norm(facts[u"number"])
            out.append((u"circuit", ok, u"circuit no. {}{}".format(
                facts[u"number"], u"" if ok else u" (Excel {})".format(
                    number))))
        poles = CABLE_POLES.get(norm((info or {}).get(u"poles")))
        if poles and facts[u"poles"]:
            ok = poles == facts[u"poles"]
            out.append((u"poles", ok, u"{} pole(s){}".format(
                facts[u"poles"], u"" if ok else u" (Excel {})".format(
                    info[u"poles"]))))
        breaker = cable_num((values or {}).get(u"JAC_EL_LS_BreakerRating"))
        if breaker and facts[u"rating"]:
            ok = abs(breaker - facts[u"rating"]) < 0.5
            out.append((u"breaker", ok, u"breaker {:g} A{}".format(
                facts[u"rating"], u"" if ok else u" (Excel {:g} A)".format(
                    breaker))))
        excel = dict((k, cable_num((info or {}).get(k)))
                     for k in (u"r", u"y", u"b", u"kw", u"kva"))
        excel = dict((k, v) for k, v in excel.items() if v is not None)
        if excel:
            pairs = {u"r": (u"r", u"ra"), u"y": (u"y", u"ya"),
                     u"b": (u"b", u"ba"), u"kw": (u"kw", u"kva"),
                     u"kva": (u"kva", u"kva")}
            worst = {}
            for k, v in excel.items():
                true, apparent = [facts[x] for x in pairs[k]]
                diffs = [abs(v - x) for x in (true, apparent)
                         if x is not None]
                if diffs:
                    worst[k] = min(diffs)
            if worst:
                big = max(worst.values())
                ok = big <= CABLE_LOAD_TOL
                shown = u"/".join(u"{:.2f}".format(facts[k] or 0.0)
                                  for k in (u"r", u"y", u"b"))
                out.append((u"load", ok, (
                    u"load within {:g} kW".format(CABLE_LOAD_TOL) if ok
                    else u"LOAD differs {:.2f} kW (Revit R/Y/B {} kW, Excel "
                    u"{})".format(big, shown, u"/".join(
                        u"{:g}".format(excel[k]) for k in (u"r", u"y", u"b")
                        if k in excel) or u"{:g}".format(
                            excel.get(u"kw", excel.get(u"kva", 0)))))))
        return out

    def match(self, feeder, info, values):
        """-> dict(found, how, checks, action, note)"""
        key = load_key(feeder)
        cache_key = (key, load_key((info or {}).get(u"panel")),
                     (info or {}).get(u"circuit"), (info or {}).get(u"r"),
                     (values or {}).get(u"JAC_EL_LS_BreakerRating"))
        if cache_key in self._cache:
            return self._cache[cache_key]
        result = self._match(key, info or {}, values or {})
        self._cache[cache_key] = result
        return result

    def _summary(self, checks):
        good = [t for _, ok, t in checks if ok]
        bad = [t for _, ok, t in checks if not ok]
        return good, bad

    def _match(self, key, info, values):
        panel_key = load_key(info.get(u"panel"))
        exact = list(self.circuits.get(key, []))
        if exact and panel_key and len(exact) > 1:
            same = [x for x in exact
                    if self.facts(x)[u"panel_key"] == panel_key]
            exact = same or exact
        if len(exact) > 1:        # same name on several: keep those that fit
            fits = [x for x in exact if all(
                ok for _, ok, _ in self.checks(x, info, values, key))]
            exact = fits or exact
        if exact:
            checks = self.checks(exact[0], info, values, key)
            good, bad = self._summary(checks)
            wrong_panel = any(w == u"panel" and not ok
                              for w, ok, _ in checks)
            if not wrong_panel:
                return {u"found": exact, u"how": u"Load Name",
                        u"checks": checks,
                        u"action": CABLE_CHECK if bad else CABLE_WRITE,
                        u"note": u""}
            # the same name on another panel: look on the Excel panel first
            better = self._close(key, info, values, panel_key) \
                if self.fuzzy else None
            if better and better[u"found"]:
                return better
            if better and better[u"note"]:
                note = better[u"note"]
            else:
                note = u""
            return self._missing(key, u"Load Name only on panel {} - "
                                 u"Excel panel {}; not written{}".format(
                                     u", ".join(sorted(set(
                                         self.facts(x)[u"panel"]
                                         for x in exact))),
                                     info.get(u"panel"),
                                     u" ({})".format(note) if note else u""))
        if not self.fuzzy:
            return self._missing(key, u"")
        return self._close(key, info, values, panel_key) or \
            self._missing(key, u"")

    def _close(self, key, info, values, panel_key):
        candidates = {}
        for system, other in self.all:
            ratio = cable_ratio(key, other)
            if ratio >= CABLE_SIMILAR:
                candidates[id_value(system.Id)] = (system, ratio, u"name")
        number = norm(info.get(u"circuit"))
        if panel_key and number:
            for system, other in self.all:
                facts = self.facts(system)
                if facts[u"panel_key"] == panel_key and \
                        norm(facts[u"number"]) == number:
                    candidates.setdefault(id_value(system.Id), (
                        system, cable_ratio(key, other), u"circuit no."))
        if key in self.boards:
            for system in self.feeding().get(key, []):
                candidates.setdefault(id_value(system.Id), (
                    system, cable_ratio(key, load_key(
                        self.facts(system)[u"name"])), u"board fed"))
        scored, refused = [], []
        for system, ratio, via in candidates.values():
            checks = self.checks(system, info, values, key)
            good, bad = self._summary(checks)
            entry = (len(good), ratio, system, checks, via, bad)
            if not bad and (ratio >= CABLE_SIMILAR or len(good) >= 2):
                scored.append(entry)
            else:
                refused.append(entry)
        scored.sort(key=lambda e: (e[0], e[1]), reverse=True)
        if scored:
            best = scored[0]
            if len(scored) > 1 and scored[1][:2] == best[:2]:
                return self._missing(key, u"several close circuits fit "
                                     u"equally: " + u", ".join(
                                         circuit_label(e[2])
                                         for e in scored[:3]))
            how = u"{} - name {:.0f} % alike".format(
                {u"name": u"close Load Name", u"circuit no.":
                 u"same panel + circuit no.", u"board fed":
                 u"feeds the board of that name"}[best[4]], best[1] * 100)
            return {u"found": [best[2]], u"how": how, u"checks": best[3],
                    u"action": CABLE_CLOSE, u"note": u""}
        if refused:
            refused.sort(key=lambda e: (len(e[5]), -e[1], -e[0]))
            e = refused[0]
            return self._missing(key, u"closest {} ({:.0f} % alike) not "
                                 u"taken: {}".format(
                                     circuit_label(e[2]), e[1] * 100,
                                     u"; ".join(e[5]) or u"too few checks"))
        return None

    def _missing(self, key, note):
        if not note:
            close = difflib.get_close_matches(key, list(self.circuits), n=2,
                                              cutoff=0.8)
            if close:
                note = u"closest: " + u", ".join(
                    self.facts(self.circuits[k][0])[u"name"] or k
                    for k in close)
        return {u"found": [], u"how": u"", u"checks": [],
                u"action": CABLE_MISSING, u"note": note}


def cable_checks_text(checks):
    """'OK: panel, breaker, load | DIFFERENT: poles 1 (Excel TP)'"""
    good = [w for w, ok, _ in checks if ok]
    bad = [t for _, ok, t in checks if not ok]
    parts = []
    if good:
        parts.append(u"OK: " + u", ".join(good))
    if bad:
        parts.append(u"DIFFERENT: " + u"; ".join(bad))
    return u"  |  ".join(parts) or u"-"


def cable_plan(tables, ctx):
    """Every feeder row matched -> [dict(sheet, row, feeder, values, info,
    found, how, checks, action, note, twice)]"""
    seen = {}
    for table in tables:
        for row, feeder, _ in table[u"rows"]:
            info = table.get(u"info", {}).get(row, {})
            seen.setdefault((load_key(info.get(u"panel")),
                             load_key(feeder)), []).append(
                u"{} row {}".format(table[u"sheet"], row))
    out = []
    for table in tables:
        for row, feeder, values in table[u"rows"]:
            info = table.get(u"info", {}).get(row, {})
            result = dict(ctx.match(feeder, info, values))
            where = seen.get((load_key(info.get(u"panel")),
                              load_key(feeder)), [])
            me = u"{} row {}".format(table[u"sheet"], row)
            result[u"twice"] = (u"feeder also in " + u", ".join(
                w for w in where if w != me) + u" - the lower row wins") \
                if len(where) > 1 else u""
            if result[u"twice"] and result[u"found"]:
                result[u"action"] = CABLE_TWICE
            result.update({u"sheet": table[u"sheet"], u"row": row,
                           u"feeder": feeder, u"values": values,
                           u"info": info})
            out.append(result)
    return out


def cable_incomer_board(table, index, ctx):
    """The board an INCOMER row belongs to -> (board or None, how).
    1. the Panel Tag No. above it
    2. the board that most feeders under it (up to the next INCOMER) are
       circuits of
    3. a board named in the row, the title lines above it or the sheet name
    4. INCOMER row with no feeders under it (at the end of its block): the
       board of the feeders above it
    """
    incomers = table[u"incomers"]
    incomer = incomers[index]
    boards = ctx.boards
    tag = (incomer.get(u"info") or {}).get(u"panel")
    if tag:
        found = boards.get(load_key(tag))
        if not found:
            close = [k for k in boards
                     if cable_ratio(load_key(tag), k) >= CABLE_SIMILAR]
            found = boards[close[0]] if len(close) == 1 else None
        if found and len(found) == 1:
            return found[0], u"Panel Tag No. {}".format(tag)
    rows = table[u"rows"]
    start = incomer[u"at"]
    end = incomers[index + 1][u"at"] if index + 1 < len(incomers) \
        else len(rows)

    def vote(group, where):
        votes, by_id = {}, {}
        for row, feeder, values in group:
            info = table.get(u"info", {}).get(row, {})
            for system in ctx.match(feeder, info, values)[u"found"]:
                try:
                    base = system.BaseEquipment
                except Exception:
                    base = None
                if base is None:
                    continue
                key = id_value(base.Id)
                votes[key] = votes.get(key, 0) + 1
                by_id[key] = base
        if not votes:
            return None, None
        best = max(votes, key=lambda k: votes[k])
        return by_id[best], u"{} of the {} feeder(s) {} are circuits of " \
            u"this board".format(votes[best], len(group), where)

    board, how = vote(rows[start:end], u"under it")
    if board is not None:
        return board, how
    hints = [(incomer[u"feeder"], u"named in the row")] + \
        [(t, u"named in the row") for t in incomer[u"texts"]] + \
        [(t, u"named in the title above") for t in
         reversed(incomer[u"titles"])] + \
        [(table[u"sheet"], u"sheet name")]
    for text, how in hints:
        found = cable_name_hint(text, boards)
        if len(found) == 1:
            return found[0], how
    if start == end:
        board, how = vote(rows[incomers[index - 1][u"at"] if index else 0:
                               start], u"above it")
        if board is not None:
            return board, how
    return None, u"no board found - no Panel Tag No., no feeder under it " \
        u"is a Revit circuit, no board name in the row, title or sheet name"


def cable_incomer_checks(board, incomer, ctx):
    """The circuit feeding the board vs the INCOMER row: Fed From (its
    panel), breaker, poles, loads (+/- 1 kW)."""
    supply = ctx.feeding().get(load_key(els_panel_name(board)), [])
    if not supply:
        return []
    info = dict(incomer.get(u"info") or {})
    info[u"panel"] = info.get(u"fed")
    info.pop(u"circuit", None)
    checks = ctx.checks(supply[0], info, incomer[u"values"])
    return [(u"fed from" if w == u"panel" else w, ok,
             t.replace(u"panel ", u"fed from ", 1) if w == u"panel" else t)
            for w, ok, t in checks]


def cable_incomer_plan(tables, ctx):
    """[(table, incomer, board or None, how, checks)] of every INCOMER
    row"""
    out = []
    for table in tables:
        for index, incomer in enumerate(table.get(u"incomers") or []):
            board, how = cable_incomer_board(table, index, ctx)
            checks = cable_incomer_checks(board, incomer, ctx) \
                if board is not None else []
            out.append((table, incomer, board, how, checks))
    return out


def cable_incomer_label(incomer):
    circuit = (incomer.get(u"info") or {}).get(u"circuit") or u""
    texts = [t for t in [incomer[u"feeder"], circuit] + incomer[u"texts"]
             if t and any(w in norm(t) for w in CABLE_INCOMER_WORDS)]
    label = incomer[u"feeder"] or (texts[0] if texts else u"INCOMER")
    return label.strip().rstrip(u":").strip() or u"INCOMER"


def load_key(name):
    """'MCC-C1-B01-02' / 'mcc c1 b01 02' -> 'MCCC1B0102'"""
    return re.sub(r"[^A-Z0-9]", u"", (name or u"").upper())


def circuits_by_load_name():
    """{load key: [circuit]} of every circuit in the model"""
    from Autodesk.Revit.DB.Electrical import ElectricalSystem
    out = {}
    for system in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        name = u""
        try:
            name = system.LoadName or u""
        except Exception:
            try:
                name = system.get_Parameter(
                    DB.BuiltInParameter.RBS_ELEC_CIRCUIT_NAME).AsString() or u""
            except Exception:
                pass
        key = load_key(name)
        if key and name.strip().upper() not in CABLE_SKIP_NAMES:
            out.setdefault(key, []).append(system)
    return out


def circuit_label(system):
    try:
        return u"{} : {}".format(system.PanelName, system.CircuitNumber)
    except Exception:
        return u"circuit {}".format(id_value(system.Id))


def circuit_param(system, name, guid):
    param = None
    if guid is not None:
        try:
            param = system.get_Parameter(guid)
        except Exception:
            param = None
    return param or system.LookupParameter(name)


def cable_set(param, text, overwrite):
    """-> 'set', 'same', 'kept' (has a value, overwrite off)"""
    kind = param.StorageType
    if kind == DB.StorageType.String:
        current = param.AsString() or u""
        if current == text:
            return u"same"
        if current.strip() and not overwrite:
            return u"kept"
        param.Set(text)
        return u"set"
    if kind == DB.StorageType.Integer:
        number = int(round(float(text.replace(u",", u"."))))
        if param.HasValue and param.AsInteger() == number:
            return u"same"
        if param.HasValue and not overwrite:
            return u"kept"
        param.Set(number)
        return u"set"
    if kind == DB.StorageType.Double:
        shown = param.AsValueString() or u""
        if shown == text:
            return u"same"
        number = re.match(r"\s*(-?[0-9]+(?:[.,][0-9]+)?)", shown)
        try:
            if param.HasValue and number and abs(
                    float(number.group(1).replace(u",", u".")) -
                    float(text.replace(u",", u"."))) < 1e-6:
                return u"same"
        except ValueError:
            pass
        if param.HasValue and param.AsDouble() and not overwrite:
            return u"kept"
        if not param.SetValueString(text):
            raise ValueError(u"Revit does not accept '{}'".format(text))
        return u"set"
    raise ValueError(u"parameter type not supported")


def fed_equipment(system):
    """Electrical Equipment (boards) the circuit feeds."""
    out = []
    try:
        elements = list(system.Elements)
    except Exception:
        return out
    equipment = id_value(DB.ElementId(
        DB.BuiltInCategory.OST_ElectricalEquipment))
    for element in elements:
        try:
            if id_value(element.Category.Id) == equipment:
                out.append(element)
        except Exception:
            pass
    return out


def cable_write_values(targets, values, guids, overwrite, counts, problems):
    """values -> the parameters of every (element, label) target"""
    for element, where in targets:
        for name, value in values.items():
            param = circuit_param(element, name, guids.get(name))
            if param is None:
                problems.append(u"{}{} missing".format(where, name))
                continue
            if param.IsReadOnly:
                problems.append(u"{}{} read-only".format(where, name))
                continue
            try:
                counts[cable_set(param, value, overwrite)] += 1
            except Exception as error:
                problems.append(u"{}{} = '{}': {}".format(
                    where, name, value, error))


def cable_counts_text(counts):
    return u"{} written{}{}".format(
        counts[u"set"],
        u", {} same".format(counts[u"same"]) if counts[u"same"] else u"",
        u", {} kept (had a value)".format(counts[u"kept"])
        if counts[u"kept"] else u"")


def cable_import(tables, overwrite, add_params, to_equipment=False,
                 incomers=True, fuzzy=True):
    """Write every table into the circuits (inside its own transaction) -
    with to_equipment also into the boards those circuits feed, with
    incomers the INCOMER rows into the board itself (schedule header).
    add_params: missing parameters made like JAC_EL_LS_CableType and the
    ticked categories (PARAMS_TARGETS) added to existing ones.
    -> (results, notes)"""
    names = cable_param_names(tables)
    notes, results = [], []
    transaction = DB.Transaction(doc, u"Cable data from Excel")
    transaction.Start()
    try:
        guids = {}
        model = PARAMS_MODEL if els_binding(PARAMS_MODEL)[0] is not None \
            else None
        for name in names:
            definition, _ = els_binding(name)
            if add_params:
                try:
                    _, message = ensure_circuit_param(name, model)
                except Exception as error:
                    message = u"not possible - {}".format(error)
                notes.append(u"**{}**: {}".format(name, message))
                definition, _ = els_binding(name)
            elif definition is None:
                notes.append(u"**{}**: not in the project - its values are "
                             u"skipped (tick 'Add missing parameters')"
                             .format(name))
            guids[name] = shared_guid(definition) if definition else None
        doc.Regenerate()
        ctx = CableMatch(fuzzy)
        plan = cable_incomer_plan(tables, ctx) if incomers else []
        own_header = set(id_value(p[2].Id) for p in plan
                         if p[2] is not None)
        for entry in cable_plan(tables, ctx):
            found = entry[u"found"]
            checks = cable_checks_text(entry[u"checks"])
            if not found:
                results.append((entry[u"sheet"], entry[u"row"],
                                entry[u"feeder"], u"NOT FOUND" + (
                                    u" - " + entry[u"note"]
                                    if entry[u"note"] else u""),
                                u"-", entry[u"twice"], u"-"))
                continue
            counts = {u"set": 0, u"same": 0, u"kept": 0}
            problems = [entry[u"twice"]] if entry[u"twice"] else []
            boards = []
            targets = []
            for system in found:
                targets.append((system, u""))
                if to_equipment:
                    for board in fed_equipment(system):
                        if id_value(board.Id) in own_header:
                            problems.append(
                                u"board {}: its INCOMER row is used"
                                .format(els_panel_name(board)))
                            continue
                        if all(id_value(board.Id) != id_value(b.Id)
                               for b in boards):
                            boards.append(board)
                            targets.append((board, u"board {}: ".format(
                                els_panel_name(board))))
            cable_write_values(targets, entry[u"values"], guids, overwrite,
                               counts, problems)
            results.append((
                entry[u"sheet"], entry[u"row"], entry[u"feeder"],
                u", ".join(circuit_label(x) for x in found) + (
                    u" + board " + u", ".join(
                        els_panel_name(b) for b in boards)
                    if boards else u""),
                cable_counts_text(counts),
                u"; ".join(sorted(set(problems))),
                u"{} - {}".format(entry[u"how"], checks)))
        header_done = {}
        for table, incomer, board, how, checks in plan:
            label = u"INCOMER: " + cable_incomer_label(incomer)
            if board is None:
                results.append((table[u"sheet"], incomer[u"row"], label,
                                u"NOT FOUND - " + how, u"-", u"", u"-"))
                continue
            name = els_panel_name(board)
            problems = []
            key = id_value(board.Id)
            if key in header_done:
                problems.append(u"board also has the INCOMER row {} - the "
                                u"lower row wins".format(header_done[key]))
            header_done[key] = u"{} row {}".format(table[u"sheet"],
                                                   incomer[u"row"])
            counts = {u"set": 0, u"same": 0, u"kept": 0}
            cable_write_values([(board, u"board {}: ".format(name))],
                               incomer[u"values"], guids, overwrite, counts,
                               problems)
            results.append((table[u"sheet"], incomer[u"row"], label,
                            u"board {} (header)".format(name),
                            cable_counts_text(counts),
                            u"; ".join(sorted(set(problems))),
                            u"{} - {}".format(how,
                                              cable_checks_text(checks))))
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    return results, notes


# -----------------------------------------------------------------------------
# More shared parameters for Cable Data - from an Excel list or from a
# shared parameter file (.txt); bound as instance parameters on the ticked
# categories (Electrical Circuits and / or Electrical Equipment).
# -----------------------------------------------------------------------------
EXTRA_NONE = u"none"
EXTRA_EXCEL = u"excel"
EXTRA_FILE = u"file"
EXTRA_SPECS = (
    # words in the Excel DATA TYPE cell, SpecTypeId path
    ((u"yesno", u"yes", u"bool", u"boolean"), (u"Boolean", u"YesNo")),
    ((u"integer", u"int", u"whole"), (u"Int", u"Integer")),
    ((u"number", u"decimal", u"real", u"double"), (u"Number",)),
    ((u"length", u"distance"), (u"Length",)),
    ((u"current", u"amp", u"ampere"), (u"Current",)),
    ((u"power", u"watt", u"kw"), (u"ElectricalPower",)),
    ((u"apparentpower", u"va", u"kva"), (u"ApparentPower",)),
    ((u"voltage", u"volt"), (u"ElectricalPotential",)),
    ((u"text", u"string"), (u"String", u"Text")),
)


def extra_spec(text):
    """DATA TYPE cell -> (SpecTypeId, label). Empty / unknown: Text."""
    key = norm(text)
    for words, path in EXTRA_SPECS:
        if key and key in words:
            value = DB.SpecTypeId
            try:
                for part in path:
                    value = getattr(value, part)
                return value, u"Yes/No" if path[-1] == u"YesNo" else path[-1]
            except Exception:
                break
    return DB.SpecTypeId.String.Text, u"Text"


def extra_clean_name(text):
    """'<JCB_LS_P1-Name>' -> 'JCB_LS_P1-Name'"""
    return (text or u"").strip().strip(u"<>").strip()


def extra_from_excel(path):
    """Parameter list from an Excel / CSV: a heading PARAMETER NAME (or
    PARAMETER / NAME), optional DATA TYPE and GROUP columns; without such a
    heading every text in column A of the first sheet.
    -> ([{'name', 'spec', 'type', 'group'}], error or None)"""
    try:
        sheets = read_workbook(path)
    except Exception as error:
        return [], u"Could not read the file (close it in Excel and try " \
            u"again): {}".format(error)
    out, seen = [], set()

    def add(name, type_text, group):
        name = extra_clean_name(name)
        if not name or name.lower() in seen or len(name) > 120:
            return
        seen.add(name.lower())
        spec, label = extra_spec(type_text)
        out.append({u"name": name, u"spec": spec, u"type": label,
                    u"group": (group or u"").strip() or None})

    for sheet in sorted(sheets):
        cells = sheets[sheet]
        if not cells:
            continue
        max_row = max(r for r, _ in cells)
        for r in range(1, min(max_row, 30) + 1):
            heads = dict((c, norm(v)) for (rr, c), v in cells.items()
                         if rr == r and (v or u"").strip())
            name_col = None
            for c in sorted(heads):
                if u"parameter" in heads[c] and u"name" in heads[c]:
                    name_col = c
                    break
            if name_col is None:
                for c in sorted(heads):
                    if heads[c] in (u"parameter", u"parameters", u"name"):
                        name_col = c
                        break
            if name_col is None:
                continue
            type_col = group_col = None
            for c in sorted(heads):
                if c == name_col:
                    continue
                if type_col is None and (
                        heads[c] in (u"type", u"spec", u"typeofparameter")
                        or u"datatype" in heads[c]):
                    type_col = c
                if group_col is None and u"group" in heads[c]:
                    group_col = c
            for rr in range(r + 1, max_row + 1):
                add(cells.get((rr, name_col)),
                    cells.get((rr, type_col)) if type_col else u"",
                    cells.get((rr, group_col)) if group_col else u"")
            break
    if not out and sheets:
        cells = sheets[sorted(sheets)[0]]
        for (r, c) in sorted(cells):
            if c == 1:
                add(cells[(r, c)], u"", u"")
    if not out:
        return [], u"No parameter names found - put them under a heading " \
            u"PARAMETER NAME (optional DATA TYPE and GROUP columns), or in " \
            u"column A."
    return out, None


def with_shared_file(path, action):
    """Run action(opened DefinitionFile) with Revit's shared parameter file
    switched to path for the moment - your setting is put back."""
    app = doc.Application
    original = app.SharedParametersFilename or u""
    try:
        app.SharedParametersFilename = path
        opened = app.OpenSharedParameterFile()
        if opened is None:
            raise ValueError(u"not a shared parameter file")
        return action(opened)
    finally:
        try:
            app.SharedParametersFilename = original
        except Exception:
            pass


def extra_from_file(path):
    """Parameters of a shared parameter file (.txt).
    -> ([{'name', 'spec', 'type', 'group'}], error or None)"""
    def read(opened):
        out = []
        for group in opened.Groups:
            for definition in group.Definitions:
                try:
                    spec = definition.GetDataType()
                    label = DB.LabelUtils.GetLabelForSpec(spec)
                except Exception:
                    spec, label = None, u"?"
                out.append({u"name": definition.Name, u"spec": spec,
                            u"type": label, u"group": group.Name})
        return sorted(out, key=lambda e: (e[u"group"].lower(),
                                          e[u"name"].lower()))
    try:
        found = with_shared_file(path, read)
    except Exception as error:
        return [], u"Could not open the shared parameter file: {}".format(
            error)
    if not found:
        return [], u"The shared parameter file has no parameters."
    return found, None


def extra_state(name):
    """'new' / 'add' / 'ok' / 'type' for the ticked categories."""
    definition, binding = project_binding(name)
    if definition is None:
        return u"new"
    if isinstance(binding, DB.TypeBinding):
        return u"type"
    return u"add" if missing_categories(binding) else u"ok"


def extra_apply(source, path, entries):
    """Bind the ticked parameters (inside a transaction). -> notes"""
    notes = []
    model, _ = els_binding(PARAMS_MODEL)
    palette = def_group(model) if model is not None else None
    states = dict((e[u"name"], extra_state(e[u"name"])) for e in entries)
    externals = {}
    new = [e[u"name"] for e in entries if states[e[u"name"]] == u"new"]
    if source == EXTRA_FILE and new:
        def pick(opened):
            for group in opened.Groups:
                for definition in group.Definitions:
                    if definition.Name in new and \
                            definition.Name not in externals:
                        externals[definition.Name] = definition
            return True
        with_shared_file(path, pick)
    for entry in entries:
        name = entry[u"name"]
        state = states[name]
        try:
            if state == u"ok":
                message = u"already on " + binding_categories(
                    project_binding(name)[1])
            elif state == u"type":
                message = u"TYPE parameter in the project - not changed"
            elif state == u"add":
                _, message = ensure_circuit_param(name, None)
            else:
                if source == EXTRA_FILE:
                    external = externals.get(name)
                    where = u"from {}".format(path)
                else:
                    external, file_path, group_name, how = \
                        shared_definition_like(
                            name, entry[u"spec"] or DB.SpecTypeId.String.Text,
                            None, entry[u"group"])
                    where = u"{} {}, group '{}'".format(how, file_path,
                                                         group_name)
                if external is None:
                    raise ValueError(u"not in the shared parameter file")
                categories = doc.Application.Create.NewCategorySet()
                for category in params_categories():
                    categories.Insert(category)
                if not insert_binding(
                        external, doc.Application.Create.NewInstanceBinding(
                            categories), palette):
                    raise ValueError(u"Revit did not add it to the project")
                message = u"new shared parameter ({}, Instance, {}) - {}" \
                    .format(entry[u"type"], binding_categories(
                        project_binding(name)[1]), where)
        except Exception as error:
            message = u"not possible - {}".format(error)
        notes.append(u"**{}**: {}".format(name, message))
    return notes


CABLE_VERSION = u"Cable Data v2.5 - 2026-12-17"
CABLE_DEFAULTS = (("overwrite", "cable_overwrite", True),
                  ("add_params", "cable_add", True),
                  ("make_cells", "cable_cells", False),
                  ("on_circuits", "cable_on_circuits", True),
                  ("on_equipment", "cable_on_equipment", True),
                  ("to_boards", "cable_to_boards", False),
                  ("incomers", "cable_incomers", True),
                  ("fuzzy", "cable_fuzzy", True))
CABLE_P_NEW = u"New shared parameter"
CABLE_P_ADD = u"Categories added"
CABLE_P_OK = u"Already there"
CABLE_P_SKIP = u"Not in project - skipped"
CABLE_P_TYPE = u"Type parameter - not changed"


def cable_targets(options, tables=None):
    """PARAMS_TARGETS for the ticked categories (Equipment is added when
    values also go to the boards, or INCOMER rows of the tables go to
    their board). -> label text, or None (none ticked)"""
    has_incomers = any(t.get(u"incomers") for t in tables or [])
    wanted = []
    if options.get("on_circuits"):
        wanted.append(u"OST_ElectricalCircuit")
    if options.get("on_equipment") or (
            (options.get("to_boards") or
             (options.get("incomers") and has_incomers)) and
            options.get("add_params")):
        wanted.append(u"OST_ElectricalEquipment")
    if not wanted:
        PARAMS_TARGETS[:] = [n for n, _ in PARAMS_CATEGORIES]
        return None
    PARAMS_TARGETS[:] = wanted
    return u" + ".join(label for name, label in PARAMS_CATEGORIES
                       if name in PARAMS_TARGETS)


def cable_param_names(tables):
    """JAC_EL_LS_ parameters of the Excel columns - all cable columns when
    no Excel is loaded (parameters only)."""
    if not tables:
        return [name for _, name in CABLE_COLUMNS]
    names = []
    for table in tables:
        for _, _, name in table[u"columns"]:
            if name not in names:
                names.append(name)
    return names


def cable_load(path):
    """Read the workbook -> (feeder tables, 'Cable' sheet first; error
    text or None)"""
    if path.lower().endswith(u".xls"):
        return [], u"Old .xls file - open it in Excel and save as .xlsx " \
            u"first."
    try:
        sheets = read_workbook(path)
    except Exception as error:
        return [], u"Could not read the file (close it in Excel and try " \
            u"again): {}".format(error)
    tables = []
    for sheet, cells in sheets.items():
        table = cable_table(cells)
        if table and table[u"columns"] and (table[u"rows"] or
                                            table[u"incomers"]):
            table[u"sheet"] = sheet
            tables.append(table)
    if not tables:
        return [], u"No sheet has a CIRCUIT/FEEDER NO. column with cable " \
            u"columns (PHASE CABLE SIZE, ECC CABLE SIZE, CABLE TYPE, NO OF " \
            u"RUNS, NO OF CORES, BREAKER RATING) below it. Sheets: {}" \
            .format(u", ".join(sorted(sheets)))
    return sorted(tables, key=lambda t: (norm(t[u"sheet"]) != u"cable",
                                         t[u"sheet"].lower())), None


def cable_pick_file(last):
    import os
    try:
        return forms.pick_file(
            files_filter=u"Excel workbook (*.xlsx;*.xlsm)|*.xlsx;*.xlsm|"
                         u"CSV (*.csv)|*.csv",
            init_dir=os.path.dirname(last) if last else u"",
            title=u"Excel with the CIRCUIT/FEEDER NO. table")
    except Exception:
        return forms.pick_file(file_ext="xlsx")


def cable_param_rows(tables, options, cell_names_now):
    """Preview of the parameters: [(parameter, kind, what happens, now on)]"""
    rows = []
    model_ok = els_binding(PARAMS_MODEL)[0] is not None
    like = PARAMS_MODEL if model_ok else u"Text"
    for name in cable_param_names(tables):
        definition, binding = els_binding(name)
        if definition is None:
            what = CABLE_P_NEW if options.get("add_params") else CABLE_P_SKIP
            now = u"-"
        else:
            now = binding_categories(binding)
            if isinstance(binding, DB.TypeBinding):
                what = CABLE_P_TYPE
            elif options.get("add_params") and missing_categories(binding):
                what = CABLE_P_ADD
            else:
                what = CABLE_P_OK
        if what == CABLE_P_NEW:
            what += u" (like {})".format(like)
        elif what == CABLE_P_ADD:
            what += u": " + u", ".join(
                c.Name for c in missing_categories(binding))
        rows.append((name, u"JAC column", what, now))
    for name in cell_names_now or []:
        definition, binding = project_binding(name)
        if definition is None:
            what, now = CABLE_P_NEW + u" (like {})".format(like), u"-"
        else:
            now = binding_categories(binding)
            what = CABLE_P_ADD + u": " + u", ".join(
                c.Name for c in missing_categories(binding)) \
                if missing_categories(binding) else CABLE_P_OK
        rows.append((name, u"JCB <Name> cell", what, now))
    return rows


def cable_values_text(values):
    return u"  |  ".join(u"{} {}".format(n.replace(u"JAC_EL_LS_", u""), v)
                         for n, v in sorted(values.items()))


def cable_feeder_rows(tables, ctx, to_boards, incomers=True):
    """Preview: [(sheet, row, feeder, circuits, boards, values, action,
    matched by / checks)] - feeders, then the INCOMER rows"""
    out = []
    for entry in cable_plan(tables, ctx):
        boards = []
        if to_boards:
            for system in entry[u"found"]:
                for board in fed_equipment(system):
                    name = els_panel_name(board)
                    if name not in boards:
                        boards.append(name)
        if entry[u"found"]:
            how = u"{} - {}".format(entry[u"how"],
                                    cable_checks_text(entry[u"checks"]))
        else:
            how = entry[u"note"] or u"no circuit with this Load Name"
        if entry[u"twice"]:
            how += u"  |  " + entry[u"twice"]
        out.append((entry[u"sheet"], entry[u"row"], entry[u"feeder"],
                    u", ".join(circuit_label(x) for x in entry[u"found"])
                    or u"-",
                    u", ".join(boards) or (u"-" if to_boards else u""),
                    cable_values_text(entry[u"values"]), entry[u"action"],
                    how))
    if not incomers:
        return out
    for table, incomer, board, how, checks in cable_incomer_plan(tables,
                                                                 ctx):
        out.append((table[u"sheet"], incomer[u"row"],
                    u"INCOMER: " + cable_incomer_label(incomer),
                    u"board {} (header)".format(els_panel_name(board))
                    if board is not None else u"-",
                    u"", cable_values_text(incomer[u"values"]),
                    CABLE_MISSING if board is None else CABLE_CHECK
                    if any(not ok for _, ok, _ in checks) else CABLE_INCOMER,
                    u"{} - {}".format(how, cable_checks_text(checks))
                    if board is not None else how))
    return out


CABLE_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="JR Tools - Cable Data" Width="1240" Height="800"
        MinWidth="940" MinHeight="580" WindowStartupLocation="CenterScreen"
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
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style TargetType="DataGrid">
      <Setter Property="IsReadOnly" Value="True"/>
      <Setter Property="AutoGenerateColumns" Value="True"/>
      <Setter Property="CanUserAddRows" Value="False"/>
      <Setter Property="HeadersVisibility" Value="Column"/>
      <Setter Property="GridLinesVisibility" Value="Horizontal"/>
      <Setter Property="HorizontalGridLinesBrush" Value="#E3EAF4"/>
      <Setter Property="BorderBrush" Value="#C9D6E8"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="RowBackground" Value="White"/>
      <Setter Property="SelectionMode" Value="Extended"/>
    </Style>
  </Window.Resources>
  <DockPanel>
    <Border DockPanel.Dock="Top" Background="#1F3864" Padding="16,10">
      <DockPanel>
        <TextBlock x:Name="version_text" DockPanel.Dock="Right"
                   Foreground="#C9D6E8" VerticalAlignment="Center"/>
        <StackPanel Orientation="Horizontal">
          <TextBlock Text="JR Tools  |  Cable Data" Foreground="White"
                     FontSize="17" FontWeight="Bold"/>
          <TextBlock x:Name="file_text" Foreground="#C9D6E8" Margin="14,0,0,0"
                     VerticalAlignment="Center"/>
        </StackPanel>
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
                   Text="Nothing is changed until you click Apply. Empty Excel cells never clear a value. One undo step (Ctrl+Z)."/>
      </DockPanel>
    </Border>
    <Grid Margin="12">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="420"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>
      <ScrollViewer Grid.Column="0" Margin="0,0,12,0"
                    VerticalScrollBarVisibility="Auto">
        <StackPanel>
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <Border Style="{StaticResource CardHead}"><StackPanel Orientation="Horizontal">
                <Border Style="{StaticResource Num}"><TextBlock Text="1" Style="{StaticResource NumText}"/></Border>
                <TextBlock Text="Excel cable schedule" Style="{StaticResource HeadText}"/>
              </StackPanel></Border>
              <StackPanel Margin="12,8">
                <DockPanel Margin="0,0,0,6">
                  <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
                    <Button Content="Browse..." Click="browse_click"
                            Margin="6,0,0,0"/>
                    <Button x:Name="reload_button" Content="Reload"
                            Click="reload_click" Margin="6,0,0,0"
                            ToolTip="Read the file again (after editing it in Excel)"/>
                  </StackPanel>
                  <TextBlock x:Name="path_text" VerticalAlignment="Center"
                             TextTrimming="CharacterEllipsis"
                             Foreground="#1F3864" FontWeight="SemiBold"
                             Text="No Excel loaded yet"/>
                </DockPanel>
                <StackPanel x:Name="sheets_panel"/>
                <TextBlock Style="{StaticResource Note}" Margin="0,6,0,0"
                           Text="Each feeder (CIRCUIT/FEEDER NO.) is matched to the Revit circuits with that Load Name - case, spaces and dashes ignored."/>
              </StackPanel>
            </StackPanel>
          </Border>
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <Border Style="{StaticResource CardHead}"><StackPanel Orientation="Horizontal">
                <Border Style="{StaticResource Num}"><TextBlock Text="2" Style="{StaticResource NumText}"/></Border>
                <TextBlock Text="Shared parameters" Style="{StaticResource HeadText}"/>
              </StackPanel></Border>
              <StackPanel Margin="12,8">
                <CheckBox x:Name="opt_add_params" Click="option_changed"
                          Content="JAC_EL_LS_ parameters of the Excel columns"/>
                <TextBlock Style="{StaticResource Note}" Margin="20,0,0,4"
                           Text="Missing ones made like JAC_EL_LS_CableType; the categories below added to existing ones (data type kept)."/>
                <CheckBox x:Name="opt_make_cells" Click="option_changed"
                          Content="JCB_LS_ parameters (JCB_LS_P1-Name ... P8-Load)"/>
                <TextBlock x:Name="cells_note" Style="{StaticResource Note}"
                           Margin="20,0,0,4"/>
                <TextBlock Text="On categories" FontWeight="SemiBold"
                           Foreground="#1F3864" Margin="0,6,0,2"/>
                <StackPanel Orientation="Horizontal">
                  <CheckBox x:Name="opt_on_circuits" Click="option_changed"
                            Margin="0,3,18,3" Content="Electrical Circuits"/>
                  <CheckBox x:Name="opt_on_equipment" Click="option_changed"
                            Content="Electrical Equipment"/>
                </StackPanel>
              </StackPanel>
            </StackPanel>
          </Border>
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <Border Style="{StaticResource CardHead}"><StackPanel Orientation="Horizontal">
                <Border Style="{StaticResource Num}"><TextBlock Text="3" Style="{StaticResource NumText}"/></Border>
                <TextBlock Text="More shared parameters from" Style="{StaticResource HeadText}"/>
              </StackPanel></Border>
              <StackPanel Margin="12,8">
                <StackPanel Orientation="Horizontal">
                  <RadioButton x:Name="src_none" GroupName="extra"
                               Margin="0,3,14,3" Checked="source_changed"
                               Content="None"/>
                  <RadioButton x:Name="src_excel" GroupName="extra"
                               Margin="0,3,14,3" Checked="source_changed"
                               Content="Excel list"/>
                  <RadioButton x:Name="src_file" GroupName="extra"
                               Margin="0,3,14,3" Checked="source_changed"
                               Content="Shared parameter file"/>
                </StackPanel>
                <StackPanel x:Name="extra_panel">
                  <DockPanel Margin="0,4,0,4">
                    <Button DockPanel.Dock="Right" Content="Browse..."
                            Click="extra_browse_click" Margin="6,0,0,0"/>
                    <TextBlock x:Name="extra_path_text"
                               VerticalAlignment="Center"
                               TextTrimming="CharacterEllipsis"
                               Foreground="#1F3864" FontWeight="SemiBold"/>
                  </DockPanel>
                  <DockPanel Margin="0,0,0,4">
                    <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
                      <Button Content="All" Click="extra_all_click" Padding="8,1"/>
                      <Button Content="None" Click="extra_none_click" Padding="8,1" Margin="0"/>
                    </StackPanel>
                    <TextBox x:Name="extra_filter" TextChanged="extra_filter_changed"
                             ToolTip="Filter the list (e.g. JCB_LS)" Margin="0,0,6,0"/>
                  </DockPanel>
                  <Border BorderBrush="#C9D6E8" BorderThickness="1"
                          CornerRadius="3" MaxHeight="200">
                    <ScrollViewer VerticalScrollBarVisibility="Auto">
                      <StackPanel x:Name="extra_list" Margin="6,2"/>
                    </ScrollViewer>
                  </Border>
                  <TextBlock x:Name="extra_note" Style="{StaticResource Note}"
                             Margin="0,4,0,0"/>
                </StackPanel>
              </StackPanel>
            </StackPanel>
          </Border>
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <Border Style="{StaticResource CardHead}"><StackPanel Orientation="Horizontal">
                <Border Style="{StaticResource Num}"><TextBlock Text="4" Style="{StaticResource NumText}"/></Border>
                <TextBlock Text="Values" Style="{StaticResource HeadText}"/>
              </StackPanel></Border>
              <StackPanel Margin="12,8">
                <CheckBox x:Name="opt_overwrite" Click="option_changed"
                          Content="Overwrite values already in Revit"/>
                <CheckBox x:Name="opt_to_boards" Click="option_changed"
                          Content="Also write to the board (equipment) each circuit feeds"/>
                <TextBlock Style="{StaticResource Note}" Margin="20,0,0,0"
                           Text="E.g. the SMDB feeder cable also on the SMDB itself."/>
                <CheckBox x:Name="opt_fuzzy" Click="option_changed"
                          Content="Load Name not exact: find the circuit by other checks"/>
                <TextBlock Style="{StaticResource Note}" Margin="20,0,0,0"
                           Text="A close Load Name (90 % alike or more), the same panel (Panel Tag No.) and CIRCUIT NO., or the circuit feeding the board of that name - taken only when nothing differs: panel tag, circuit no., poles (SP/TP), breaker rating, loads R/Y/B, TCL within 1 kW, board it feeds. Exact names are checked the same way and marked 'Write - check' when something differs. The same Load Name on several panels: the one on the Excel panel."/>
                <CheckBox x:Name="opt_incomers" Click="option_changed"
                          Content="INCOMER rows -> the board itself (schedule header)"/>
                <TextBlock Style="{StaticResource Note}" Margin="20,0,0,0"
                           Text="A row with INCOMER / INCOMING (or under an INCOMING title) goes to its board's Electrical Equipment, so the header INCOMER row of the panel schedule shows it. The board: the one most feeders under that row are circuits of, else a board named in the row, the title above it or the sheet name. Boards with an INCOMER row are not given the feeder values by the option above."/>
              </StackPanel>
            </StackPanel>
          </Border>
        </StackPanel>
      </ScrollViewer>
      <Border Grid.Column="1" Style="{StaticResource Card}" Margin="0">
        <DockPanel>
          <Border DockPanel.Dock="Top" Style="{StaticResource CardHead}">
            <DockPanel>
              <CheckBox x:Name="opt_problems_only" DockPanel.Dock="Right"
                        Margin="0" Click="option_changed"
                        Content="Only rows with problems"/>
              <StackPanel Orientation="Horizontal">
                <Border Style="{StaticResource Num}"><TextBlock Text="5" Style="{StaticResource NumText}"/></Border>
                <TextBlock Text="Preview" Style="{StaticResource HeadText}"/>
              </StackPanel>
            </DockPanel>
          </Border>
          <TextBlock x:Name="summary_text" DockPanel.Dock="Top"
                     Margin="12,8,12,6" TextWrapping="Wrap"
                     FontWeight="SemiBold" Foreground="#1F3864"/>
          <TabControl Margin="12,0,12,12">
            <TabItem x:Name="feeders_tab" Header="Feeders">
              <DataGrid x:Name="feeder_grid" Margin="4">
                <DataGrid.RowStyle>
                  <Style TargetType="DataGridRow">
                    <Style.Triggers>
                      <DataTrigger Binding="{Binding Action}" Value="Write">
                        <Setter Property="Background" Value="#E3F4EA"/>
                      </DataTrigger>
                      <DataTrigger Binding="{Binding Action}" Value="Write - check">
                        <Setter Property="Background" Value="#FFE3B3"/>
                      </DataTrigger>
                      <DataTrigger Binding="{Binding Action}" Value="Close match">
                        <Setter Property="Background" Value="#D9F2F0"/>
                      </DataTrigger>
                      <DataTrigger Binding="{Binding Action}" Value="Incomer -> board">
                        <Setter Property="Background" Value="#DCE8F6"/>
                      </DataTrigger>
                      <DataTrigger Binding="{Binding Action}" Value="Listed twice">
                        <Setter Property="Background" Value="#FFF1D6"/>
                      </DataTrigger>
                      <DataTrigger Binding="{Binding Action}" Value="Not found">
                        <Setter Property="Background" Value="#FBE3E3"/>
                      </DataTrigger>
                    </Style.Triggers>
                  </Style>
                </DataGrid.RowStyle>
              </DataGrid>
            </TabItem>
            <TabItem x:Name="params_tab" Header="Parameters">
              <DataGrid x:Name="param_grid" Margin="4">
                <DataGrid.RowStyle>
                  <Style TargetType="DataGridRow">
                    <Style.Triggers>
                      <DataTrigger Binding="{Binding State}" Value="new">
                        <Setter Property="Background" Value="#E3F4EA"/>
                      </DataTrigger>
                      <DataTrigger Binding="{Binding State}" Value="add">
                        <Setter Property="Background" Value="#E2ECFA"/>
                      </DataTrigger>
                      <DataTrigger Binding="{Binding State}" Value="skip">
                        <Setter Property="Background" Value="#FBE3E3"/>
                      </DataTrigger>
                    </Style.Triggers>
                  </Style>
                </DataGrid.RowStyle>
              </DataGrid>
            </TabItem>
          </TabControl>
        </DockPanel>
      </Border>
    </Grid>
  </DockPanel>
</Window>
"""


class CableDataWindow(forms.WPFWindow):
    """Opens with the options first; the Excel is chosen with Browse."""
    def __init__(self, last_path, circuits, options, cell_info,
                 extra=None):
        self._ready = False
        forms.WPFWindow.__init__(self, CABLE_XAML, literal_string=True)
        self.version_text.Text = CABLE_VERSION
        extra = extra or {}
        self.extra_source = EXTRA_NONE
        self.extra_path = None
        self.extra_last = dict((k, extra.get(k) or u"")
                               for k in (EXTRA_EXCEL, EXTRA_FILE))
        self.extra_boxes = []           # (CheckBox, entry)
        self.extra_ticked = set(n.lower() for n in extra.get(u"ticked", []))
        self.path = None
        self.last_path = last_path
        self.circuits = circuits            # CableMatch
        self.cell_info = cell_info          # (info, where) of the templates
        self.result = None
        self.sheet_boxes = []
        self.reload_button.IsEnabled = False
        for key, _, _ in CABLE_DEFAULTS:
            getattr(self, u"opt_" + key).IsChecked = bool(options[key])
        if last_path:
            self.path_text.Text = u"No Excel loaded yet  (last: {})".format(
                last_path)
            self.path_text.ToolTip = last_path
        source = extra.get(u"source") or EXTRA_NONE
        {EXTRA_EXCEL: self.src_excel, EXTRA_FILE: self.src_file}.get(
            source, self.src_none).IsChecked = True
        self.show_extra_source(source, load_last=True)
        self._ready = True
        self.refresh()

    # ---- more shared parameters (Excel list / shared parameter file) -------
    def show_extra_source(self, source, load_last=False):
        import os
        from System.Windows import Visibility
        self.extra_source = source
        self.extra_panel.Visibility = Visibility.Collapsed \
            if source == EXTRA_NONE else Visibility.Visible
        self.extra_list.Children.Clear()
        self.extra_boxes = []
        self.extra_path = None
        self.extra_path_text.Text = u"Browse... for the {}".format(
            u"Excel list of parameters" if source == EXTRA_EXCEL
            else u"shared parameter file (.txt)")
        self.extra_note.Text = (
            u"A sheet with a PARAMETER NAME heading (optional DATA TYPE - "
            u"Text, Integer, Number, Length, Current, Power, Yes/No - and "
            u"GROUP columns), or the names in column A; <Name> brackets are "
            u"removed. New definitions go into Revit's shared parameter file "
            u"(read-only: %APPDATA%\\JR Tools)."
            if source == EXTRA_EXCEL else
            u"Ticked parameters are added as instance parameters with the "
            u"data type of the file. Your Revit shared parameter file "
            u"setting is not changed.")
        last = self.extra_last.get(source)
        if load_last and last and os.path.isfile(last):
            self.load_extra(last, quiet=True)

    def load_extra(self, path, quiet=False):
        import os
        from System.Windows.Controls import CheckBox
        reader = extra_from_excel if self.extra_source == EXTRA_EXCEL \
            else extra_from_file
        entries, error = reader(path)
        if error:
            if not quiet:
                forms.alert(error, title=CABLE_TITLE)
            return
        self.extra_path = path
        self.extra_last[self.extra_source] = path
        self.extra_path_text.Text = os.path.basename(path)
        self.extra_path_text.ToolTip = path
        self.extra_list.Children.Clear()
        self.extra_boxes = []
        tips = {u"new": u"new in the project",
                u"add": u"in the project - the ticked categories added",
                u"ok": u"already on the ticked categories",
                u"type": u"TYPE parameter in the project - not changed"}
        for entry in entries:
            state = extra_state(entry[u"name"])
            box = CheckBox()
            box.Content = u"{}   ({}{})".format(
                entry[u"name"], entry[u"type"],
                u", " + entry[u"group"] if entry[u"group"] else u"")
            box.IsChecked = entry[u"name"].lower() in self.extra_ticked \
                if self.extra_ticked else state in (u"new", u"add")
            box.IsEnabled = state != u"type"
            box.ToolTip = tips[state]
            box.Click += self.option_changed
            self.extra_list.Children.Add(box)
            self.extra_boxes.append((box, entry))
        self.extra_filter_changed(None, None)
        if self._ready:
            self.refresh()

    def extra_entries(self):
        if self.extra_source == EXTRA_NONE or not self.extra_path:
            return []
        return [e for box, e in self.extra_boxes if box.IsChecked]

    def source_changed(self, sender, args):
        if not self._ready:
            return
        source = EXTRA_EXCEL if self.src_excel.IsChecked else \
            EXTRA_FILE if self.src_file.IsChecked else EXTRA_NONE
        self.show_extra_source(source, load_last=True)
        self.refresh()

    def extra_browse_click(self, sender, args):
        import os
        last = self.extra_path or self.extra_last.get(self.extra_source) \
            or self.path or self.last_path
        start = os.path.dirname(last) if last else u""
        try:
            if self.extra_source == EXTRA_EXCEL:
                path = forms.pick_file(
                    files_filter=u"Excel workbook (*.xlsx;*.xlsm)|"
                                 u"*.xlsx;*.xlsm|CSV (*.csv)|*.csv",
                    init_dir=start, title=u"Excel list of parameters")
            else:
                path = forms.pick_file(
                    files_filter=u"Shared parameter file (*.txt)|*.txt",
                    init_dir=start, title=u"Shared parameter file")
        except Exception:
            path = forms.pick_file(file_ext=u"xlsx" if self.extra_source ==
                                   EXTRA_EXCEL else u"txt")
        if path:
            self.load_extra(path)

    def extra_set_all(self, value):
        from System.Windows import Visibility
        for box, _ in self.extra_boxes:
            if box.IsEnabled and box.Visibility == Visibility.Visible:
                box.IsChecked = value
        self.refresh()

    def extra_all_click(self, sender, args):
        self.extra_set_all(True)

    def extra_none_click(self, sender, args):
        self.extra_set_all(False)

    def extra_filter_changed(self, sender, args):
        from System.Windows import Visibility
        text = (self.extra_filter.Text or u"").strip().lower()
        for box, entry in self.extra_boxes:
            box.Visibility = Visibility.Visible \
                if not text or text in entry[u"name"].lower() \
                else Visibility.Collapsed

    def load(self, path):
        import os
        from System.Windows.Controls import CheckBox
        tables, error = cable_load(path)
        if error:
            forms.alert(error, title=CABLE_TITLE)
            return
        self.path = path
        self.path_text.Text = os.path.basename(path)
        self.path_text.ToolTip = path
        self.file_text.Text = os.path.basename(path)
        self.reload_button.IsEnabled = True
        self.sheets_panel.Children.Clear()
        self.sheet_boxes = []
        has_cable = norm(tables[0][u"sheet"]) == u"cable"
        for index, table in enumerate(tables):
            found = sum(1 for e in cable_plan([table], self.circuits)
                        if e[u"found"])
            box = CheckBox()
            box.Content = u"{}  -  {} feeders, {} found, {} columns{}".format(
                table[u"sheet"], len(table[u"rows"]), found,
                len(table[u"columns"]),
                u", {} INCOMER row(s)".format(len(table[u"incomers"]))
                if table[u"incomers"] else u"")
            box.ToolTip = u"\n".join(
                [u"{}  ->  {}".format(h, n) for _, h, n in table[u"columns"]]
                + ([u"not used: " + u", ".join(table[u"unused"])]
                   if table[u"unused"] else []))
            box.IsChecked = index == 0 or not has_cable
            box.Click += self.option_changed
            self.sheets_panel.Children.Add(box)
            self.sheet_boxes.append((box, table))
        self.refresh()

    def browse_click(self, sender, args):
        path = cable_pick_file(self.path or self.last_path)
        if path:
            self.load(path)

    def reload_click(self, sender, args):
        if self.path:
            self.load(self.path)

    def options(self):
        return dict((key, bool(getattr(self, u"opt_" + key).IsChecked))
                    for key, _, _ in CABLE_DEFAULTS)

    def chosen_tables(self):
        return [t for box, t in self.sheet_boxes if box.IsChecked]

    def refresh(self):
        try:
            self._refresh()
        except Exception as error:
            output.print_md(u"### Cable Data preview error")
            output.print_code(traceback.format_exc())
            self.summary_text.Text = u"Preview error: {} (details in the " \
                u"output window)".format(error)

    def _refresh(self):
        from System.Data import DataTable
        options = self.options()
        tables = self.chosen_tables()
        on_text = cable_targets(options, tables)
        cells = []
        if options["make_cells"] and on_text:
            cells, _ = cell_param_plan_from(*self.cell_info)
        info, where = self.cell_info
        self.cells_note.Text = (
            u"{} <Name> cell name(s) in {} template(s) - cells linked, "
            u"templates re-applied to their schedules.".format(
                len(info), len(set(t for ts in where.values() for t in ts)))
            if info else u"No template has <Name> cells yet - the 24 "
            u"parameters JCB_LS_P1-Name ... JCB_LS_P8-Load are made.")
        if self.circuits.fuzzy != options["fuzzy"]:
            self.circuits.fuzzy = options["fuzzy"]
            self.circuits._cache = {}
        rows = cable_feeder_rows(tables, self.circuits,
                                 options["to_boards"], options["incomers"])
        writes = sum(1 for r in rows if r[6] != CABLE_MISSING)
        counts = dict((a, sum(1 for r in rows if r[6] == a))
                      for a in (CABLE_WRITE, CABLE_TWICE, CABLE_MISSING,
                                CABLE_INCOMER, CABLE_CHECK, CABLE_CLOSE))
        prows = cable_param_rows(tables, options, cells)
        source_label = u"Excel list" if self.extra_source == EXTRA_EXCEL \
            else u"Shared parameter file"
        for entry in self.extra_entries():
            state = extra_state(entry[u"name"])
            definition, binding = project_binding(entry[u"name"])
            now = binding_categories(binding) if definition else u"-"
            if state == u"new":
                what = CABLE_P_NEW + u" ({})".format(entry[u"type"])
            elif state == u"add":
                what = CABLE_P_ADD + u": " + u", ".join(
                    c.Name for c in missing_categories(binding))
            elif state == u"type":
                what = CABLE_P_TYPE
            else:
                what = CABLE_P_OK
            prows.append((entry[u"name"], source_label, what, now))
        made = sum(1 for p in prows if p[2].startswith(CABLE_P_NEW))
        added = sum(1 for p in prows if p[2].startswith(CABLE_P_ADD))
        heads = sum(1 for r in rows if r[2].startswith(u"INCOMER: "))
        parts = [u"{} feeders".format(len(rows) - heads),
                 u"{} to write".format(counts[CABLE_WRITE])]
        if counts[CABLE_CHECK]:
            parts.append(u"{} by name but something differs (orange)"
                         .format(counts[CABLE_CHECK]))
        if counts[CABLE_CLOSE]:
            parts.append(u"{} close match, checked".format(
                counts[CABLE_CLOSE]))
        if counts[CABLE_INCOMER]:
            parts.append(u"{} INCOMER row(s) to their board".format(
                counts[CABLE_INCOMER]))
        if counts[CABLE_TWICE]:
            parts.append(u"{} listed twice (lower row wins)".format(
                counts[CABLE_TWICE]))
        if counts[CABLE_MISSING]:
            parts.append(u"{} not found in Revit".format(
                counts[CABLE_MISSING]))
        parts.append(u"{} new parameter(s), {} get categories{}".format(
            made, added, u" ({})".format(on_text) if on_text else u""))
        self.summary_text.Text = u"  |  ".join(parts)
        problem = None
        if self.path is None:
            parts[:2] = [u"No Excel yet - Browse... to load the cable "
                         u"schedule (or Apply for the parameters only)"]
            self.summary_text.Text = u"  |  ".join(parts)
            if not (options["add_params"] or options["make_cells"] or
                    self.extra_entries()):
                problem = u"Browse... for the Excel cable schedule, or " \
                    u"tick parameters to make."
            elif not on_text:
                problem = u"Tick Electrical Circuits and / or Electrical " \
                    u"Equipment for the parameters."
        elif not tables:
            problem = u"Tick at least one sheet."
        elif (options["add_params"] or options["make_cells"] or
              self.extra_entries()) and not on_text:
            problem = u"Tick Electrical Circuits and / or Electrical " \
                u"Equipment for the parameters."
        self.status_text.Text = problem or (
            u"Nothing is changed until you click Apply. Empty Excel cells "
            u"never clear a value. One undo step (Ctrl+Z).")
        self.apply_button.Content = u"Apply ({} feeder{})".format(
            writes, u"" if writes == 1 else u"s") if self.path else \
            u"Apply (parameters only)"
        self.apply_button.IsEnabled = problem is None and \
            (writes > 0 or made > 0 or added > 0)
        self.feeders_tab.Header = u"Feeders ({})".format(len(rows))
        self.params_tab.Header = u"Parameters ({})".format(len(prows))
        table = DataTable("feeders")
        columns = [u"Sheet", u"Excel row", u"Feeder", u"Revit circuits"]
        if options["to_boards"]:
            columns.append(u"Board fed")
        columns += [u"Values", u"Action", u"Matched by / checks"]
        for column in columns:
            table.Columns.Add(column)
        only = bool(self.opt_problems_only.IsChecked)
        for sheet, row, feeder, found, boards, values, action, how in rows:
            if only and action in (CABLE_WRITE, CABLE_INCOMER):
                continue
            item = table.NewRow()
            for column, value in zip(
                    (u"Sheet", u"Excel row", u"Feeder",
                     u"Revit circuits"),
                    (sheet, row, feeder, found)):
                item[column] = u"{}".format(value)
            if options["to_boards"]:
                item[u"Board fed"] = boards
            item[u"Values"] = values
            item[u"Action"] = action
            item[u"Matched by / checks"] = how
            table.Rows.Add(item)
        self.feeder_grid.ItemsSource = table.DefaultView
        ptable = DataTable("params")
        for column in (u"Parameter", u"For", u"What happens", u"Now on",
                       u"State"):
            ptable.Columns.Add(column)
        for name, kind, what, now in prows:
            item = ptable.NewRow()
            item[u"Parameter"], item[u"For"] = name, kind
            item[u"What happens"], item[u"Now on"] = what, now
            item[u"State"] = u"new" if what.startswith(CABLE_P_NEW) else \
                u"add" if what.startswith(CABLE_P_ADD) else \
                u"skip" if what.startswith(CABLE_P_SKIP) else u"ok"
            ptable.Rows.Add(item)
        self.param_grid.ItemsSource = ptable.DefaultView

    def option_changed(self, sender, args):
        if self._ready:
            self.refresh()

    def extra_result(self):
        return {u"source": self.extra_source, u"path": self.extra_path,
                u"entries": self.extra_entries(), u"last": self.extra_last}

    def apply_click(self, sender, args):
        self.result = (self.path, self.chosen_tables(), self.options(),
                       self.extra_result())
        self.Close()

    def close_click(self, sender, args):
        self.Close()


def cable_print_preview(tables, options, circuits, cell_info):
    """The window's preview, as tables in the output window."""
    cable_targets(options, tables)
    rows = cable_feeder_rows(tables, circuits, options["to_boards"],
                             options["incomers"])
    output.print_md(u"## Cable Data - preview ({} rows: {} to write, {} "
                    u"by name but something differs, {} close match, {} "
                    u"INCOMER rows to their board, {} "
                    u"listed twice, {} not found)".format(
                        len(rows),
                        sum(1 for r in rows if r[6] == CABLE_WRITE),
                        sum(1 for r in rows if r[6] == CABLE_CHECK),
                        sum(1 for r in rows if r[6] == CABLE_CLOSE),
                        sum(1 for r in rows if r[6] == CABLE_INCOMER),
                        sum(1 for r in rows if r[6] == CABLE_TWICE),
                        sum(1 for r in rows if r[6] == CABLE_MISSING)))
    output.print_table(
        [[md_safe(u"{}".format(x)) for x in r] for r in rows],
        columns=[u"Sheet", u"Excel row", u"Feeder", u"Revit circuits",
                 u"Board fed", u"Values", u"Action", u"Matched by / checks"])
    cells = []
    if options["make_cells"]:
        cells, _ = cell_param_plan_from(*cell_info)
    prows = cable_param_rows(tables, options, cells)
    if prows:
        output.print_md(u"### Parameters")
        output.print_table(
            [[md_safe(x) for x in r] for r in prows],
            columns=[u"Parameter", u"For", u"What happens", u"Now on"])


def cable_fallback(order, options, circuits=None, cell_info=None):
    """Sheets + switches in plain pyRevit forms (window did not open),
    preview in the output window. -> (tables, options) or None"""
    if len(order) > 1:
        labels = [u"{}  - {} feeders, {} columns".format(
            t[u"sheet"], len(t[u"rows"]), len(t[u"columns"])) for t in order]
        has_cable = norm(order[0][u"sheet"]) == u"cable"
        items = []
        for index, label in enumerate(labels):
            try:
                items.append(forms.TemplateListItem(
                    label, checked=index == 0 or not has_cable))
            except Exception:
                items.append(label)
        chosen = forms.SelectFromList.show(
            items, multiselect=True, button_name=u"Next",
            title=u"Sheets to read (tick)", width=600, height=400)
        if not chosen:
            return None
        if not isinstance(chosen, (list, tuple)):
            chosen = [chosen]
        chosen = [getattr(c, "item", c) for c in chosen]
        order = [t for t, label in zip(order, labels) if label in chosen]
    texts = {"overwrite": u"Overwrite values already in Revit",
             "add_params": u"JAC_EL_LS_ parameters (like {}) - make / add "
                           u"categories".format(PARAMS_MODEL),
             "make_cells": u"JCB_LS_ parameters (JCB_LS_P1-Name ... "
                           u"P8-Load)",
             "on_circuits": u"Parameters on Electrical Circuits",
             "on_equipment": u"Parameters on Electrical Equipment",
             "to_boards": u"Also write to the board each circuit feeds",
             "incomers": u"INCOMER rows -> the board itself (schedule "
                         u"header)",
             "fuzzy": u"Load Name not exact: close name (90 %) / panel + "
                      u"circuit no., cross-checked (loads +/- 1 kW)"}
    result = forms.CommandSwitchWindow.show(
        [u"Write to the circuits"],
        switches=dict((texts[k], options[k]) for k in texts),
        message=u"Cable data from {} sheet(s)".format(len(order)))
    if not result:
        return None
    choice, switches = result if isinstance(result, tuple) else (
        result, dict((texts[k], options[k]) for k in texts))
    if not choice:
        return None
    options = dict((k, bool(switches.get(texts[k]))) for k in texts)
    if circuits is not None and cell_info is not None:
        try:
            cable_print_preview(order, options, circuits, cell_info)
        except Exception:
            output.print_code(traceback.format_exc())
        if not forms.alert(u"Preview in the output window. Apply?",
                           title=CABLE_TITLE, yes=True, no=True):
            return None
    return order, options


def run_cable_import():
    """Cable Data button: the window opens with the options first, the
    Excel feeder table is loaded with Browse; values -> circuit parameters
    (and the JAC / JCB shared parameters on Electrical Circuits /
    Equipment)."""
    import os
    bind()
    config = script.get_config()
    last = config.get_option("cable_excel", u"")
    options = dict((key, bool(config.get_option(option, default)))
                   for key, option, default in CABLE_DEFAULTS)
    circuits = CableMatch(options["fuzzy"])
    items = all_items()
    templates = [i for i in items if i.is_template]
    cell_info = cell_info_of(templates)
    try:
        extra_saved = {
            u"source": config.get_option("cable_extra_source", EXTRA_NONE),
            EXTRA_EXCEL: config.get_option("cable_extra_excel", u""),
            EXTRA_FILE: config.get_option("cable_extra_file", u""),
            u"ticked": [n for n in config.get_option(
                "cable_extra_ticked", u"").split(u";") if n]}
        window = CableDataWindow(last, circuits, options, cell_info,
                                 extra_saved)
    except Exception as error:
        output.print_md(u"### Cable Data window could not open - simple "
                        u"forms, preview here")
        output.print_code(traceback.format_exc())
        forms.alert(u"The Cable Data window could not open:\n\n{}\n\nThe "
                    u"options follow as simple forms, the preview is in the "
                    u"output window. Please send the error text in the "
                    u"output window.".format(error), title=CABLE_TITLE)
        window = None
    if window is not None:
        window.ShowDialog()
        if not window.result:
            return
        path, order, options, extra = window.result
        config.cable_extra_source = extra[u"source"]
        config.cable_extra_excel = extra[u"last"].get(EXTRA_EXCEL) or u""
        config.cable_extra_file = extra[u"last"].get(EXTRA_FILE) or u""
        if extra[u"entries"]:
            config.cable_extra_ticked = u";".join(
                e[u"name"] for e in extra[u"entries"])
    else:
        path = cable_pick_file(last)
        if not path:
            return
        order, error = cable_load(path)
        if error:
            forms.alert(error, title=CABLE_TITLE)
            return
        chosen = cable_fallback(order, options, circuits, cell_info)
        if not chosen:
            return
        order, options = chosen
        extra = {u"source": EXTRA_NONE, u"path": None, u"entries": []}
    if path:
        config.cable_excel = path
    for key, option, _ in CABLE_DEFAULTS:
        setattr(config, option, options[key])
    script.save_config()
    on_text = cable_targets(options, order)
    if (options["add_params"] or options["make_cells"] or
            extra[u"entries"]) and not on_text:
        forms.alert(u"Tick Electrical Circuits and / or Electrical "
                    u"Equipment for the parameters.", title=CABLE_TITLE)
        return
    cell_names_list, cell_targets = [], []
    if options["make_cells"]:
        cell_names_list, where = cell_param_plan_from(*cell_info)
        if u"OST_ElectricalCircuit" in PARAMS_TARGETS:
            cell_targets = [t for t in templates if any(
                t in where.get(n, []) for n in cell_names_list)]
    extra_notes = []
    group = DB.TransactionGroup(doc, u"Cable data from Excel")
    group.Start()
    try:
        if extra[u"entries"]:
            transaction = DB.Transaction(doc, u"Shared parameters")
            transaction.Start()
            try:
                extra_notes = extra_apply(extra[u"source"], extra[u"path"],
                                          extra[u"entries"])
                transaction.Commit()
            except Exception:
                if transaction.GetStatus() == DB.TransactionStatus.Started:
                    transaction.RollBack()
                raise
        if cell_names_list:
            s = Settings()
            s.mode = u"params"
            s.params_model = PARAMS_MODEL \
                if els_binding(PARAMS_MODEL)[0] is not None else u""
            s.params_specs = []
            s.params_cells = True
            s.params_cell_names = cell_names_list
            s.params_copy = False
            s.params_reapply = True
            apply_params(items, cell_targets, s)
        results, notes = cable_import(order, options["overwrite"],
                                      options["add_params"],
                                      options["to_boards"],
                                      options["incomers"],
                                      options["fuzzy"])
        group.Assimilate()
    except Exception as error:
        if group.GetStatus() == DB.TransactionStatus.Started:
            group.RollBack()
        output.print_md(u"### Cable data stopped with an error")
        output.print_code(traceback.format_exc())
        forms.alert(u"Stopped with an error - nothing was changed:\n\n{}"
                    .format(error), title=CABLE_TITLE)
        return
    output.print_md(u"## Cable data from Excel - {} - {}".format(
        md_safe(os.path.basename(path)) if path else u"parameters only",
        VERSION))
    for t in order:
        output.print_md(u"- Sheet '{}': {} feeders{} - {}".format(
            md_safe(t[u"sheet"]), len(t[u"rows"]),
            u", {} INCOMER row(s){}".format(
                len(t[u"incomers"]), u"" if options["incomers"]
                else u" (not used - option off)")
            if t.get(u"incomers") else u"", md_safe(u", ".join(
                u"{} -> {}".format(h, n) for _, h, n in t[u"columns"]))))
    if options["add_params"] or options["make_cells"] or extra[u"entries"]:
        output.print_md(u"- Parameters on: " + md_safe(on_text))
    if extra_notes:
        output.print_md(u"### Shared parameters from the {} {}".format(
            u"Excel list" if extra[u"source"] == EXTRA_EXCEL
            else u"shared parameter file", md_safe(extra[u"path"] or u"")))
        for line in extra_notes:
            output.print_md(u"- " + md_safe(line))
    if options["make_cells"] and not cell_names_list:
        output.print_md(u"- JCB_LS_ parameters: all already on " +
                        md_safe(on_text))
    for line in notes:
        output.print_md(u"- " + md_safe(line))
    if not path:
        forms.alert(u"Parameters done on {}{}{}. Details in the output "
                    u"window. One undo step (Ctrl+Z).".format(
                        on_text or u"-", u"; {} JCB_LS_ parameter(s)".format(
                            len(cell_names_list))
                        if cell_names_list else u"",
                        u"; {} from the {}".format(
                            len(extra[u"entries"]),
                            u"Excel list" if extra[u"source"] == EXTRA_EXCEL
                            else u"shared parameter file")
                        if extra[u"entries"] else u""), title=CABLE_TITLE)
        return
    output.print_table(
        [[md_safe(u"{}".format(x)) for x in r] for r in results],
        columns=[u"Sheet", u"Row", u"CIRCUIT/FEEDER NO.",
                 u"Revit circuits (panel : no.) / board" + (
                     u" + boards fed" if options["to_boards"] else u""),
                 u"Values", u"Problems", u"Matched by / checks"])
    missing = [r for r in results if r[3].startswith(u"NOT FOUND")]
    heads = [r for r in results if r[2].startswith(u"INCOMER: ")]
    differ = [r for r in results if u"DIFFERENT:" in r[6]]
    if differ:
        output.print_md(u"### Check these - written, but something differs "
                        u"from Revit ({})".format(len(differ)))
        output.print_table(
            [[md_safe(u"{}".format(x)) for x in (r[0], r[1], r[2], r[3],
                                                 r[6])] for r in differ],
            columns=[u"Sheet", u"Row", u"CIRCUIT/FEEDER NO.",
                     u"Revit", u"Matched by / checks"])
    heads_missing = [r for r in heads if r in missing]
    missing = [r for r in missing if r not in heads_missing]
    output.print_md(u"The panel schedules show the values where their "
                    u"columns use these parameters (Column Parameters "
                    u"button). One undo step (Ctrl+Z).")
    written = 0
    for r in results:
        try:
            written += int(r[4].split(u" ")[0])
        except (ValueError, IndexError):
            pass
    forms.alert(u"{} Excel row(s) matched to Revit circuits, {} value(s) "
                u"written.\n{} feeder(s) not found.{}{}{}\n\n"
                u"Details in the output window.".format(
                    len(results) - len(heads) - len(missing), written,
                    len(missing),
                    u"\n{} INCOMER row(s) written to their board (header)"
                    u"{}.".format(len(heads) - len(heads_missing),
                                  u", {} without a board".format(
                                      len(heads_missing))
                                  if heads_missing else u"")
                    if heads else u"",
                    u"\n{} row(s) where the panel / circuit no. / poles / "
                    u"breaker / load (+/- 1 kW) differ from Revit - see "
                    u"'Check these' in the output window.".format(
                        len(differ)) if differ else u"",
                    u"\n{} JCB_LS_ parameter(s) on {}.".format(
                        len(cell_names_list), on_text)
                    if cell_names_list else u""),
                title=CABLE_TITLE)


# =============================================================================
# ELS rating - one value (e.g. 30 mA) on every circuit of DB / LDB / PDB / EDB panels
# -----------------------------------------------------------------------------
# A panel schedule column such as ELS RATING shows an instance parameter of
# each electrical circuit. This writes one value into that parameter on all
# circuits (and spares) of the ticked panel schedules - only for distribution
# panels (by panel name: DB, LDB, PDB, EDB, ELDB, EPDB - tick which; never
# MDB / SMDB / ESMDB). Rows without a circuit can get a spare first, so the
# whole column is filled. Text parameter -> the text as typed ("30 mA");
# Electrical Current parameter -> 0.03 A (shown as set in the template);
# Number parameter -> the number (30).
# Missing parameter: added to Electrical Circuits (instance) - an existing
# project parameter of that name gets the category, else a Text shared
# parameter from Revit's shared parameter file or %APPDATA%\JR Tools\
# JR_Tools_Shared_Parameters.txt. An empty ELS RATING column in the template
# is linked to it and the template re-applied to the ticked schedules.
# =============================================================================
MODE_ELS = u"ELS rating for DB / LDB / PDB / EDB circuits  (e.g. 30 mA in every row)"
ELS_PARAM = u"ELS Rating"         # default circuit parameter name
ELS_VALUE = u"30 mA"              # default value
ELS_PARAM_WORDS = (u"els", u"rcd", u"rccb", u"elcb", u"leak", u"residual",
                   u"earthleak")
ELS_KIND_RE = re.compile(r"^(E?)([LP]?)DB\d*[A-Z]?$")
ELS_KINDS = (u"DB", u"LDB", u"PDB", u"EDB", u"ELDB", u"EPDB")   # tick boxes
ELS_KIND_NAMES = {u"DB": u"DB", u"LDB": u"LDB (lighting)",
                  u"PDB": u"PDB (power)", u"EDB": u"EDB (emergency)",
                  u"ELDB": u"ELDB (emerg. lighting)",
                  u"EPDB": u"EPDB (emerg. power)"}


def els_kind(name):
    """'DB' / 'LDB' / 'PDB' / 'EDB' / 'ELDB' / 'EPDB' from a panel name,
    else None. MDB, SMDB, ESMDB ... are never a match."""
    if not isinstance(name, basestring_types):
        return None
    for token in re.split(r"[^A-Za-z0-9]+", (name or u"").upper()):
        found = ELS_KIND_RE.match(token)
        if found:
            return found.group(1) + found.group(2) + u"DB"
    return None


def els_panel(view):
    try:
        return doc.GetElement(view.GetPanel())
    except Exception:
        return None


def els_panel_name(panel):
    """The panel's Panel Name (what the schedule shows), else its name."""
    if panel is None:
        return u""
    try:
        param = panel.get_Parameter(DB.BuiltInParameter.RBS_ELEC_PANEL_NAME)
        if param is not None and param.AsString():
            return param.AsString()
    except Exception:
        pass
    return element_name(panel)


def els_item_kind(item, kinds=None):
    """Safe wrapper - a schedule that cannot be read is simply not a
    DB / LDB / PDB / EDB board."""
    try:
        return _els_item_kind(item, kinds)
    except Exception:
        return None


def _els_item_kind(item, kinds=None):
    """DB / LDB / PDB / EDB ... kind of a schedule item (panel name, then
    schedule name, then template name) - None for templates, other boards
    and kinds not in kinds (None = all kinds)."""
    if item.is_template:
        return None
    view = item.element
    names = [els_panel_name(els_panel(view)), element_name(view)]
    try:
        names.append(element_name(doc.GetElement(view.GetTemplate())))
    except Exception:
        pass
    for name in names:
        if not isinstance(name, basestring_types):
            continue
        kind = els_kind(name)
        if kind:
            return kind if kinds is None or kind in kinds else None
        if name and re.search(r"(^|[^A-Z])(E?S?M)DB", name.upper()):
            return None            # MDB / SMDB / ESMDB board
    return None


def els_circuits(panel):
    """Circuits, spares and spaces fed by the panel."""
    from Autodesk.Revit.DB.Electrical import ElectricalSystem
    out = []
    pid = id_value(panel.Id)
    for system in DB.FilteredElementCollector(doc).OfClass(ElectricalSystem):
        try:
            base = system.BaseEquipment
        except Exception:
            base = None
        if base is not None and id_value(base.Id) == pid:
            out.append(system)
    return out


def els_circuit_type(system):
    try:
        return u"{}".format(system.CircuitType)     # Circuit / Spare / Space
    except Exception:
        return u"Circuit"


def els_param_names(items):
    """Writable parameter names of a circuit of the first DB / LDB / PDB / EDB panel -
    likely ELS / RCD ones first."""
    for item in items:
        if not getattr(item, "els", None):
            continue
        panel = els_panel(item.element)
        circuits = els_circuits(panel) if panel else []
        circuits = [c for c in circuits if els_circuit_type(c) == u"Circuit"]
        if not circuits:
            continue
        names = set()
        for param in circuits[0].Parameters:
            try:
                if param.IsReadOnly or param.StorageType not in (
                        DB.StorageType.String, DB.StorageType.Double,
                        DB.StorageType.Integer):
                    continue
                names.add(param.Definition.Name)
            except Exception:
                pass
        return sorted(names, key=lambda n: (
            not any(w in norm(n) for w in ELS_PARAM_WORDS), n.lower()))
    return []


def els_number(text):
    """'30 mA' -> (30.0, 'ma'), '0.03 A' -> (0.03, 'a'), else (None, '')"""
    found = re.match(r"^\s*([0-9]+(?:[.,][0-9]+)?)\s*([a-zA-Z]*)\s*$",
                     text or u"")
    if not found:
        return None, u""
    return float(found.group(1).replace(u",", u".")), found.group(2).lower()


def els_is_current(param):
    try:
        return param.Definition.GetDataType() == DB.SpecTypeId.Current
    except Exception:
        try:
            return u"{}".format(param.Definition.UnitType) == u"UT_Electrical_Current"
        except Exception:
            return False


def els_current_internal(amps):
    try:
        return DB.UnitUtils.ConvertToInternalUnits(amps, DB.UnitTypeId.Amperes)
    except Exception:
        return amps                # internal unit of current is the ampere


def els_is_empty(param):
    try:
        if not param.HasValue:
            return True
        if param.StorageType == DB.StorageType.String:
            return not (param.AsString() or u"").strip()
        if param.StorageType == DB.StorageType.Double:
            return abs(param.AsDouble()) < 1e-9
        if param.StorageType == DB.StorageType.Integer:
            return param.AsInteger() == 0
    except Exception:
        pass
    return False


def els_set(param, text):
    """Write the value. -> 'set' / 'same' / reason it was not written"""
    if param.IsReadOnly:
        return u"read-only (formula or built-in)"
    kind = param.StorageType
    if kind == DB.StorageType.String:
        if (param.AsString() or u"") == text:
            return u"same"
        param.Set(text)
        return u"set"
    number, unit = els_number(text)
    if number is None:
        return u"'{}' is not a number for a number parameter".format(text)
    if kind == DB.StorageType.Double:
        if els_is_current(param):
            amps = number / 1000.0 if unit == u"ma" else number
            value = els_current_internal(amps)
        else:
            value = number
        if param.HasValue and abs(param.AsDouble() - value) < 1e-9:
            return u"same"
        param.Set(value)
        return u"set"
    if kind == DB.StorageType.Integer:
        if param.HasValue and param.AsInteger() == int(round(number)):
            return u"same"
        param.Set(int(round(number)))
        return u"set"
    return u"parameter type not supported"


def els_fill_spares(view):
    """A spare in every empty slot of the schedule. -> number added"""
    body = view.GetTableData().GetSectionData(DB.SectionType.Body)
    if body is None:
        return 0
    added, seen = 0, set()
    for r in rows(body):
        for c in cols(body):
            try:
                slot = view.GetSlotNumberByCell(r, c)
            except Exception:
                continue
            if slot is None or slot <= 0 or slot in seen:
                continue
            try:
                circuit = view.GetCircuitIdByCell(r, c)
            except Exception:
                continue
            if circuit is None or circuit == DB.ElementId.InvalidElementId:
                try:
                    if view.IsSpace(r, c) or view.IsSpare(r, c):
                        seen.add(slot)
                        continue
                except Exception:
                    pass
                try:
                    view.AddSpare(r, c)
                    added += 1
                except Exception:
                    continue
            seen.add(slot)
    return added


ELS_SHARED_GROUP = u"JR Tools"
ELS_SHARED_FILE = u"JR_Tools_Shared_Parameters.txt"   # in %APPDATA%\JR Tools


def els_circuit_category():
    return doc.Settings.Categories.get_Item(
        DB.BuiltInCategory.OST_ElectricalCircuit)


def els_binding(name):
    """(definition, binding) of the project parameter called name"""
    iterator = doc.ParameterBindings.ForwardIterator()
    iterator.Reset()
    while iterator.MoveNext():
        if iterator.Key is not None and iterator.Key.Name == name:
            return iterator.Key, iterator.Current
    return None, None


def els_param_id(name):
    definition, _ = els_binding(name)
    try:
        return definition.Id
    except Exception:
        return None


def els_shared_definition(name):
    """External definition called name: from the shared parameter file
    already set in Revit, else made in the JR Tools file (Text)."""
    import io
    import os
    app = doc.Application
    original = app.SharedParametersFilename or u""
    try:
        if original and os.path.isfile(original):
            opened = app.OpenSharedParameterFile()
            if opened is not None:
                for group in opened.Groups:
                    for definition in group.Definitions:
                        if definition.Name == name:
                            return definition, original
        folder = os.path.join(os.environ.get("APPDATA") or
                              os.path.expanduser(u"~"), u"JR Tools")
        if not os.path.isdir(folder):
            os.makedirs(folder)
        path = os.path.join(folder, ELS_SHARED_FILE)
        if not os.path.isfile(path):
            with io.open(path, "w", encoding="utf-16") as f:
                f.write(u"")
        app.SharedParametersFilename = path
        opened = app.OpenSharedParameterFile()
        group = opened.Groups.get_Item(ELS_SHARED_GROUP) or \
            opened.Groups.Create(ELS_SHARED_GROUP)
        definition = group.Definitions.get_Item(name)
        if definition is None:
            try:
                options = DB.ExternalDefinitionCreationOptions(
                    name, DB.SpecTypeId.String.Text)
            except Exception:
                options = DB.ExternalDefinitionCreationOptions(
                    name, DB.ParameterType.Text)
            options.Description = u"ELS / RCD rating of the circuit"
            definition = group.Definitions.Create(options)
        return definition, path
    finally:
        try:
            app.SharedParametersFilename = original
        except Exception:
            pass


def els_insert(definition, binding, again=False):
    bindings = doc.ParameterBindings
    method = bindings.ReInsert if again else bindings.Insert
    for group in (u"GroupTypeId", u"BuiltInParameterGroup"):
        try:
            value = DB.GroupTypeId.Electrical if group == u"GroupTypeId" \
                else DB.BuiltInParameterGroup.PG_ELECTRICAL
            if method(definition, binding, value):
                return True
        except Exception:
            pass
    return bool(method(definition, binding))


def els_ensure_param(name):
    """Make sure name is an instance parameter of Electrical Circuits.
    -> (ok, message)"""
    category = els_circuit_category()
    definition, binding = els_binding(name)
    if definition is not None:
        if binding.Categories.Contains(category):
            return True, u"already on Electrical Circuits"
        if isinstance(binding, DB.TypeBinding):
            return False, (u"'{}' is a TYPE parameter - circuits need an "
                           u"instance parameter".format(name))
        categories = binding.Categories
        categories.Insert(category)
        new = doc.Application.Create.NewInstanceBinding(categories)
        if els_insert(definition, new, again=True):
            return True, u"Electrical Circuits added to the existing " \
                u"parameter"
        return False, u"could not add Electrical Circuits to '{}'".format(name)
    definition, path = els_shared_definition(name)
    categories = doc.Application.Create.NewCategorySet()
    categories.Insert(category)
    binding = doc.Application.Create.NewInstanceBinding(categories)
    if els_insert(definition, binding):
        return True, u"new shared parameter '{}' (from {}) added to " \
            u"Electrical Circuits".format(name, path)
    return False, u"could not add '{}' to Electrical Circuits".format(name)


def els_link_template(template, name):
    """Show the parameter in the template's ELS RATING column (body cells
    that are empty or plain text). -> 'linked' / 'already' / reason"""
    pid = els_param_id(name)
    if pid is None:
        return u"parameter not in the project"
    data = template.GetTableData()
    body = data.GetSectionData(DB.SectionType.Body)
    if body is None or body.NumberOfRows == 0:
        return u"template has no circuit rows"
    columns = [c for c, key in sorted(body_headings(data).items())
               if key.startswith(u"els")]
    if not columns:
        return u"no ELS RATING column found in the template"
    category = DB.ElementId(DB.BuiltInCategory.OST_ElectricalCircuit)
    linked = already = other = 0
    for c in columns:
        for r in rows(body):
            if is_child(body, r, c):
                continue
            current = param_key(body, r, c)
            if current == id_value(pid):
                already += 1
                continue
            if current is not None:
                other += 1          # shows another parameter - left as is
                continue
            if text_of(body, r, c).strip():
                other += 1          # typed text - left as is
                continue
            try:
                if body.IsAcceptableParamIdAndCategoryId(r, pid, category):
                    body.SetCellParamIdAndCategoryId(r, c, pid, category)
                    linked += 1
            except Exception:
                pass
    if linked:
        template.SetTableData(data)
        return u"linked"
    if already:
        return u"already"
    return u"ELS column shows something else - left as is" if other \
        else u"Revit did not accept the parameter in the column"


def els_prepare(targets, s):
    """Parameter on circuits + template column, before the values.
    -> list of report lines"""
    lines = []
    if s.els_bind:
        ok, message = els_ensure_param(s.els_param)
        lines.append(u"Parameter: " + message)
        doc.Regenerate()
    if s.els_link and els_param_id(s.els_param) is not None:
        templates = {}
        for item in targets:
            try:
                template_id = item.element.GetTemplate()
                templates.setdefault(id_value(template_id),
                                     (template_id, []))[1].append(item)
            except Exception:
                pass
        for template_id, items in templates.values():
            template = doc.GetElement(template_id)
            if template is None:
                continue
            result = els_link_template(template, s.els_param)
            lines.append(u"Template {}: {}".format(element_name(template),
                                                   result))
            if result != u"linked":
                continue
            for item in items:
                try:
                    item.element.GenerateInstanceFromTemplate(template_id)
                except Exception as error:
                    lines.append(u"{}: template not re-applied - {}".format(
                        item.display, error))
        doc.Regenerate()
    return lines


def els_panel_run(view, s):
    """Fill the ELS parameter on one schedule's panel (inside a transaction).
    -> dict of counts / problems"""
    out = {u"set": 0, u"same": 0, u"kept": 0, u"spares added": 0,
           u"skipped": 0, u"no parameter": 0, u"notes": []}
    panel = els_panel(view)
    if panel is None:
        out[u"notes"].append(u"no panel")
        return out
    if s.els_fill:
        out[u"spares added"] = els_fill_spares(view)
        if out[u"spares added"]:
            doc.Regenerate()
    allowed = [u"Circuit"] + ([u"Spare"] if s.els_spares else []) + \
        ([u"Space"] if s.els_spaces else [])
    reasons = {}
    for circuit in els_circuits(panel):
        if els_circuit_type(circuit) not in allowed:
            out[u"skipped"] += 1
            continue
        param = circuit.LookupParameter(s.els_param)
        if param is None:
            out[u"no parameter"] += 1
            continue
        if not s.els_overwrite and not els_is_empty(param):
            out[u"kept"] += 1
            continue
        try:
            result = els_set(param, s.els_value)
        except Exception as error:
            result = u"{}".format(error)
        if result in (u"set", u"same"):
            out[result] += 1
        else:
            reasons[result] = reasons.get(result, 0) + 1
    for reason, count in sorted(reasons.items()):
        out[u"notes"].append(u"{} circuit(s): {}".format(count, reason))
    if out[u"no parameter"]:
        out[u"notes"].append(
            u"{} circuit(s) have no '{}' parameter - add it as an instance "
            u"parameter of Electrical Circuits".format(out[u"no parameter"],
                                                      s.els_param))
    return out


def els_summary(out):
    parts = [u"{} set".format(out[u"set"])]
    for key in (u"same", u"kept", u"spares added", u"no parameter"):
        if out.get(key):
            parts.append(u"{} {}".format(out[key], {
                u"same": u"already right", u"kept": u"kept (had a value)",
                u"spares added": u"spares added",
                u"no parameter": u"without the parameter"}[key]))
    return u", ".join(parts) + (u"; " + u"; ".join(out[u"notes"])
                                if out[u"notes"] else u"")


def els_problem(s):
    if not (s.els_param or u"").strip():
        return u"Type the circuit parameter name (e.g. ELS Rating)."
    if not (s.els_value or u"").strip():
        return u"Type the value (e.g. 30 mA)."
    if not s.els_kinds:
        return u"Tick at least one board type (DB, LDB, PDB, EDB ...)."
    return None


def apply_els(targets, s):
    """Write the ELS value for real: one transaction. -> schedules done"""
    results = []
    transaction = DB.Transaction(doc, u"ELS rating {} - DB / LDB / PDB / EDB".format(
        s.els_value))
    transaction.Start()
    try:
        boards = [i for i in targets if els_item_kind(i, s.els_kinds)]
        notes = els_prepare(boards, s)
        for item in targets:
            kind = els_item_kind(item, s.els_kinds)
            if not kind:
                results.append((item.display, u"-", u"skipped - not a DB / "
                                u"LDB panel"))
                continue
            out = els_panel_run(item.element, s)
            results.append((item.display, kind, els_summary(out)))
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    output.print_md(u"## Copy Format - ELS rating '{}' in '{}' - {}".format(
        s.els_value, s.els_param, VERSION))
    for line in notes:
        output.print_md(u"- " + line)
    output.print_table([list(r) for r in results],
                       columns=[u"Schedule", u"Board", u"Circuits"])
    return len([r for r in results if r[1] != u"-"])


def run_lines_menu():
    """Step-by-step Fix lines (when the window cannot open)."""
    items = [i for i in all_items() if i.is_template]
    names = line_names()
    labels = []
    for item in items:
        try:
            count = missing_lines(item.element.GetTableData(), names)
        except Exception:
            count = 0
        labels.append((u"{}   - {} missing".format(item.display, count)
                       if count else item.display, item, count))
    chosen = forms.SelectFromList.show(
        [l for l, _, n in labels if n] + [l for l, _, n in labels if not n],
        multiselect=True, button_name=u"Fix lines",
        title=u"Templates (missing lines first)")
    if not chosen:
        return
    s = Settings()
    s.mode = u"lines"
    s.also = True
    targets = [i for l, i, _ in labels if l in chosen]
    done = apply_settings(all_items(), targets, s)
    forms.alert(u"{} table(s) done. One undo step (Ctrl+Z).".format(done),
                title=TITLE)


def run_els_menu():
    """Step-by-step version (when the window cannot open)."""
    config = script.get_config()
    s = Settings()
    s.mode = u"els"
    s.els_param = forms.ask_for_string(
        default=config.get_option("els_param", ELS_PARAM),
        prompt=u"Circuit parameter shown in the ELS column:", title=TITLE)
    if not s.els_param:
        return
    s.els_value = forms.ask_for_string(
        default=config.get_option("els_value", ELS_VALUE),
        prompt=u"Value for every circuit of the chosen DB / LDB / PDB / EDB panels:",
        title=TITLE)
    if not s.els_value:
        return
    kinds = forms.SelectFromList.show(
        [ELS_KIND_NAMES[k] for k in ELS_KINDS], multiselect=True,
        button_name=u"Next", title=u"Which boards?")
    if not kinds:
        return
    s.els_kinds = [k for k in ELS_KINDS if ELS_KIND_NAMES[k] in kinds]
    items = [i for i in all_items() if els_item_kind(i, s.els_kinds)]
    if not items:
        forms.alert(u"No DB / LDB / PDB / EDB panel schedules found (by panel name).",
                    title=TITLE)
        return
    chosen = forms.SelectFromList.show(
        [i.display for i in items], multiselect=True, button_name=u"Apply",
        title=u"DB / LDB / PDB / EDB schedules - {} in {}".format(s.els_value,
                                                    s.els_param))
    if not chosen:
        return
    config.els_param, config.els_value = s.els_param, s.els_value
    script.save_config()
    done = apply_els([i for i in items if i.display in chosen], s)
    forms.alert(u"{} schedule(s) done. One undo step (Ctrl+Z). Details in "
                u"the output window.".format(done), title=TITLE)


# =============================================================================
# Run
# =============================================================================
class Item(object):
    def __init__(self, element, is_template):
        self._element = element
        self.id = element.Id
        self.is_template = is_template
        if is_template:
            try:
                kind = u"{}".format(element.GetPanelScheduleType())
            except Exception:
                kind = u"?"
            self.display = u"[Template]  {}   ({})".format(
                element_name(element), kind)
        else:
            template = doc.GetElement(element.GetTemplate())
            self.display = u"[Schedule]  {}   (template: {})".format(
                element_name(element),
                element_name(template) if template else u"none")


def _element_of(item):
    """The item's element - fetched again by id when the one held is no
    longer valid (undo, rolled-back preview, schedule rebuilt ...)."""
    element = item._element
    try:
        if element is not None and element.IsValidObject:
            return element
    except Exception:
        pass
    item._element = doc.GetElement(item.id)
    return item._element


Item.element = property(_element_of)


def valid(element):
    try:
        return element is not None and element.IsValidObject
    except Exception:
        return False


def all_items():
    templates = sorted(
        DB.FilteredElementCollector(doc).OfClass(PanelScheduleTemplate),
        key=lambda t: element_name(t).lower())
    schedules = sorted(
        [v for v in DB.FilteredElementCollector(doc).OfClass(PanelScheduleView)
         if not v.IsPanelScheduleTemplate()],
        key=lambda v: element_name(v).lower())
    return [Item(t, True) for t in templates] + \
        [Item(v, False) for v in schedules]


def ask_groups(fit_only=False):
    """-> (groups, also schedules, fit text, capitals) or Nones"""
    config = script.get_config()
    switches = {}
    if not fit_only:
        for group in GROUP_ORDER:
            switches[group] = bool(config.get_option(
                "copy_" + group.lower(), True))
        switches[FIT_SWITCH] = bool(config.get_option("fit_text", True))
        switches[CAPS_SWITCH] = bool(config.get_option("capitals", True))
    switches[ALSO_SCHEDULES] = bool(config.get_option("also_schedules", True))
    switches[REAPPLY] = bool(config.get_option("reapply", False))
    result = forms.CommandSwitchWindow.show(
        [u"Fit text" if fit_only else u"Copy format"], switches=switches,
        message=u"Parameters and formulas are never changed:")
    if not result:
        return None, None, None, None
    choice, values = result if isinstance(result, tuple) else (result,
                                                               switches)
    if not choice:
        return None, None, None, None
    groups = [g for g in GROUP_ORDER if values.get(g)]
    fit = fit_only or bool(values.get(FIT_SWITCH))
    caps = not fit_only and bool(values.get(CAPS_SWITCH))
    if not fit_only:
        for group in GROUP_ORDER:
            setattr(config, "copy_" + group.lower(), bool(values.get(group)))
        config.fit_text = fit
        config.capitals = caps
        if not groups and not fit and not caps:
            return None, None, None, None
    config.also_schedules = bool(values.get(ALSO_SCHEDULES))
    OPTIONS["reapply"] = config.reapply = bool(values.get(REAPPLY))
    script.save_config()
    return groups, bool(values.get(ALSO_SCHEDULES)), fit, caps


def run():
    """Open the Copy Format window (the step-by-step menus if it fails)."""
    bind()
    del KEPT[:]
    OPTIONS["reapply"] = False
    try:
        window = CopyFormatWindow()
    except Exception:
        output.print_md(u"Copy Format window could not open - using the "
                        u"step-by-step menus instead.")
        output.print_code(traceback.format_exc())
        run_menu()
        return
    try:
        window.ShowDialog()
    except Exception:
        output.print_md(u"### Copy Format stopped with an error")
        output.print_code(traceback.format_exc())
        raise


def run_menu():
    mode = forms.CommandSwitchWindow.show(
        [MODE_MDB, MODE_JR, MODE_COPY, MODE_ROWS, MODE_TIDY, MODE_FIT,
         MODE_LINES, MODE_SHADE, MODE_UNITS, MODE_PARAMS, MODE_ELS],
        message=u"Copy Format - " + VERSION)
    if mode == MODE_MDB:
        run_jr(layout=True)
    elif mode == MODE_JR:
        run_jr()
    elif mode == MODE_COPY:
        run_copy()
    elif mode == MODE_ROWS:
        run_rows()
    elif mode == MODE_TIDY:
        run_tidy()
    elif mode == MODE_FIT:
        run_fit()
    elif mode == MODE_LINES:
        run_lines_menu()
    elif mode == MODE_SHADE:
        run_shade_menu()
    elif mode == MODE_UNITS:
        run_units_menu()
    elif mode == MODE_PARAMS:
        run_params_menu()
    elif mode == MODE_ELS:
        run_els_menu()


class LiveTable(object):
    """A schedule's sections, edited in place (view.GetSectionData)."""

    def __init__(self, view):
        self.view = view
        self.data = view.GetTableData()

    def GetSectionData(self, section_type):
        try:
            return self.view.GetSectionData(section_type)
        except Exception:
            return self.data.GetSectionData(section_type)


def is_template(element):
    try:
        return isinstance(element, PanelScheduleTemplate) or \
            bool(element.IsPanelScheduleTemplate())
    except Exception:
        return False


def get_table(element):
    """Table to edit: a template's data copy (saved with save_table), or a
    schedule's live sections."""
    if is_template(element) or not hasattr(element, "GetSectionData"):
        return element.GetTableData()
    return LiveTable(element)


def save_table(label, element, data, problems):
    """GetTableData() of a template is a COPY - changes only reach the
    template with SetTableData. Then read back what Revit kept."""
    # Revit makes `data` invalid once SetTableData has used it, so note
    # what was built BEFORE saving and compare with that afterwards.
    built = table_snapshot(data)
    if not isinstance(data, LiveTable) and hasattr(element, "SetTableData"):
        try:
            element.SetTableData(data)
        except Exception as error:
            problems.append(u"{}: not saved - {}".format(label, error))
    KEPT.append((label, element, lost_cells(element, built)))
    return built


def table_snapshot(data):
    """{section name: (rows, {(r, c): (style signature, text)})}"""
    snap = {}
    for name, section_type in SECTIONS:
        try:
            section = data.GetSectionData(section_type)
        except Exception:
            continue
        if section is None:
            continue
        cells = {}
        for r in rows(section):
            for c in cols(section):
                try:
                    cells[(r, c)] = (signature(section.GetTableCellStyle(
                        r, c)), text_of(section, r, c))
                except Exception:
                    pass
        snap[name] = (section.NumberOfRows, cells)
    return snap


def lost_cells(element, built):
    """Cells whose look / text differ between what was built and what Revit
    gives back now. None = could not check."""
    try:
        fresh = element.GetTableData()
    except Exception:
        return None
    lost = 0
    for name, section_type in SECTIONS:
        b = fresh.GetSectionData(section_type)
        if name not in built or b is None:
            continue
        count, cells = built[name]
        if count != b.NumberOfRows:
            lost += abs(count - b.NumberOfRows)
            continue
        for (r, c), (sig, text) in cells.items():
            try:
                if signature(b.GetTableCellStyle(r, c)) != sig or \
                        text_of(b, r, c) != text:
                    lost += 1
            except Exception:
                pass
    return lost


def reapply_step(items, targets, problems):
    """Rebuild the schedules of the chosen templates from them. -> count"""
    if not OPTIONS.get("reapply"):
        return None
    ids = set(id_value(t.element.Id) for t in targets if t.is_template)
    done = []
    for item in items:
        if item.is_template or not valid(item.element):
            continue
        try:
            template_id = item.element.GetTemplate()
            if id_value(template_id) in ids:
                item.element.GenerateInstanceFromTemplate(template_id)
                done.append(item.display)
        except Exception as error:
            problems.append(u"{}: template not re-applied - {}".format(
                item.display, error))
    return done


def report_saved(regen):
    """What Revit kept, and schedules re-applied."""
    if regen is not None:
        output.print_md(u"**{} schedule(s) rebuilt from their template:**"
                        .format(len(regen)))
        for name in regen:
            output.print_md(u"- " + name)
        if not regen:
            output.print_md(u"No schedule uses the ticked template(s). Tick "
                            u"the schedule itself (its template is then "
                            u"changed and the schedule rebuilt).")
    bad = [(label, lost) for label, _, lost in KEPT if lost]
    if bad:
        output.print_md(u"### Not kept by Revit")
        output.print_table([[label, lost] for label, lost in bad],
                           columns=[u"Table", u"Cells not kept"])
        output.print_md(u"Schedules keep their own copy of the template - "
                        u"run again with **Re-apply the template to its "
                        u"schedules** ticked to update them.")
    elif KEPT:
        output.print_md(u"Checked: every change was kept by Revit "
                        u"({} table(s)).".format(len(KEPT)))


def caps_step(label, data, caps_done, problems):
    try:
        caps_done[0] += caps_table(data)
    except Exception as error:
        problems.append(u"{}: capitals failed - {}".format(label, error))


def fit_step(label, element, data, fits, problems):
    try:
        fits.append((label, fit_table(element, data)))
    except Exception as error:
        problems.append(u"{}: fit text failed - {}".format(label, error))


def run_fit():
    items = all_items()
    if not items:
        forms.alert(u"No panel schedule templates in this project.",
                    title=TITLE)
        return
    targets = forms.SelectFromList.show(
        items, name_attr="display", multiselect=True,
        title=u"Fit text - tick the templates / schedules with wrapped "
              u"labels", button_name=u"Next", width=760, height=600)
    if not targets:
        return
    if not isinstance(targets, list):
        targets = [targets]
    _, also, _, _ = ask_groups(fit_only=True)
    if also is None:
        return
    fits, problems = [], []
    transaction = DB.Transaction(doc, u"Copy format: fit text")
    transaction.Start()
    try:
        for label, element in with_schedules(items, targets, also):
            data = get_table(element)
            fit_step(label, element, data, fits, problems)
            save_table(label, element, data, problems)
        regen = reapply_step(items, targets, problems)
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    report_saved(regen)
    output.print_md(u"## Copy Format - fit text - " + VERSION)
    print_fit(fits)
    if problems:
        output.print_md(u"### Not done")
        for line in problems:
            output.print_md(u"- " + line)
    fixed = sum(f[u"wider"] + f[u"smaller"] + f[u"taller"] for _, f in fits)
    left = sum(f[u"wraps"] for _, f in fits)
    forms.alert(u"{} label(s) fitted in {} table(s).{}\n\nOne undo step "
                u"(Ctrl+Z). Details in the output window."
                .format(fixed, len(fits), u"\n{} still wrap - see the "
                        u"output window.".format(left) if left else u""),
                title=TITLE)


def with_schedules(items, targets, also):
    tables = [(t.display, t.element) for t in targets]
    if not also or OPTIONS.get("reapply"):
        return tables              # re-applied schedules get it anyway
    template_ids = set(id_value(t.element.Id) for t in targets
                       if t.is_template)
    chosen_ids = set(id_value(t.element.Id) for t in targets)
    for item in items:
        if item.is_template or id_value(item.element.Id) in chosen_ids:
            continue
        try:
            if id_value(item.element.GetTemplate()) in template_ids:
                tables.append((item.display + u"  - uses a chosen template",
                               item.element))
        except Exception:
            pass
    return tables


def run_jr(layout=False):
    items = all_items()
    if not items:
        forms.alert(u"No panel schedule templates in this project.",
                    title=TITLE)
        return
    # switchboard / MDB templates first
    items.sort(key=lambda i: (not i.is_template,
                              u"switchboard" not in i.display.lower() and
                              u"mdb" not in i.display.lower(),
                              i.display.lower()))
    targets = forms.SelectFromList.show(
        items, name_attr="display", multiselect=True,
        title=u"JR standard - tick the MDB template (and any others) to get "
              u"the JR look", button_name=u"Next", width=760, height=600)
    if not targets:
        return
    if not isinstance(targets, list):
        targets = [targets]
    groups, also, fit, caps = ask_groups()
    if groups is None:
        return
    tables = with_schedules(items, targets, also)
    results, problems, fits, caps_done = [], [], [], [0]
    transaction = DB.Transaction(doc, u"Copy format: JR standard")
    transaction.Start()
    try:
        for label, element in tables:
            data = get_table(element)
            if layout and is_template(element):
                done, missing = mdb_layout(data)
                problems.extend(u"{}: {}".format(label, m) for m in missing)
                for line in done:
                    output.print_md(u"- {}: {}".format(label, line))
            try:
                results.append((label, jr_table(data, groups)))
            except Exception as error:
                problems.append(u"{}: failed - {}".format(label, error))
            if caps:
                caps_step(label, data, caps_done, problems)
            if fit:
                fit_step(label, element, data, fits, problems)
            save_table(label, element, data, problems)
        regen = reapply_step(items, targets, problems)
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    report_saved(regen)
    output.print_md(u"## Copy Format - JR standard - " + VERSION)
    output.print_md(u"Changed: {}  \nParameters, formulas and merged "
                    u"cells were not changed.".format(
                        u", ".join(groups + ([u"Fit text"] if fit else []) +
                                   ([u"Capitals ({} texts)".format(
                                       caps_done[0])] if caps else []))))
    output.print_table(
        [[label, c[u"title"], c[u"heading"], c[u"label"], c[u"value"],
          c[u"total"], c[u"locked"] + c[u"no match"]]
         for label, c in results],
        columns=[u"Table", u"Titles", u"Headings", u"Info labels",
                 u"Values", u"Totals", u"Left as is"])
    print_fit(fits)
    if problems:
        output.print_md(u"### Not done")
        for line in problems:
            output.print_md(u"- " + line)
    forms.alert(u"JR standard look applied to {} table(s).\n\nNext: run Copy "
                u"Format again, choose 'Copy the look...', pick the MDB "
                u"template as source and your DB / SMDB templates as "
                u"targets.\n\nOne undo step (Ctrl+Z)."
                .format(len(results)), title=TITLE)


def run_copy():
    items = all_items()
    if not items:
        forms.alert(u"No panel schedule templates or schedules in this "
                    u"project.", title=TITLE)
        return
    picked = forms.SelectFromList.show(
        items, name_attr="display", multiselect=False,
        title=u"1/3  SOURCE - the panel schedule (or template) that already "
              u"looks right", button_name=u"Use this look",
        width=760, height=600)
    if not picked:
        return
    source_item = picked[0] if isinstance(picked, list) else picked
    targets = forms.SelectFromList.show(
        [i for i in items if i.element.Id != source_item.element.Id],
        name_attr="display", multiselect=True,
        title=u"2/3  TARGETS - templates / schedules to get the same look "
              u"(DB, SMDB, ...)", button_name=u"Next", width=760, height=600)
    if not targets:
        return
    if not isinstance(targets, list):
        targets = [targets]
    groups, also, fit, caps = ask_groups()
    if groups is None:
        return
    tables = with_schedules(items, targets, also)
    source = Source(source_item.element.GetTableData())
    results, problems, fits, caps_done = [], [], [], [0]
    transaction = DB.Transaction(doc, u"Copy format: " +
                                 element_name(source_item.element))
    transaction.Start()
    try:
        for label, element in tables:
            data = get_table(element)
            try:
                counts = format_table(source, data, groups)
                results.append((label, counts))
            except Exception as error:
                problems.append(u"{}: failed - {}".format(label, error))
            if caps:
                caps_step(label, data, caps_done, problems)
            if fit:
                fit_step(label, element, data, fits, problems)
            save_table(label, element, data, problems)
        regen = reapply_step(items, targets, problems)
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    report_saved(regen)
    if caps:
        groups = groups + [u"Capitals ({} texts)".format(caps_done[0])]
    report(source_item, groups, results, problems, fits)


def report(source_item, groups, results, problems, fits=()):
    output.print_md(u"## Copy Format - " + VERSION)
    output.print_md(u"Source: **{}**  \nCopied: {}  \nCell contents, "
                    u"formulas and merged cells were not changed (texts "
                    u"only in capitals if chosen)."
                    .format(source_item.display, u", ".join(
                        groups + ([u"Fit text"] if fits else []))))
    rows_out = []
    for label, c in results:
        rows_out.append([label, c[u"text"], c[u"parameter"] + c[u"label"],
                         c[u"column"], c[u"kind"],
                         c[u"locked"] + c[u"no match"]])
    output.print_table(rows_out, columns=[
        u"Target", u"Same text", u"Same parameter / label",
        u"Same column heading", u"By kind of cell", u"Left as is"])
    output.print_md(u"*By kind of cell* = no matching heading / parameter "
                    u"in the source - the look most source cells of that "
                    u"kind have was used. Check those areas once.")
    print_fit(list(fits))
    if problems:
        output.print_md(u"### Not done")
        for line in problems:
            output.print_md(u"- " + line)
    formatted = sum(sum(v for k, v in c.items()
                        if k not in (u"locked", u"no match"))
                    for _, c in results)
    forms.alert(u"{} table(s) formatted like '{}' ({} cells).\n\nOne undo "
                u"step (Ctrl+Z). Details in the output window."
                .format(len(results), element_name(source_item.element),
                        formatted), title=TITLE)


# =============================================================================
# One window: everything above, with a live preview
# =============================================================================
# Left: what to do, source, targets, options. Right: preview of the source
# and of one target before / after - the "after" is worked out in a Revit
# transaction that is rolled back, so nothing changes until Apply.
PREVIEW_BODY_ROWS = 14        # circuit rows shown in the preview
PREVIEW_WIDTH_PX = 860.0      # widest section is drawn this wide

MODES = [  # key, radio button name
    (u"mdb", u"mode_mdb"), (u"jr", u"mode_jr"), (u"copy", u"mode_copy"), (u"rows", u"mode_rows"),
    (u"tidy", u"mode_tidy"), (u"fit", u"mode_fit"), (u"lines", u"mode_lines"),
    (u"shade", u"mode_shade"), (u"units", u"mode_units"),
    (u"params", u"mode_params"), (u"els", u"mode_els")]
MODE_NOTES = {
    u"mdb": u"MDB layout as the approved image: adds the title rows "
            u"(<Project Name> | <Project Code>, MAIN DISTRIBUTION BOARD "
            u"SCHEDULE - <Panel Name>), LOAD SUMMARY title, standard TCL / "
            u"DF / MDL / ODF / TDL and TOTAL LOAD PER PHASE labels and the "
            u"note row - only where missing - then the JR standard look. "
            u"Tick the MDB template(s): their panel schedules are rebuilt "
            u"from the template afterwards so they show the new rows.",
    u"jr": u"JR standard: black text on white, pale blue headings and "
           u"labels, pale amber key totals (busbar, phase totals, TCL, MDL, "
           u"TDL), thick black outline. Arial 7 pt, title rows 16 pt bold, 14 mm high, pale blue.",
    u"copy": u"Copies the look of the source (e.g. your MDB) to the ticked "
             u"templates - matched by text, meaning, parameter and column.",
    u"rows": u"Adds the ticked header rows of the source (e.g. Project Name / "
             u"Project Code) at the top of each ticked template.",
    u"tidy": u"Same font, size, bold and alignment for every cell of a kind - "
             u"e.g. footer totals labels in different sizes.",
    u"fit": u"Labels that wrap or run over the cell lines get a wider cell, "
            u"else slightly smaller text or a taller row.",
    u"lines": u"Every cell gets its border lines - also blank, merged and "
              u"title cells - with a thick outline round the table. 'Tick "
              u"templates with missing lines' finds them for you. ONLY the "
              u"border lines change - text, font, size, colours, alignment, "
              u"widths, rows and formulas stay exactly as they are. Tick "
              u"'Re-apply the template' so placed schedules show them too.",
    u"shade": u"One fill colour for the header (title rows, panel info, "
              u"INCOMING, OUTGOING column headings) and the totals block "
              u"(TCL / DF / MDL / ODF / TDL + note row); every other cell "
              u"white - the tan input shading goes too. ONLY the fill "
              u"changes: text, lines and formulas stay.",
    u"units": u"Number format of the load cells (True Load, Apparent Load, "
               u"phase loads, TCL / TDL ...) per board type - e.g. kW / kVA "
               u"for MDB / SMDB, W / VA for DB / LDB. Project units stay "
               u"kW. ONLY the number format changes: values, parameters, "
               u"text, lines and colours stay.",
    u"params": u"New shared parameters with the same settings as one you "
                u"use (e.g. JAC_EL_LS_CableType: Text, Instance, Electrical "
                u"Engineering, same categories), linked to the template "
                u"columns whose heading has the words - e.g. BREAKER RATING, "
                u"NO OF RUNS, NO OF CORES, PHASE / ECC CABLE SIZE; other "
                u"columns "
                u"are not touched. What the columns show now is copied "
                u"into them "
                u"first, so no value is lost. Cells written as <Name> in "
                u"the circuit rows (e.g. <JCB_LS_P1-Name>, <JCB_LS_P1-Count>"
                u", <JCB_LS_P1-Load>) can be made parameters of Electrical "
                u"Circuits too - tick the option below.",
    u"els": u"DB / LDB / PDB / EDB panels only (by panel name - MDB / SMDB / ESMDB are "
            u"never changed): writes the value into the circuit parameter "
            u"of every circuit, so the whole ELS RATING column shows it. "
            u"Changes circuit data, not the template look."}

CF_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="JR Tools - Copy Format" Width="1420" Height="900"
        MinWidth="1100" MinHeight="660" WindowStartupLocation="CenterScreen"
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
      <Setter Property="Margin" Value="0,3,0,3"/>
      <Setter Property="VerticalContentAlignment" Value="Center"/>
    </Style>
    <Style x:Key="Tab" TargetType="RadioButton">
      <Setter Property="Margin" Value="0,0,4,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="RadioButton">
            <Border x:Name="b" Background="White" BorderBrush="#C9D6E8"
                    BorderThickness="1" CornerRadius="4" Padding="12,4">
              <ContentPresenter/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsChecked" Value="True">
                <Setter TargetName="b" Property="Background" Value="#1F3864"/>
                <Setter Property="Foreground" Value="White"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
  </Window.Resources>
  <DockPanel>
    <Border DockPanel.Dock="Top" Background="#1F3864" Padding="16,10">
      <DockPanel>
        <TextBlock x:Name="version_text" DockPanel.Dock="Right"
                   Foreground="#C9D6E8" VerticalAlignment="Center"/>
        <TextBlock Text="JR Tools  |  Copy Format" Foreground="White"
                   FontSize="17" FontWeight="Bold"/>
      </DockPanel>
    </Border>
    <Border DockPanel.Dock="Bottom" Background="White" BorderBrush="#C9D6E8"
            BorderThickness="0,1,0,0" Padding="14,10">
      <DockPanel>
        <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
          <Button Content="Close" Click="close_click" IsCancel="True"/>
          <Button x:Name="apply_button" Content="Apply" Style="{StaticResource Primary}"
                  Click="apply_click"/>
        </StackPanel>
        <TextBlock x:Name="status_text" VerticalAlignment="Center"
                   TextWrapping="Wrap" Foreground="#5B6B84"
                   Text="Nothing is changed until you click Apply. One undo step (Ctrl+Z)."/>
      </DockPanel>
    </Border>
    <Grid Margin="12">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="400"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>
      <ScrollViewer Grid.Column="0" VerticalScrollBarVisibility="Auto"
                    Margin="0,0,12,0">
        <StackPanel>
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <Border Style="{StaticResource CardHead}"><StackPanel Orientation="Horizontal">
                <Border Style="{StaticResource Num}"><TextBlock Text="1" Style="{StaticResource NumText}"/></Border>
                <TextBlock Text="What to do" Style="{StaticResource HeadText}"/>
              </StackPanel></Border>
              <StackPanel Margin="12,8">
                <RadioButton x:Name="mode_mdb" GroupName="mode" Checked="mode_changed"
                             Content="MDB layout as the approved image (+ JR standard look)"/>
                <RadioButton x:Name="mode_copy" GroupName="mode" Checked="mode_changed"
                             Content="Copy the look of a source (MDB &#8594; DB / SMDB / lighting)"/>
                <RadioButton x:Name="mode_jr" GroupName="mode" Checked="mode_changed"
                             Content="JR standard (black on white, pale blue headings)"/>
                <RadioButton x:Name="mode_rows" GroupName="mode" Checked="mode_changed"
                             Content="Copy top rows (Project Name, Project Code ...)"/>
                <RadioButton x:Name="mode_tidy" GroupName="mode" Checked="mode_changed"
                             Content="Tidy text (same size for labels of a kind)"/>
                <RadioButton x:Name="mode_fit" GroupName="mode" Checked="mode_changed"
                             Content="Fit text only (labels that wrap)"/>
                <RadioButton x:Name="mode_lines" GroupName="mode" Checked="mode_changed"
                             Content="Fix lines (add missing border lines, thick outline)"/>
                <RadioButton x:Name="mode_shade" GroupName="mode" Checked="mode_changed"
                             Content="Shading (header + totals block one colour, rest white)"/>
                <RadioButton x:Name="mode_units" GroupName="mode" Checked="mode_changed"
                             Content="Units (kW / kVA for MDB / SMDB, W / VA for DB / LDB)"/>
                <RadioButton x:Name="mode_params" GroupName="mode" Checked="mode_changed"
                             Content="Column parameters (shared parameters like JAC_EL_LS_CableType for breaker, runs, cores, phase / ECC size)"/>
                <RadioButton x:Name="mode_els" GroupName="mode" Checked="mode_changed"
                             Content="ELS rating for DB / LDB / PDB / EDB circuits (e.g. 30 mA every row)"/>
                <TextBlock x:Name="mode_note" Style="{StaticResource Note}" Margin="0,6,0,0"/>
              </StackPanel>
            </StackPanel>
          </Border>
          <Border x:Name="source_card" Style="{StaticResource Card}">
            <StackPanel>
              <Border Style="{StaticResource CardHead}"><StackPanel Orientation="Horizontal">
                <Border Style="{StaticResource Num}"><TextBlock Text="2" Style="{StaticResource NumText}"/></Border>
                <TextBlock Text="Source - the one that already looks right" Style="{StaticResource HeadText}"/>
              </StackPanel></Border>
              <StackPanel Margin="12,8">
                <ComboBox x:Name="source_box" SelectionChanged="source_changed"/>
                <StackPanel x:Name="rows_card" Margin="0,8,0,0">
                  <TextBlock Text="Rows to copy:" FontWeight="SemiBold" Foreground="#1F3864"/>
                  <Border BorderBrush="#C9D6E8" BorderThickness="1" Margin="0,4,0,0" MaxHeight="150">
                    <ScrollViewer VerticalScrollBarVisibility="Auto">
                      <StackPanel x:Name="rows_panel" Margin="6,2"/>
                    </ScrollViewer>
                  </Border>
                  <StackPanel Orientation="Horizontal" Margin="0,6,0,0">
                    <TextBlock Text="Text size for the new rows:" VerticalAlignment="Center"/>
                    <TextBox x:Name="size_box" Width="50" Margin="6,0,0,0" LostFocus="option_changed"/>
                    <TextBlock Text="(blank = as source)" Style="{StaticResource Note}"
                               VerticalAlignment="Center" Margin="6,0,0,0"/>
                  </StackPanel>
                </StackPanel>
              </StackPanel>
            </StackPanel>
          </Border>
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <Border Style="{StaticResource CardHead}"><StackPanel Orientation="Horizontal">
                <Border Style="{StaticResource Num}"><TextBlock Text="3" Style="{StaticResource NumText}"/></Border>
                <TextBlock Text="Templates / schedules to change" Style="{StaticResource HeadText}"/>
              </StackPanel></Border>
              <StackPanel Margin="12,8">
                <DockPanel>
                  <Button DockPanel.Dock="Right" Content="None" Click="none_click" Margin="6,0,0,0"/>
                  <Button DockPanel.Dock="Right" Content="All shown" Click="all_click" Margin="6,0,0,0"/>
                  <TextBox x:Name="search_box" TextChanged="search_changed" Padding="5,3"
                           ToolTip="Search (e.g. DB, SMDB, lighting)"/>
                </DockPanel>
                <CheckBox x:Name="templates_only" Content="Templates only" IsChecked="True"
                          Click="search_changed"/>
                <Border BorderBrush="#C9D6E8" BorderThickness="1" Height="220">
                  <ScrollViewer VerticalScrollBarVisibility="Auto">
                    <StackPanel x:Name="targets_panel" Margin="6,2"/>
                  </ScrollViewer>
                </Border>
              </StackPanel>
            </StackPanel>
          </Border>
          <Border Style="{StaticResource Card}">
            <StackPanel>
              <Border Style="{StaticResource CardHead}"><StackPanel Orientation="Horizontal">
                <Border Style="{StaticResource Num}"><TextBlock Text="4" Style="{StaticResource NumText}"/></Border>
                <TextBlock Text="Options" Style="{StaticResource HeadText}"/>
              </StackPanel></Border>
              <StackPanel Margin="12,8">
                <StackPanel x:Name="params_panel" Margin="0,0,0,8">
                  <TextBlock Text="Column parameters" FontWeight="SemiBold" Foreground="#1F3864"/>
                  <DockPanel Margin="0,4,0,2">
                    <TextBlock Text="Same settings as:" Width="150" VerticalAlignment="Center"/>
                    <ComboBox x:Name="params_model_box" IsEditable="True"
                              SelectionChanged="params_model_changed" LostFocus="params_model_changed"/>
                  </DockPanel>
                  <TextBlock x:Name="params_model_note" Style="{StaticResource Note}" Margin="150,0,0,6"/>
                  <Grid>
                    <Grid.ColumnDefinitions>
                      <ColumnDefinition Width="*"/>
                      <ColumnDefinition Width="*"/>
                    </Grid.ColumnDefinitions>
                    <Grid.RowDefinitions>
                      <RowDefinition Height="Auto"/>
                      <RowDefinition Height="Auto"/>
                      <RowDefinition Height="Auto"/>
                      <RowDefinition Height="Auto"/>
                      <RowDefinition Height="Auto"/>
                      <RowDefinition Height="Auto"/>
                    </Grid.RowDefinitions>
                    <TextBlock Text="Column heading contains" FontWeight="SemiBold"/>
                    <TextBlock Grid.Column="1" Text="New shared parameter" FontWeight="SemiBold"/>
                    <TextBox x:Name="params_words_1" Grid.Row="1" Margin="0,3,6,0" Padding="4,2" LostFocus="option_changed"/>
                    <TextBox x:Name="params_name_1" Grid.Row="1" Grid.Column="1" Margin="0,3,0,0" Padding="4,2" LostFocus="option_changed"/>
                    <TextBox x:Name="params_words_2" Grid.Row="2" Margin="0,3,6,0" Padding="4,2" LostFocus="option_changed"/>
                    <TextBox x:Name="params_name_2" Grid.Row="2" Grid.Column="1" Margin="0,3,0,0" Padding="4,2" LostFocus="option_changed"/>
                    <TextBox x:Name="params_words_3" Grid.Row="3" Margin="0,3,6,0" Padding="4,2" LostFocus="option_changed"/>
                    <TextBox x:Name="params_name_3" Grid.Row="3" Grid.Column="1" Margin="0,3,0,0" Padding="4,2" LostFocus="option_changed"/>
                    <TextBox x:Name="params_words_4" Grid.Row="4" Margin="0,3,6,0" Padding="4,2" LostFocus="option_changed"/>
                    <TextBox x:Name="params_name_4" Grid.Row="4" Grid.Column="1" Margin="0,3,0,0" Padding="4,2" LostFocus="option_changed"/>
                    <TextBox x:Name="params_words_5" Grid.Row="5" Margin="0,3,6,0" Padding="4,2" LostFocus="option_changed"/>
                    <TextBox x:Name="params_name_5" Grid.Row="5" Grid.Column="1" Margin="0,3,0,0" Padding="4,2" LostFocus="option_changed"/>
                  </Grid>
                  <CheckBox x:Name="params_cells" Click="option_changed" Margin="0,8,0,0"
                            Content="Also cells written as &lt;Name&gt; in the circuit rows (e.g. &lt;JCB_LS_P1-Name&gt;, &lt;JCB_LS_P1-Count&gt;, &lt;JCB_LS_P1-Load&gt;): make them parameters of Electrical Circuits"/>
                  <TextBlock Style="{StaticResource Note}" Margin="20,0,0,2"
                             Text="A parameter already in the project gets Electrical Circuits + Electrical Equipment added where missing (its data type stays); a missing one is made like the parameter above (or Text), on Electrical Circuits + Equipment. Then the cells are linked. The preview lists every name and what happens."/>
                  <CheckBox x:Name="params_copy" Click="option_changed" Margin="0,6,0,3"
                            Content="Copy what the columns show now into the new parameters (empty ones only) - no value is lost"/>
                  <CheckBox x:Name="params_reapply" Click="option_changed"
                            Content="Re-apply the templates to their schedules so they show the new columns"/>
                  <TextBlock Style="{StaticResource Note}" Margin="20,0,0,4"
                             Text="Circuit data stays; text typed by hand into schedule cells is lost (the column values are copied first)."/>
                  <StackPanel Orientation="Horizontal" Margin="0,4,0,0">
                    <Button Content="Tick templates with these columns / cells" Click="params_find_click"/>
                    <TextBlock x:Name="params_found" Style="{StaticResource Note}" VerticalAlignment="Center"/>
                  </StackPanel>
                </StackPanel>
                <StackPanel x:Name="units_panel" Margin="0,0,0,8">
                  <TextBlock Text="Units - number format of load cells" FontWeight="SemiBold" Foreground="#1F3864"/>
                  <Grid Margin="0,4,0,4">
                    <Grid.ColumnDefinitions>
                      <ColumnDefinition Width="150"/>
                      <ColumnDefinition Width="*"/>
                    </Grid.ColumnDefinitions>
                    <Grid.RowDefinitions>
                      <RowDefinition Height="Auto"/>
                      <RowDefinition Height="Auto"/>
                      <RowDefinition Height="Auto"/>
                      <RowDefinition Height="Auto"/>
                    </Grid.RowDefinitions>
                    <TextBlock Text="MDB / SMDB boards:" VerticalAlignment="Center"/>
                    <ComboBox x:Name="units_big_box" Grid.Column="1" SelectionChanged="option_changed"/>
                    <TextBlock Grid.Row="1" Text="DB / LDB / PDB / EDB:" VerticalAlignment="Center" Margin="0,4,0,0"/>
                    <ComboBox x:Name="units_small_box" Grid.Row="1" Grid.Column="1" Margin="0,4,0,0"
                              SelectionChanged="option_changed"/>
                    <TextBlock Grid.Row="2" Text="Board type unknown:" VerticalAlignment="Center" Margin="0,4,0,0"/>
                    <ComboBox x:Name="units_other_box" Grid.Row="2" Grid.Column="1" Margin="0,4,0,0"
                              SelectionChanged="option_changed"/>
                    <TextBlock Grid.Row="3" Text="Unit symbol:" VerticalAlignment="Center" Margin="0,4,0,0"/>
                    <ComboBox x:Name="units_symbol_box" Grid.Row="3" Grid.Column="1" Margin="0,4,0,0"
                              SelectionChanged="option_changed"/>
                  </Grid>
                  <TextBlock Style="{StaticResource Note}" Margin="0,2,0,0"
                             Text="Board type from the template name (MDB, SMDB, DB, LDB ...), else from the panels whose schedules use it, else the template type - shown in [ ] in the list. Project units are not changed."/>
                  <TextBlock Style="{StaticResource Note}" Margin="0,4,0,0"
                             Text="Only the number format of power (W / kW) and apparent load (VA / kVA) cells changes - values, parameters, text, lines and colours stay. Combined-parameter cells always use the project units (listed in the report). Placed schedules: tick 'Also the schedules that use the ticked templates' (changed in place); if the report says a schedule did not take it, run again with 'Re-apply the template'."/>
                </StackPanel>
                <StackPanel x:Name="shade_panel" Margin="0,0,0,8">
                  <TextBlock Text="Shading" FontWeight="SemiBold" Foreground="#1F3864"/>
                  <DockPanel Margin="0,4,0,4">
                    <TextBlock Text="Fill colour:" Width="120" VerticalAlignment="Center"/>
                    <Border x:Name="shade_swatch" DockPanel.Dock="Right" Width="28" Height="20"
                            BorderBrush="#8A97AB" BorderThickness="1" Margin="6,0,0,0"/>
                    <ComboBox x:Name="shade_color_box" IsEditable="True"
                              SelectionChanged="shade_color_changed" LostFocus="shade_color_changed"/>
                  </DockPanel>
                  <CheckBox x:Name="shade_header" Click="option_changed"
                            Content="Header: title rows, panel info, INCOMING, OUTGOING column headings"/>
                  <CheckBox x:Name="shade_totals" Click="option_changed"
                            Content="Totals block: TCL / DF / MDL / ODF / TDL + note row"/>
                  <CheckBox x:Name="shade_lc" Click="option_changed"
                            Content="Load summary heading row (LOAD CLASSIFICATION ...)"/>
                  <CheckBox x:Name="shade_white" Click="option_changed"
                            Content="Every other cell white (removes the tan / brown input shading)"/>
                  <CheckBox x:Name="shade_spares" Click="option_changed" Margin="0,6,0,3"
                            Content="Spare rows in placed schedules"/>
                  <CheckBox x:Name="shade_spaces" Click="option_changed"
                            Content="Space rows too"/>
                  <DockPanel Margin="0,4,0,0">
                    <TextBlock Text="Spare colour:" Width="120" VerticalAlignment="Center"/>
                    <Border x:Name="shade_spare_swatch" DockPanel.Dock="Right" Width="28" Height="20"
                            BorderBrush="#8A97AB" BorderThickness="1" Margin="6,0,0,0"/>
                    <ComboBox x:Name="shade_spare_box" IsEditable="True"
                              SelectionChanged="shade_color_changed" LostFocus="shade_color_changed"/>
                  </DockPanel>
                  <TextBlock Style="{StaticResource Note}" Margin="0,2,0,0"
                             Text="Spares exist only in placed schedules: tick the schedules (untick 'Templates only') or tick 'Also the schedules that use the ticked templates'. Preview a schedule to see them."/>
                  <TextBlock Style="{StaticResource Note}" Margin="0,4,0,0"
                             Text="Only the fill colour changes - no value, text, parameter or formula. Placed schedules: tick 'Also the schedules that use the ticked templates' - they are shaded directly, nothing is rebuilt (Re-apply is off for Shading). The report checks every cell's value before and after."/>
                </StackPanel>
                <StackPanel x:Name="lines_panel" Margin="0,0,0,8">
                  <TextBlock Text="Fix lines" FontWeight="SemiBold" Foreground="#1F3864"/>
                  <Grid Margin="0,4,0,4">
                    <Grid.ColumnDefinitions>
                      <ColumnDefinition Width="120"/>
                      <ColumnDefinition Width="*"/>
                    </Grid.ColumnDefinitions>
                    <Grid.RowDefinitions>
                      <RowDefinition Height="Auto"/>
                      <RowDefinition Height="Auto"/>
                    </Grid.RowDefinitions>
                    <TextBlock Text="Inside lines:" VerticalAlignment="Center"/>
                    <ComboBox x:Name="lines_thin_box" Grid.Column="1" SelectionChanged="option_changed"/>
                    <TextBlock Grid.Row="1" Text="Outline:" VerticalAlignment="Center" Margin="0,4,0,0"/>
                    <ComboBox x:Name="lines_heavy_box" Grid.Row="1" Grid.Column="1" Margin="0,4,0,0"
                              SelectionChanged="option_changed"/>
                  </Grid>
                  <TextBlock x:Name="lines_learned" Style="{StaticResource Note}" Margin="0,0,0,4"/>
                  <TextBlock Style="{StaticResource Note}" Margin="0,0,0,4"
                             Text="Placed panel schedules keep their own copy of the template. To see the lines there too, tick 'Re-apply the template to its schedules' below (circuit data stays; cell text typed in a schedule is lost), or tick the schedules themselves in the list (untick 'Templates only')."/>
                  <CheckBox x:Name="lines_missing" Click="option_changed"
                            Content="Only add missing lines (keep the lines that are there)"/>
                  <TextBlock Style="{StaticResource Note}" Margin="20,0,0,4"
                             Text="Untick to REPLACE every line with the styles chosen above - e.g. when lines were drawn with a wrong / invisible style before."/>
                  <CheckBox x:Name="lines_outline" Click="option_changed"
                            Content="Thick outline round the whole table"/>
                  <StackPanel Orientation="Horizontal" Margin="0,4,0,0">
                    <Button Content="Tick templates with missing lines" Click="lines_find_click"/>
                    <Button Content="Line report" Click="lines_report_click"/>
                    <TextBlock x:Name="lines_found" Style="{StaticResource Note}" VerticalAlignment="Center"/>
                  </StackPanel>
                </StackPanel>
                <StackPanel x:Name="els_panel" Margin="0,0,0,8">
                  <TextBlock Text="ELS rating - DB / LDB / PDB / EDB only" FontWeight="SemiBold" Foreground="#1F3864"/>
                  <Grid Margin="0,4,0,0">
                    <Grid.ColumnDefinitions>
                      <ColumnDefinition Width="120"/>
                      <ColumnDefinition Width="*"/>
                    </Grid.ColumnDefinitions>
                    <Grid.RowDefinitions>
                      <RowDefinition Height="Auto"/>
                      <RowDefinition Height="Auto"/>
                    </Grid.RowDefinitions>
                    <TextBlock Text="Circuit parameter:" VerticalAlignment="Center"/>
                    <ComboBox x:Name="els_param_box" Grid.Column="1" IsEditable="True"
                              LostFocus="option_changed" SelectionChanged="option_changed"/>
                    <TextBlock Grid.Row="1" Text="Value:" VerticalAlignment="Center" Margin="0,4,0,0"/>
                    <ComboBox x:Name="els_value_box" Grid.Row="1" Grid.Column="1" IsEditable="True"
                              Margin="0,4,0,0" LostFocus="option_changed" SelectionChanged="option_changed"/>
                  </Grid>
                  <CheckBox x:Name="els_bind" Click="option_changed"
                            Content="Add the parameter to Electrical Circuits if missing (Text, shared)"/>
                  <CheckBox x:Name="els_link" Click="option_changed"
                            Content="Show it in the template's ELS RATING column if that column is empty (re-applies the template to the ticked schedules)"/>
                  <CheckBox x:Name="els_spares" Content="Spares too" Click="option_changed"/>
                  <CheckBox x:Name="els_fill" Click="option_changed"
                            Content="Add a spare in empty rows (so every row shows the value)"/>
                  <CheckBox x:Name="els_spaces" Content="Spaces too" Click="option_changed"/>
                  <CheckBox x:Name="els_overwrite" Content="Overwrite values already there (untick = only empty ones)" Click="option_changed"/>
                  <TextBlock Text="Boards (by panel name):" Margin="0,6,0,0" FontWeight="SemiBold" Foreground="#1F3864"/>
                  <WrapPanel x:Name="els_kinds_panel"/>
                  <TextBlock Style="{StaticResource Note}"
                             Text="Text parameter gets the text as typed. Electrical Current parameter gets 0.03 A for 30 mA - set the column format to mA in the template."/>
                </StackPanel>
                <WrapPanel x:Name="groups_panel">
                  <CheckBox x:Name="opt_font" Content="Font / size" Margin="0,3,14,3" Click="option_changed"/>
                  <CheckBox x:Name="opt_colours" Content="Colours / shading" Margin="0,3,14,3" Click="option_changed"/>
                  <CheckBox x:Name="opt_align" Content="Alignment" Margin="0,3,14,3" Click="option_changed"/>
                  <CheckBox x:Name="opt_borders" Content="Borders" Margin="0,3,14,3" Click="option_changed"/>
                </WrapPanel>
                <CheckBox x:Name="opt_brown" Content="Brown shading for input columns (fault duty, ELCB, cable type, 1PH / 3PH, remarks ...) - untick = without colour" Click="option_changed"/>
                <CheckBox x:Name="opt_caps" Content="CAPITAL letters for labels / headings (kW, kVA, mm kept)" Click="option_changed"/>
                <CheckBox x:Name="opt_fit" Content="Fit text - no wrapped labels" Click="option_changed"/>
                <CheckBox x:Name="opt_also" Content="Also the schedules that use the ticked templates" Click="option_changed"/>
                <CheckBox x:Name="opt_reapply" Click="option_changed"
                          Content="Re-apply the template to its schedules afterwards"/>
                <TextBlock Style="{StaticResource Note}" Margin="20,0,0,0"
                           Text="Like Revit's template change: placed schedules get the new look. Circuit data stays; cell edits typed in a schedule are lost."/>
              </StackPanel>
            </StackPanel>
          </Border>
        </StackPanel>
      </ScrollViewer>
      <Border Grid.Column="1" Style="{StaticResource Card}" Margin="0">
        <DockPanel>
          <Border DockPanel.Dock="Top" Style="{StaticResource CardHead}">
            <DockPanel>
              <StackPanel DockPanel.Dock="Right" Orientation="Horizontal">
                <RadioButton x:Name="tab_source" Style="{StaticResource Tab}" GroupName="tab" Content="Source" Checked="tab_changed"/>
                <RadioButton x:Name="tab_before" Style="{StaticResource Tab}" GroupName="tab" Content="Before" Checked="tab_changed"/>
                <RadioButton x:Name="tab_after" Style="{StaticResource Tab}" GroupName="tab" Content="After" Checked="tab_changed" IsChecked="True"/>
              </StackPanel>
              <StackPanel Orientation="Horizontal">
                <Border Style="{StaticResource Num}"><TextBlock Text="5" Style="{StaticResource NumText}"/></Border>
                <TextBlock Text="Preview" Style="{StaticResource HeadText}"/>
                <ComboBox x:Name="preview_box" Width="380" Margin="12,0,0,0"
                          SelectionChanged="preview_changed"/>
              </StackPanel>
            </DockPanel>
          </Border>
          <TextBlock DockPanel.Dock="Bottom" x:Name="preview_note" Style="{StaticResource Note}"
                     Margin="12,6"/>
          <ScrollViewer x:Name="preview_scroll" HorizontalScrollBarVisibility="Auto"
                        VerticalScrollBarVisibility="Auto" Background="#F4F7FB">
            <ContentControl x:Name="preview_host" Margin="12"/>
          </ScrollViewer>
        </DockPanel>
      </Border>
    </Grid>
  </DockPanel>
</Window>
"""


class Settings(object):
    def __init__(self):
        self.mode = u"copy"
        self.source = None
        self.groups = list(GROUP_ORDER)
        self.caps = self.fit = self.also = True
        self.brown = False
        self.reapply = False
        self.rows = []
        self.size_text = ROWS_TEXT_SIZE
        self.els_param = ELS_PARAM
        self.els_value = ELS_VALUE
        self.els_spares = True
        self.els_spaces = False
        self.els_fill = False
        self.els_overwrite = True
        self.els_kinds = list(ELS_KINDS)
        self.lines_missing_only = True
        self.lines_outline = True
        self.lines_thin = LINES_AUTO
        self.lines_heavy = LINES_AUTO
        self.shade_color = SHADE_DEFAULT
        self.shade_header = True
        self.shade_totals = True
        self.shade_lc = False
        self.shade_white_rest = True
        self.shade_spares = False
        self.shade_spaces = False
        self.shade_spare_color = SPARE_DEFAULT
        self.units_big = UNIT_DEFAULTS[u"big"]
        self.units_small = UNIT_DEFAULTS[u"small"]
        self.units_other = UNIT_DEFAULTS[u"other"]
        self.units_symbol = u"keep"
        self.params_model = PARAMS_MODEL
        self.params_specs = list(PARAMS_DEFAULTS)
        self.params_copy = True
        self.params_reapply = True
        self.params_cells = False
        self.params_cell_names = None      # None = every name that needs it
        self.els_bind = True
        self.els_link = True


def look_cells(counts):
    if isinstance(counts, dict):
        return sum(v for k, v in counts.items()
                   if k not in (u"locked", u"no match", u"brown"))
    return counts or 0


def process(element, data, s, prep):
    """Run the chosen mode (+ capitals, fit) on one table's data.
    -> {look, caps, fit, rows}"""
    OPTIONS["brown"] = bool(getattr(s, "brown", False))
    out = {u"look": None, u"caps": None, u"fit": None, u"rows": None,
           u"layout": None, u"missing": None}
    if s.mode == u"rows":
        added, skipped = prep["rows"].place(data, s.size_text)
        out[u"rows"] = u"already there" if added is None else \
            u"{} added{}".format(added, u", {} cell(s) no room".format(
                skipped) if skipped else u"")
        return out
    if s.mode == u"mdb":
        if is_template(element):
            done, missing = mdb_layout(data)
            out[u"layout"] = done
            out[u"missing"] = missing
        if s.groups:
            counts = jr_table(data, s.groups)
            out[u"look"] = look_cells(counts)
            out[u"brown"] = counts.get(u"brown", 0) if s.brown else None
    elif s.mode == u"jr" and s.groups:
        counts = jr_table(data, s.groups)
        out[u"look"] = look_cells(counts)
        out[u"brown"] = counts.get(u"brown", 0) if s.brown else None
    elif s.mode == u"copy" and s.groups:
        out[u"look"] = look_cells(format_table(prep["source"], data,
                                               s.groups))
    elif s.mode == u"tidy":
        out[u"look"] = tidy_table(data)
    elif s.mode == u"shade":
        out[u"shade"] = shade_table(data, s)
        return out
    elif s.mode == u"units":
        out[u"units"] = units_table(data, s, units_kind(element)[0])
        return out
    elif s.mode == u"lines":
        LINES_LOCKED[0] = 0
        out[u"lines"] = lines_table(data, s.lines_missing_only,
                                    s.lines_outline, s.lines_thin,
                                    s.lines_heavy)
        out[u"lines locked"] = LINES_LOCKED[0]
        out[u"lines styles"] = u"inside {}, outline {}".format(*LINES_USED)
        return out
    if s.mode in (u"jr", u"copy", u"tidy", u"mdb") and \
            not (s.mode == u"copy" and s.groups == [u"Borders"]):
        space_table(data)
    if s.caps and s.mode in (u"jr", u"copy", u"tidy", u"mdb"):
        out[u"caps"] = caps_table(data)
    if s.fit or s.mode == u"fit":
        out[u"fit"] = fit_table(element, data)   # (lines mode returned above)
    return out


def prepare(s):
    prep = {}
    if s.mode == u"copy":
        prep["source"] = Source(s.source.element.GetTableData())
    if s.mode == u"rows":
        header = s.source.element.GetTableData().GetSectionData(
            DB.SectionType.Header)
        prep["rows"] = SourceRows(header, s.rows)
        prep["rows"].signatures = [row_signature(header, r)
                                   for r in prep["rows"].chosen]
    return prep


# ---- preview drawing --------------------------------------------------------
_BRUSHES = {}
_PARAM_NAMES = {}


def wpf_brush(rgb):
    from System.Windows.Media import Color, SolidColorBrush
    if rgb not in _BRUSHES:
        brush = SolidColorBrush(Color.FromRgb(rgb[0], rgb[1], rgb[2]))
        brush.Freeze()
        _BRUSHES[rgb] = brush
    return _BRUSHES[rgb]


def rgb_of(color):
    try:
        if color is not None and color.IsValid:
            return (int(color.Red), int(color.Green), int(color.Blue))
    except Exception:
        pass
    return None


def drawn_colors(style):
    """(fill, text) as Revit draws them; an unset fill reads as black."""
    fill, text = rgb_of(style.BackgroundColor), rgb_of(style.TextColor)
    try:
        if not style.GetCellStyleOverrideOptions().BackgroundColor:
            fill = None if fill is None or sum(fill) < 60 else fill
    except Exception:
        pass
    if fill is not None and sum(fill) < 60 and \
            not (text and sum(text) > 480):
        fill = None
    return fill or (255, 255, 255), text or (0, 0, 0)


def shown_text(section, section_type, r, c, view):
    kind = cell_type(section, r, c)
    if kind == u"Text":
        return text_of(section, r, c)
    if kind not in PARAM_TYPES:
        return u""
    if view is not None:
        try:
            text = view.GetCellText(section_type, r, c)
            if text:
                return text
        except Exception:
            pass
    if kind == u"CombinedParameter":
        return u"<combined>"
    if kind == u"CalculatedValue":
        return u"<formula>"
    pid = param_key(section, r, c)
    if pid is None:
        return u"<value>"
    if pid not in _PARAM_NAMES:
        try:
            _PARAM_NAMES[pid] = u"<{}>".format(
                param_name(section.GetCellParamId(r, c)))
        except Exception:
            _PARAM_NAMES[pid] = u"<value>"
    return _PARAM_NAMES[pid]


def draw_table(data, view=None, marks=None):
    """WPF picture of a panel schedule table (all sections).
    marks: {(section name, r, c): (fill rgb, text or None, tooltip)} -
    cells drawn in that colour (the Column Parameters preview)."""
    from System.Windows import (GridLength, Thickness, TextAlignment,
                                VerticalAlignment, HorizontalAlignment,
                                FontWeights, FontStyles, TextWrapping,
                                TextTrimming)
    from System.Windows.Controls import (Grid, ColumnDefinition,
                                         RowDefinition, Border, TextBlock,
                                         StackPanel)
    from System.Windows.Media import FontFamily
    widest = 0.0
    sections = []
    for name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        width = sum(section.GetColumnWidth(c) for c in cols(section))
        widest = max(widest, width)
        sections.append((name, section_type, section))
    panel = StackPanel()
    if not sections:
        note = TextBlock()
        note.Text = u"(empty table)"
        panel.Children.Add(note)
        return panel
    px_per_ft = PREVIEW_WIDTH_PX / (widest or 1.0)
    zoom = px_per_ft / 1152.0                    # 96 px per inch
    line = wpf_brush((150, 165, 190))
    dark = wpf_brush((0, 0, 0))
    pale = wpf_brush((225, 230, 238))
    try:
        names = line_names()
    except Exception:
        names = None
    labels = {"Header": u"HEADER", "Body": u"CIRCUIT TABLE",
              "Summary": u"LOAD SUMMARY", "Footer": u"FOOTER"}
    for name, section_type, section in sections:
        last = section.LastRowNumber
        extra = 0
        if name == "Body" and section.NumberOfRows > PREVIEW_BODY_ROWS:
            last = section.FirstRowNumber + PREVIEW_BODY_ROWS - 1
            keys = [k for k in (marks or {}) if k[0] == name]
            seen = set(k[2] for k in keys if k[1] <= last)
            hidden = [k[1] for k in keys if k[1] > last and k[2] not in seen]
            if hidden:          # a marked cell further down: show it too
                last = max(last, min(max(hidden), section.FirstRowNumber +
                                     59, section.LastRowNumber))
            extra = section.LastRowNumber - last
        title = TextBlock()
        title.Text = labels.get(name, name) + (
            u"   (first {} rows of {})".format(
                last - section.FirstRowNumber + 1, section.NumberOfRows)
            if extra else u"")
        title.FontSize = 10
        title.FontWeight = FontWeights.Bold
        title.Foreground = wpf_brush((91, 107, 132))
        title.Margin = Thickness(0, 8, 0, 2)
        panel.Children.Add(title)
        grid = Grid()
        grid.HorizontalAlignment = HorizontalAlignment.Left
        first_c = section.FirstColumnNumber
        first_r = section.FirstRowNumber
        for c in cols(section):
            column = ColumnDefinition()
            column.Width = GridLength(max(4.0, section.GetColumnWidth(c) *
                                          px_per_ft))
            grid.ColumnDefinitions.Add(column)
        for r in range(first_r, last + 1):
            row = RowDefinition()
            try:
                height = section.GetRowHeight(r) * px_per_ft
            except Exception:
                height = 16
            row.Height = GridLength(max(12.0, min(90.0, height)))
            grid.RowDefinitions.Add(row)
        for r in range(first_r, last + 1):
            for c in cols(section):
                if is_child(section, r, c):
                    continue
                top, left, bottom, right = merged_area(section, r, c)
                try:
                    style = section.GetTableCellStyle(r, c)
                except Exception:
                    continue
                fill, ink = drawn_colors(style)
                mark = marks.get((name, r, c)) if marks else None
                if mark is not None:
                    fill = mark[0]
                cell = Border()
                cell.Background = wpf_brush(fill)
                outer_cell = cell
                if names is None:
                    cell.BorderBrush = line
                    cell.BorderThickness = Thickness(0.5)
                else:
                    # dark = line in Revit (thick = heavy), pale = missing
                    widths = {}
                    for side in LINE_SIDES:
                        widths[side] = (1.8 if is_heavy(style, side, names)
                                        else 0.8) \
                            if has_line(style, side, names) else 0.0
                    cell.BorderBrush = dark
                    cell.BorderThickness = Thickness(
                        widths["Left"], widths["Top"], widths["Right"],
                        widths["Bottom"])
                    outer_cell = Border()
                    outer_cell.BorderBrush = pale
                    outer_cell.BorderThickness = Thickness(
                        0 if widths["Left"] else 0.5,
                        0 if widths["Top"] else 0.5,
                        0 if widths["Right"] else 0.5,
                        0 if widths["Bottom"] else 0.5)
                    outer_cell.Child = cell
                text = TextBlock()
                text.Text = mark[1] if mark is not None and mark[1] else \
                    shown_text(section, section_type, r, c, view)
                if mark is not None and mark[2]:
                    outer_cell.ToolTip = mark[2]
                text.Foreground = wpf_brush(ink)
                try:
                    text.FontFamily = FontFamily(style.FontName or u"Arial")
                except Exception:
                    pass
                text.FontSize = max(6.0, min(30.0, size_pt(style) * 1.333 *
                                             zoom * 1.0))
                if style.IsFontBold:
                    text.FontWeight = FontWeights.Bold
                if style.IsFontItalic:
                    text.FontStyle = FontStyles.Italic
                h = u"{}".format(style.FontHorizontalAlignment)
                text.TextAlignment = TextAlignment.Center if h == u"Center" \
                    else (TextAlignment.Right if h == u"Right"
                          else TextAlignment.Left)
                v = u"{}".format(style.FontVerticalAlignment)
                text.VerticalAlignment = VerticalAlignment.Center \
                    if v == u"Middle" else (VerticalAlignment.Bottom
                                            if v == u"Bottom"
                                            else VerticalAlignment.Top)
                text.TextWrapping = TextWrapping.Wrap
                text.TextTrimming = TextTrimming.CharacterEllipsis
                text.Margin = Thickness(2, 0, 2, 0)
                cell.Child = text
                Grid.SetRow(outer_cell, r - first_r)
                Grid.SetColumn(outer_cell, c - first_c)
                Grid.SetRowSpan(outer_cell, max(1, min(bottom, last) - r + 1))
                Grid.SetColumnSpan(outer_cell, max(1, right - c + 1))
                grid.Children.Add(outer_cell)
        panel.Children.Add(grid)
        if extra:
            more = TextBlock()
            more.Text = u"... {} more circuit rows".format(extra)
            more.FontSize = 10
            more.Foreground = wpf_brush((91, 107, 132))
            panel.Children.Add(more)
    return panel


def message_block(text):
    from System.Windows.Controls import TextBlock
    from System.Windows import TextWrapping
    block = TextBlock()
    block.Text = text
    block.TextWrapping = TextWrapping.Wrap
    block.Foreground = wpf_brush((91, 107, 132))
    block.FontSize = 13
    return block


class CopyFormatWindow(forms.WPFWindow):
    def __init__(self):
        self._ready = False
        forms.WPFWindow.__init__(self, CF_XAML, literal_string=True)
        self.version_text.Text = VERSION
        self.config = script.get_config()
        self.items = all_items()
        self.target_checks = []            # (CheckBox, Item)
        self.row_checks = []               # (CheckBox, row)
        self.applied = 0
        cfg = self.config
        sources = sorted(self.items, key=lambda i: (
            not i.is_template, u"mdb" not in i.display.lower() and
            u"switchboard" not in i.display.lower(), i.display.lower()))
        self.source_items = sources
        self.source_box.ItemsSource = [i.display for i in sources]
        last_source = cfg.get_option("last_source", u"")
        names = [i.display for i in sources]
        self.source_box.SelectedIndex = names.index(last_source) \
            if last_source in names else (0 if names else -1)
        for item in self.items:
            from System.Windows.Controls import CheckBox
            check = CheckBox()
            check.Content = item.display
            check.Click += self.targets_changed
            self.target_checks.append((check, item))
            self.targets_panel.Children.Add(check)
        self.opt_font.IsChecked = bool(cfg.get_option("copy_font", True))
        self.opt_colours.IsChecked = bool(cfg.get_option("copy_colours",
                                                          True))
        self.opt_align.IsChecked = bool(cfg.get_option("copy_alignment",
                                                        True))
        self.opt_borders.IsChecked = bool(cfg.get_option("copy_borders",
                                                          True))
        self.opt_caps.IsChecked = bool(cfg.get_option("capitals", True))
        self.opt_brown.IsChecked = bool(cfg.get_option("brown_inputs", True))
        self.opt_fit.IsChecked = bool(cfg.get_option("fit_text", True))
        self.opt_also.IsChecked = bool(cfg.get_option("also_schedules",
                                                       True))
        self.opt_reapply.IsChecked = bool(cfg.get_option("reapply", False))
        self.size_box.Text = cfg.get_option("rows_text_size", ROWS_TEXT_SIZE)
        self.els_spares.IsChecked = bool(cfg.get_option("els_spares", True))
        self.els_spaces.IsChecked = bool(cfg.get_option("els_spaces", False))
        self.els_fill.IsChecked = bool(cfg.get_option("els_fill", False))
        self.els_overwrite.IsChecked = bool(cfg.get_option("els_overwrite",
                                                           True))
        chosen = cfg.get_option("els_kinds", u",".join(ELS_KINDS)).split(u",")
        counts = {}
        for item in self.items:
            kind = els_item_kind(item)
            if kind:
                counts[kind] = counts.get(kind, 0) + 1
        self.els_kind_checks = []
        from System.Windows.Controls import CheckBox
        from System.Windows import Thickness
        for kind in ELS_KINDS:
            check = CheckBox()
            check.Content = u"{}  ({})".format(ELS_KIND_NAMES[kind],
                                              counts.get(kind, 0))
            check.Margin = Thickness(0, 3, 14, 3)
            check.IsChecked = kind in chosen
            check.Click += self.els_kind_changed
            self.els_kind_checks.append((check, kind))
            self.els_kinds_panel.Children.Add(check)
        self.els_bind.IsChecked = bool(cfg.get_option("els_bind", True))
        units_reset()
        try:
            self.params_model_box.ItemsSource = project_param_names()
        except Exception:
            pass
        self.params_model_box.Text = cfg.get_option("params_model",
                                                    PARAMS_MODEL)
        specs = params_specs_parse(cfg.get_option(
            PARAMS_CONFIG, params_specs_text(PARAMS_DEFAULTS))) or \
            list(PARAMS_DEFAULTS)
        for i in range(PARAMS_ROWS):
            words, name = specs[i] if i < len(specs) else (u"", u"")
            getattr(self, "params_words_{}".format(i + 1)).Text = words
            getattr(self, "params_name_{}".format(i + 1)).Text = name
        self.params_copy.IsChecked = bool(cfg.get_option("params_copy",
                                                         True))
        self.params_reapply.IsChecked = bool(cfg.get_option("params_reapply",
                                                            True))
        self.params_cells.IsChecked = bool(cfg.get_option("params_cells",
                                                          True))
        self.show_params_model()
        self.lines_missing.IsChecked = bool(cfg.get_option("lines_missing",
                                                           True))
        self.lines_outline.IsChecked = bool(cfg.get_option("lines_outline",
                                                           True))
        try:
            learned = learned_line()
        except Exception:
            learned = None
        self.lines_learned.Text = (
            u"Revit's own lines in this project use '{}' - Auto uses it. "
            u"Pick another style only if you know it shows in panel "
            u"schedules.".format(learned[2]) if learned else
            u"No line drawn by Revit found in this project's templates - "
            u"set one cell's Borders by hand in Edit Template so Auto can "
            u"copy it.")
        self.shade_color_box.ItemsSource = SHADE_PRESETS
        self.shade_color_box.Text = cfg.get_option("shade_color",
                                                   SHADE_DEFAULT)
        self.shade_header.IsChecked = bool(cfg.get_option("shade_header",
                                                          True))
        self.shade_totals.IsChecked = bool(cfg.get_option("shade_totals",
                                                          True))
        self.shade_lc.IsChecked = bool(cfg.get_option("shade_lc", False))
        self.shade_white.IsChecked = bool(cfg.get_option("shade_white", True))
        self.shade_spares.IsChecked = bool(cfg.get_option("shade_spares",
                                                          False))
        self.shade_spaces.IsChecked = bool(cfg.get_option("shade_spaces",
                                                          False))
        for box, key, default in (
                (self.units_big_box, "units_big", UNIT_DEFAULTS[u"big"]),
                (self.units_small_box, "units_small", UNIT_DEFAULTS[u"small"]),
                (self.units_other_box, "units_other",
                 UNIT_DEFAULTS[u"other"])):
            keys = [c[0] for c in UNIT_CHOICES]
            box.ItemsSource = [c[1] for c in UNIT_CHOICES]
            last = cfg.get_option(key, default)
            box.SelectedIndex = keys.index(last) if last in keys else \
                keys.index(default)
        symbol_keys = [k for k, _ in UNIT_SYMBOLS]
        self.units_symbol_box.ItemsSource = [l for _, l in UNIT_SYMBOLS]
        last = cfg.get_option("units_symbol", u"keep")
        self.units_symbol_box.SelectedIndex = symbol_keys.index(last) \
            if last in symbol_keys else 0
        self.shade_spare_box.ItemsSource = SPARE_PRESETS
        self.shade_spare_box.Text = cfg.get_option("shade_spare_color",
                                                   SPARE_DEFAULT)
        self.show_swatch()
        choices = [LINES_AUTO] + line_style_names()
        for box, key in ((self.lines_thin_box, "lines_thin"),
                         (self.lines_heavy_box, "lines_heavy")):
            box.ItemsSource = choices
            last = cfg.get_option(key, LINES_AUTO)
            box.SelectedIndex = choices.index(last) if last in choices else 0
        self.els_link.IsChecked = bool(cfg.get_option("els_link", True))
        self.mark_els()
        params = els_param_names(self.items)
        last_param = cfg.get_option("els_param", ELS_PARAM)
        if last_param not in params:
            params.insert(0, last_param)
        self.els_param_box.ItemsSource = params
        self.els_param_box.Text = last_param
        self.els_value_box.ItemsSource = [u"30 mA", u"100 mA", u"300 mA",
                                          u"10 mA"]
        self.els_value_box.Text = cfg.get_option("els_value", ELS_VALUE)
        mode = cfg.get_option("last_mode", u"copy")
        getattr(self, dict(MODES).get(mode, u"mode_copy")).IsChecked = True
        self._ready = True
        self.fill_rows()
        self.search_changed(None, None)
        self.mode_changed(None, None)

    # ---- reading the controls ------------------------------------------
    def mode(self):
        for key, name in MODES:
            if getattr(self, name).IsChecked:
                return key
        return u"copy"

    def source_item(self):
        index = self.source_box.SelectedIndex
        return self.source_items[index] if 0 <= index < \
            len(self.source_items) else None

    def ticked(self):
        return [item for check, item in self.target_checks if check.IsChecked]

    def settings(self):
        s = Settings()
        s.mode = self.mode()
        s.source = self.source_item()
        s.groups = [g for g, box in ((u"Font", self.opt_font),
                                     (u"Colours", self.opt_colours),
                                     (u"Alignment", self.opt_align),
                                     (u"Borders", self.opt_borders))
                    if box.IsChecked]
        s.caps = bool(self.opt_caps.IsChecked)
        s.brown = bool(self.opt_brown.IsChecked)
        s.fit = bool(self.opt_fit.IsChecked)
        s.also = bool(self.opt_also.IsChecked)
        s.reapply = bool(self.opt_reapply.IsChecked)
        s.rows = [r for check, r in self.row_checks if check.IsChecked]
        s.size_text = (self.size_box.Text or u"").strip()
        s.els_param = (self.els_param_box.Text or u"").strip()
        s.els_value = (self.els_value_box.Text or u"").strip()
        s.els_spares = bool(self.els_spares.IsChecked)
        s.els_spaces = bool(self.els_spaces.IsChecked)
        s.els_fill = bool(self.els_fill.IsChecked)
        s.els_overwrite = bool(self.els_overwrite.IsChecked)
        s.els_kinds = self.els_kinds()
        s.lines_missing_only = bool(self.lines_missing.IsChecked)
        s.lines_outline = bool(self.lines_outline.IsChecked)
        s.shade_color = (self.shade_color_box.Text or u"").strip()
        s.shade_header = bool(self.shade_header.IsChecked)
        s.shade_totals = bool(self.shade_totals.IsChecked)
        s.shade_lc = bool(self.shade_lc.IsChecked)
        s.shade_white_rest = bool(self.shade_white.IsChecked)
        s.shade_spares = bool(self.shade_spares.IsChecked)
        s.shade_spaces = bool(self.shade_spaces.IsChecked)
        s.shade_spare_color = (self.shade_spare_box.Text or u"").strip()
        for attr, box in ((u"units_big", self.units_big_box),
                          (u"units_small", self.units_small_box),
                          (u"units_other", self.units_other_box)):
            index = box.SelectedIndex
            setattr(s, attr, UNIT_CHOICES[index][0]
                    if 0 <= index < len(UNIT_CHOICES) else u"leave")
        s.params_model = (self.params_model_box.Text or u"").strip()
        s.params_specs = [
            ((getattr(self, "params_words_{}".format(i + 1)).Text or u""),
             (getattr(self, "params_name_{}".format(i + 1)).Text or u""))
            for i in range(PARAMS_ROWS)]
        s.params_copy = bool(self.params_copy.IsChecked)
        s.params_reapply = bool(self.params_reapply.IsChecked)
        s.params_cells = bool(self.params_cells.IsChecked)
        index = self.units_symbol_box.SelectedIndex
        s.units_symbol = UNIT_SYMBOLS[index][0] \
            if 0 <= index < len(UNIT_SYMBOLS) else u"keep"
        s.lines_thin = self.lines_thin_box.SelectedItem or LINES_AUTO
        s.lines_heavy = self.lines_heavy_box.SelectedItem or LINES_AUTO
        s.els_bind = bool(self.els_bind.IsChecked)
        s.els_link = bool(self.els_link.IsChecked)
        return s

    def els_kinds(self):
        return [kind for check, kind in self.els_kind_checks
                if check.IsChecked]

    def mark_els(self):
        """Note on each schedule item whether it is a DB / LDB / PDB / EDB board."""
        kinds = self.els_kinds()
        for check, item in self.target_checks:
            item.els = els_item_kind(item, kinds)
            if not item.is_template:
                check.Content = item.display + (
                    u"   [{}]".format(item.els) if item.els else u"")

    def mark_units(self, on):
        """Board type in [ ] after each item while Units is chosen."""
        for check, item in self.target_checks:
            if on:
                try:
                    tag = units_tag(item.element)
                except Exception:
                    tag = u"board type unknown"
                check.Content = u"{}   [{}]".format(item.display, tag)
            elif item.is_template:
                check.Content = item.display
            else:
                check.Content = item.display + (
                    u"   [{}]".format(item.els)
                    if getattr(item, "els", None) else u"")

    def problem(self, s):
        if s.mode == u"els":
            return els_problem(s)
        if s.mode == u"params":
            return params_problem(s)
        if s.mode == u"units":
            if s.units_big == s.units_small == s.units_other == u"leave":
                return u"Pick a number format for at least one board type."
            return None
        if s.mode == u"shade":
            if not parse_hex(s.shade_color):
                return u"Type a fill colour like #D9D9D9."
            if (s.shade_spares or s.shade_spaces) and \
                    not parse_hex(s.shade_spare_color):
                return u"Type a spare colour like #FFF2CC."
            if not (s.shade_header or s.shade_totals or s.shade_lc or
                    s.shade_white_rest or s.shade_spares or s.shade_spaces):
                return u"Tick at least one shading option."
            return None
        if s.mode in (u"copy", u"rows") and s.source is None:
            return u"Pick a source."
        if s.mode == u"rows" and not s.rows:
            return u"Tick the source rows to copy."
        if s.mode == u"rows" and s.size_text and \
                text_size_pt(s.size_text) is None:
            return u"'{}' is not a text size.".format(s.size_text)
        if s.mode in (u"jr", u"copy") and not (s.groups or s.caps or s.fit):
            return u"Tick at least one option."
        return None

    # ---- events ------------------------------------------------------------
    def mode_changed(self, sender, args):
        if not self._ready:
            return
        mode = self.mode()
        self.mode_note.Text = MODE_NOTES.get(mode, u"")
        uses_source = mode in (u"copy", u"rows")
        self.source_card.IsEnabled = uses_source
        self.source_card.Opacity = 1.0 if uses_source else 0.45
        from System.Windows import Visibility
        self.rows_card.Visibility = Visibility.Visible if mode == u"rows" \
            else Visibility.Collapsed
        self.groups_panel.IsEnabled = mode in (u"jr", u"copy", u"mdb")
        self.opt_caps.IsEnabled = mode in (u"jr", u"copy", u"tidy", u"mdb")
        self.opt_brown.IsEnabled = mode in (u"jr", u"mdb")
        self.opt_fit.IsEnabled = mode in (u"jr", u"copy", u"tidy", u"mdb")
        self.opt_caps.IsEnabled = self.opt_caps.IsEnabled and \
            mode not in (u"lines", u"shade")
        self.opt_also.IsEnabled = mode not in (u"els", u"params")
        self.opt_reapply.IsEnabled = mode not in (u"els", u"shade", u"params")
        self.els_panel.Visibility = Visibility.Visible if mode == u"els" \
            else Visibility.Collapsed
        self.lines_panel.Visibility = Visibility.Visible \
            if mode == u"lines" else Visibility.Collapsed
        self.shade_panel.Visibility = Visibility.Visible \
            if mode == u"shade" else Visibility.Collapsed
        self.units_panel.Visibility = Visibility.Visible \
            if mode == u"units" else Visibility.Collapsed
        self.params_panel.Visibility = Visibility.Visible \
            if mode == u"params" else Visibility.Collapsed
        self.mark_units(mode == u"units")
        self.templates_only.IsEnabled = mode != u"els"
        if mode == u"els":
            for check, item in self.target_checks:
                if check.IsChecked and not item.els:
                    check.IsChecked = False
            self.targets_changed(None, None)
        self.search_changed(None, None)
        self.tab_source.IsEnabled = uses_source
        if not uses_source and self.tab_source.IsChecked:
            self.tab_after.IsChecked = True
        self.refresh()

    def source_changed(self, sender, args):
        if not self._ready:
            return
        self.fill_rows()
        self.refresh()

    def fill_rows(self):
        from System.Windows.Controls import CheckBox
        self.rows_panel.Children.Clear()
        self.row_checks = []
        item = self.source_item()
        if item is None:
            return
        try:
            header = item.element.GetTableData().GetSectionData(
                DB.SectionType.Header)
        except Exception:
            header = None
        if header is None or header.NumberOfRows == 0:
            return
        for r in rows(header):
            texts = [describe(cell_content(header, r, c))
                     for c in cols(header) if not is_child(header, r, c)]
            texts = [t for t in texts if t]
            if not texts:
                continue
            check = CheckBox()
            check.Content = u"Row {}:  {}".format(
                r - header.FirstRowNumber + 1, u"  |  ".join(texts)[:90])
            check.IsChecked = len(self.row_checks) < 2   # first two rows
            check.Click += self.option_changed
            self.row_checks.append((check, r))
            self.rows_panel.Children.Add(check)

    def search_changed(self, sender, args):
        if not self._ready:
            return
        from System.Windows import Visibility
        text = (self.search_box.Text or u"").strip().lower()
        only = bool(self.templates_only.IsChecked)
        els = self.mode() == u"els"
        for check, item in self.target_checks:
            show = (not text or text in item.display.lower()) and \
                ((bool(getattr(item, "els", None)) if els else
                  (item.is_template or not only)))
            check.Visibility = Visibility.Visible if show \
                else Visibility.Collapsed

    def all_click(self, sender, args):
        from System.Windows import Visibility
        source = self.source_item()
        for check, item in self.target_checks:
            if check.Visibility == Visibility.Visible and \
                    (source is None or item is not source or
                     self.mode() not in (u"copy", u"rows")):
                check.IsChecked = True
        self.targets_changed(None, None)

    def none_click(self, sender, args):
        for check, _ in self.target_checks:
            check.IsChecked = False
        self.targets_changed(None, None)

    def targets_changed(self, sender, args):
        if not self._ready:
            return
        current = self.preview_box.SelectedItem
        names = [item.display for item in self.ticked()]
        self._ready = False
        self.preview_box.ItemsSource = names
        if current in names:
            self.preview_box.SelectedItem = current
        elif names:
            self.preview_box.SelectedIndex = 0
        self._ready = True
        self.refresh()

    def show_swatch(self):
        for box, swatch in ((self.shade_color_box, self.shade_swatch),
                            (self.shade_spare_box, self.shade_spare_swatch)):
            color = parse_hex(box.Text)
            if color:
                swatch.Background = wpf_brush(
                    (int(color[1:3], 16), int(color[3:5], 16),
                     int(color[5:7], 16)))

    def shade_color_changed(self, sender, args):
        if not self._ready:
            return
        if sender is not None and getattr(sender, "SelectedItem", None) \
                and args is not None and hasattr(args, "AddedItems"):
            sender.Text = sender.SelectedItem
        self.show_swatch()
        self.refresh()

    def lines_report_click(self, sender, args):
        """Print what the borders hold (nothing is changed)."""
        del _LEARNED[:]
        item = self.preview_item()
        targets = [item] if item is not None else []
        output.print_md(u"## Copy Format - line report - " + VERSION)
        print_line_overview(targets)
        self.status_text.Text = u"Line report written to the output window."

    def lines_find_click(self, sender, args):
        """Tick every shown template / schedule that has missing lines."""
        from System.Windows import Visibility
        names = line_names()
        found = 0
        for check, item in self.target_checks:
            if check.Visibility != Visibility.Visible:
                continue
            try:
                count = missing_lines(item.element.GetTableData(), names)
            except Exception:
                count = 0
            check.IsChecked = count > 0
            if count:
                found += 1
                check.Content = u"{}   - {} missing".format(item.display,
                                                           count)
            else:
                check.Content = item.display
        self.lines_found.Text = u"  {} with missing lines".format(found)
        self.targets_changed(None, None)

    def show_params_model(self):
        name = (self.params_model_box.Text or u"").strip()
        definition, binding = els_binding(name) if name else (None, None)
        self.params_model_note.Text = def_text(definition, binding) \
            if definition is not None else \
            u"Not a parameter of this project - pick one from the list."
        if definition is not None:
            try:
                known = params_known_names(name)
            except Exception:
                known = []
            if known:
                self.params_model_note.Text += (
                    u"\nAlready there (type the same name to reuse one): " +
                    u", ".join(known[:25]) +
                    (u" ..." if len(known) > 25 else u""))

    def params_model_changed(self, sender, args):
        if not self._ready:
            return
        if sender is not None and getattr(sender, "SelectedItem", None) \
                and args is not None and hasattr(args, "AddedItems"):
            sender.Text = sender.SelectedItem
        self.show_params_model()
        self.refresh()

    def params_find_click(self, sender, args):
        """Tick every shown template that has one of the columns."""
        from System.Windows import Visibility
        s = self.settings()
        specs = params_specs(s)
        found = 0
        for check, item in self.target_checks:
            if check.Visibility != Visibility.Visible or not item.is_template:
                continue
            try:
                data = item.element.GetTableData()
                hit = any(params_columns(data, w) for w, _ in specs)
                if not hit and s.params_cells:
                    hit = any(name_needs_work(name, entry) for name, entry
                              in cell_names([data]).items())
            except Exception:
                hit = False
            check.IsChecked = hit
            found += 1 if hit else 0
        self.params_found.Text = u"  {} template(s) with these columns{}" \
            .format(found, u" or <Name> cells" if s.params_cells else u"")
        self.targets_changed(None, None)

    def els_kind_changed(self, sender, args):
        if not self._ready:
            return
        self.mark_els()
        self.mode_changed(None, None)

    def preview_changed(self, sender, args):
        if self._ready:
            self.refresh()

    def option_changed(self, sender, args):
        if self._ready:
            self.refresh()

    def tab_changed(self, sender, args):
        if getattr(self, "_ready", False):
            self.refresh()

    # ---- preview ---------------------------------------------------------
    def preview_item(self):
        name = self.preview_box.SelectedItem
        for item in self.items:
            if item.display == name:
                return item
        return None

    def refresh(self):
        if not self._ready:
            return
        s = self.settings()
        try:
            if self.tab_source.IsChecked:
                self.show_source(s)
            elif self.tab_before.IsChecked:
                self.show_before()
            else:
                self.show_after(s)
        except Exception as error:
            self.preview_host.Content = message_block(
                u"Preview failed: {}\n\n{}".format(error,
                                                   traceback.format_exc()))

    def show_source(self, s):
        if s.source is None:
            self.preview_host.Content = message_block(u"Pick a source.")
            return
        element = s.source.element
        self.preview_host.Content = draw_table(
            element.GetTableData(), None if is_template(element) else element)
        self.preview_note.Text = u"Source: " + s.source.display

    def show_before(self):
        item = self.preview_item()
        if item is None:
            self.preview_host.Content = message_block(
                u"Tick a template on the left to see it here.")
            return
        element = item.element
        self.preview_host.Content = draw_table(
            element.GetTableData(), None if is_template(element) else element)
        self.preview_note.Text = u"Now: " + item.display

    def show_after(self, s):
        item = self.preview_item()
        if item is None:
            self.preview_host.Content = message_block(
                u"Tick a template on the left - the preview shows how it "
                u"will look.")
            return
        trouble = self.problem(s)
        if trouble:
            self.preview_host.Content = message_block(trouble)
            return
        element = item.element
        if s.mode == u"els":
            self.show_els_after(item, s)
            return
        if s.mode == u"params":
            self.preview_host.Content = message_block(
                params_preview(element, s))
            self.preview_note.Text = u"Nothing changes until Apply."
            return
        transaction = DB.Transaction(doc, u"Copy format preview")
        transaction.Start()
        try:
            # Shading of a placed schedule works on its live table (spares
            # are found through the view)
            data = get_table(element) if s.mode in (u"shade", u"units") \
                and not is_template(element) else element.GetTableData()
            out = process(element, data, s, prepare(s))
            if s.mode == u"units" and not is_template(element):
                try:
                    doc.Regenerate()
                except Exception:
                    pass
            self.preview_host.Content = draw_table(
                data, None if is_template(element) else element)
        finally:
            transaction.RollBack()
        self.preview_note.Text = u"After (not applied yet): {}   -   {}" \
            .format(item.display, summary_text(out))

    def show_els_after(self, item, s):
        if not item.els:
            self.preview_host.Content = message_block(
                u"Not a DB / LDB / PDB / EDB panel - it is not changed.")
            return
        view = item.element
        transaction = DB.Transaction(doc, u"ELS rating preview")
        transaction.Start()
        try:
            notes = els_prepare([item], s)
            out = els_panel_run(view, s)
            doc.Regenerate()
            self.preview_host.Content = draw_table(view.GetTableData(), view)
        finally:
            transaction.RollBack()
        self.preview_note.Text = u"After (not applied yet): {}  [{}]   -   {}" \
            .format(item.display, item.els, u"; ".join(
                notes + [els_summary(out)]))

    # ---- apply -------------------------------------------------------------
    def apply_click(self, sender, args):
        s = self.settings()
        trouble = self.problem(s)
        targets = self.ticked()
        if s.mode in (u"copy", u"rows") and s.source is not None:
            targets = [t for t in targets if t is not s.source]
        if not trouble and not targets:
            trouble = u"Tick the DB / LDB / PDB / EDB schedules to change." \
                if s.mode == u"els" else u"Tick the templates to change."
        if trouble:
            forms.alert(trouble, title=TITLE)
            return
        self.save_choices(s)
        try:
            if s.mode == u"els":
                done = apply_els(targets, s)
            elif s.mode == u"params":
                done = apply_params(self.items, targets, s)
            else:
                done = apply_settings(self.items, targets, s)
        except Exception as error:
            output.print_md(u"### Copy Format stopped with an error")
            output.print_code(traceback.format_exc())
            forms.alert(u"Stopped with an error - nothing was changed:\n\n{}"
                        u"\n\nThe full error is in the output window."
                        .format(error), title=TITLE)
            return
        self.applied += done
        self.status_text.Text = (u"Done - {} table(s) changed. Details in "
                                 u"the output window. Ctrl+Z after closing "
                                 u"undoes it.".format(done))
        self.tab_before.IsChecked = True
        self.refresh()

    def save_choices(self, s):
        cfg = self.config
        cfg.last_mode = s.mode
        cfg.last_source = s.source.display if s.source else u""
        for group in GROUP_ORDER:
            setattr(cfg, "copy_" + group.lower(), group in s.groups)
        cfg.capitals, cfg.fit_text = s.caps, s.fit
        cfg.brown_inputs = s.brown
        cfg.also_schedules, cfg.reapply = s.also, s.reapply
        if s.mode == u"rows":
            cfg.rows_text_size = s.size_text
        if s.mode == u"els":
            cfg.els_param, cfg.els_value = s.els_param, s.els_value
            cfg.els_spares, cfg.els_spaces = s.els_spares, s.els_spaces
            cfg.els_fill, cfg.els_overwrite = s.els_fill, s.els_overwrite
            cfg.els_kinds = u",".join(s.els_kinds)
        if s.mode == u"shade":
            cfg.shade_color = s.shade_color
            cfg.shade_header, cfg.shade_totals = s.shade_header, s.shade_totals
            cfg.shade_lc, cfg.shade_white = s.shade_lc, s.shade_white_rest
            cfg.shade_spares, cfg.shade_spaces = s.shade_spares, \
                s.shade_spaces
            cfg.shade_spare_color = s.shade_spare_color
        if s.mode == u"params":
            cfg.params_model = s.params_model
            setattr(cfg, PARAMS_CONFIG, params_specs_text(params_specs(s)))
            cfg.params_copy, cfg.params_reapply = s.params_copy, \
                s.params_reapply
            cfg.params_cells = s.params_cells
        if s.mode == u"units":
            cfg.units_big, cfg.units_small = s.units_big, s.units_small
            cfg.units_other, cfg.units_symbol = s.units_other, s.units_symbol
        if s.mode == u"lines":
            cfg.lines_missing = s.lines_missing_only
            cfg.lines_outline = s.lines_outline
            cfg.lines_thin, cfg.lines_heavy = s.lines_thin, s.lines_heavy
            cfg.els_bind, cfg.els_link = s.els_bind, s.els_link
        script.save_config()

    def close_click(self, sender, args):
        self.Close()


def summary_text(out):
    parts = []
    if out.get(u"look") is not None:
        parts.append(u"{} cells styled".format(out[u"look"]))
    if out.get(u"values changed") is not None:
        parts.append(u"values unchanged (checked)"
                     if not out[u"values changed"] else
                     u"WARNING {} values changed".format(
                         out[u"values changed"]))
    if out.get(u"content changed") is not None:
        parts.append(u"cell contents unchanged (checked)"
                     if not out[u"content changed"] else
                     u"WARNING {} cell contents changed".format(
                         out[u"content changed"]))
    if out.get(u"units") is not None:
        parts.append(units_summary(out))
    if out.get(u"shade") is not None:
        shade = out[u"shade"]
        parts.append(u"{} cells shaded, {} white{}{}".format(
            shade[u"shaded"], shade[u"white"],
            u", {} spare / space cells".format(shade[u"spare"])
            if shade.get(u"spare") else u"",
            u", {} locked by Revit".format(shade[u"locked"])
            if shade[u"locked"] else u""))
    if out.get(u"lines") is not None:
        parts.append(u"{} cell lines added ({})".format(
            out[u"lines"], out.get(u"lines styles", u"")))
        if out.get(u"lines after") is not None:
            parts.append(u"{} still missing after saving".format(
                out[u"lines after"]) if out[u"lines after"]
                else u"no lines missing after saving")
        if out.get(u"lines locked"):
            parts.append(u"{} cells locked by Revit (use Re-apply the "
                         u"template)".format(out[u"lines locked"]))
    if out.get(u"brown") is not None:
        parts.append(u"{} input cells brown".format(out[u"brown"]))
    if out.get(u"caps"):
        parts.append(u"{} texts in capitals".format(out[u"caps"]))
    fit = out.get(u"fit")
    if fit:
        bits = [u"{} {}".format(fit[k], name) for k, name in (
            (u"wider", u"wider"), (u"smaller", u"smaller text"),
            (u"taller", u"taller rows"), (u"wraps", u"still wrap"))
            if fit.get(k)]
        parts.append(u"fit: " + (u", ".join(bits) if bits else u"all fit"))
    if out.get(u"rows"):
        parts.append(u"rows: " + out[u"rows"])
    if out.get(u"layout") is not None:
        parts.insert(0, u"layout: " + (u"; ".join(out[u"layout"]) or
                                        u"already as the standard"))
    return u"; ".join(parts) or u"no change"


def rows_not_kept(label, element, built):
    """Compare row counts of what was built with the saved template."""
    out = []
    try:
        fresh = element.GetTableData()
    except Exception as error:
        return [u"{}: could not read the template back ({})".format(
            label, error)]
    for name, section_type in SECTIONS:
        b = fresh.GetSectionData(section_type)
        if name not in built or b is None:
            continue
        if b.NumberOfRows < built[name][0]:
            out.append(u"{}: Revit did NOT keep the new {} rows ({} built, "
                       u"{} saved)".format(label, name, built[name][0],
                                           b.NumberOfRows))
    return out


def mdb_targets(items, targets):
    """MDB layout works on templates: a ticked schedule brings in its
    template (the schedule is then rebuilt from it)."""
    by_id = dict((id_value(i.id), i) for i in items if i.is_template)
    out = [t for t in targets if t.is_template]
    for t in targets:
        if t.is_template:
            continue
        try:
            item = by_id.get(id_value(t.element.GetTemplate()))
        except Exception:
            item = None
        if item is not None and item not in out:
            out.append(item)
    return out


def apply_settings(items, targets, s):
    """Do it for real: one transaction, report in the output window.
    -> number of tables changed"""
    del KEPT[:]
    del _LEARNED[:]
    del _GS_IDS[:]
    units_reset()
    # new rows / merges only reach a schedule when it is rebuilt from its
    # template - so the MDB layout always re-applies
    # Shading changes fills only - never rebuild schedules (that would drop
    # values typed in schedule cells); placed schedules are shaded in place
    OPTIONS["reapply"] = (s.reapply and s.mode != u"shade") or \
        s.mode == u"mdb"
    if s.mode == u"mdb":
        targets = mdb_targets(items, targets)
    prep = prepare(s)
    tables = with_schedules(items, targets, s.also)
    results, problems = [], []
    transaction = DB.Transaction(doc, u"Copy format")
    transaction.Start()
    try:
        for label, element in tables:
            if not valid(element):
                problems.append(u"{}: skipped - no longer in the model"
                                .format(label))
                continue
            try:
                data = get_table(element)
                view = None if is_template(element) else element
                # Shading: contents + shown values; Units: contents only
                # (the shown number changes format on purpose: 36 W ->
                # 0.036 kW)
                shown = view if s.mode == u"shade" else None
                before = values_snapshot(data, shown) \
                    if s.mode in (u"shade", u"units") else None
                out = process(element, data, s, prep)
                built = save_table(label, element, data, problems)
                if before is not None:
                    try:
                        doc.Regenerate()
                        after = values_snapshot(
                            element.GetTableData() if view is None
                            else get_table(element), shown)
                        out[u"values changed" if s.mode == u"shade" else
                            u"content changed"] = values_changed(before,
                                                                 after)
                    except Exception as error:
                        problems.append(u"{}: values not checked - {}"
                                        .format(label, error))
                if s.mode == u"units":
                    units_verify(element, out, problems, label)
                if s.mode == u"lines":
                    lines_verify(element, s, out, problems, label)
                if s.mode == u"mdb" and is_template(element):
                    problems.extend(rows_not_kept(label, element, built))
            except Exception as error:
                problems.append(u"{}: {}".format(label, error))
                output.print_code(traceback.format_exc())
                continue
            results.append((label, out))
            for line in out.get(u"missing") or ():
                problems.append(u"{}: {}".format(label, line))
        regen = reapply_step(items, targets, problems)
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    titles = {u"mdb": u"MDB layout + JR standard", u"jr": u"JR standard look", u"copy": u"copy the look",
              u"rows": u"copy top rows", u"tidy": u"tidy text",
              u"fit": u"fit text", u"lines": u"fix lines",
              u"shade": u"shading", u"units": u"units (number format)"}
    output.print_md(u"## Copy Format - {} - {}".format(titles[s.mode],
                                                       VERSION))
    if s.source is not None and s.mode in (u"copy", u"rows"):
        output.print_md(u"Source: **{}**".format(s.source.display))
    kept = dict((label, lost) for label, _, lost in KEPT)
    output.print_table(
        [[label, md_safe(summary_text(out)),
          u"yes" if not kept.get(label) else
          u"NO - {} cells".format(kept[label])]
         for label, out in results],
        columns=[u"Table", u"Changes", u"Kept by Revit"])
    report_saved(regen)
    if s.mode == u"units":
        output.print_md(
            u"Project units were not changed. Board type comes from the "
            u"template / panel name - check the [ ] tag in the list if a "
            u"board got the wrong format. Combined-parameter cells "
            u"always show the project units: Revit has no number format "
            u"for them - put the parameter in its own cell to format it.")
    if s.mode == u"lines":
        try:
            print_line_overview(targets)
        except Exception:
            output.print_code(traceback.format_exc())
    if s.mode == u"lines" and regen is None and \
            any(t.is_template for t in targets):
        output.print_md(u"**Placed panel schedules are not updated yet** - "
                        u"they keep their own copy of the template. Run Fix "
                        u"lines again with **Re-apply the template to its "
                        u"schedules** ticked to show the lines there too.")
    if problems:
        output.print_md(u"### Not done")
        for line in problems:
            output.print_md(u"- " + line)
    return len(results)

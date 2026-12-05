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
# Cell contents are never touched: texts, parameters, combined parameters,
# calculated values (formulas), merged cells, column widths and row heights
# all stay exactly as they are in each target.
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
# JR STANDARD (first choice in the menu) gives the chosen templates the JR
# Tools house style instead of copying from a source - e.g. on your MDB
# template; then copy the MDB look to DB / SMDB with the second choice:
#   title rows / INCOMING / OUTGOING  navy fill, white bold, centred
#   column headings                   light blue fill, navy bold, centred
#   panel info labels                 light blue fill, navy bold, left
#   panel info values                 white, black, left
#   circuit rows                      white / pale blue every other row,
#                                     black, centred (load name / remarks
#                                     columns left)
#   footer labels + values            light blue labels, bold values;
#                                     key totals (TCL, total diversified
#                                     load, busbar) amber
#   one font and one text size for the whole table (bigger titles kept)
# Colours and font are set in JR_* below.
# Same Revit project only (Transfer Project Standards > Panel Schedule
# Templates brings a template into another project first).
# Revit 2024, pyRevit (IronPython or CPython engine).
# =============================================================================

import re

from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import PanelScheduleTemplate, PanelScheduleView
from pyrevit import forms, revit, script

VERSION = u"2026-12-05 v2 (JR standard)"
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
PARAM_TYPES = ("Parameter", "Inherited", "CombinedParameter",
               "CalculatedValue")


# ---- JR standard ------------------------------------------------------------
JR_FONT = u"Arial"
JR_NAVY = u"#1F3864"       # title fill, heading / label text
JR_HEAD = u"#DCE8F6"       # heading + label fill
JR_ZEBRA = u"#F4F7FB"      # every other circuit row (u"" = all white)
JR_WHITE = u"#FFFFFF"
JR_BLACK = u"#000000"
JR_KEY_FILL = u"#FFF6D9"   # key totals
JR_KEY_TEXT = u"#5C4400"
JR_TITLES = ("incoming", "outgoing", "panelschedule", "distributionboard",
             "mainDistributionboard".lower(), "loadschedule")
JR_INFO_LABELS = ("paneltagno", "paneltag", "panelname", "panellocation",
                  "location", "fedfrom", "suppliedfrom", "voltage",
                  "voltagev", "spdtypeatincomer", "spdtype", "busbarrating",
                  "faultrating", "iprating", "noofways", "ways", "phase",
                  "phases", "wires", "mains", "mainsrating", "enclosure",
                  "mounting", "frequency", "earthing", "remarks")
JR_KEY_LABELS = ("totalconnectedload", "totaldiversifiedload",
                 "maximumdemandload", "busbar")
JR_LEFT_COLUMNS = ("loadname", "description", "loaddescription",
                   "circuitdescription", "remarks", "notes", "feeder",
                   "feedername", "servicedescription")
MODE_JR = u"JR standard look  (navy / light blue / amber - for your MDB " \
          u"template)"
MODE_COPY = u"Copy the look of a template or schedule to others  (MDB -> " \
            u"DB / SMDB ...)"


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
        style = source.by_text.get((name, text)) or \
            source.by_text.get((u"*", text))
        if style is not None:
            return style, u"text"
    pid = param_key(section, r, c)
    if pid is not None:
        style = source.by_param.get((name, pid))
        if style is not None and name != "Body":
            return style, u"parameter"
    if klass == u"param" and name != "Body":
        label = label_left(section, r, c)
        style = source.by_label.get((name, label)) if label else None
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
                if key is None or key < 0:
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


def jr_look(name, section, r, c, kind, headings, left_cols):
    """{property: value} of the JR look for one cell, or None."""
    klass = cell_class(section, r, c)
    text = norm(text_of(section, r, c))
    heading = dict(fill=JR_HEAD, text=JR_NAVY, bold=True, h=u"Center")
    if is_title(name, section, r, c, kind, text):
        return dict(fill=JR_NAVY, text=JR_WHITE, bold=True, h=u"Center",
                    title=True)
    if name in ("Summary", "Footer"):
        if klass == u"text":
            return dict(fill=JR_HEAD, text=JR_NAVY, bold=True, h=u"Left")
        if klass == u"param":
            label = label_left(section, r, c) or u""
            if any(label.startswith(k) for k in JR_KEY_LABELS):
                return dict(fill=JR_KEY_FILL, text=JR_KEY_TEXT, bold=True,
                            h=u"Center")
            return dict(fill=JR_WHITE, text=JR_BLACK, bold=True,
                        h=u"Center")
        return dict(fill=JR_WHITE)
    if klass == u"text" and (text in JR_INFO_LABELS or
                             (kind == u"value" and name == "Header")):
        return dict(fill=JR_HEAD, text=JR_NAVY, bold=True, h=u"Left")
    if kind == u"heading":
        return heading                    # blank cells too: continuous band
    if klass == u"param" or (klass == u"text" and kind == u"value"):
        if name == "Body":
            zebra = JR_ZEBRA and (r - section.FirstRowNumber) % 2 == 1
            return dict(fill=JR_ZEBRA if zebra else JR_WHITE, text=JR_BLACK,
                        bold=False,
                        h=u"Left" if headings.get(c) in left_cols
                        else u"Center")
        label = label_left(section, r, c) or u""
        if label.startswith("busbar"):
            return dict(fill=JR_KEY_FILL, text=JR_KEY_TEXT, bold=True,
                        h=u"Left")
        return dict(fill=JR_WHITE, text=JR_BLACK, bold=False, h=u"Left")
    return dict(fill=JR_WHITE) if kind == u"value" else None


def apply_look(section, r, c, look, groups, size, line):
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
        if look.get("bold") is not None:
            style.IsFontBold = look["bold"]
            options.Bold = True
        style.IsFontItalic = False
        options.Italics = True
        style.IsFontUnderline = False
        options.Underline = True
        try:
            keep = look.get("title") and size and style.TextSize > size
        except Exception:
            keep = False
        if size and not keep:
            style.TextSize = size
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
    if u"Borders" in groups and line is not None:
        for side in ("Top", "Bottom", "Left", "Right"):
            try:
                setattr(style, "Border{}LineStyle".format(side), line)
                setattr(options, "Border{}LineStyle".format(side), True)
            except Exception:
                pass
    style.SetCellStyleOverrideOptions(options)
    section.SetCellStyle(r, c, style)
    return True


def jr_table(data, groups, size=None, line=None):
    """Give one table the JR look. -> counts"""
    counts = {u"title": 0, u"heading": 0, u"label": 0, u"value": 0,
              u"total": 0, u"locked": 0, u"no match": 0}
    size = size or common_size(data)
    line = line if line is not None else common_line(data)
    headings = body_headings(data)
    left_cols = set(JR_LEFT_COLUMNS)
    for name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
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
                try:
                    if not apply_look(section, r, c, look, groups, size,
                                      line):
                        counts[u"locked"] += 1
                        continue
                except Exception:
                    counts[u"locked"] += 1
                    continue
                if look.get("title"):
                    counts[u"title"] += 1
                elif name in ("Summary", "Footer"):
                    counts[u"total"] += 1
                elif look.get("h") == u"Left" and look.get("fill") == JR_HEAD:
                    counts[u"label"] += 1
                elif look.get("fill") == JR_HEAD:
                    counts[u"heading"] += 1
                else:
                    counts[u"value"] += 1
    return counts


# =============================================================================
# Run
# =============================================================================
class Item(object):
    def __init__(self, element, is_template):
        self.element = element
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


def ask_groups():
    config = script.get_config()
    switches = {}
    for group in GROUP_ORDER:
        switches[group] = bool(config.get_option("copy_" + group.lower(),
                                                 True))
    switches[ALSO_SCHEDULES] = bool(config.get_option("also_schedules", True))
    result = forms.CommandSwitchWindow.show(
        [u"Copy format"], switches=switches,
        message=u"What to copy (cell contents, formulas and widths are "
                u"never changed):")
    if not result:
        return None, None
    choice, values = result if isinstance(result, tuple) else (result,
                                                               switches)
    if not choice:
        return None, None
    groups = [g for g in GROUP_ORDER if values.get(g)]
    for group in GROUP_ORDER:
        setattr(config, "copy_" + group.lower(), bool(values.get(group)))
    config.also_schedules = bool(values.get(ALSO_SCHEDULES))
    script.save_config()
    return groups, bool(values.get(ALSO_SCHEDULES))


def run():
    bind()
    mode = forms.CommandSwitchWindow.show(
        [MODE_JR, MODE_COPY], message=u"Copy Format - " + VERSION)
    if mode == MODE_JR:
        run_jr()
    elif mode == MODE_COPY:
        run_copy()


def with_schedules(items, targets, also):
    tables = [(t.display, t.element) for t in targets]
    if not also:
        return tables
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


def run_jr():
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
    groups, also = ask_groups()
    if not groups:
        return
    tables = with_schedules(items, targets, also)
    results, problems = [], []
    transaction = DB.Transaction(doc, u"Copy format: JR standard")
    transaction.Start()
    try:
        for label, element in tables:
            try:
                results.append((label, jr_table(element.GetTableData(),
                                                groups)))
            except Exception as error:
                problems.append(u"{}: failed - {}".format(label, error))
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    output.print_md(u"## Copy Format - JR standard - " + VERSION)
    output.print_md(u"Changed: {}  \nCell contents, formulas, merged cells "
                    u"and widths were not changed.".format(u", ".join(groups)))
    output.print_table(
        [[label, c[u"title"], c[u"heading"], c[u"label"], c[u"value"],
          c[u"total"], c[u"locked"] + c[u"no match"]]
         for label, c in results],
        columns=[u"Table", u"Titles", u"Headings", u"Info labels",
                 u"Values", u"Totals", u"Left as is"])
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
    groups, also = ask_groups()
    if not groups:
        return
    tables = with_schedules(items, targets, also)
    source = Source(source_item.element.GetTableData())
    results, problems = [], []
    transaction = DB.Transaction(doc, u"Copy format: " +
                                 element_name(source_item.element))
    transaction.Start()
    try:
        for label, element in tables:
            try:
                counts = format_table(source, element.GetTableData(), groups)
                results.append((label, counts))
            except Exception as error:
                problems.append(u"{}: failed - {}".format(label, error))
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    report(source_item, groups, results, problems)


def report(source_item, groups, results, problems):
    output.print_md(u"## Copy Format - " + VERSION)
    output.print_md(u"Source: **{}**  \nCopied: {}  \nCell contents, "
                    u"formulas, merged cells and widths were not changed."
                    .format(source_item.display, u", ".join(groups)))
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

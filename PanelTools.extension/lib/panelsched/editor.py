# -*- coding: utf-8 -*-
__title__ = "Panel Template\nEditor"
__doc__ = (
    "Edit panel schedule templates quickly: export a template to an "
    "Excel-ready CSV grid and import your edits back, edit circuit-table "
    "columns (parameter, width, insert, remove, move), copy one template's "
    "layout to many templates, and apply fonts / alignment / colours in bulk."
)

# =============================================================================
# PANEL SCHEDULE TEMPLATE EDITOR
# -----------------------------------------------------------------------------
# One button, seven tools (picked from a menu):
#
#   1. EXPORT TO EXCEL (CSV)
#        Writes each chosen template as a grid, laid out like the Revit
#        template editor: one block per section (Header, Body = circuit
#        table, Summary, Footer), one CSV row per table row, one CSV column
#        per table column, plus a row of column widths in mm.
#        Cell values:
#            plain text          -> text cell
#            {Parameter Name}    -> parameter cell, e.g. {Load Name}
#                                   (project, shared or built-in parameter)
#            [[...]]             -> combined parameters in one cell, e.g.
#                                   [[{No. Cables} x {Cores}C x {Wire Size}]]
#                                   text before the first {} = prefix,
#                                   text between two {} = separator,
#                                   text after the last {} = suffix
#            <calc:Name>         -> calculated value (formula) cell
#            <merged>            -> covered by a merged cell (ignored)
#            <keep:...>          -> image / other cell - never changed
#            (empty)             -> empty cell
#
#   2. IMPORT FROM EXCEL (CSV)
#        Reads files written by Export (edit them in Excel, save as CSV).
#        Only cells and widths you CHANGED are written back. A summary of
#        every change is shown and must be confirmed before it is kept.
#        To change a parameter, type its name in braces: {Wire Size}.
#        SHARED PARAMETERS: any shared parameter already in the project works
#        by name. If it is only in the shared parameter file (Manage >
#        Shared Parameters), you are asked to add it to the project as an
#        instance parameter (Electrical Circuits for the circuit table,
#        Electrical Equipment for the other sections), then it is used.
#        FORMULAS: the Revit API cannot create or edit calculated values.
#        Make the formula once in Revit's template editor (Calculated
#        Value), then place it anywhere from Excel with <calc:Its Name> -
#        it is copied from a cell that already has it, in any template.
#        Rows/columns are not added or removed by import - use tool 3.
#
#   3. COLUMN EDITOR (circuit table)
#        Lists the Body columns (number, width, parameter) and lets you:
#        set parameter, set width, insert column, remove columns, move a
#        column left/right. Repeat as often as you like; at the end you
#        keep or discard everything.
#
#   4. COPY LAYOUT TO MANY
#        Copies a finished template (from this project or any other open
#        project) onto many templates of the same type - Revit's own
#        PanelScheduleTemplate.CopyFrom. Target names are kept.
#
#   5. BULK FORMATTING
#        Font, text size, bold / italic / underline, horizontal and vertical
#        alignment, text and background colour for chosen sections, chosen
#        columns and all / parameter / text cells, in many templates at once.
#        Border line styles (the project's Line Styles) on every side of each
#        cell, only the outline of the chosen area, only the lines inside it,
#        or just horizontal / vertical / one side - plus the borders around
#        the whole schedule and around each section.
#
#   6. EDIT IN GRID (inside Revit, no export)
#        The same grid as the CSV, shown in a window inside Revit: pick a
#        section, double-click cells to type, or select cells and click a
#        parameter in the searchable list (project, shared-file and,
#        optionally, built-in parameters) to put it in, add it to a
#        combined cell, place a formula or clear cells. The first row holds
#        column widths in mm. "Apply" shows the list of changes to confirm.
#        Cells are drawn with their Revit background colour, text colour,
#        bold and italic; columns are sized like their Revit widths.
#        The parameter list shows only parameters Revit accepts in the
#        section you are viewing (untick to see all).
#
#   7. LIST AVAILABLE PARAMETERS
#        Asks Revit which parameters each section of a template accepts
#        (Body = circuit parameters, Header / Footer = panel parameters,
#        Summary = load summary) and prints them with their kind (built-in,
#        shared, project), category and whether a template already uses
#        them. Also lists shared-file parameters not yet in the project.
#        Can be saved as CSV.
#
# MODIFIES THE MODEL - every tool works in one undoable step (Ctrl+Z).
# Panel schedules using an edited template are updated by Revit.
# Revit 2024 (also 2023 - 2027), pyRevit, IronPython or CPython engine.
# Every Revit API call used here is checked against the Revit 2024 API.
# =============================================================================

import io
import os
import re

import System
from Autodesk.Revit import DB
from Autodesk.Revit.DB.Electrical import PanelScheduleTemplate, PanelScheduleView
from pyrevit import forms, revit, script

doc = revit.doc
output = script.get_output()


def bind():
    """Point this module at the active document (call at every run)."""
    global doc, output
    doc = revit.doc
    output = script.get_output()

TITLE = "Panel Schedule Template Editor"
FT_TO_MM = 304.8

SECTIONS = [
    ("Header", DB.SectionType.Header),
    ("Body", DB.SectionType.Body),
    ("Summary", DB.SectionType.Summary),
    ("Footer", DB.SectionType.Footer),
]
SECTION_BY_NAME = dict(SECTIONS)

TYPE_LABELS = {
    "Branch": "Branch Panel",
    "BranchPanel": "Branch Panel",
    "Switchboard": "Switchboard",
    "Data": "Data Panel",
    "DataPanel": "Data Panel",
}

MERGED = "<merged>"
KEEP_PREFIX = "<keep:"
CALC_PREFIX = "<calc:"
PARAM_RE = re.compile(r"^\{([^{}]+)\}$")
CALC_RE = re.compile(r"^<calc:(.+)>$")
COMBINED_RE = re.compile(r"^\[\[(.*)\]\]$")
BRACE_RE = re.compile(r"\{([^{}]+)\}")

CELL_TEXT = DB.CellType.Text
CELL_PARAM = DB.CellType.Parameter
CELL_INHERITED = DB.CellType.Inherited
CELL_COMBINED = DB.CellType.CombinedParameter
CELL_CALC = DB.CellType.CalculatedValue


# =============================================================================
# General helpers
# =============================================================================
def element_id_value(element_id):
    """ElementId -> integer (Revit 2024+ .Value, 2023 .IntegerValue)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def is_valid_id(element_id):
    return (element_id is not None
            and element_id != DB.ElementId.InvalidElementId)


def element_name(element):
    try:
        return element.Name
    except Exception:
        return DB.Element.Name.GetValue(element)


def template_type_label(template):
    try:
        key = str(template.GetPanelScheduleType())
    except Exception:
        return "Unknown"
    return TYPE_LABELS.get(key, key)


def safe_file_name(text):
    return re.sub(r'[\\/:*?"<>|]+', "_", text).strip() or "template"


def section_rows(section):
    return range(section.FirstRowNumber, section.LastRowNumber + 1)


def section_cols(section):
    return range(section.FirstColumnNumber, section.LastColumnNumber + 1)


def parse_column_list(text, valid_columns):
    """'1-3, 7' -> [1, 2, 3, 7] (only columns that exist). Blank -> all."""
    text = (text or "").strip()
    if not text:
        return list(valid_columns)
    result = []
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start, end = part.split("-", 1)
            result.extend(range(int(start), int(end) + 1))
        else:
            result.append(int(part))
    valid = set(valid_columns)
    return sorted(set(c for c in result if c in valid))


def parse_hex_color(text):
    """'#RRGGBB' or 'R,G,B' -> DB.Color. Blank -> None."""
    text = (text or "").strip()
    if not text:
        return None
    if "," in text:
        r, g, b = [int(v) for v in text.split(",")]
    else:
        text = text.lstrip("#")
        if len(text) != 6:
            raise ValueError("colour must be #RRGGBB or R,G,B")
        r, g, b = int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    for v in (r, g, b):
        if not 0 <= v <= 255:
            raise ValueError("colour values must be 0 - 255")
    return DB.Color(r, g, b)


# ---- CSV (written by hand so it behaves the same on IronPython & CPython) --
def csv_line(values):
    out = []
    for value in values:
        text = u"" if value is None else u"{}".format(value)
        out.append(u'"' + text.replace(u'"', u'""') + u'"')
    return u",".join(out)


def csv_parse(text):
    """Return a list of rows (lists of strings). Handles quotes and
    newlines inside quoted fields, comma or semicolon separators."""
    separator = u","
    first_line = text.split(u"\n", 1)[0]
    if first_line.count(u";") > first_line.count(u","):
        separator = u";"   # Excel in many locales saves with ';'
    rows, row, field = [], [], []
    in_quotes = False
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if in_quotes:
            if ch == u'"':
                if i + 1 < n and text[i + 1] == u'"':
                    field.append(u'"')
                    i += 1
                else:
                    in_quotes = False
            else:
                field.append(ch)
        else:
            if ch == u'"':
                in_quotes = True
            elif ch == separator:
                row.append(u"".join(field))
                field = []
            elif ch == u"\n":
                row.append(u"".join(field))
                rows.append(row)
                row, field = [], []
            elif ch == u"\r":
                pass
            else:
                field.append(ch)
        i += 1
    if field or row:
        row.append(u"".join(field))
        rows.append(row)
    return rows


# =============================================================================
# Templates
# =============================================================================
class TemplateItem(object):
    def __init__(self, template, source_doc=None):
        self.template = template
        self.doc = source_doc or doc
        self.name = element_name(template)
        self.type_label = template_type_label(template)

    @property
    def display(self):
        text = u"[{}]  {}".format(self.type_label, self.name)
        if self.doc is not doc:
            text += u"   ({})".format(self.doc.Title)
        return text


def project_templates(source_doc=None):
    source_doc = source_doc or doc
    items = [TemplateItem(t, source_doc) for t in
             DB.FilteredElementCollector(source_doc)
             .OfClass(PanelScheduleTemplate)]
    items.sort(key=lambda i: (i.type_label, i.name.lower()))
    return items


def pick_templates(title, multiselect=True, items=None, button="Select"):
    items = items if items is not None else project_templates()
    if not items:
        forms.alert("No panel schedule templates found in this project.",
                    title=TITLE)
        return None
    return forms.SelectFromList.show(
        items, title=title, name_attr="display", multiselect=multiselect,
        button_name=button, width=650, height=550)


def get_data(template):
    """Writable PanelScheduleData - needs an open transaction."""
    return template.GetTableData()


# =============================================================================
# Parameter catalogue: id <-> readable name
# =============================================================================
COMMON_CATEGORIES = []
for _bic_name in ("OST_ElectricalCircuit", "OST_ElectricalEquipment",
                  "OST_ElectricalLoadClassifications"):
    try:
        COMMON_CATEGORIES.append(
            DB.ElementId(getattr(DB.BuiltInCategory, _bic_name)))
    except Exception:
        pass


class ParamCatalog(object):
    """Collects parameters that can go into panel schedule cells and
    translates between ElementIds and the names shown in the CSV."""

    def __init__(self):
        self._names = {}          # param id value -> name
        self.entries = {}         # name.lower() -> list of entries
        self._seen = set()        # (param id value, category id value)
        self.used_categories = {}  # section name -> [category ElementId]
        self._builtins_loaded = False
        self.calcs = {}           # calculated value name.lower() -> data
        self.allow_shared = None  # None = ask, True / False = decided
        self.added_shared = []    # names bound to the project this run

    # ---- names -------------------------------------------------------------
    def name_of(self, param_id):
        key = element_id_value(param_id)
        if key in self._names:
            return self._names[key]
        name = None
        if key < 0:
            try:
                bip = System.Enum.ToObject(DB.BuiltInParameter, int(key))
                name = DB.LabelUtils.GetLabelFor(bip)
            except Exception:
                name = None
        else:
            element = doc.GetElement(param_id)
            if element is not None:
                name = element_name(element)
        if not name:
            name = u"#{}".format(key)
        self._names[key] = name
        return name

    # ---- collecting --------------------------------------------------------
    def add(self, param_id, category_id, used=False, section_name=None):
        if not is_valid_id(param_id):
            return
        key = (element_id_value(param_id),
               element_id_value(category_id) if is_valid_id(category_id)
               else None)
        if section_name and is_valid_id(category_id):
            cats = self.used_categories.setdefault(section_name, [])
            if all(element_id_value(c) != key[1] for c in cats):
                cats.append(category_id)
        if key in self._seen:
            if used:
                for entry in self.entries.get(
                        self.name_of(param_id).lower(), []):
                    if (entry["pid_value"], entry["cid_value"]) == key:
                        entry["used"] = True
            return
        self._seen.add(key)
        name = self.name_of(param_id)
        self.entries.setdefault(name.lower(), []).append({
            "name": name,
            "pid": param_id,
            "cid": category_id if is_valid_id(category_id) else None,
            "pid_value": key[0],
            "cid_value": key[1],
            "used": used,
        })

    def harvest_templates(self, templates):
        """Read every parameter cell of the given templates (inside an open
        transaction)."""
        for template in templates:
            data = get_data(template)
            for section_name, section_type in SECTIONS:
                section = data.GetSectionData(section_type)
                if section is None:
                    continue
                for r in section_rows(section):
                    for c in section_cols(section):
                        try:
                            cell_type = section.GetCellType(r, c)
                            if cell_type == CELL_CALC:
                                calc = section.GetCellCalculatedValue(r, c)
                                if calc is not None:
                                    self.calcs.setdefault(
                                        calc.GetName().lower(), calc)
                                continue
                            if cell_type == CELL_COMBINED:
                                for part in section.GetCellCombinedParameters(
                                        r, c):
                                    self.add(part.ParamId, part.CategoryId,
                                             used=True,
                                             section_name=section_name)
                                continue
                            pid = section.GetCellParamId(r, c)
                            if is_valid_id(pid):
                                self.add(pid, section.GetCellCategoryId(r, c),
                                         used=True,
                                         section_name=section_name)
                        except Exception:
                            pass

    def add_project_parameters(self):
        for element in DB.FilteredElementCollector(doc).OfClass(
                DB.ParameterElement):
            self.add(element.Id, None)

    def add_builtin_parameters(self):
        if self._builtins_loaded:
            return
        self._builtins_loaded = True
        for bip in System.Enum.GetValues(DB.BuiltInParameter):
            try:
                if bip == DB.BuiltInParameter.INVALID:
                    continue
                label = DB.LabelUtils.GetLabelFor(bip)
                if not label:
                    continue
                param_id = DB.ElementId(bip)
                key = element_id_value(param_id)
                self._names.setdefault(key, label)
                self.add(param_id, None)
            except Exception:
                pass

    # ---- resolving ---------------------------------------------------------
    def category_candidates(self, entry, section_name, current_cid):
        candidates = []
        for cid in ([current_cid] if is_valid_id(current_cid) else []) + \
                ([entry["cid"]] if entry["cid"] is not None else []) + \
                self.used_categories.get(section_name, []) + \
                COMMON_CATEGORIES:
            if cid is not None and all(
                    element_id_value(cid) != element_id_value(x)
                    for x in candidates):
                candidates.append(cid)
        return candidates

    def resolve(self, name, section, section_name, row, current_cid=None):
        """Name -> (param id, category id) acceptable for this row."""
        name = name.strip()
        if name.startswith(u"#"):          # {#-1140128} id form
            try:
                pid = DB.ElementId(System.Int64(int(name[1:])))
            except Exception:
                pid = DB.ElementId(int(name[1:]))
            self.add(pid, None)
            name = self.name_of(pid)
        found = self.entries.get(name.lower())
        if not found:
            self.add_builtin_parameters()
            found = self.entries.get(name.lower())
        if not found and self.bind_shared_parameter(name, section_name):
            found = self.entries.get(name.lower())
        if not found:
            raise ValueError(
                u"parameter '{}' not found in the project or the shared "
                u"parameter file".format(name))
        # prefer parameters already used in templates
        found = sorted(found, key=lambda e: not e["used"])
        for entry in found:
            for cid in self.category_candidates(entry, section_name,
                                                current_cid):
                try:
                    if section.IsAcceptableParamIdAndCategoryId(
                            row, entry["pid"], cid):
                        return entry["pid"], cid
                except Exception:
                    pass
        raise ValueError(
            u"parameter '{}' cannot be used in this cell".format(name))

    def bind_shared_parameter(self, name, section_name):
        """Find `name` in the shared parameter file and, after asking, add
        it to the project as an instance parameter. Must run inside an open
        transaction. Returns True when the parameter is now available."""
        try:
            sp_file = doc.Application.OpenSharedParameterFile()
        except Exception:
            sp_file = None
        if sp_file is None:
            return False
        definition = None
        for group in sp_file.Groups:
            for candidate in group.Definitions:
                if candidate.Name.lower() == name.lower():
                    definition = candidate
                    break
            if definition is not None:
                break
        if definition is None:
            return False
        existing = DB.SharedParameterElement.Lookup(doc, definition.GUID)
        if existing is None:
            bic = DB.BuiltInCategory.OST_ElectricalCircuit \
                if section_name == "Body" \
                else DB.BuiltInCategory.OST_ElectricalEquipment
            category = DB.Category.GetCategory(doc, bic)
            if self.allow_shared is None:
                answer = forms.alert(
                    u"'{}' is in the shared parameter file but not in this "
                    u"project.\n\nAdd it as an instance parameter of {}?"
                    .format(definition.Name, category.Name),
                    title=TITLE,
                    options=["Add", "Add all without asking", "Don't add"])
                if answer == "Add all without asking":
                    self.allow_shared = True
                elif answer != "Add":
                    self.allow_shared = False if answer else None
                    return False
            elif self.allow_shared is False:
                return False
            categories = doc.Application.Create.NewCategorySet()
            categories.Insert(category)
            binding = DB.InstanceBinding(categories)
            try:
                inserted = doc.ParameterBindings.Insert(
                    definition, binding, DB.GroupTypeId.Electrical)
            except Exception:
                inserted = doc.ParameterBindings.Insert(definition, binding)
            if not inserted:
                return False
            existing = DB.SharedParameterElement.Lookup(doc, definition.GUID)
            if existing is None:
                return False
            self.added_shared.append(u"{} ({})".format(definition.Name,
                                                       category.Name))
            self.add(existing.Id, category.Id, section_name=section_name)
        else:
            self.add(existing.Id, None)
        return name.lower() in self.entries

    def shared_file_names(self):
        """Names in the shared parameter file (may not be in the project)."""
        names = []
        try:
            sp_file = doc.Application.OpenSharedParameterFile()
            for group in sp_file.Groups:
                for definition in group.Definitions:
                    names.append(definition.Name)
        except Exception:
            pass
        return names

    def kind_of(self, entry):
        """'Built-in', 'Shared' or 'Project'."""
        if entry["pid_value"] < 0:
            return u"Built-in"
        element = doc.GetElement(entry["pid"])
        if isinstance(element, DB.SharedParameterElement):
            return u"Shared"
        return u"Project"

    def usable_entries(self, section, section_name, row, include_builtins):
        """[(entry, category id)] acceptable in the given row - asked from
        Revit itself (TableSectionData.IsAcceptableParamIdAndCategoryId)."""
        if include_builtins:
            self.add_builtin_parameters()
        result = []
        for key in sorted(self.entries):
            for entry in self.entries[key]:
                fit = None
                for cid in self.category_candidates(entry, section_name,
                                                    None):
                    try:
                        if section.IsAcceptableParamIdAndCategoryId(
                                row, entry["pid"], cid):
                            fit = cid
                            break
                    except Exception:
                        pass
                if fit is not None:
                    result.append((entry, fit))
                    break
        return result

    def choices_for(self, section, section_name, row, include_builtins):
        """Readable names that are acceptable in the given row."""
        return [entry["name"] for entry, _ in self.usable_entries(
            section, section_name, row, include_builtins)]


# =============================================================================
# Cell read / write
# =============================================================================
def is_merged_child(section, r, c):
    try:
        merged = section.GetMergedCell(r, c)
        return merged.Top != r or merged.Left != c
    except Exception:
        return False


def cell_token(section, r, c, catalog):
    """The text that represents one cell in the CSV."""
    if is_merged_child(section, r, c):
        return MERGED
    try:
        cell_type = section.GetCellType(r, c)
    except Exception:
        return KEEP_PREFIX + "unknown>"
    if cell_type == CELL_TEXT:
        return section.GetCellText(r, c) or u""
    if cell_type in (CELL_PARAM, CELL_INHERITED):
        pid = section.GetCellParamId(r, c)
        if is_valid_id(pid):
            return u"{" + catalog.name_of(pid) + u"}"
        return section.GetCellText(r, c) or u""
    if cell_type == CELL_COMBINED:
        try:
            parts = list(section.GetCellCombinedParameters(r, c))
            text = u""
            for index, part in enumerate(parts):
                text += (part.Prefix or u"") + u"{" + \
                    catalog.name_of(part.ParamId) + u"}" + \
                    (part.Suffix or u"")
                if index < len(parts) - 1:
                    text += part.Separator or u""
            return u"[[" + text + u"]]"
        except Exception:
            return KEEP_PREFIX + "CombinedParameter>"
    if cell_type == CELL_CALC:
        try:
            return CALC_PREFIX + section.GetCellCalculatedValue(
                r, c).GetName() + u">"
        except Exception:
            return KEEP_PREFIX + "CalculatedValue>"
    return KEEP_PREFIX + str(cell_type) + ">"


def cell_snapshot(section, r, c):
    """Everything needed to rewrite a cell elsewhere (used for moves)."""
    cell_type = section.GetCellType(r, c)
    if cell_type in (CELL_PARAM, CELL_INHERITED):
        pid = section.GetCellParamId(r, c)
        if is_valid_id(pid):
            return ("param", pid, section.GetCellCategoryId(r, c))
    if cell_type == CELL_TEXT:
        return ("text", section.GetCellText(r, c) or u"", None)
    if cell_type in (CELL_PARAM, CELL_INHERITED):
        return ("empty", None, None)
    return ("keep", None, None)


def write_snapshot(section, r, c, snapshot):
    kind, value, extra = snapshot
    if kind == "param":
        section.SetCellParamIdAndCategoryId(r, c, value, extra)
    elif kind == "text":
        if value:
            section.SetCellText(r, c, value)
        else:
            section.ClearCell(r, c)
    elif kind == "empty":
        section.ClearCell(r, c)


def write_token(section, section_name, r, c, token, catalog):
    """Write one CSV value into a cell."""
    if token == u"":
        section.ClearCell(r, c)
        return
    match = COMBINED_RE.match(token)
    if match:
        write_combined(section, section_name, r, c, match.group(1), catalog)
        return
    match = CALC_RE.match(token)
    if match:
        calc = catalog.calcs.get(match.group(1).strip().lower())
        if calc is None:
            raise ValueError(
                u"no calculated value '{}' found in any template - create "
                u"it once in Revit's template editor first".format(
                    match.group(1)))
        section.SetCellCalculatedValue(r, c, calc)
        return
    match = PARAM_RE.match(token)
    if match:
        current_cid = None
        try:
            current_cid = section.GetCellCategoryId(r, c)
        except Exception:
            pass
        pid, cid = catalog.resolve(match.group(1), section, section_name, r,
                                   current_cid)
        section.SetCellParamIdAndCategoryId(r, c, pid, cid)
    else:
        section.SetCellText(r, c, token)


def write_combined(section, section_name, r, c, inner, catalog):
    """'{A} x {B}C' -> combined parameter cell.
    Text before the first {} is the prefix, text between two {} the
    separator, text after the last {} the suffix."""
    from System.Collections.Generic import List
    pieces = BRACE_RE.split(inner)   # [text, name, text, name, ..., text]
    names = pieces[1::2]
    texts = pieces[0::2]
    if not names:
        raise ValueError(u"[[...]] needs at least one {Parameter}")
    parts = List[DB.TableCellCombinedParameterData]()
    for index, name in enumerate(names):
        pid, cid = catalog.resolve(name, section, section_name, r)
        part = DB.TableCellCombinedParameterData.Create()
        part.ParamId = pid
        part.CategoryId = cid
        part.Prefix = texts[0] if index == 0 else u""
        last = index == len(names) - 1
        part.Separator = u"" if last else texts[index + 1]
        part.Suffix = texts[-1] if last else u""
        part.SampleValue = u""
        parts.Add(part)
    try:
        section.SetCellType(r, c, CELL_COMBINED)
    except Exception:
        pass
    section.SetCellCombinedParameters(r, c, parts)


def sample_row(section, section_name):
    """A representative row to test parameters against: the first circuit
    row in the Body, the first row elsewhere."""
    if section_name == "Body":
        rows = body_parameter_rows(section)
        if rows:
            return rows[0]
    return section.FirstRowNumber


def body_parameter_rows(section):
    """Body rows that hold at least one parameter (the circuit rows)."""
    rows = []
    for r in section_rows(section):
        for c in section_cols(section):
            try:
                if (section.GetCellType(r, c) in (CELL_PARAM, CELL_INHERITED)
                        and is_valid_id(section.GetCellParamId(r, c))):
                    rows.append(r)
                    break
            except Exception:
                pass
    return rows


# =============================================================================
# 1. EXPORT
# =============================================================================
def export_template(template, folder, catalog):
    data = get_data(template)
    name = element_name(template)
    lines = [csv_line([u"#TEMPLATE", name, template_type_label(template)]),
             csv_line([u"# Edit cells, keep the # lines. {Name} = parameter, "
                       u"[[{A} x {B}]] = combined parameters, <calc:Name> = "
                       u"formula, <merged>/<keep:..> are ignored on import."])]
    for section_name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        cols = list(section_cols(section))
        lines.append(u"")
        lines.append(csv_line([u"#SECTION", section_name]))
        lines.append(csv_line([u"#COLUMN"] + [u"C{}".format(c)
                                             for c in cols]))
        lines.append(csv_line(
            [u"#WIDTH_MM"] +
            [round(section.GetColumnWidth(c) * FT_TO_MM, 1) for c in cols]))
        for r in section_rows(section):
            lines.append(csv_line(
                [u"R{}".format(r)] +
                [cell_token(section, r, c, catalog) for c in cols]))
    path = os.path.join(folder, safe_file_name(name) + u".csv")
    with io.open(path, "w", encoding="utf-8-sig") as handle:
        handle.write(u"\n".join(lines) + u"\n")
    return path


def run_export(chosen=None):
    chosen = chosen or pick_templates("Export templates to CSV (Excel)",
                            button="Export")
    if not chosen:
        return
    folder = forms.pick_folder(title="Folder for the CSV files")
    if not folder:
        return
    catalog = ParamCatalog()
    paths = []
    transaction = DB.Transaction(doc, "Read panel schedule templates")
    transaction.Start()
    try:
        for item in chosen:
            paths.append(export_template(item.template, folder, catalog))
    finally:
        transaction.RollBack()   # reading only - nothing is changed
    output.print_md("## Exported {} template(s)".format(len(paths)))
    for path in paths:
        output.print_md(u"- `{}`".format(path))
    output.print_md(
        "Open in Excel, edit, **save as CSV (UTF-8)**, then use "
        "*Import from Excel (CSV)*. Type parameters as `{Parameter Name}`.")
    try:
        os.startfile(folder)
    except Exception:
        pass


# =============================================================================
# 2. IMPORT
# =============================================================================
def parse_export_file(path):
    with io.open(path, "r", encoding="utf-8-sig") as handle:
        rows = csv_parse(handle.read())
    result = {"template": None, "sections": {}}
    current = None
    for row in rows:
        if not row or all(not v.strip() for v in row):
            continue
        key = row[0].strip()
        if key == u"#TEMPLATE":
            result["template"] = row[1].strip() if len(row) > 1 else None
        elif key == u"#SECTION":
            current = {"columns": [], "widths": [], "rows": {}}
            result["sections"][row[1].strip()] = current
        elif current is None:
            continue
        elif key == u"#COLUMN":
            current["columns"] = [int(v.strip()[1:]) for v in row[1:]
                                  if v.strip().upper().startswith(u"C")]
        elif key == u"#WIDTH_MM":
            current["widths"] = row[1:]
        elif re.match(r"^R-?\d+$", key):
            current["rows"][int(key[1:])] = row[1:]
    return result


def import_into_template(template, parsed, catalog, changes, problems):
    data = get_data(template)
    name = element_name(template)
    for section_name, block in parsed["sections"].items():
        section_type = SECTION_BY_NAME.get(section_name)
        if section_type is None:
            problems.append(u"{}: unknown section '{}'".format(
                name, section_name))
            continue
        section = data.GetSectionData(section_type)
        cols = list(section_cols(section))
        file_cols = block["columns"] or cols
        if file_cols != cols:
            problems.append(
                u"{} / {}: file has {} columns, template has {} - only "
                u"matching columns are used".format(
                    name, section_name, len(file_cols), len(cols)))
        col_set = set(cols)
        # widths
        for index, value in enumerate(block["widths"]):
            if index >= len(file_cols) or file_cols[index] not in col_set:
                continue
            c = file_cols[index]
            try:
                new_mm = float(value.replace(u",", u"."))
            except ValueError:
                continue
            old_mm = section.GetColumnWidth(c) * FT_TO_MM
            if abs(new_mm - old_mm) > 0.05:
                try:
                    section.SetColumnWidth(c, new_mm / FT_TO_MM)
                    changes.append(u"{} / {} C{} width {:.1f} -> {:.1f} mm"
                                   .format(name, section_name, c, old_mm,
                                           new_mm))
                except Exception as error:
                    problems.append(u"{} / {} C{} width: {}".format(
                        name, section_name, c, error))
        # cells
        valid_rows = set(section_rows(section))
        for r, values in sorted(block["rows"].items()):
            if r not in valid_rows:
                problems.append(u"{} / {}: row R{} does not exist - "
                                u"skipped".format(name, section_name, r))
                continue
            for index, new in enumerate(values):
                if index >= len(file_cols) or file_cols[index] not in col_set:
                    continue
                c = file_cols[index]
                new = new.strip()
                old = cell_token(section, r, c, catalog)
                if new == old or old == MERGED or new == MERGED \
                        or new.startswith(KEEP_PREFIX) \
                        or old.startswith(KEEP_PREFIX):
                    continue
                try:
                    write_token(section, section_name, r, c, new, catalog)
                    changes.append(u"{} / {} R{} C{}: '{}' -> '{}'".format(
                        name, section_name, r, c, old, new))
                except Exception as error:
                    problems.append(u"{} / {} R{} C{} '{}': {}".format(
                        name, section_name, r, c, new, error))
    template.SetTableData(data)


def run_import():
    paths = forms.pick_file(file_ext="csv", multi_file=True,
                            title="CSV files exported by this tool")
    if not paths:
        return
    if isinstance(paths, str):
        paths = [paths]
    by_name = {}
    for item in project_templates():
        by_name.setdefault(item.name, []).append(item)

    changes, problems = [], []
    transaction = DB.Transaction(doc, "Import panel schedule templates")
    transaction.Start()
    try:
        catalog = ParamCatalog()
        catalog.harvest_templates([i.template for i in project_templates()])
        catalog.add_project_parameters()
        for path in paths:
            try:
                parsed = parse_export_file(path)
            except Exception as error:
                problems.append(u"{}: cannot read ({})".format(path, error))
                continue
            name = parsed["template"]
            targets = by_name.get(name or u"", [])
            if len(targets) != 1:
                chosen = pick_templates(
                    u"Template for '{}'".format(os.path.basename(path)),
                    multiselect=False, button="Import into this")
                if not chosen:
                    problems.append(u"{}: skipped".format(path))
                    continue
                targets = [chosen]
            import_into_template(targets[0].template, parsed, catalog,
                                 changes, problems)

        finish_changes(transaction, changes, problems, catalog,
                       "Import", "No changes found in the CSV file(s).")
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise


def finish_changes(transaction, changes, problems, catalog, label,
                   nothing_message):
    """Show the change summary, then commit or roll back the open
    transaction, and print the report."""
    if not changes:
        transaction.RollBack()
        message = nothing_message
        if problems:
            message += "\n\nProblems:\n" + "\n".join(problems[:20])
        forms.alert(message, title=TITLE)
        return False
    summary = u"{} change(s):\n".format(len(changes)) + \
        u"\n".join(changes[:25])
    if catalog.added_shared:
        summary = u"Shared parameters added to the project: {}\n\n" \
            .format(u", ".join(catalog.added_shared)) + summary
    if len(changes) > 25:
        summary += u"\n... and {} more (see output)".format(
            len(changes) - 25)
    if problems:
        summary += u"\n\n{} problem(s) - see output.".format(len(problems))
    summary += u"\n\nKeep these changes?"
    kept = bool(forms.alert(summary, title=TITLE, yes=True, no=True))
    if kept:
        transaction.Commit()
    else:
        transaction.RollBack()
    output.print_md(u"## {} {}".format(label, "done" if kept
                                       else "discarded"))
    if catalog.added_shared:
        output.print_md(u"**Shared parameters added{}:** {}".format(
            u"" if kept else u" (undone)", u", ".join(catalog.added_shared)))
    for line in changes:
        output.print_md(u"- " + line)
    if problems:
        output.print_md("### Problems")
        for line in problems:
            output.print_md(u"- " + line)
    return kept


# =============================================================================
# 3. COLUMN EDITOR (Body section)
# =============================================================================
class ColumnItem(object):
    def __init__(self, column, width_mm, parameter):
        self.column = column
        self.width_mm = width_mm
        self.parameter = parameter

    @property
    def display(self):
        return u"C{:<3}  {:>6.1f} mm   {}".format(
            self.column, self.width_mm, self.parameter or u"-")


def describe_columns(section, catalog):
    param_rows = body_parameter_rows(section)
    items = []
    for c in section_cols(section):
        counts = {}
        for r in param_rows:
            try:
                pid = section.GetCellParamId(r, c)
            except Exception:
                continue
            if is_valid_id(pid):
                name = catalog.name_of(pid)
                counts[name] = counts.get(name, 0) + 1
        parameter = max(counts, key=counts.get) if counts else u""
        if len(counts) > 1:
            parameter += u"  (+{} other)".format(len(counts) - 1)
        items.append(ColumnItem(c, section.GetColumnWidth(c) * FT_TO_MM,
                                parameter))
    return items, param_rows


ACTION_PARAM = "Set parameter"
ACTION_WIDTH = "Set width"
ACTION_INSERT_RIGHT = "Insert column to the right"
ACTION_INSERT_LEFT = "Insert column to the left"
ACTION_REMOVE = "Remove columns"
ACTION_MOVE_LEFT = "Move column left"
ACTION_MOVE_RIGHT = "Move column right"
ACTION_DONE = "Finish"


def swap_columns(section, a, b):
    for r in section_rows(section):
        if is_merged_child(section, r, a) or is_merged_child(section, r, b):
            continue
        snap_a = cell_snapshot(section, r, a)
        snap_b = cell_snapshot(section, r, b)
        if snap_a[0] == "keep" or snap_b[0] == "keep":
            continue
        write_snapshot(section, r, a, snap_b)
        write_snapshot(section, r, b, snap_a)
    width_a, width_b = section.GetColumnWidth(a), section.GetColumnWidth(b)
    section.SetColumnWidth(a, width_b)
    section.SetColumnWidth(b, width_a)


def column_action(template, catalog, log):
    """One round of the column editor. Returns False when finished."""
    data = get_data(template)
    section = data.GetSectionData(DB.SectionType.Body)
    items, param_rows = describe_columns(section, catalog)
    chosen = forms.SelectFromList.show(
        items, name_attr="display", multiselect=True,
        title=u"{} - circuit table columns (select, then pick an action)"
        .format(element_name(template)),
        button_name="Choose action", width=650, height=600)
    if not chosen:
        return False
    action = forms.CommandSwitchWindow.show(
        [ACTION_PARAM, ACTION_WIDTH, ACTION_INSERT_RIGHT, ACTION_INSERT_LEFT,
         ACTION_REMOVE, ACTION_MOVE_LEFT, ACTION_MOVE_RIGHT, ACTION_DONE],
        message=u"Columns: {}".format(
            u", ".join(u"C{}".format(i.column) for i in chosen)))
    if not action or action == ACTION_DONE:
        return False
    columns = sorted(i.column for i in chosen)
    first_col, last_col = section.FirstColumnNumber, section.LastColumnNumber

    if action == ACTION_PARAM:
        if not param_rows:
            forms.alert("No circuit rows with parameters were found in the "
                        "Body section.", title=TITLE)
            return True
        include_builtins = forms.alert(
            "List only parameters already used in templates and project "
            "parameters, or also every Revit built-in parameter (slower)?",
            title=TITLE, options=["Used + project", "Include built-in"]) \
            == "Include built-in"
        names = catalog.choices_for(section, "Body", param_rows[0],
                                    include_builtins)
        name = forms.SelectFromList.show(
            names, title="Parameter for C" + ", C".join(
                str(c) for c in columns),
            multiselect=False, button_name="Use parameter",
            width=500, height=600)
        if not name:
            return True
        for c in columns:
            for r in param_rows:
                if is_merged_child(section, r, c):
                    continue
                pid, cid = catalog.resolve(name, section, "Body", r)
                section.SetCellParamIdAndCategoryId(r, c, pid, cid)
            log.append(u"{}: C{} parameter -> {}".format(
                element_name(template), c, name))

    elif action == ACTION_WIDTH:
        value = forms.ask_for_string(
            default=u"{:.1f}".format(chosen[0].width_mm),
            prompt="Width in mm for C" + ", C".join(str(c) for c in columns),
            title=TITLE)
        if not value:
            return True
        width_mm = float(value.replace(",", "."))
        for c in columns:
            section.SetColumnWidth(c, width_mm / FT_TO_MM)
            log.append(u"{}: C{} width -> {} mm".format(
                element_name(template), c, width_mm))

    elif action in (ACTION_INSERT_RIGHT, ACTION_INSERT_LEFT):
        index = columns[-1] + 1 if action == ACTION_INSERT_RIGHT \
            else columns[0]
        if not section.CanInsertColumn(index):
            forms.alert("Revit does not allow a column there.", title=TITLE)
            return True
        section.InsertColumn(index)
        log.append(u"{}: column inserted at C{}".format(
            element_name(template), index))

    elif action == ACTION_REMOVE:
        if len(columns) >= section.NumberOfColumns:
            forms.alert("At least one column must remain.", title=TITLE)
            return True
        if not forms.alert("Remove column(s) C{}?".format(
                ", C".join(str(c) for c in columns)),
                title=TITLE, yes=True, no=True):
            return True
        for c in reversed(columns):
            if section.CanRemoveColumn(c):
                section.RemoveColumn(c)
                log.append(u"{}: C{} removed".format(
                    element_name(template), c))
            else:
                log.append(u"{}: C{} cannot be removed".format(
                    element_name(template), c))

    elif action in (ACTION_MOVE_LEFT, ACTION_MOVE_RIGHT):
        if len(columns) != 1:
            forms.alert("Select exactly one column to move.", title=TITLE)
            return True
        c = columns[0]
        other = c - 1 if action == ACTION_MOVE_LEFT else c + 1
        if other < first_col or other > last_col:
            return True
        swap_columns(section, c, other)
        log.append(u"{}: C{} moved to C{}".format(
            element_name(template), c, other))

    template.SetTableData(data)
    return True


def run_column_editor(item=None):
    item = item or pick_templates("Template whose circuit table columns to edit",
                          multiselect=False, button="Edit columns")
    if not item:
        return
    log = []
    group = DB.TransactionGroup(doc, "Panel template column editor")
    group.Start()
    try:
        catalog = None
        while True:
            transaction = DB.Transaction(doc, "Edit panel template columns")
            transaction.Start()
            try:
                if catalog is None:
                    catalog = ParamCatalog()
                    catalog.harvest_templates(
                        [i.template for i in project_templates()])
                    catalog.add_project_parameters()
                carry_on = column_action(item.template, catalog, log)
                transaction.Commit()
            except Exception as error:
                if transaction.GetStatus() == DB.TransactionStatus.Started:
                    transaction.RollBack()
                forms.alert(u"That change failed and was undone:\n{}"
                            .format(error), title=TITLE, warn_icon=True)
                carry_on = True
            if not carry_on:
                break
        if log and forms.alert(
                u"{} change(s) made:\n{}\n\nKeep them?".format(
                    len(log), u"\n".join(log[-25:])),
                title=TITLE, yes=True, no=True):
            group.Assimilate()
            output.print_md("## Column editor - changes kept")
            for line in log:
                output.print_md(u"- " + line)
        else:
            group.RollBack()
    except Exception:
        if group.GetStatus() == DB.TransactionStatus.Started:
            group.RollBack()
        raise


# =============================================================================
# 4. COPY LAYOUT TO MANY
# =============================================================================
def run_copy_layout(targets_hint=None):
    """targets_hint: templates pre-selected in the Panel Tools window -
    they are offered first as targets (same type as the source only)."""
    sources = []
    for open_doc in revit.docs:
        if open_doc.IsFamilyDocument or open_doc.IsLinked:
            continue
        sources.extend(project_templates(open_doc))
    source = pick_templates("SOURCE template (from any open project)",
                            multiselect=False, items=sources,
                            button="Use as source")
    if not source:
        return
    targets = [i for i in project_templates()
               if i.template.Id != source.template.Id or source.doc is not doc]
    targets = [i for i in targets
               if i.template.GetPanelScheduleType()
               == source.template.GetPanelScheduleType()]
    if not targets:
        forms.alert(u"No other {} templates in this project.".format(
            source.type_label), title=TITLE)
        return
    hint_ids = set(element_id_value(t.template.Id)
                   for t in (targets_hint or []))
    chosen = [t for t in targets
              if element_id_value(t.template.Id) in hint_ids] or \
        pick_templates(
            u"Copy layout of '{}' onto (same type only)".format(source.name),
            items=targets, button="Copy layout")
    if not chosen:
        return
    if not forms.alert(
            u"Replace the complete layout (sections, columns, parameters, "
            u"widths, formatting, options) of {} template(s) with "
            u"'{}'?\nTemplate names are kept. Panel schedules using them "
            u"will update.".format(len(chosen), source.name),
            title=TITLE, yes=True, no=True):
        return
    done, failed = [], []
    transaction = DB.Transaction(doc, "Copy panel template layout")
    transaction.Start()
    try:
        for item in chosen:
            sub = DB.SubTransaction(doc)
            sub.Start()
            try:
                name = item.name
                item.template.CopyFrom(source.doc, source.template)
                if element_name(item.template) != name:
                    item.template.Name = name
                sub.Commit()
                done.append(name)
            except Exception as error:
                if sub.GetStatus() == DB.TransactionStatus.Started:
                    sub.RollBack()
                failed.append(u"{}: {}".format(item.name, error))
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    output.print_md(u"## Layout of '{}' copied to {} template(s)".format(
        source.name, len(done)))
    for name in done:
        output.print_md(u"- " + name)
    if failed:
        output.print_md("### Failed")
        for line in failed:
            output.print_md(u"- " + line)


# =============================================================================
# 5. BULK FORMATTING
# =============================================================================
KEEP = "(keep)"
NO_LINE = "(no line)"

SIDES_ALL = "Every cell - all four sides"
SIDES_OUTLINE = "Outline of the area only"
SIDES_INSIDE = "Inside lines only (between cells)"
SIDES_H = "Every cell - top + bottom (horizontal lines)"
SIDES_V = "Every cell - left + right (vertical lines)"
SIDES_TOP = "Every cell - top"
SIDES_BOTTOM = "Every cell - bottom"
SIDES_LEFT = "Every cell - left"
SIDES_RIGHT = "Every cell - right"
SIDE_CHOICES = [SIDES_ALL, SIDES_OUTLINE, SIDES_INSIDE, SIDES_H, SIDES_V,
                SIDES_TOP, SIDES_BOTTOM, SIDES_LEFT, SIDES_RIGHT]
FIXED_SIDES = {
    SIDES_ALL: ("top", "bottom", "left", "right"),
    SIDES_H: ("top", "bottom"),
    SIDES_V: ("left", "right"),
    SIDES_TOP: ("top",),
    SIDES_BOTTOM: ("bottom",),
    SIDES_LEFT: ("left",),
    SIDES_RIGHT: ("right",),
}
BORDER_PROPS = {   # side -> (TableCellStyle property, override option)
    "top": ("BorderTopLineStyle", "BorderTopLineStyle"),
    "bottom": ("BorderBottomLineStyle", "BorderBottomLineStyle"),
    "left": ("BorderLeftLineStyle", "BorderLeftLineStyle"),
    "right": ("BorderRightLineStyle", "BorderRightLineStyle"),
}


def line_styles():
    """Line style name -> GraphicsStyle id (the project's Lines
    subcategories, the same list as Manage > Additional Settings > Line
    Styles). Cell borders take GraphicsStyle element ids."""
    result = {}
    lines = DB.Category.GetCategory(doc, DB.BuiltInCategory.OST_Lines)
    for sub in lines.SubCategories:
        try:
            style = sub.GetGraphicsStyle(DB.GraphicsStyleType.Projection)
            if style is not None:
                result[sub.Name] = style.Id
        except Exception:
            pass
    return result


def border_sides(section, r, c, mode, area_rows, area_cols):
    """Which sides of cell (r, c) get the border line for this mode.
    The area is all rows of the section x the chosen columns; a merged cell
    counts with its full extent."""
    if mode in FIXED_SIDES:
        return FIXED_SIDES[mode]
    try:
        merged = section.GetMergedCell(r, c)
        bottom, right = merged.Bottom, merged.Right
    except Exception:
        bottom, right = r, c
    on_edge = {
        "top": r == area_rows[0],
        "bottom": bottom >= area_rows[-1],
        "left": (c - 1) not in area_cols,
        "right": (right + 1) not in area_cols,
    }
    if mode == SIDES_OUTLINE:
        return tuple(side for side, edge in on_edge.items() if edge)
    return tuple(side for side, edge in on_edge.items() if not edge)


def current_style_hint(template):
    """Font name / size of the first Body cell, shown as a hint."""
    transaction = DB.Transaction(doc, "Read template style")
    transaction.Start()
    try:
        section = get_data(template).GetSectionData(DB.SectionType.Body)
        style = section.GetTableCellStyle(section.FirstRowNumber,
                                          section.FirstColumnNumber)
        return style.FontName, style.TextSize
    except Exception:
        return u"?", u"?"
    finally:
        transaction.RollBack()


def ask_formatting(font_hint, size_hint, style_names):
    from pyrevit.forms import FlexForm, Label, ComboBox, TextBox, CheckBox, \
        Button, Separator
    on_off = [KEEP, "On", "Off"]
    components = [
        Label("Sections:"),
        CheckBox("sec_Header", "Header"),
        CheckBox("sec_Body", "Body (circuit table)", default=True),
        CheckBox("sec_Summary", "Summary"),
        CheckBox("sec_Footer", "Footer"),
        Label("Cells:"),
        ComboBox("cells", ["All cells", "Parameter cells only",
                           "Text cells only"], default="All cells"),
        Label("Columns (e.g. 1-3, 7; blank = all):"),
        TextBox("columns", Text=""),
        Separator(),
        Label(u"Font name (blank = keep; now: {}):".format(font_hint)),
        TextBox("font", Text=""),
        Label(u"Text size (blank = keep; same units as now: {}):".format(
            size_hint)),
        TextBox("size", Text=""),
        Label("Bold:"), ComboBox("bold", on_off, default=KEEP),
        Label("Italic:"), ComboBox("italic", on_off, default=KEEP),
        Label("Underline:"), ComboBox("underline", on_off, default=KEEP),
        Label("Horizontal alignment:"),
        ComboBox("halign", [KEEP, "Left", "Center", "Right"], default=KEEP),
        Label("Vertical alignment:"),
        ComboBox("valign", [KEEP, "Top", "Middle", "Bottom"], default=KEEP),
        Label("Text colour (#RRGGBB or R,G,B; blank = keep):"),
        TextBox("text_color", Text=""),
        Label("Background colour (#RRGGBB or R,G,B; blank = keep):"),
        TextBox("back_color", Text=""),
        Separator(),
        Label("Cell border line style:"),
        ComboBox("border", [KEEP, NO_LINE] + style_names, default=KEEP),
        Label("Border on:"),
        ComboBox("border_sides", SIDE_CHOICES, default=SIDES_ALL),
        Label("Border around the whole schedule (instances / sheets):"),
        ComboBox("border_schedule", [KEEP] + style_names, default=KEEP),
        Label("Border around each section (instances / sheets):"),
        ComboBox("border_sections", [KEEP] + style_names, default=KEEP),
        Separator(),
        Button("Apply"),
    ]
    form = FlexForm(TITLE + " - bulk formatting", components)
    form.show()
    return form.values


def apply_style(section, r, c, settings, sides=()):
    if is_merged_child(section, r, c):
        return False
    try:
        if not section.AllowOverrideCellStyle(r, c):
            return False
    except Exception:
        pass
    style = section.GetTableCellStyle(r, c)
    options = style.GetCellStyleOverrideOptions()
    if settings["font"]:
        style.FontName = settings["font"]
        options.Font = True
    if settings["size"] is not None:
        style.TextSize = settings["size"]
        options.FontSize = True
    for key, attr, option in (("bold", "IsFontBold", "Bold"),
                              ("italic", "IsFontItalic", "Italics"),
                              ("underline", "IsFontUnderline", "Underline")):
        if settings[key] is not None:
            setattr(style, attr, settings[key])
            setattr(options, option, True)
    if settings["halign"] is not None:
        style.FontHorizontalAlignment = settings["halign"]
        options.HorizontalAlignment = True
    if settings["valign"] is not None:
        style.FontVerticalAlignment = settings["valign"]
        options.VerticalAlignment = True
    if settings["text_color"] is not None:
        style.TextColor = settings["text_color"]
        options.FontColor = True
    if settings["back_color"] is not None:
        style.BackgroundColor = settings["back_color"]
        options.BackgroundColor = True
    if settings["border"] is not None:
        for side in sides:
            prop, option = BORDER_PROPS[side]
            setattr(style, prop, settings["border"])
            setattr(options, option, True)
    style.SetCellStyleOverrideOptions(options)
    section.SetCellStyle(r, c, style)
    return True


def run_bulk_formatting(chosen=None):
    chosen = chosen or pick_templates("Templates to format", button="Next")
    if not chosen:
        return
    font_hint, size_hint = current_style_hint(chosen[0].template)
    styles = line_styles()
    values = ask_formatting(font_hint, size_hint,
                            sorted(styles, key=lambda n: n.lower()))
    if not values:
        return

    def on_off(value):
        return None if value == KEEP else (value == "On")

    try:
        settings = {
            "font": (values.get("font") or u"").strip(),
            "size": float(values["size"].replace(",", "."))
            if (values.get("size") or u"").strip() else None,
            "bold": on_off(values.get("bold")),
            "italic": on_off(values.get("italic")),
            "underline": on_off(values.get("underline")),
            "halign": None if values.get("halign") in (None, KEEP) else
            getattr(DB.HorizontalAlignmentStyle, values["halign"]),
            "valign": None if values.get("valign") in (None, KEEP) else
            getattr(DB.VerticalAlignmentStyle, values["valign"]),
            "text_color": parse_hex_color(values.get("text_color")),
            "back_color": parse_hex_color(values.get("back_color")),
        }
        border = values.get("border") or KEEP
        settings["border"] = None if border == KEEP else (
            DB.ElementId.InvalidElementId if border == NO_LINE
            else styles[border])
        schedule_border = values.get("border_schedule") or KEEP
        sections_border = values.get("border_sections") or KEEP
        schedule_border = None if schedule_border == KEEP \
            else styles[schedule_border]
        sections_border = None if sections_border == KEEP \
            else styles[sections_border]
    except Exception as error:
        forms.alert(u"Invalid value: {}".format(error), title=TITLE)
        return
    border_mode = values.get("border_sides") or SIDES_ALL
    cell_changes = any(v not in (None, u"") for v in settings.values())
    if not cell_changes and schedule_border is None \
            and sections_border is None:
        forms.alert("Nothing to change - every option is '(keep)'.",
                    title=TITLE)
        return
    section_names = [name for name, _ in SECTIONS
                     if values.get("sec_" + name)]
    if not section_names:
        forms.alert("Tick at least one section.", title=TITLE)
        return
    cells_mode = values.get("cells", "All cells")

    count, failed = 0, []
    transaction = DB.Transaction(doc, "Bulk format panel templates")
    transaction.Start()
    try:
        for item in chosen:
            data = get_data(item.template)
            try:
                if schedule_border is not None:
                    data.SetBorderAroundSchedule(schedule_border)
                if sections_border is not None:
                    data.SetBorderAroundSections(sections_border)
            except Exception as error:
                failed.append(u"{}: schedule / section border: {}".format(
                    item.name, error))
            for section_name in section_names if cell_changes else []:
                section = data.GetSectionData(SECTION_BY_NAME[section_name])
                if section is None or section.NumberOfRows == 0:
                    continue
                columns = parse_column_list(values.get("columns"),
                                            section_cols(section))
                area_rows = list(section_rows(section))
                area_cols = set(columns)
                for r in area_rows:
                    for c in columns:
                        try:
                            cell_type = section.GetCellType(r, c)
                            if cells_mode == "Parameter cells only" and \
                                    cell_type not in (CELL_PARAM,
                                                      CELL_INHERITED):
                                continue
                            if cells_mode == "Text cells only" and \
                                    cell_type != CELL_TEXT:
                                continue
                            sides = border_sides(section, r, c, border_mode,
                                                 area_rows, area_cols) \
                                if settings["border"] is not None else ()
                            if apply_style(section, r, c, settings, sides):
                                count += 1
                        except Exception as error:
                            failed.append(u"{} / {} R{} C{}: {}".format(
                                item.name, section_name, r, c, error))
            item.template.SetTableData(data)
        transaction.Commit()
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise
    output.print_md(u"## Formatted {} cell(s) in {} template(s)".format(
        count, len(chosen)))
    if failed:
        output.print_md(u"### {} cell(s) could not be formatted".format(
            len(failed)))
        for line in failed[:200]:
            output.print_md(u"- " + line)


# =============================================================================
# 6. EDIT IN GRID (inside Revit, no export)
# =============================================================================
GRID_XAML = """
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Panel Schedule Template - Grid Editor"
        Width="1300" Height="800" WindowStartupLocation="CenterScreen"
        ShowInTaskbar="False" ResizeMode="CanResizeWithGrip">
  <DockPanel Margin="8">
    <DockPanel DockPanel.Dock="Top" Margin="0,0,0,6">
      <TextBlock Text="Section:" VerticalAlignment="Center" Margin="0,0,6,0"/>
      <ComboBox x:Name="section_box" Width="200"
                SelectionChanged="section_changed"/>
      <TextBlock x:Name="info_text" VerticalAlignment="Center"
                 Margin="12,0,0,0" TextWrapping="Wrap"
                 Text="Double-click a cell to type. {Name} = parameter,  [[{A} x {B}]] = combined,  &lt;calc:Name&gt; = formula. First row = column widths in mm."/>
    </DockPanel>
    <StackPanel DockPanel.Dock="Bottom" Orientation="Horizontal"
                HorizontalAlignment="Right" Margin="0,8,0,0">
      <Button Content="Apply to template" Width="150" Height="30"
              Margin="0,0,8,0" Click="apply_click" IsDefault="False"/>
      <Button Content="Cancel" Width="100" Height="30"
              Click="cancel_click" IsCancel="True"/>
    </StackPanel>
    <DockPanel DockPanel.Dock="Right" Width="290" Margin="8,0,0,0">
      <TextBlock DockPanel.Dock="Top" Text="Parameters (search):"
                 Margin="0,0,0,4"/>
      <TextBox DockPanel.Dock="Top" x:Name="search_box"
               TextChanged="search_changed" Margin="0,0,0,4"/>
      <CheckBox DockPanel.Dock="Top" x:Name="usable_check"
                Content="Only parameters usable in this section"
                IsChecked="True" Click="search_changed" Margin="0,0,0,4"/>
      <CheckBox DockPanel.Dock="Top" x:Name="builtin_check"
                Content="Include all Revit built-in parameters"
                Click="search_changed" Margin="0,0,0,4"/>
      <StackPanel DockPanel.Dock="Bottom" Margin="0,6,0,0">
        <Button Content="Put parameter in selected cells" Height="28"
                Margin="0,0,0,4" Click="put_param_click"/>
        <Button Content="Add parameter to combined cell" Height="28"
                Margin="0,0,0,4" Click="add_combined_click"/>
        <Button Content="Put formula in selected cells" Height="28"
                Margin="0,0,0,4" Click="put_calc_click"/>
        <Button Content="Clear selected cells" Height="28"
                Click="clear_click"/>
      </StackPanel>
      <ListBox x:Name="param_list" MouseDoubleClick="put_param_click"/>
    </DockPanel>
    <DataGrid x:Name="grid" AutoGenerateColumns="True"
              CanUserAddRows="False" CanUserDeleteRows="False"
              CanUserSortColumns="False" CanUserReorderColumns="False"
              SelectionUnit="Cell" SelectionMode="Extended"
              FrozenColumnCount="1" HeadersVisibility="Column"
              GridLinesVisibility="All" RowHeight="24"
              EnableRowVirtualization="True"
              AutoGeneratingColumn="auto_column"/>
  </DockPanel>
</Window>
"""

WIDTH_ROW = u"Width mm"


def cell_text(value):
    """DataTable value -> text (DBNull / None -> '')."""
    if value is None or value is System.DBNull.Value:
        return u""
    return u"{}".format(value)


def read_grid(template, catalog):
    """Template -> {section: {"columns", "widths", "rows"}} in the same
    shape parse_export_file() returns, so import_into_template() can apply
    the edited grid."""
    data = get_data(template)
    sections = {}
    for section_name, section_type in SECTIONS:
        section = data.GetSectionData(section_type)
        if section is None or section.NumberOfRows == 0:
            continue
        cols = list(section_cols(section))
        sections[section_name] = {
            "columns": cols,
            "widths": [u"{:.1f}".format(section.GetColumnWidth(c) * FT_TO_MM)
                       for c in cols],
            "rows": dict((r, [cell_token(section, r, c, catalog)
                              for c in cols])
                         for r in section_rows(section)),
            "styles": dict((r, [cell_look(section, r, c) for c in cols])
                           for r in section_rows(section)),
        }
    return sections


def _rgb(color):
    try:
        if color is not None and color.IsValid:
            return (color.Red, color.Green, color.Blue)
    except Exception:
        pass
    return None


def cell_look(section, r, c):
    """(background rgb, text rgb, bold, italic) of a cell, as Revit draws
    it. A merged child takes the look of the merged cell's top-left."""
    try:
        merged = section.GetMergedCell(r, c)
        style = section.GetTableCellStyle(merged.Top, merged.Left)
        return (_rgb(style.BackgroundColor), _rgb(style.TextColor),
                bool(style.IsFontBold), bool(style.IsFontItalic))
    except Exception:
        return (None, None, False, False)


# Hidden DataTable columns that carry each cell's look; the visible cell
# binds its Background / Foreground / FontWeight / FontStyle to them.
LOOK_SUFFIXES = ("__bg", "__fg", "__fw", "__fs")


def _brush(rgb, default):
    from System.Windows.Media import Color, SolidColorBrush
    if rgb is None:
        return default
    brush = SolidColorBrush(Color.FromRgb(rgb[0], rgb[1], rgb[2]))
    brush.Freeze()
    return brush


class GridEditor(forms.WPFWindow):
    def __init__(self, template_name, sections, catalog, usable=None):
        forms.WPFWindow.__init__(self, GRID_XAML, literal_string=True)
        from System.Data import DataTable
        self._usable = usable          # (section, builtins) -> names
        self._usable_cache = {}
        from System.Windows import FontStyles, FontWeights
        from System.Windows.Media import Brushes
        self.Title = u"Grid Editor - " + template_name
        self.sections = sections
        self.catalog = catalog
        self.applied = False
        self.tables = {}
        self.widths = {}      # column name -> width in mm (current section)
        object_type = System.Type.GetType("System.Object")
        grey = _brush((235, 235, 235), Brushes.LightGray)
        merged_fg = _brush((150, 150, 150), Brushes.Gray)
        for section_name, block in sections.items():
            table = DataTable(section_name)
            table.Columns.Add("Row")
            for c in block["columns"]:
                table.Columns.Add(u"C{}".format(c))
                for suffix in LOOK_SUFFIXES:
                    table.Columns.Add(u"C{}{}".format(c, suffix), object_type)
            # width row: plain grey
            values = [WIDTH_ROW]
            for width in block["widths"]:
                values += [width, grey, Brushes.Black, FontWeights.Normal,
                           FontStyles.Italic]
            table.Rows.Add(System.Array[System.Object](values))
            for r in sorted(block["rows"]):
                looks = block.get("styles", {}).get(r) or \
                    [(None, None, False, False)] * len(block["rows"][r])
                values = [u"R{}".format(r)]
                for token, look in zip(block["rows"][r], looks):
                    background, text, bold, italic = look
                    foreground = merged_fg if token == MERGED \
                        else _brush(text, Brushes.Black)
                    values += [
                        token,
                        _brush(background, Brushes.White),
                        foreground,
                        FontWeights.Bold if bold else FontWeights.Normal,
                        FontStyles.Italic if (italic or token == MERGED)
                        else FontStyles.Normal,
                    ]
                table.Rows.Add(System.Array[System.Object](values))
            table.Columns["Row"].ReadOnly = True
            self.tables[section_name] = table
        names = [n for n, _ in SECTIONS if n in self.tables]
        self.section_box.ItemsSource = names
        self.section_box.SelectedItem = "Body" if "Body" in names \
            else names[0]
        self._base_names = sorted(
            set(e["name"] for lst in catalog.entries.values() for e in lst) |
            set(catalog.shared_file_names()), key=lambda n: n.lower())
        self._calc_names = sorted(
            set(c.GetName() for c in catalog.calcs.values()),
            key=lambda n: n.lower())
        self.search_changed(None, None)

    # ---- helpers -----------------------------------------------------------
    def _commit(self):
        try:
            self.grid.CommitEdit()
            self.grid.CommitEdit()
        except Exception:
            pass

    def _selected_cells(self):
        """(DataRowView, column name) of every selected cell, skipping the
        Row column and the width row."""
        cells = []
        for info in self.grid.SelectedCells:
            column = info.Column
            row = info.Item
            if column is None or row is None:
                continue
            name = u"{}".format(column.Header)
            if name == u"Row" or cell_text(row["Row"]) == WIDTH_ROW:
                continue
            cells.append((row, name))
        return cells

    def _set_selected(self, func):
        self._commit()
        cells = self._selected_cells()
        if not cells:
            forms.alert("Select one or more cells in the grid first.",
                        title=TITLE)
            return
        for row, name in cells:
            row[name] = func(cell_text(row[name]))
        self.grid.Items.Refresh()

    def _picked_param(self):
        name = self.param_list.SelectedItem
        if not name:
            forms.alert("Pick a parameter in the list first.", title=TITLE)
        return name

    # ---- events ------------------------------------------------------------
    def section_changed(self, sender, args):
        self._commit()
        name = self.section_box.SelectedItem
        if name in self.tables:
            block = self.sections[name]
            self.widths = {}
            for c, width in zip(block["columns"], block["widths"]):
                try:
                    self.widths[u"C{}".format(c)] = float(width)
                except ValueError:
                    pass
            self.grid.ItemsSource = None
            self.grid.ItemsSource = self.tables[name].DefaultView
            if hasattr(self, "_base_names"):
                self.search_changed(None, None)

    def auto_column(self, sender, args):
        """Hide the look columns and give every C column a cell style
        bound to its look columns, plus a width like Revit's."""
        from System.Windows import Setter, SystemColors, Trigger
        from System.Windows import Style as WpfStyle
        from System.Windows.Controls import DataGridCell, DataGridLength
        from System.Windows.Data import Binding
        name = u"{}".format(args.PropertyName)
        if any(name.endswith(suffix) for suffix in LOOK_SUFFIXES):
            args.Cancel = True
            return
        if name == u"Row":
            args.Column.Width = DataGridLength(70)
            return
        style = WpfStyle(DataGridCell)
        for prop, suffix in ((DataGridCell.BackgroundProperty, "__bg"),
                             (DataGridCell.ForegroundProperty, "__fg"),
                             (DataGridCell.FontWeightProperty, "__fw"),
                             (DataGridCell.FontStyleProperty, "__fs")):
            style.Setters.Add(Setter(prop, Binding(u"[{}{}]".format(
                name, suffix))))
        selected = Trigger()
        selected.Property = DataGridCell.IsSelectedProperty
        selected.Value = True
        selected.Setters.Add(Setter(DataGridCell.BackgroundProperty,
                                    SystemColors.HighlightBrush))
        selected.Setters.Add(Setter(DataGridCell.ForegroundProperty,
                                    SystemColors.HighlightTextBrush))
        style.Triggers.Add(selected)
        args.Column.CellStyle = style
        width_mm = self.widths.get(name)
        if width_mm:
            # about 4 px per mm, kept readable
            args.Column.Width = DataGridLength(
                max(55.0, min(320.0, width_mm * 4.0)))

    def search_changed(self, sender, args):
        builtins = bool(self.builtin_check.IsChecked)
        section_name = self.section_box.SelectedItem
        if self.usable_check.IsChecked and self._usable and section_name:
            key = (section_name, builtins)
            if key not in self._usable_cache:
                usable = set(self._usable(section_name, builtins))
                # shared-file parameters not in the project yet are added
                # to the right category on Apply, so keep them listed
                in_project = set(e["name"] for lst in
                                 self.catalog.entries.values() for e in lst)
                usable |= set(n for n in self._base_names
                              if n not in in_project)
                self._usable_cache[key] = sorted(usable,
                                                 key=lambda n: n.lower())
            names = self._usable_cache[key]
        elif builtins:
            self.catalog.add_builtin_parameters()
            names = sorted(set(self._base_names) | set(
                e["name"] for lst in self.catalog.entries.values()
                for e in lst), key=lambda n: n.lower())
        else:
            names = self._base_names
        text = (self.search_box.Text or u"").strip().lower()
        if text:
            names = [n for n in names if text in n.lower()]
        self.param_list.ItemsSource = names

    def put_param_click(self, sender, args):
        name = self._picked_param()
        if name:
            self._set_selected(lambda old: u"{" + name + u"}")

    def add_combined_click(self, sender, args):
        name = self._picked_param()
        if not name:
            return

        def combine(old):
            inner = old
            match = COMBINED_RE.match(old)
            if match:
                inner = match.group(1)
            elif PARAM_RE.match(old):
                inner = old
            elif old:
                inner = old          # existing text becomes a prefix
            separator = u" " if inner else u""
            return u"[[" + inner + separator + u"{" + name + u"}]]"
        self._set_selected(combine)

    def put_calc_click(self, sender, args):
        if not self._calc_names:
            forms.alert("No calculated values (formulas) exist in any "
                        "template yet. Create one once in Revit's template "
                        "editor, then it can be placed from here.",
                        title=TITLE)
            return
        name = forms.SelectFromList.show(
            self._calc_names, title="Formula (calculated value)",
            multiselect=False, button_name="Use formula")
        if name:
            self._set_selected(lambda old: CALC_PREFIX + name + u">")

    def clear_click(self, sender, args):
        self._set_selected(lambda old: old if old == MERGED else u"")

    def apply_click(self, sender, args):
        self._commit()
        for section_name, table in self.tables.items():
            block = self.sections[section_name]
            rows = {}
            for data_row in table.Rows:
                values = [cell_text(data_row[u"C{}".format(c)])
                          for c in block["columns"]]
                key = cell_text(data_row["Row"])
                if key == WIDTH_ROW:
                    block["widths"] = values
                else:
                    rows[int(key[1:])] = values
            block["rows"] = rows
        self.applied = True
        self.Close()

    def cancel_click(self, sender, args):
        self.Close()


def run_grid_editor(item=None):
    item = item or pick_templates("Template to edit in the grid", multiselect=False,
                          button="Open grid")
    if not item:
        return
    transaction = DB.Transaction(doc, "Edit panel schedule template (grid)")
    transaction.Start()
    try:
        catalog = ParamCatalog()
        catalog.harvest_templates([i.template for i in project_templates()])
        catalog.add_project_parameters()
        sections = read_grid(item.template, catalog)
        data = get_data(item.template)

        def usable(section_name, builtins):
            section = data.GetSectionData(SECTION_BY_NAME[section_name])
            return catalog.choices_for(section, section_name,
                                       sample_row(section, section_name),
                                       builtins)

        editor = GridEditor(item.name, sections, catalog, usable)
        editor.ShowDialog()
        if not editor.applied:
            transaction.RollBack()
            return
        changes, problems = [], []
        import_into_template(item.template,
                             {"template": item.name, "sections": sections},
                             catalog, changes, problems)
        finish_changes(transaction, changes, problems, catalog,
                       "Grid editor", "No cells were changed.")
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise


# =============================================================================
# 7. LIST AVAILABLE PARAMETERS
# =============================================================================
def run_list_parameters(item=None):
    item = item or pick_templates("Template to check (parameters depend on its type)",
                          multiselect=False, button="List parameters")
    if not item:
        return
    answer = forms.alert(
        "Which parameters should be checked?", title=TITLE,
        options=["Project + shared (fast)",
                 "Also every Revit built-in parameter (slower)"])
    if not answer:
        return
    include_builtins = answer.startswith("Also")
    rows_out = []
    transaction = DB.Transaction(doc, "Read panel template parameters")
    transaction.Start()
    try:
        catalog = ParamCatalog()
        catalog.harvest_templates([i.template for i in project_templates()])
        catalog.add_project_parameters()
        data = get_data(item.template)
        for section_name, section_type in SECTIONS:
            section = data.GetSectionData(section_type)
            if section is None or section.NumberOfRows == 0:
                continue
            found = catalog.usable_entries(
                section, section_name, sample_row(section, section_name),
                include_builtins)
            for entry, cid in found:
                category = doc.GetElement(cid) if is_valid_id(cid) else None
                try:
                    category_name = DB.Category.GetCategory(doc, cid).Name
                except Exception:
                    category_name = element_name(category) if category \
                        else u""
                rows_out.append([section_name, entry["name"],
                                 catalog.kind_of(entry), category_name,
                                 u"yes" if entry["used"] else u""])
    finally:
        transaction.RollBack()      # reading only

    shared_missing = [n for n in catalog.shared_file_names()
                      if n.lower() not in catalog.entries]
    output.print_md(u"## Parameters usable in '{}' ({})".format(
        item.name, item.type_label))
    output.print_md(
        "Checked by Revit itself. **Body** = circuit table (circuit "
        "parameters), **Header / Footer** = panel parameters, **Summary** = "
        "load summary. *Used* = already in a template.")
    for section_name, _ in SECTIONS:
        section_rows_out = [r[1:] for r in rows_out if r[0] == section_name]
        if not section_rows_out:
            continue
        output.print_md(u"### {} ({})".format(section_name,
                                              len(section_rows_out)))
        output.print_table(section_rows_out,
                           columns=["Parameter", "Kind", "Category", "Used"])
    if shared_missing:
        output.print_md(
            u"### In the shared parameter file but not in this project ({})"
            .format(len(shared_missing)))
        output.print_md(
            "These can still be typed as {Name}: Import / Grid editor offer "
            "to add them (Electrical Circuits for the Body, Electrical "
            "Equipment for other sections).")
        output.print_md(u", ".join(sorted(shared_missing,
                                          key=lambda n: n.lower())))
    if rows_out and forms.alert("Save this list as a CSV for Excel?",
                                title=TITLE, yes=True, no=True):
        path = forms.save_file(file_ext="csv",
                               default_name=safe_file_name(
                                   item.name + u" - parameters"))
        if path:
            lines = [csv_line(["Section", "Parameter", "Kind", "Category",
                               "Used in a template"])]
            lines += [csv_line(r) for r in rows_out]
            with io.open(path, "w", encoding="utf-8-sig") as handle:
                handle.write(u"\n".join(lines) + u"\n")
            output.print_md(u"Saved: `{}`".format(path))


# =============================================================================
# Menu (used by the stand-alone Template Editor button)
# =============================================================================
TOOLS = [
    ("1. Export to Excel (CSV)", run_export),
    ("2. Import from Excel (CSV)", run_import),
    ("3. Column editor (circuit table)", run_column_editor),
    ("4. Copy layout to many templates", run_copy_layout),
    ("5. Bulk formatting", run_bulk_formatting),
    ("6. Edit in grid (inside Revit, no export)", run_grid_editor),
    ("7. List available parameters", run_list_parameters),
]


def show_menu():
    bind()
    if doc.IsFamilyDocument:
        forms.alert("Panel schedule templates exist only in project "
                    "documents.", title=TITLE)
        return
    choice = forms.CommandSwitchWindow.show(
        [name for name, _ in TOOLS], message="Panel schedule templates:")
    if choice:
        dict(TOOLS)[choice]()

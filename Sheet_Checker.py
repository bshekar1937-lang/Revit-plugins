# -*- coding: utf-8 -*-
__title__ = "Sheet Checker"
__doc__ = (
    "Check sheet and title block details in the model against an Excel "
    "drawing list: sheet name, revision, dates, drawn / checked by and any "
    "other column. Optional rules check text notes, revisions, views and "
    "title block parameters on each sheet. Results open in the output "
    "window with clickable sheet links and are saved as a CSV report. "
    "Mismatched values can be updated from the Excel list on request."
)

# =============================================================================
# SHEET CHECKER  -  sheets / title blocks vs. Excel drawing list
# -----------------------------------------------------------------------------
# What it does
#   1. You pick the Excel drawing list (.xlsx or .csv). The header row and the
#      Sheet Number column are found automatically. No Excel install needed:
#      the .xlsx file is read directly.
#   2. Every other column is matched to a Revit parameter, looked up in this
#      order:
#         built-in sheet parameter (Sheet Name, Current Revision, Drawn By...)
#         -> sheet parameter with the same name
#         -> title block parameter with the same name
#         -> Project Information parameter with the same name
#      You see the matches and choose which columns to check.
#   3. Each sheet in the list is compared with the model. Text is compared
#      ignoring upper/lower case and extra spaces; dates match in any common
#      format (05/11/2026 = 05-Nov-2026 = 2026-11-05); 1 = 1.0.
#   4. OPTIONAL RULES: a tab called "Revit Rules" in the same Excel file
#      checks specific things on each sheet:
#         Rule | Sheets | Look In | Region | Check | Value
#      Look In : Sheet text       - text notes placed on the sheet
#                Title block      - every sheet + title block parameter value
#                Parameter: <name>- one parameter (sheet, title block or
#                                   project information)
#                Revisions        - revisions on the sheet (revision schedule)
#                Views            - views, legends and schedules on the sheet
#      Region  : only for Sheet text - left,top,right,bottom as fractions of
#                the title block (0,0 = top-left, 1,1 = bottom-right).
#                Blank = whole sheet.
#      Check   : CONTAINS, NOT CONTAINS, EQUALS, LIST COLUMN, REGEX, NOT EMPTY
#      Sheets  : ALL, or sheet numbers / wildcards: E-1*, E-201
#   5. Results: summary + issue table in the pyRevit output window (click a
#      sheet number to open it) and a CSV report next to the Excel file.
#   6. OPTIONAL FIX: mismatched values held in editable text parameters can
#      be updated to the Excel value. You are asked first; one transaction,
#      one Undo. Sheet numbers and read-only values (e.g. Current Revision,
#      which comes from the Revision elements) are never changed.
#
# READ-ONLY unless you answer Yes to the update question at the end.
#
# Revit versions: 2023, 2024, 2025, 2026, 2027 (pyRevit, IronPython engine).
#   - Element ids are read through element_id_value(): ElementId.IntegerValue
#     was removed in Revit 2026 (ElementId.Value exists from 2024).
# =============================================================================

import datetime
import fnmatch
import io
import os
import re
import zipfile

try:
    text_type = unicode          # IronPython 2.7
except NameError:                # CPython 3
    text_type = str

TITLE = "Sheet Checker"
RULES_TAB = "Revit Rules"
CHECK_TYPES = ("CONTAINS", "NOT CONTAINS", "EQUALS", "LIST COLUMN", "REGEX",
               "NOT EMPTY")

# Excel header (normalised) -> built-in sheet parameter name
BUILTIN_ALIASES = [
    ("SHEET_NAME", ["sheet name", "sheet title", "drawing title", "drawing name",
                    "title", "name"]),
    ("SHEET_CURRENT_REVISION", ["current revision", "revision", "rev",
                                "current rev", "rev no", "revision no"]),
    ("SHEET_CURRENT_REVISION_DATE", ["current revision date", "revision date",
                                     "rev date", "date"]),
    ("SHEET_CURRENT_REVISION_DESCRIPTION", ["current revision description",
                                            "revision description",
                                            "rev description"]),
    ("SHEET_DRAWN_BY", ["drawn by", "drawn", "drawn by initials"]),
    ("SHEET_CHECKED_BY", ["checked by", "checked", "checker"]),
    ("SHEET_APPROVED_BY", ["approved by", "approved", "approver"]),
    ("SHEET_DESIGNED_BY", ["designed by", "designed", "designer"]),
    ("SHEET_ISSUE_DATE", ["sheet issue date", "issue date", "issued"]),
]
SHEET_NUMBER_HINTS = ["sheet number", "sheet no", "drawing number",
                      "drawing no", "dwg no", "dwg number", "drg no",
                      "sheet", "drawing", "dwg", "number"]


# =============================================================================
# Text helpers (no Revit needed)
# =============================================================================
def to_text(value):
    if value is None:
        return u""
    if isinstance(value, float) and value == int(value):
        return text_type(int(value))
    if isinstance(value, datetime.datetime):
        return text_type(value.strftime("%d/%m/%Y"))
    if isinstance(value, datetime.date):
        return text_type(value.strftime("%d/%m/%Y"))
    try:
        return text_type(value).strip()
    except Exception:
        return text_type(str(value)).strip()


def norm(value):
    """Upper case, punctuation to spaces, single spaces, padded."""
    text = to_text(value).upper().replace(u"&", u" AND ")
    text = re.sub(r"[^A-Z0-9]+", u" ", text, flags=re.UNICODE)
    return u" " + u" ".join(text.split()) + u" "


def norm_header(value):
    return u" ".join(re.sub(r"[^a-z0-9]+", u" ", to_text(value).lower()).split())


DATE_FORMATS = ["%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y",
                "%d.%m.%y", "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%d %b %Y",
                "%d %B %Y", "%d-%b-%Y", "%d-%b-%y", "%d %b %y", "%b %d %Y",
                "%B %d %Y", "%b %d, %Y", "%B %d, %Y", "%d%m%Y", "%Y%m%d"]
US_DATE_FORMATS = ["%m/%d/%Y", "%m-%d-%Y", "%m.%d.%Y", "%m/%d/%y", "%m-%d-%y"]


def parse_dates(value):
    """All dates a value could mean (day-first and month-first readings)."""
    if isinstance(value, datetime.datetime):
        return set([value.date()])
    if isinstance(value, datetime.date):
        return set([value])
    text = to_text(value)
    if not text or not re.search(r"\d", text):
        return set()
    text = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", text.strip(), flags=re.I)
    text = u" ".join(text.split())
    found = set()
    for fmt in DATE_FORMATS + US_DATE_FORMATS:
        try:
            found.add(datetime.datetime.strptime(str(text), fmt).date())
        except (ValueError, UnicodeEncodeError):
            pass
    return found


def values_equal(expected, actual):
    """(equal, note). expected = Excel cell value, actual = Revit text."""
    exp_text, act_text = to_text(expected), to_text(actual)
    if norm(exp_text) == norm(act_text):
        if exp_text.strip() != act_text.strip() and \
                u" ".join(exp_text.upper().split()) != u" ".join(act_text.upper().split()):
            return True, u"punctuation differs"
        return True, u""
    exp_dates, act_dates = parse_dates(expected), parse_dates(act_text)
    if exp_dates and act_dates and exp_dates & act_dates:
        return True, u"same date, different format"
    try:
        if abs(float(exp_text) - float(act_text)) < 1e-9:
            return True, u""
    except ValueError:
        pass
    return False, u""


def text_contains(texts, value):
    needle = norm(value)
    if needle.strip() == u"":
        return False
    return any(needle in norm(t) for t in texts)


def sheet_applies(patterns, sheet_number):
    patterns = to_text(patterns)
    if patterns.strip().upper() in (u"", u"ALL", u"*"):
        return True
    for pattern in re.split(r"[,;]", patterns):
        pattern = pattern.strip().upper()
        if pattern and fnmatch.fnmatchcase(to_text(sheet_number).upper(), pattern):
            return True
    return False


def parse_region(text):
    text = to_text(text).replace(u" ", u"")
    if not text:
        return None
    try:
        vals = [float(v) for v in text.split(u",")]
    except ValueError:
        vals = []
    if len(vals) != 4 or not all(0 <= v <= 1 for v in vals) \
            or vals[0] >= vals[2] or vals[1] >= vals[3]:
        raise ValueError(u"Region '{}' must be left,top,right,bottom between "
                         u"0 and 1, e.g. 0.6,0.7,1,1".format(text))
    return vals


def evaluate_rule(check, value, texts, record):
    """Return (ok, expected_text, detail). texts = list of strings found."""
    shown = [t for t in texts if t]
    # hide values that are only a part of another value (e.g. revision parts)
    shown = [t for t in shown if not any(t != o and norm(t) in norm(o) for o in shown)]
    joined = u" | ".join(shown) if shown else u""
    short = joined if len(joined) <= 150 else joined[:147] + u"..."
    if check == "NOT EMPTY":
        if any(to_text(t) for t in texts):
            return True, u"any value", u""
        return False, u"any value", u"nothing found"
    if check == "CONTAINS":
        if text_contains(texts, value):
            return True, to_text(value), u""
        return False, to_text(value), u"not found. Found: " + (short or u"(nothing)")
    if check == "NOT CONTAINS":
        if text_contains(texts, value):
            return False, u"not '" + to_text(value) + u"'", u"found"
        return True, u"not '" + to_text(value) + u"'", u""
    if check == "EQUALS":
        for t in texts:
            if values_equal(value, t)[0]:
                return True, to_text(value), u""
        return False, to_text(value), u"found: " + (short or u"(nothing)")
    if check == "REGEX":
        try:
            match = re.search(to_text(value), joined, re.IGNORECASE)
        except re.error as error:
            return False, to_text(value), u"bad pattern: {}".format(error)
        if match is None:
            for t in texts:
                match = re.search(to_text(value), to_text(t), re.IGNORECASE)
                if match:
                    break
        if match:
            return True, to_text(value), match.group(0)
        return False, to_text(value), u"no match. Found: " + (short or u"(nothing)")
    if check == "LIST COLUMN":
        column = find_key(record, value)
        if column is None:
            return False, to_text(value), u"column '{}' not in drawing list".format(value)
        expected = record[column]
        if to_text(expected) == u"":
            return True, u"(blank in list)", u"not checked"
        for t in texts:
            if values_equal(expected, t)[0]:
                return True, to_text(expected), u""
        if text_contains(texts, to_text(expected)):
            return True, to_text(expected), u""
        return False, to_text(expected), u"found: " + (short or u"(nothing)")
    return False, to_text(value), u"unknown check"


def find_key(record, name):
    wanted = norm_header(name)
    for key in record:
        if norm_header(key) == wanted:
            return key
    return None


# =============================================================================
# Excel / CSV reading (no Excel or openpyxl needed)
# =============================================================================
XML_ENTITIES = {u"amp": u"&", u"lt": u"<", u"gt": u">", u"quot": u'"', u"apos": u"'"}


def xml_unescape(text):
    def repl(match):
        name = match.group(1)
        if name.startswith(u"#x"):
            return unichr_(int(name[2:], 16))
        if name.startswith(u"#"):
            return unichr_(int(name[1:]))
        return XML_ENTITIES.get(name, match.group(0))
    return re.sub(r"&(#x[0-9a-fA-F]+|#\d+|\w+);", repl, text)


def unichr_(code):
    try:
        return unichr(code)
    except NameError:
        return chr(code)


def xml_attrs(tag_text):
    return dict((k, xml_unescape(v)) for k, v in
                re.findall(r'([\w:]+)\s*=\s*"([^"]*)"', tag_text))


def read_zip_member(archive, name):
    try:
        data = archive.read(name)
    except KeyError:
        return None
    if isinstance(data, bytes) and not isinstance(data, text_type):
        return data.decode("utf-8")
    return text_type(data)


def text_runs(xml):
    """Concatenate every <t> run (handles rich text)."""
    return u"".join(xml_unescape(t) for t in
                    re.findall(r"<(?:\w+:)?t(?:\s[^>]*)?>(.*?)</(?:\w+:)?t>", xml, re.S))


def column_index(cell_ref):
    letters = re.match(r"([A-Z]+)", cell_ref).group(1)
    index = 0
    for ch in letters:
        index = index * 26 + (ord(ch) - 64)
    return index - 1


BUILTIN_DATE_FORMATS = set(list(range(14, 23)) + [27, 30, 36, 45, 46, 47, 50, 57])


def read_xlsx(path):
    """{tab name: [[cell values]]}, tabs in workbook order. Dates -> datetime."""
    archive = zipfile.ZipFile(path)
    try:
        workbook = read_zip_member(archive, "xl/workbook.xml") or u""
        rels = read_zip_member(archive, "xl/_rels/workbook.xml.rels") or u""
        targets = {}
        for tag in re.findall(r"<(?:\w+:)?Relationship\b([^>]*)>", rels):
            attrs = xml_attrs(tag)
            target = attrs.get("Target", u"")
            if target.startswith(u"/"):
                target = target[1:]
            elif not target.startswith(u"xl/"):
                target = u"xl/" + target
            targets[attrs.get("Id")] = target

        shared = []
        sst = read_zip_member(archive, "xl/sharedStrings.xml")
        if sst:
            for si in re.findall(r"<(?:\w+:)?si>(.*?)</(?:\w+:)?si>", sst, re.S):
                shared.append(text_runs(si))

        date_styles = set()
        styles = read_zip_member(archive, "xl/styles.xml")
        if styles:
            custom_dates = set()
            for tag in re.findall(r"<(?:\w+:)?numFmt\b([^>]*)>", styles):
                attrs = xml_attrs(tag)
                code = re.sub(r'"[^"]*"|\[[^\]]*\]', u"", attrs.get("formatCode", u"")).lower()
                if re.search(r"[dy]", code) or re.search(r"m.*[dy]|[dy].*m", code):
                    custom_dates.add(int(attrs.get("numFmtId", "0")))
            xfs = re.search(r"<(?:\w+:)?cellXfs\b[^>]*>(.*?)</(?:\w+:)?cellXfs>", styles, re.S)
            if xfs:
                for i, tag in enumerate(re.findall(r"<(?:\w+:)?xf\b([^>]*)>", xfs.group(1))):
                    fmt = int(xml_attrs(tag).get("numFmtId", "0"))
                    if fmt in BUILTIN_DATE_FORMATS or fmt in custom_dates:
                        date_styles.add(i)
        date1904 = bool(re.search(r'date1904\s*=\s*"(1|true)"', workbook))
        epoch = datetime.datetime(1904, 1, 1) if date1904 else datetime.datetime(1899, 12, 30)

        tabs = []
        for tag in re.findall(r"<(?:\w+:)?sheet\b([^>]*)>", workbook):
            attrs = xml_attrs(tag)
            rid = next((v for k, v in attrs.items() if k.endswith(":id")), None)
            tabs.append((attrs.get("name", u"Sheet"), targets.get(rid)))

        result = []
        for name, target in tabs:
            xml = read_zip_member(archive, target) if target else None
            rows = []
            if xml:
                for row_xml in re.findall(r"<(?:\w+:)?row\b[^>]*?(?:/>|>(.*?)</(?:\w+:)?row>)", xml, re.S):
                    cells = {}
                    for c_attrs, c_body in re.findall(
                            r"<(?:\w+:)?c\b([^>]*?)(?:/>|>(.*?)</(?:\w+:)?c>)", row_xml, re.S):
                        attrs = xml_attrs(c_attrs)
                        ref = attrs.get("r")
                        if not ref:
                            continue
                        kind = attrs.get("t", "n")
                        v = re.search(r"<(?:\w+:)?v>(.*?)</(?:\w+:)?v>", c_body or u"", re.S)
                        raw = xml_unescape(v.group(1)) if v else None
                        if kind == "s" and raw is not None:
                            value = shared[int(raw)]
                        elif kind == "inlineStr":
                            value = text_runs(c_body or u"")
                        elif kind in ("str", "e"):
                            value = raw
                        elif kind == "b":
                            value = u"TRUE" if raw == u"1" else u"FALSE"
                        elif raw is None:
                            value = None
                        else:
                            try:
                                value = float(raw)
                            except ValueError:
                                value = raw
                            if isinstance(value, float) and \
                                    int(attrs.get("s", "0") or 0) in date_styles:
                                value = epoch + datetime.timedelta(days=value)
                        cells[column_index(ref)] = value
                    if cells:
                        width = max(cells) + 1
                        rows.append([cells.get(i) for i in range(width)])
                    else:
                        rows.append([])
            result.append((name, rows))
        return result
    finally:
        archive.close()


def read_csv(path):
    import csv
    with io.open(path, "r", encoding="utf-8-sig") as handle:
        text = handle.read()
    lines = text.splitlines()
    try:
        reader = csv.reader(lines)
        rows = [[to_text(c) for c in row] for row in reader]
    except Exception:
        rows = [[c.strip() for c in line.split(",")] for line in lines]
    return [(os.path.splitext(os.path.basename(path))[0], rows)]


def read_workbook(path):
    if path.lower().endswith(".csv"):
        return read_csv(path)
    return read_xlsx(path)


def find_header_row(rows, hints):
    for i, row in enumerate(rows[:25]):
        texts = [norm_header(c) for c in row if to_text(c)]
        if len(texts) >= 2 and any(h in t for t in texts for h in hints):
            return i
    for i, row in enumerate(rows[:25]):
        if sum(1 for c in row if to_text(c)) >= 2:
            return i
    return None


def drawing_list_from_rows(rows):
    """-> (headers, sheet number header, [records as dicts])"""
    hdr_i = find_header_row(rows, SHEET_NUMBER_HINTS[:7])
    if hdr_i is None:
        raise ValueError(u"No header row found in the drawing list.")
    headers = [to_text(c) for c in rows[hdr_i]]
    key = None
    for hint in SHEET_NUMBER_HINTS:
        for h in headers:
            if h and hint in norm_header(h):
                key = h
                break
        if key:
            break
    if key is None:
        raise ValueError(u"Could not find a Sheet Number column. Columns: "
                         + u", ".join(h for h in headers if h))
    key_i = headers.index(key)
    records = []
    for row in rows[hdr_i + 1:]:
        if key_i >= len(row) or not to_text(row[key_i]):
            continue
        rec = {}
        for i, h in enumerate(headers):
            if h:
                rec[h] = row[i] if i < len(row) else None
        records.append(rec)
    return [h for h in headers if h], key, records


def rules_from_rows(rows):
    hdr_i = None
    for i, row in enumerate(rows[:25]):
        names = [norm_header(c) for c in row]
        if "check" in names and ("look in" in names or "lookin" in names):
            hdr_i = i
            break
    if hdr_i is None:
        raise ValueError(u"'{}' tab needs a header row with: Rule, Sheets, "
                         u"Look In, Region, Check, Value".format(RULES_TAB))
    names = [norm_header(c) for c in rows[hdr_i]]

    def col(row, *keys):
        for k in keys:
            if k in names and names.index(k) < len(row):
                return to_text(row[names.index(k)])
        return u""

    rules = []
    for n, row in enumerate(rows[hdr_i + 1:], start=hdr_i + 2):
        if not any(to_text(c) for c in row):
            continue
        check = col(row, "check").upper() or u"CONTAINS"
        if check not in CHECK_TYPES:
            raise ValueError(u"{} row {}: Check must be one of {}, not '{}'".format(
                RULES_TAB, n, u", ".join(CHECK_TYPES), check))
        look_in = col(row, "look in", "lookin") or u"Sheet text"
        kind = norm_header(look_in.split(u":")[0])
        if kind not in ("sheet text", "title block", "parameter", "revisions", "views"):
            raise ValueError(u"{} row {}: Look In must be Sheet text, Title block, "
                             u"Parameter: <name>, Revisions or Views - not '{}'".format(
                                 RULES_TAB, n, look_in))
        param = look_in.split(u":", 1)[1].strip() if kind == "parameter" and u":" in look_in else u""
        if kind == "parameter" and not param:
            raise ValueError(u"{} row {}: write the parameter name, e.g. 'Parameter: Drawn By'".format(
                RULES_TAB, n))
        try:
            region = parse_region(col(row, "region"))
        except ValueError as error:
            raise ValueError(u"{} row {}: {}".format(RULES_TAB, n, error))
        rules.append({"name": col(row, "rule", "name", "area") or u"Rule row {}".format(n),
                      "sheets": col(row, "sheets", "sheet") or u"ALL",
                      "kind": kind, "param": param, "region": region,
                      "check": check, "value": col(row, "value", "expected")})
    return rules


def csv_line(fields):
    out = []
    for f in fields:
        f = to_text(f)
        if any(ch in f for ch in u',"\n\r'):
            f = u'"' + f.replace(u'"', u'""') + u'"'
        out.append(f)
    return u",".join(out)


# =============================================================================
# Revit part
# =============================================================================
def element_id_value(element_id):
    """ElementId -> integer on every Revit version (2023 - 2027)."""
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def param_text(doc, param):
    """Parameter value as the text a user sees."""
    from Autodesk.Revit import DB
    if param is None or not param.HasValue:
        return u""
    storage = param.StorageType
    if storage == DB.StorageType.String:
        return to_text(param.AsString())
    if storage == DB.StorageType.ElementId:
        element = doc.GetElement(param.AsElementId())
        return to_text(element.Name) if element is not None else u""
    return to_text(param.AsValueString() or (param.AsInteger() if storage == DB.StorageType.Integer
                                              else param.AsDouble()))


def builtin_param(element, name):
    from Autodesk.Revit import DB
    try:
        return element.get_Parameter(getattr(DB.BuiltInParameter, name))
    except AttributeError:
        return None


def lookup_by_name(element, name):
    if element is None:
        return None
    param = element.LookupParameter(name)
    if param is not None:
        return param
    wanted = norm_header(name)
    for p in element.Parameters:
        try:
            if norm_header(p.Definition.Name) == wanted:
                return p
        except Exception:
            pass
    return None


class SheetContext(object):
    """Everything on one sheet that the checks need, read once."""

    def __init__(self, doc, sheet):
        from Autodesk.Revit import DB
        self.doc = doc
        self.sheet = sheet
        blocks = list(DB.FilteredElementCollector(doc, sheet.Id)
                      .OfCategory(DB.BuiltInCategory.OST_TitleBlocks)
                      .WhereElementIsNotElementType())
        self.title_block = blocks[0] if blocks else None
        self.title_block_count = len(blocks)
        self._texts = None

    def resolve(self, column):
        """-> (Parameter, source label) for an Excel column, or (None, None)."""
        header = norm_header(column)
        for builtin, aliases in BUILTIN_ALIASES:
            if header in aliases:
                p = builtin_param(self.sheet, builtin)
                if p is not None:
                    return p, u"Sheet"
        p = lookup_by_name(self.sheet, column)
        if p is not None:
            return p, u"Sheet"
        p = lookup_by_name(self.title_block, column)
        if p is not None:
            return p, u"Title block"
        if self.title_block is not None:
            p = lookup_by_name(self.doc.GetElement(self.title_block.GetTypeId()), column)
            if p is not None:
                return p, u"Title block type"
        p = lookup_by_name(self.doc.ProjectInformation, column)
        if p is not None:
            return p, u"Project info"
        return None, None

    def value(self, column):
        p, _ = self.resolve(column)
        return param_text(self.doc, p) if p is not None else None

    def all_param_texts(self):
        out = []
        for element in (self.sheet, self.title_block):
            if element is None:
                continue
            for p in element.Parameters:
                try:
                    t = param_text(self.doc, p)
                except Exception:
                    t = u""
                if t:
                    out.append(t)
        return out

    def text_notes(self, region=None):
        from Autodesk.Revit import DB
        if self._texts is None:
            self._texts = []
            for note in DB.FilteredElementCollector(self.doc, self.sheet.Id).OfClass(DB.TextNote):
                box = note.get_BoundingBox(self.sheet)
                centre = None
                if box is not None:
                    centre = ((box.Min.X + box.Max.X) / 2.0, (box.Min.Y + box.Max.Y) / 2.0)
                self._texts.append((to_text(note.Text).replace(u"\r", u" ").strip(), centre))
        if region is None:
            return [t for t, _ in self._texts]
        outline = None
        if self.title_block is not None:
            outline = self.title_block.get_BoundingBox(self.sheet)
        if outline is None:
            outline = self.sheet.Outline
            minx, miny, maxx, maxy = outline.Min.U, outline.Min.V, outline.Max.U, outline.Max.V
        else:
            minx, miny, maxx, maxy = outline.Min.X, outline.Min.Y, outline.Max.X, outline.Max.Y
        width, height = maxx - minx, maxy - miny
        if width <= 0 or height <= 0:
            return []
        left, top, right, bottom = region
        picked = []
        for text, centre in self._texts:
            if centre is None:
                continue
            fx = (centre[0] - minx) / width
            fy = (maxy - centre[1]) / height          # 0 = top of sheet
            if left <= fx <= right and top <= fy <= bottom:
                picked.append(text)
        return picked

    def revisions(self):
        out = []
        for rid in self.sheet.GetAllRevisionIds():
            rev = self.doc.GetElement(rid)
            if rev is None:
                continue
            try:
                number = self.sheet.GetRevisionNumberOnSheet(rid)
            except Exception:
                number = u""
            out.append(u"{} {} {}".format(number or u"", to_text(rev.RevisionDate),
                                          to_text(rev.Description)).strip())
            for part in (number, rev.RevisionDate, rev.Description):
                if to_text(part):
                    out.append(to_text(part))
        return out

    def views(self):
        from Autodesk.Revit import DB
        names = []
        for vid in self.sheet.GetAllPlacedViews():
            view = self.doc.GetElement(vid)
            if view is not None:
                names.append(to_text(view.Name))
        for inst in DB.FilteredElementCollector(self.doc, self.sheet.Id) \
                .OfClass(DB.ScheduleSheetInstance):
            if not getattr(inst, "IsTitleblockRevisionSchedule", False):
                names.append(to_text(inst.Name))
        return names

    def texts_for(self, rule):
        kind = rule["kind"]
        if kind == "sheet text":
            return self.text_notes(rule["region"])
        if kind == "title block":
            return self.all_param_texts()
        if kind == "parameter":
            v = self.value(rule["param"])
            return [] if v is None else [v]
        if kind == "revisions":
            return self.revisions()
        if kind == "views":
            return self.views()
        return []


def run():
    from Autodesk.Revit import DB
    from pyrevit import forms, revit, script

    doc = revit.doc
    output = script.get_output()
    config = script.get_config()

    # ---- 1. Excel file -----------------------------------------------------
    last = getattr(config, "last_excel", "") or ""
    path = forms.pick_file(files_filter="Drawing list (*.xlsx;*.csv)|*.xlsx;*.csv",
                           init_dir=os.path.dirname(last) if last else "")
    if not path:
        return
    config.last_excel = path
    script.save_config()

    try:
        tabs = read_workbook(path)
    except Exception as error:
        forms.alert(u"Could not read the file:\n{}\n\nIf it is open in Excel with "
                    u"unsaved changes, save it first.".format(error), title=TITLE, warn_icon=True)
        return
    tab_names = [name for name, _ in tabs]
    rules_rows = next((rows for name, rows in tabs if name.strip().lower() == RULES_TAB.lower()), None)
    list_tabs = [(n, r) for n, r in tabs if n.strip().lower() != RULES_TAB.lower() and r]
    if not list_tabs:
        forms.alert(u"No drawing list found in the file.", title=TITLE, warn_icon=True)
        return
    if len(list_tabs) > 1:
        chosen = forms.CommandSwitchWindow.show([n for n, _ in list_tabs],
                                                message=u"Which tab holds the drawing list?")
        if not chosen:
            return
        list_rows = dict(list_tabs)[chosen]
        list_tab = chosen
    else:
        list_tab, list_rows = list_tabs[0]

    try:
        headers, key_col, records = drawing_list_from_rows(list_rows)
    except ValueError as error:
        forms.alert(to_text(error), title=TITLE, warn_icon=True)
        return
    rules = []
    if rules_rows:
        try:
            rules = rules_from_rows(rules_rows)
        except ValueError as error:
            forms.alert(to_text(error), title=TITLE, warn_icon=True)
            return

    # ---- 2. Sheets in the model ------------------------------------------
    sheets = {}
    for sheet in DB.FilteredElementCollector(doc).OfClass(DB.ViewSheet):
        if sheet.IsTemplate:
            continue
        sheets[norm(sheet.SheetNumber)] = sheet
    if not sheets:
        forms.alert(u"This model has no sheets.", title=TITLE, warn_icon=True)
        return

    # ---- 3. Column -> parameter mapping ----------------------------------
    sample = None
    for rec in records:
        sample = sheets.get(norm(rec[key_col]))
        if sample is not None:
            break
    sample_ctx = SheetContext(doc, sample or list(sheets.values())[0])
    options, option_to_col = [], {}
    unmapped = []
    for h in headers:
        if h == key_col:
            continue
        p, source = sample_ctx.resolve(h)
        if p is None:
            unmapped.append(h)
            continue
        label = u"{}  ->  {} [{}]".format(h, p.Definition.Name, source)
        options.append(label)
        option_to_col[label] = h
    if not options and not rules:
        forms.alert(u"None of the Excel columns match a sheet, title block or project "
                    u"parameter.\n\nColumns: {}".format(u", ".join(headers)), title=TITLE, warn_icon=True)
        return
    check_cols = []
    if options:
        picked = forms.SelectFromList.show(
            sorted(options), multiselect=True, title=u"Columns to check (Excel -> Revit parameter)",
            button_name=u"Check", width=650, height=450)
        if picked is None:
            return
        check_cols = [option_to_col[p] for p in picked]

    # ---- 4. Compare -------------------------------------------------------
    issues = []        # (sheet number, sheet id or None, what, expected, revit, detail)
    fixable = []       # (sheet, column, expected text)
    seen = set()
    dup_rows = set()
    ok_sheets = 0
    rule_fail_count = {}

    with forms.ProgressBar(title=u"Checking sheets ({value} of {max_value})") as bar:
        for n, rec in enumerate(records, start=1):
            bar.update_progress(n, len(records))
            number = to_text(rec[key_col])
            key = norm(number)
            if key in seen:
                dup_rows.add(number)
            seen.add(key)
            sheet = sheets.get(key)
            if sheet is None:
                issues.append((number, None, u"Sheet", u"in drawing list", u"not in model", u"MISSING SHEET"))
                continue
            ctx = SheetContext(doc, sheet)
            bad = False
            if ctx.title_block_count != 1:
                issues.append((number, sheet.Id, u"Title block", u"1 title block",
                               u"{} found".format(ctx.title_block_count), u"CHECK"))
                bad = True
            for col in check_cols:
                expected = rec.get(col)
                if to_text(expected) == u"":
                    continue
                p, source = ctx.resolve(col)
                if p is None:
                    issues.append((number, sheet.Id, col, to_text(expected), u"(no parameter)",
                                   u"PARAMETER NOT FOUND"))
                    bad = True
                    continue
                actual = param_text(doc, p)
                equal, note = values_equal(expected, actual)
                if not equal:
                    issues.append((number, sheet.Id, col, to_text(expected), actual or u"(empty)",
                                   u"MISMATCH"))
                    bad = True
                    # project info / title block TYPE values are shared by many
                    # sheets, so they are reported but never updated from here
                    if not p.IsReadOnly and p.StorageType == DB.StorageType.String \
                            and source in (u"Sheet", u"Title block"):
                        fixable.append((sheet, col, to_text(expected)))
            for rule in rules:
                if not sheet_applies(rule["sheets"], number):
                    continue
                ok, expected, detail = evaluate_rule(rule["check"], rule["value"],
                                                     ctx.texts_for(rule), rec)
                if not ok:
                    what = u"Rule: {} ({})".format(rule["name"], rule["check"])
                    issues.append((number, sheet.Id, what, expected, u"", detail))
                    rule_fail_count[rule["name"]] = rule_fail_count.get(rule["name"], 0) + 1
                    bad = True
            if not bad:
                ok_sheets += 1

    not_in_list = sorted(s.SheetNumber for k, s in sheets.items()
                         if k not in seen and not s.IsPlaceholder)

    # ---- 5. Report --------------------------------------------------------
    output.set_title(TITLE)
    output.print_md(u"# Sheet Checker")
    output.print_md(u"**Drawing list:** {} (tab *{}*)  \n**Model:** {}".format(
        os.path.basename(path), list_tab, doc.Title))
    missing = sum(1 for i in issues if i[5] == u"MISSING SHEET")
    summary = [
        [u"Sheets in drawing list", text_type(len(records))],
        [u"Sheets fully correct", text_type(ok_sheets)],
        [u"Sheets with issues", text_type(len(set(i[0] for i in issues if i[5] != u"MISSING SHEET")))],
        [u"In list but not in model", text_type(missing)],
        [u"In model but not in list", text_type(len(not_in_list))],
        [u"Duplicate rows in list", text_type(len(dup_rows))],
        [u"Columns checked", u", ".join(check_cols) or u"-"],
        [u"Rules checked", text_type(len(rules))],
    ]
    for col in check_cols:
        summary.append([u"'{}' mismatches".format(col),
                        text_type(sum(1 for i in issues if i[2] == col and i[5] == u"MISMATCH"))])
    for name, count in sorted(rule_fail_count.items()):
        summary.append([u"Rule '{}' failures".format(name), text_type(count)])
    output.print_table(summary, columns=[u"Item", u"Count"], title=u"Summary")
    if unmapped:
        output.print_md(u"*Columns with no matching parameter (not checked):* " + u", ".join(unmapped))

    if issues:
        rows = []
        for number, sid, what, expected, actual, status in issues:
            link = output.linkify(sid, number) if sid is not None else number
            rows.append([link, what, expected, actual, status])
        output.print_table(rows, columns=[u"Sheet", u"Check", u"Excel / expected", u"Revit", u"Result"],
                           title=u"Issues ({})".format(len(issues)))
    else:
        output.print_md(u"## All checked sheets match the drawing list.")
    if not_in_list:
        output.print_md(u"**In the model but not in the drawing list:** " + u", ".join(not_in_list))
    if dup_rows:
        output.print_md(u"**Listed more than once in Excel:** " + u", ".join(sorted(dup_rows)))

    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M")
    report = os.path.join(os.path.dirname(path), u"{}_Revit_Check_{}.csv".format(
        os.path.splitext(os.path.basename(path))[0], stamp))
    try:
        with io.open(report, "w", encoding="utf-8-sig") as handle:
            handle.write(csv_line([u"Sheet", u"Check", u"Excel / expected", u"Revit", u"Result"]) + u"\n")
            for number, _, what, expected, actual, status in issues:
                handle.write(csv_line([number, what, expected, actual, status]) + u"\n")
            for number in not_in_list:
                handle.write(csv_line([number, u"Sheet", u"not in list", u"in model", u"NOT IN LIST"]) + u"\n")
        output.print_md(u"**CSV report saved:** `{}`".format(report))
    except Exception as error:
        output.print_md(u"*Could not save the CSV report: {}*".format(error))

    # ---- 6. Optional update from Excel -----------------------------------
    if fixable:
        preview = u"\n".join(u"{}  {}:  -> '{}'".format(s.SheetNumber, c, v)
                             for s, c, v in fixable[:15])
        if len(fixable) > 15:
            preview += u"\n... and {} more".format(len(fixable) - 15)
        if forms.alert(u"{} value(s) in editable parameters differ from the drawing list.\n\n"
                       u"{}\n\nUpdate the model to match the Excel list?\n"
                       u"(One Undo reverses it. Sheet numbers and revisions are not changed.)"
                       .format(len(fixable), preview),
                       title=TITLE, yes=True, no=True):
            changed, failed = 0, []
            transaction = DB.Transaction(doc, u"Sheet Checker - update from drawing list")
            transaction.Start()
            try:
                for sheet, col, value in fixable:
                    p, _ = SheetContext(doc, sheet).resolve(col)
                    try:
                        if p is not None and p.Set(value):
                            changed += 1
                        else:
                            failed.append(u"{} {}".format(sheet.SheetNumber, col))
                    except Exception as error:
                        failed.append(u"{} {}: {}".format(sheet.SheetNumber, col, error))
                transaction.Commit()
            except Exception:
                transaction.RollBack()
                raise
            output.print_md(u"## Updated {} value(s) from the drawing list.".format(changed))
            if failed:
                output.print_md(u"*Could not update:* " + u"; ".join(failed))


if __name__ == "__main__" or "__revit__" in globals():
    run()

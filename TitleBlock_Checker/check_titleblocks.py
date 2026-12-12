#!/usr/bin/env python3
"""
Title Block Checker
===================
Compares title block details in PDF drawings against an Excel drawing list.

For every page of every PDF it:
  1. Works out which sheet it is (by matching a Sheet Number from the Excel list
     against the PDF file name, then the page text - largest text wins).
  2. Checks that every other column of that Excel row (Sheet Name, Revision,
     Date, Drawn By, ...) appears on the page / in the title block area.
  3. Writes a colour-coded Excel report.

Usage
-----
  python check_titleblocks.py --excel "Drawing List.xlsx" --pdf "C:/Drawings" --out report.xlsx

Useful options
  --sheet-col "Drawing No"           Excel column holding the sheet number (auto-detected otherwise)
  --columns "Sheet Name,Revision"    Only check these columns (default: all columns)
  --worksheet "Register"             Excel tab to read (default: first tab)
  --region 0.70,0.80,1,1             Only read text inside this part of the page
                                     (x0,y0,x1,y1 as fractions of width/height, origin top-left).
                                     0.70,0.80,1,1 = bottom-right corner, where title blocks usually are.

Requirements:  pip install pymupdf openpyxl
"""

import argparse
import datetime as dt
import difflib
import fnmatch
import glob
import os
import re
import sys

try:
    import pymupdf
except ImportError:  # older PyMuPDF
    import fitz as pymupdf
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

SHEET_COL_HINTS = ["sheet number", "sheet no", "drawing number", "drawing no", "dwg no",
                   "dwg number", "drg no", "sheet", "drawing", "dwg", "number", "no"]

GREEN = PatternFill("solid", fgColor="C6EFCE")
RED = PatternFill("solid", fgColor="FFC7CE")
YELLOW = PatternFill("solid", fgColor="FFEB9C")
GREY = PatternFill("solid", fgColor="D9D9D9")
HEADER = PatternFill("solid", fgColor="305496")


# --------------------------------------------------------------------------- text helpers
def norm(text):
    """Upper-case, turn punctuation into spaces, collapse whitespace, pad with spaces."""
    text = str(text).upper().replace("&", " AND ")
    text = re.sub(r"[^A-Z0-9]+", " ", text)
    return " " + " ".join(text.split()) + " "


def contains(haystack_norm, value_norm):
    return value_norm.strip() != "" and value_norm in haystack_norm


def cell_to_str(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (dt.datetime, dt.date)):
        return value.strftime("%d/%m/%Y")
    return str(value).strip()


def date_variants(value):
    """All the common ways a date may be printed on a title block."""
    if isinstance(value, dt.datetime):
        value = value.date()
    if not isinstance(value, dt.date):
        parsed = None
        for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%d/%m/%y", "%d %b %Y",
                    "%d %B %Y", "%d-%b-%Y", "%d-%b-%y", "%b %d %Y", "%m/%d/%Y"):
            try:
                parsed = dt.datetime.strptime(str(value).strip(), fmt).date()
                break
            except ValueError:
                pass
        if parsed is None:
            return []
        value = parsed
    d, m, y = value.day, value.month, value.year
    yy = y % 100
    mon, month = value.strftime("%b"), value.strftime("%B")
    out = set()
    for dd in (f"{d:02d}", str(d)):
        for mm in (f"{m:02d}", str(m)):
            for yr in (str(y), f"{yy:02d}"):
                out.add(f"{dd} {mm} {yr}")      # 12/05/2026
                out.add(f"{mm} {dd} {yr}")      # 05/12/2026 (US)
            out.add(f"{y} {mm} {dd}")          # 2026-05-12
        for mn in (mon, month):
            for yr in (str(y), f"{yy:02d}"):
                out.add(f"{dd} {mn} {yr}")      # 12 May 2026
                out.add(f"{mn} {dd} {yr}")      # May 12 2026
    return [norm(v) for v in out]


def looks_like_date(raw):
    return isinstance(raw, (dt.datetime, dt.date)) or bool(date_variants(raw)) and bool(
        re.search(r"\d", str(raw)))


# --------------------------------------------------------------------------- Excel
def read_drawing_list(path, worksheet=None, sheet_col=None):
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[worksheet] if worksheet else next(w for w in wb.worksheets if w.title != RULES_TAB)
    rows = [list(r) for r in ws.iter_rows(values_only=True)]

    # header row = first row (within first 20) with >= 2 text cells, preferring one with a sheet-number hint
    header_idx = None
    for i, r in enumerate(rows[:20]):
        texts = [cell_to_str(c).lower() for c in r if cell_to_str(c)]
        if len(texts) >= 2 and any(h in t for t in texts for h in SHEET_COL_HINTS[:9]):
            header_idx = i
            break
    if header_idx is None:
        header_idx = next(i for i, r in enumerate(rows) if sum(1 for c in r if cell_to_str(c)) >= 2)
    headers = [cell_to_str(c) for c in rows[header_idx]]

    if sheet_col:
        matches = [i for i, h in enumerate(headers) if h.lower() == sheet_col.lower()]
        if not matches:
            sys.exit(f"Column '{sheet_col}' not found. Columns are: {[h for h in headers if h]}")
        key_idx = matches[0]
    else:
        key_idx = None
        for hint in SHEET_COL_HINTS:
            for i, h in enumerate(headers):
                if h and hint in h.lower():
                    key_idx = i
                    break
            if key_idx is not None:
                break
        if key_idx is None:
            sys.exit(f"Could not find the sheet number column. Use --sheet-col. Columns: {headers}")

    records = []
    for r in rows[header_idx + 1:]:
        if key_idx >= len(r) or not cell_to_str(r[key_idx]):
            continue
        rec = {headers[i]: r[i] for i in range(min(len(headers), len(r))) if headers[i]}
        records.append(rec)
    return headers[key_idx], [h for h in headers if h], records


# --------------------------------------------------------------------------- PDF
def page_text(page, region):
    rect = page.rect
    clip = None
    if region:
        x0, y0, x1, y1 = region
        clip = pymupdf.Rect(rect.x0 + x0 * rect.width, rect.y0 + y0 * rect.height,
                            rect.x0 + x1 * rect.width, rect.y0 + y1 * rect.height)
    data = page.get_text("dict", clip=clip)
    lines, spans = [], []
    for block in data.get("blocks", []):
        for line in block.get("lines", []):
            line_txt = "".join(s["text"] for s in line["spans"]).strip()
            if line_txt:
                lines.append(line_txt)
            for s in line["spans"]:
                if s["text"].strip():
                    spans.append((s["text"], s["size"]))
    return lines, spans


def identify_sheet(filename, lines, spans, sheet_numbers):
    """Return (sheet_number, how_found) or (None, reason)."""
    fname_norm = norm(os.path.splitext(os.path.basename(filename))[0])
    in_name = [s for s in sheet_numbers if contains(fname_norm, norm(s))]
    if len(in_name) == 1:
        return in_name[0], "file name"

    text_norm = norm(" ".join(lines))
    found = [s for s in sheet_numbers if contains(text_norm, norm(s))]
    if in_name:
        found = [s for s in found if s in in_name] or in_name
    if not found:
        return None, "no sheet number from the list found on page"
    if len(found) == 1:
        return found[0], "page text"

    # several candidates (e.g. sheet references) -> the one printed in the largest text
    best, best_size = None, -1
    for s in found:
        sn = norm(s)
        for txt, size in spans:
            if contains(norm(txt), sn) and size > best_size:
                best, best_size = s, size
    return best, f"page text (largest of {len(found)} candidates)"


def check_value(raw, lines, text_norm):
    """Return (status, detail)."""
    value = cell_to_str(raw)
    if value == "":
        return "BLANK IN LIST", ""

    candidates = [norm(value)]
    if looks_like_date(raw):
        candidates += date_variants(raw)
    if any(contains(text_norm, c) for c in candidates):
        if len(value) <= 2:
            return "OK*", "short value - matched anywhere in text, verify visually"
        return "OK", ""

    # not found - look for the closest line to show what the PDF actually says
    target = norm(value).strip()
    best, best_ratio = "", 0.0
    for line in lines:
        ln = norm(line).strip()
        ratio = difflib.SequenceMatcher(None, target, ln).ratio()
        # also compare against same-length windows of long lines
        words = ln.split()
        n = max(1, len(target.split()))
        for i in range(max(0, len(words) - n + 1)):
            window = " ".join(words[i:i + n])
            r = difflib.SequenceMatcher(None, target, window).ratio()
            if r > ratio:
                ratio = r
        if ratio > best_ratio:
            best, best_ratio = line, ratio
    if best_ratio >= 0.6:
        return "MISMATCH", f"PDF shows: {best}"
    return "MISSING", "not found on sheet"


# --------------------------------------------------------------------------- area rules
RULES_TAB = "Area Rules"
RULE_TYPES = ("CONTAINS", "NOT CONTAINS", "LIST COLUMN", "REGEX", "NOT EMPTY")


def parse_region(text):
    vals = [float(v) for v in str(text).replace(" ", "").split(",") if v != ""]
    if len(vals) != 4 or not all(0 <= v <= 1 for v in vals) or vals[0] >= vals[2] or vals[1] >= vals[3]:
        raise ValueError(f"bad region '{text}' - use x0,y0,x1,y1 between 0 and 1, e.g. 0.6,0.7,1,1")
    return vals


def read_area_rules(path, worksheet=None):
    wb = openpyxl.load_workbook(path, data_only=True)
    if worksheet:
        ws = wb[worksheet]
    elif RULES_TAB in wb.sheetnames:
        ws = wb[RULES_TAB]
    else:
        return None
    rows = [[cell_to_str(c) for c in r] for r in ws.iter_rows(values_only=True)]
    hdr_i = next((i for i, r in enumerate(rows[:20]) if any(c.lower() == "region" for c in r)), None)
    if hdr_i is None:
        sys.exit(f"'{ws.title}' tab needs a header row with: Area, Region, Sheets, Check, Value")
    hdr = [c.lower() for c in rows[hdr_i]]

    def col(r, name):
        return r[hdr.index(name)].strip() if name in hdr and hdr.index(name) < len(r) else ""

    rules = []
    for n, r in enumerate(rows[hdr_i + 1:], start=hdr_i + 2):
        if not any(r):
            continue
        check = (col(r, "check") or "CONTAINS").upper()
        if check not in RULE_TYPES:
            sys.exit(f"Area Rules row {n}: Check must be one of {RULE_TYPES}, got '{check}'")
        try:
            region = parse_region(col(r, "region"))
        except ValueError as e:
            sys.exit(f"Area Rules row {n}: {e}")
        rules.append({"area": col(r, "area") or f"Area row {n}", "region": region,
                      "sheets": col(r, "sheets") or "ALL", "check": check, "value": col(r, "value")})
    return rules


def sheet_applies(patterns, sheet):
    if patterns.strip().upper() in ("", "ALL", "*"):
        return True
    return any(fnmatch.fnmatch(sheet.upper(), p.strip().upper()) for p in re.split(r"[,;]", patterns) if p.strip())


def run_area_rule(rule, page, record):
    """Return (status, expected, detail)."""
    lines, _ = page_text(page, rule["region"])
    raw = " | ".join(lines)
    text_norm = norm(" ".join(lines))
    check, value = rule["check"], rule["value"]
    if check == "NOT EMPTY":
        return ("OK", "any text", "") if lines else ("FAIL", "any text", "area is empty")
    if check == "CONTAINS":
        if contains(text_norm, norm(value)):
            return "OK", value, ""
        status, detail = check_value(value, lines, text_norm)
        return "FAIL", value, detail if status == "MISMATCH" else "not found in area"
    if check == "NOT CONTAINS":
        return ("FAIL", f"not '{value}'", "found in area") if contains(text_norm, norm(value)) \
            else ("OK", f"not '{value}'", "")
    if check == "REGEX":
        try:
            ok = re.search(value, raw, re.IGNORECASE)
        except re.error as e:
            return "FAIL", value, f"bad pattern: {e}"
        return ("OK", value, ok.group(0)) if ok else ("FAIL", value, f"no match. Area text: {raw[:150]}")
    if check == "LIST COLUMN":
        if value not in record:
            return "FAIL", value, f"column '{value}' not in drawing list"
        expected = cell_to_str(record[value])
        status, detail = check_value(record[value], lines, text_norm)
        if status in ("OK", "OK*", "BLANK IN LIST"):
            return ("OK" if status == "OK" else status), expected, detail
        return "FAIL", expected, detail
    return "FAIL", value, "unknown check"


def make_grid_image(pdf_path, page_no, out_png):
    """Draw a labelled 10% grid over a page so area coordinates can be read off."""
    doc = pymupdf.open(pdf_path)
    page = doc[page_no - 1]
    r = page.rect
    shape = page.new_shape()
    for i in range(1, 20):
        f = i / 20
        major = i % 2 == 0
        colour = (1, 0, 0) if major else (1, 0.7, 0.7)
        shape.draw_line((r.x0 + f * r.width, r.y0), (r.x0 + f * r.width, r.y1))
        shape.finish(color=colour, width=1.2 if major else 0.4)
        shape.draw_line((r.x0, r.y0 + f * r.height), (r.x1, r.y0 + f * r.height))
        shape.finish(color=colour, width=1.2 if major else 0.4)
    shape.commit()
    size = max(8, r.width / 90)
    for i in range(1, 10):
        f = i / 10
        page.insert_text((r.x0 + f * r.width + 2, r.y0 + size + 2), f"{f:.1f}", fontsize=size, color=(1, 0, 0))
        page.insert_text((r.x0 + 2, r.y0 + f * r.height - 2), f"{f:.1f}", fontsize=size, color=(1, 0, 0))
    zoom = 2000 / max(r.width, r.height)
    page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(out_png)
    doc.close()


def make_rules_template(path):
    wb = openpyxl.load_workbook(path) if os.path.exists(path) else openpyxl.Workbook()
    if RULES_TAB in wb.sheetnames:
        sys.exit(f"'{path}' already has an '{RULES_TAB}' tab.")
    ws = wb.create_sheet(RULES_TAB) if os.path.exists(path) else wb.active
    ws.title = RULES_TAB
    ws.append(["Area", "Region", "Sheets", "Check", "Value", "Notes"])
    examples = [
        ("Title block - project", "0.6,0.7,1,1", "ALL", "CONTAINS", "PROJECT NAME HERE",
         "Text that must be on every sheet"),
        ("Title block - status", "0.6,0.7,1,1", "ALL", "REGEX", r"FOR (CONSTRUCTION|APPROVAL)",
         "Pattern (regular expression)"),
        ("Revision table", "0.6,0.5,1,0.7", "ALL", "LIST COLUMN", "Revision",
         "Value of this drawing-list column must be in the area"),
        ("Title block", "0.6,0.7,1,1", "ALL", "NOT CONTAINS", "PRELIMINARY",
         "Text that must NOT appear"),
        ("Legend", "0,0.8,0.25,1", "E-1*,E-2*", "CONTAINS", "LEGEND",
         "Only for sheets matching E-1* or E-2*"),
        ("General notes", "0.75,0,1,0.5", "ALL", "NOT EMPTY", "", "Area must contain some text"),
    ]
    for e in examples:
        ws.append(list(e))
    style_header(ws, 6)
    autosize(ws)
    wb.save(path)


# --------------------------------------------------------------------------- main
def collect_pdfs(paths):
    out = []
    for p in paths:
        if os.path.isdir(p):
            out += sorted(glob.glob(os.path.join(p, "**", "*.pdf"), recursive=True)
                          + glob.glob(os.path.join(p, "**", "*.PDF"), recursive=True))
        else:
            out += sorted(glob.glob(p))
    return list(dict.fromkeys(out))


def main():
    ap = argparse.ArgumentParser(description="Check PDF title blocks against an Excel drawing list.")
    ap.add_argument("--excel", help="Excel drawing list (.xlsx)")
    ap.add_argument("--pdf", nargs="+", help="PDF files and/or folders")
    ap.add_argument("--out", default="TitleBlock_Check_Report.xlsx", help="Report file to write")
    ap.add_argument("--worksheet", help="Excel tab name (default: first tab)")
    ap.add_argument("--sheet-col", help="Excel column with the sheet/drawing number")
    ap.add_argument("--columns", help="Comma separated Excel columns to check (default: all)")
    ap.add_argument("--region", help="Title block area x0,y0,x1,y1 as page fractions, e.g. 0.7,0.8,1,1")
    ap.add_argument("--rules", help=f"Excel file with an '{RULES_TAB}' tab "
                                     f"(default: that tab in the --excel file, if present)")
    ap.add_argument("--rules-tab", help=f"Tab name for area rules (default: '{RULES_TAB}')")
    ap.add_argument("--grid", metavar="PDF", help="Save a PNG of a page with a coordinate grid, then exit")
    ap.add_argument("--grid-page", type=int, default=1, help="Page number for --grid (default 1)")
    ap.add_argument("--make-rules-template", metavar="XLSX",
                    help=f"Add an example '{RULES_TAB}' tab to this Excel file (created if missing), then exit")
    args = ap.parse_args()

    if args.grid:
        out_png = os.path.splitext(os.path.basename(args.grid))[0] + f"_p{args.grid_page}_grid.png"
        make_grid_image(args.grid, args.grid_page, out_png)
        print(f"Grid image saved: {os.path.abspath(out_png)}")
        print("Read the area corners off the grid: left,top,right,bottom (0 = top-left, 1 = bottom-right).")
        return
    if args.make_rules_template:
        make_rules_template(args.make_rules_template)
        print(f"Example '{RULES_TAB}' tab written to {os.path.abspath(args.make_rules_template)}")
        return
    if not args.excel or not args.pdf:
        ap.error("--excel and --pdf are required")

    region = None
    if args.region:
        region = [float(v) for v in args.region.split(",")]
        if len(region) != 4:
            sys.exit("--region needs 4 numbers: x0,y0,x1,y1")

    key_col, headers, records = read_drawing_list(args.excel, args.worksheet, args.sheet_col)
    check_cols = [c.strip() for c in args.columns.split(",")] if args.columns else \
        [h for h in headers if h != key_col]
    unknown = [c for c in check_cols if c not in headers]
    if unknown:
        sys.exit(f"Columns not in Excel: {unknown}. Available: {headers}")

    by_number = {}
    dupes_in_list = set()
    for rec in records:
        sn = cell_to_str(rec[key_col])
        if sn in by_number:
            dupes_in_list.add(sn)
        by_number[sn] = rec
    sheet_numbers = sorted(by_number, key=len, reverse=True)

    rules = read_area_rules(args.rules or args.excel, args.rules_tab) or []
    if (args.rules or args.rules_tab) and not rules:
        sys.exit(f"No area rules found in {args.rules or args.excel}")

    pdfs = collect_pdfs(args.pdf)
    if not pdfs:
        sys.exit("No PDF files found.")
    print(f"Drawing list: {len(records)} rows, key column '{key_col}', checking {check_cols}")
    print(f"Area rules: {len(rules)}")
    print(f"PDFs: {len(pdfs)} file(s)")

    results, seen, area_results = [], {}, []
    for path in pdfs:
        try:
            doc = pymupdf.open(path)
        except Exception as e:  # noqa: BLE001
            results.append({"file": path, "page": "", "sheet": "", "how": f"Cannot open: {e}",
                            "checks": {}, "overall": "ERROR"})
            continue
        for pno, page in enumerate(doc, start=1):
            lines, spans = page_text(page, region)
            if not lines:
                full_lines, _ = page_text(page, None)
                reason = "no text in title block region" if full_lines else \
                    "no text on page (scanned drawing? needs OCR)"
                results.append({"file": path, "page": pno, "sheet": "", "how": reason,
                                "checks": {}, "overall": "NO TEXT"})
                continue
            sheet, how = identify_sheet(path, lines, spans, sheet_numbers)
            if sheet is None:
                results.append({"file": path, "page": pno, "sheet": "", "how": how,
                                "checks": {}, "overall": "NOT IN LIST"})
                continue
            seen.setdefault(sheet, []).append(f"{os.path.basename(path)} p{pno}")
            text_norm = norm(" ".join(lines))
            checks = {c: check_value(by_number[sheet].get(c), lines, text_norm) for c in check_cols}
            bad = [s for s, _ in checks.values() if s in ("MISMATCH", "MISSING")]
            for rule in rules:
                if sheet_applies(rule["sheets"], sheet):
                    status, expected, detail = run_area_rule(rule, page, by_number[sheet])
                    area_results.append({"file": path, "page": pno, "sheet": sheet, "rule": rule,
                                         "status": status, "expected": expected, "detail": detail})
                    if status == "FAIL":
                        bad.append(rule["area"])
            results.append({"file": path, "page": pno, "sheet": sheet, "how": how,
                            "checks": checks, "overall": "ERRORS" if bad else "OK"})
        doc.close()

    write_report(args.out, key_col, check_cols, results, by_number, seen, dupes_in_list, area_results)

    n_ok = sum(1 for r in results if r["overall"] == "OK")
    print(f"\nChecked {len(results)} page(s): {n_ok} OK, {len(results) - n_ok} need attention")
    if rules:
        print(f"Area checks: {len(area_results)} run, "
              f"{sum(1 for a in area_results if a['status'] == 'FAIL')} failed")
    print(f"Sheets in list with no PDF: {len([s for s in by_number if s not in seen])}")
    print(f"Report written to: {os.path.abspath(args.out)}")


def style_header(ws, ncols):
    for c in range(1, ncols + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = HEADER
        cell.font = Font(bold=True, color="FFFFFF")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    ws.freeze_panes = "A2"


def autosize(ws, max_width=60):
    for col in ws.columns:
        width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
        ws.column_dimensions[get_column_letter(col[0].column)].width = min(max_width, width + 2)


def write_report(out, key_col, check_cols, results, by_number, seen, dupes_in_list, area_results=()):
    wb = openpyxl.Workbook()

    # ---- Sheet 1: per page results
    ws = wb.active
    ws.title = "Page Check"
    head = ["Result", key_col, "PDF File", "Page", "Identified By"]
    for c in check_cols:
        head += [c, f"{c} - Detail"]
    ws.append(head)
    for r in results:
        row = [r["overall"], r["sheet"], os.path.basename(r["file"]), r["page"], r["how"]]
        for c in check_cols:
            st, detail = r["checks"].get(c, ("", ""))
            row += [st, detail]
        ws.append(row)
        i = ws.max_row
        ws.cell(i, 1).fill = {"OK": GREEN, "ERRORS": RED}.get(r["overall"], YELLOW)
        for k, c in enumerate(check_cols):
            cell = ws.cell(i, 6 + 2 * k)
            cell.fill = {"OK": GREEN, "OK*": YELLOW, "MISMATCH": RED, "MISSING": RED,
                         "BLANK IN LIST": GREY}.get(cell.value, PatternFill())
    style_header(ws, len(head))
    ws.auto_filter.ref = ws.dimensions
    autosize(ws)

    # ---- Area checks
    if area_results:
        wa = wb.create_sheet("Area Check")
        wa.append(["Result", key_col, "PDF File", "Page", "Area", "Region", "Check", "Expected", "Detail"])
        for a in area_results:
            rule = a["rule"]
            wa.append([a["status"], a["sheet"], os.path.basename(a["file"]), a["page"], rule["area"],
                       ",".join(f"{v:g}" for v in rule["region"]), rule["check"], a["expected"], a["detail"]])
            wa.cell(wa.max_row, 1).fill = {"OK": GREEN, "FAIL": RED}.get(a["status"], YELLOW)
        style_header(wa, 9)
        wa.auto_filter.ref = wa.dimensions
        autosize(wa)

    # ---- Sheet 2: drawing list coverage
    ws2 = wb.create_sheet("Drawing List Coverage")
    ws2.append([key_col, "Status", "Found In"])
    for sn in sorted(by_number):
        where = seen.get(sn, [])
        if not where:
            status, fill = "NO PDF FOUND", RED
        elif len(where) > 1:
            status, fill = "FOUND MORE THAN ONCE", YELLOW
        else:
            status, fill = "Found", GREEN
        if sn in dupes_in_list:
            status += " / DUPLICATE ROW IN EXCEL"
            fill = YELLOW if fill is GREEN else fill
        ws2.append([sn, status, ", ".join(where)])
        ws2.cell(ws2.max_row, 2).fill = fill
    style_header(ws2, 3)
    ws2.auto_filter.ref = ws2.dimensions
    autosize(ws2)

    # ---- Sheet 3: summary
    ws3 = wb.create_sheet("Summary", 0)
    total = len(results)
    counts = {}
    for r in results:
        counts[r["overall"]] = counts.get(r["overall"], 0) + 1
    ws3.append(["Item", "Count"])
    ws3.append(["PDF pages checked", total])
    for k in ("OK", "ERRORS", "NOT IN LIST", "NO TEXT", "ERROR"):
        if counts.get(k):
            ws3.append([f"Pages: {k}", counts[k]])
    ws3.append(["Sheets in drawing list", len(by_number)])
    ws3.append(["Sheets in list with no PDF", sum(1 for s in by_number if s not in seen)])
    ws3.append(["Sheets found in more than one page", sum(1 for v in seen.values() if len(v) > 1)])
    ws3.append([])
    for c in check_cols:
        bad = sum(1 for r in results if r["checks"].get(c, ("",))[0] in ("MISMATCH", "MISSING"))
        ws3.append([f"'{c}' errors", bad])
    if area_results:
        ws3.append([])
        for area in dict.fromkeys(a["rule"]["area"] + " (" + a["rule"]["check"] + ")" for a in area_results):
            bad = sum(1 for a in area_results if a["status"] == "FAIL"
                      and a["rule"]["area"] + " (" + a["rule"]["check"] + ")" == area)
            ws3.append([f"Area '{area}' failures", bad])
    ws3.append([])
    ws3.append(["Legend", ""])
    for txt, fill in (("OK - value found on sheet", GREEN),
                      ("OK* - short value (1-2 chars), check visually", YELLOW),
                      ("MISMATCH - similar but different text on sheet", RED),
                      ("MISSING - value not found on sheet", RED),
                      ("BLANK IN LIST - Excel cell empty, not checked", GREY)):
        ws3.append([txt, ""])
        ws3.cell(ws3.max_row, 1).fill = fill
    style_header(ws3, 2)
    autosize(ws3, 70)

    wb.save(out)


if __name__ == "__main__":
    main()

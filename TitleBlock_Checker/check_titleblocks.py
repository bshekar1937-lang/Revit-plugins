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
    ws = wb[worksheet] if worksheet else wb.worksheets[0]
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
    ap.add_argument("--excel", required=True, help="Excel drawing list (.xlsx)")
    ap.add_argument("--pdf", required=True, nargs="+", help="PDF files and/or folders")
    ap.add_argument("--out", default="TitleBlock_Check_Report.xlsx", help="Report file to write")
    ap.add_argument("--worksheet", help="Excel tab name (default: first tab)")
    ap.add_argument("--sheet-col", help="Excel column with the sheet/drawing number")
    ap.add_argument("--columns", help="Comma separated Excel columns to check (default: all)")
    ap.add_argument("--region", help="Title block area x0,y0,x1,y1 as page fractions, e.g. 0.7,0.8,1,1")
    args = ap.parse_args()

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

    pdfs = collect_pdfs(args.pdf)
    if not pdfs:
        sys.exit("No PDF files found.")
    print(f"Drawing list: {len(records)} rows, key column '{key_col}', checking {check_cols}")
    print(f"PDFs: {len(pdfs)} file(s)")

    results, seen = [], {}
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
            results.append({"file": path, "page": pno, "sheet": sheet, "how": how,
                            "checks": checks, "overall": "ERRORS" if bad else "OK"})
        doc.close()

    write_report(args.out, key_col, check_cols, results, by_number, seen, dupes_in_list)

    n_ok = sum(1 for r in results if r["overall"] == "OK")
    print(f"\nChecked {len(results)} page(s): {n_ok} OK, {len(results) - n_ok} need attention")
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


def write_report(out, key_col, check_cols, results, by_number, seen, dupes_in_list):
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

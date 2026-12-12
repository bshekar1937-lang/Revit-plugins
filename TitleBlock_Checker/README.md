# Title Block Checker

Checks the title block details on PDF drawings against an Excel drawing list and writes a colour-coded Excel report.

## Setup (once)
```
pip install pymupdf openpyxl
```

## Run
```
python check_titleblocks.py --excel "Drawing List.xlsx" --pdf "C:\Project\PDFs" --out report.xlsx --region 0.6,0.7,1,1
```

| Option | Meaning |
|---|---|
| `--excel` | Your drawing list. The header row and sheet number column are detected automatically. |
| `--pdf` | One or more PDF files or folders (sub-folders are included). Single-sheet or multi-page sets both work. |
| `--sheet-col "Drawing No"` | Name of the sheet number column, if it isn't detected automatically. |
| `--columns "Sheet Name,Revision,Date"` | Check only these columns (default: every column). |
| `--worksheet "Register"` | Excel tab to read (default: first tab). |
| `--region x0,y0,x1,y1` | Read only the title block area, as fractions of the page (0,0 = top-left). `0.6,0.7,1,1` = bottom-right corner. Recommended: stops text elsewhere on the drawing from counting as a match. |

## Checking specific areas of the drawing
Besides the title block, you can check any area of the sheet: revision table, notes, legend, stamps and so on.

**1. Find the area coordinates.** Make a grid picture of one of your sheets:
```
python check_titleblocks.py --grid "C:\Project\PDFs\E-101.pdf"
```
Open the PNG and read off each area's corners as `left,top,right,bottom` (0 = top-left, 1 = bottom-right). Example: bottom-right title block = `0.6,0.7,1,1`.

**2. Add an `Area Rules` tab** to your drawing list (or a separate Excel file passed with `--rules`). Create one with examples:
```
python check_titleblocks.py --make-rules-template "Drawing List.xlsx"
```

| Area | Region | Sheets | Check | Value |
|---|---|---|---|---|
| Title block - project | 0.6,0.7,1,1 | ALL | CONTAINS | RIVERSIDE HOSPITAL |
| Title block - status | 0.6,0.7,1,1 | ALL | REGEX | FOR (CONSTRUCTION\|APPROVAL) |
| Title block | 0.6,0.7,1,1 | ALL | NOT CONTAINS | PRELIMINARY |
| Revision table | 0.6,0.5,1,0.7 | ALL | LIST COLUMN | Revision |
| Legend | 0,0.85,0.3,1 | E-1*,E-2* | CONTAINS | LEGEND |
| General notes | 0.75,0,1,0.2 | ALL | NOT EMPTY | |

Check types:
- **CONTAINS**: the text must be in the area. A near miss is reported, e.g. `PDF shows: RIVERSIDE HOSPTAL`.
- **NOT CONTAINS**: the text must not be in the area.
- **LIST COLUMN**: that sheet's value from the named drawing-list column must be in the area, e.g. the current revision must appear in the revision table.
- **REGEX**: the area must match a pattern.
- **NOT EMPTY**: the area must contain some text.

**Sheets** is `ALL`, or sheet numbers or wildcards separated by commas (`E-1*,E-201`).

**3. Run as normal.** The `Area Rules` tab is picked up automatically and results go to an **Area Check** tab in the report.

## Report
- **Summary**: totals and error counts per field.
- **Page Check**: one row per PDF page. Each field shows `OK`, `MISMATCH` (with what the PDF actually says), `MISSING`, or `OK*` (1–2 character values such as initials, which can match by chance, so check them visually).
- **Area Check**: one row per page per area rule, with OK/FAIL and what was found.
- **Drawing List Coverage**: sheets in the Excel list with no PDF, and sheets found more than once.

## Limits
- PDFs must contain real text (exported from Revit/AutoCAD). Scanned pages are reported as `NO TEXT` and need OCR first.
- Dates are matched in common formats (05/11/2026, 05-Nov-2026, 2026-11-05, ...).

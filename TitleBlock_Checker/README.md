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

## Report
- **Summary**: totals and error counts per field.
- **Page Check**: one row per PDF page. Each field shows `OK`, `MISMATCH` (with what the PDF actually says), `MISSING`, or `OK*` (1–2 character values such as initials, which can match by chance, so check them visually).
- **Drawing List Coverage**: sheets in the Excel list with no PDF, and sheets found more than once.

## Limits
- PDFs must contain real text (exported from Revit/AutoCAD). Scanned pages are reported as `NO TEXT` and need OCR first.
- Dates are matched in common formats (05/11/2026, 05-Nov-2026, 2026-11-05, ...).

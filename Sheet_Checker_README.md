# Sheet Checker (pyRevit)

Checks the sheets in the open Revit model against your Excel drawing list: sheet name, revision, dates, drawn / checked / approved by, title block parameters and anything else in the list. Optional rules check specific things on each sheet: text notes in an area, the revision schedule, placed views and legends, and title block values.

Works in Revit 2023–2027 with pyRevit. Excel does **not** need to be installed: the `.xlsx` file is read directly. `.csv` lists also work.

## Install
1. Copy `Sheet_Checker.py` into a pyRevit button folder in your extension, as `Sheet Checker.pushbutton\script.py`, the same way as the Cable Tray tool.
2. Reload pyRevit.

## Use
1. Click **Sheet Checker** and pick your drawing list.
2. Choose which columns to check. Each is shown with the Revit parameter it was matched to.
3. Read the results in the output window. Click a sheet number to open that sheet. A CSV report is saved next to the Excel file.
4. If editable values differ, you are asked whether to update the model to match Excel. Answer **No** to only report. A single Undo reverses an update.

## What is checked
- Every listed column against the matching parameter. Text comparison ignores upper/lower case and extra spaces. Dates match in any format (05/11/2026 = 05-Nov-2026 = 2026-11-05).
- Sheets in the list but not in the model, and sheets in the model but not in the list.
- Duplicate rows in the list.
- Sheets with no title block, or more than one.
- **Revit Rules** tab (optional). See `Sheet_Checker_Template.xlsx`:

| Look In | Checks |
|---|---|
| `Sheet text` | Text notes on the sheet. Add a **Region** (`left,top,right,bottom` fractions of the title block) to check only one area, e.g. `0.75,0,1,0.5` for the top-right notes area |
| `Title block` | All sheet and title block parameter values |
| `Parameter: <name>` | One parameter (sheet, title block, title block type or Project Information) |
| `Revisions` | Revisions on the sheet (revision number, date, description) |
| `Views` | Views, legends and schedules placed on the sheet |

Checks: `CONTAINS`, `NOT CONTAINS`, `EQUALS`, `LIST COLUMN` (value from the drawing-list column), `REGEX`, `NOT EMPTY`.

## Never changed
Sheet numbers, read-only values such as Current Revision (which comes from the Revision elements), Project Information and title block **type** parameters. Type parameters are shared by many sheets, so they are only reported.

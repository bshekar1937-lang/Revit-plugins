Schematics from Excel - a 'Create Schematics' button inside Excel
=====================================================================
The Schematics drawing straight from your Excel - Revit does not need to
be open. Same drawing, same rules, your own CAD blocks.

Files
  schematics_from_excel.py   the drawing program (Python 3)
  CreateSchematics.bas       the Excel button (VBA macro)
  schematics_settings.txt    written on the first run, next to the .py

One-time set-up (about 5 minutes)
  1. Install Python 3 from python.org (Downloads > Windows). In the
     installer tick "Add python.exe to PATH". Nothing else is needed.
  2. Put schematics_from_excel.py next to your Excel file, or in
     Documents\JR Tools\ (any other place: the button asks for it once).
  3. Open your Excel > Alt+F11 (VBA editor) > File > Import File... >
     CreateSchematics.bas > close the VBA editor.
  4. Add the button: Insert > Shapes > a rectangle, type "Create
     Schematics" on it, right-click it > Assign Macro... >
     CreateSchematics > OK.
     (Optional second button: CreateSchematicsSelected - only the boards
     whose names you selected in column A.)
  5. File > Save As > "Excel Macro-Enabled Workbook (*.xlsm)".
     When Excel shows "Macros have been disabled", click Enable Content.

Use
  Click "Create Schematics". The workbook is saved, a black window shows
  the progress, then the folder "Schematics" next to your Excel opens with
    <board> - schematic.dxf     one per board
    schematics-<date>.dxf       all boards in one file
    summary-schematics-<date>.xlsx
    schematics report.html      every board's preview + notes (TCL / MDL
                                used, missing cable sizes ...)
  The black window stays open when something is wrong - read it / send a
  photo of it.

Your Excel
  The summary sheet layout (as in your photo): a heading row
    Equipment/ Feeder Reference | Pole | A | Cable Size | ECC SIZE | TCL |
    MDL | Fed from/ Type of Outgoing | Location | Fault Duty | SPD Type |
    Busbar Detail | Breaker type | MFM | Starter | ELS
  then per board its board row (the one with SPD Type / Busbar Detail) and
  its ways under it. Type of Outgoing: 3P ISO / ISOLATOR = isolator, DB =
  DB symbol, SPARE = arrow. MFM / Starter / ELS as you typed them. TCL and
  MDL of the board row are drawn as they are. Without a heading row the
  A..P order above is assumed. Sheets with 'log' in their name (e.g.
  Cable update log) are not read. One table per board (BOARD NAME / FED
  FROM / INCOMER labels above it) is read too - see the Schematics README.

Settings (schematics_settings.txt next to schematics_from_excel.py)
  BLOCKS     your CAD blocks DXF (your schematic saved as DXF in AutoCAD)
  DEMAND     demand factor for boards with no MDL: 0.8, or SMDB=0.6; DB=0.8
  BUS_WIDTH  busbar width as AutoCAD shows it
  LOAD_UNIT  kVA or kW
  OUTPUT     folder for the files (empty = 'Schematics' next to the Excel)
  SUMMARY / OPEN_FOLDER   yes / no
  Empty values use what you set in the Revit Schematics button (blocks
  file, your block matching, busbar width, demand factor, kVA) when pyRevit
  is installed on the same PC.

Without the button
  Double-click schematics_from_excel.py and pick the Excel, or:
    py -3 schematics_from_excel.py "D:\Project\boards.xlsx"

# Stand-alone panel schedule scripts

Each `script.py` here is complete on its own (no lib folder needed).
Copy a whole `<Name>.pushbutton` folder - or just its `script.py` into a
pushbutton folder of your own - into any pyRevit extension panel, then
reload pyRevit.

| Folder | Button |
|---|---|
| Panel Tools.pushbutton | All tools in one window with tabs |
| Template Editor.pushbutton | Template tools from a menu |
| Schedule Manager.pushbutton | Switch / create schedules, auto by panel name |
| Bulk Delete Templates.pushbutton | Delete templates (skip or reassign used ones) |
| Load Calcs.pushbutton | Formulas from an Excel sheet written to parameters |
| MDB Review Fixes.pushbutton | Applies the MDB review mark-up: headings, location, voltage, IP, incomer busbar, alignment, blank spare/space rows, fault duty |
| Copy Format.pushbutton | Copies only the look (fonts, text colours, fills, alignment, borders) from one panel schedule template or schedule to many others, a JR standard look, Copy top rows (title rows from the MDB to DB / SMDB), Tidy text (same size for all labels of a kind) and Fit text for labels that wrap - contents and formulas unchanged. Also Shading (header + totals one colour, rest white), Units (kW / kVA for MDB / SMDB, W / VA for DB / LDB - number format only, project units unchanged), Column parameters (shared parameters like JAC_EL_LS_CableType for the BREAKER RATING / NO OF RUNS / NO OF CORES / PHASE and ECC CABLE SIZE columns, linked in the templates, values kept), Fix lines (missing cell borders) and ELS rating for DB / LDB / PDB / EDB (tick which): one value (e.g. 30 mA) in the ELS Rating parameter of every circuit |
| Column Parameters.pushbutton | One click: shared parameters with the same settings as JAC_EL_LS_CableType, added to Electrical Circuits + Electrical Equipment, for the BREAKER RATING, NO OF RUNS, NO OF CORES, PHASE CABLE SIZE and ECC CABLE SIZE columns (JAC_EL_LS_BreakerRating, _NoOfRuns, _NoOfCores, _PhaseCableSize, _ECCCableSize), linked in the ticked templates; what the columns showed is copied into them first, then the templates are re-applied. FAULT DUTY / ELCB and other columns are not touched |
| Cable Data.pushbutton | Excel cable schedule -> circuits: pick the workbook (.xlsx / .xlsm / .csv, Excel need not be installed), the sheet with a CIRCUIT/FEEDER NO. column (the "Cable" sheet is ticked first) is read and each feeder is matched to the Revit circuits with that Load Name (case, spaces and dashes ignored). PHASE CABLE SIZE, ECC CABLE SIZE, CABLE TYPE, NO OF RUNS, NO OF CORES and BREAKER RATING go into JAC_EL_LS_PhaseCableSize, _ECCCableSize, _CableType, _NoOfRuns, _NoOfCores, _BreakerRating. Empty Excel cells never clear a value; options: overwrite values already in Revit, add missing parameters like JAC_EL_LS_CableType. The report lists every row, the circuits written, feeders not found (with the closest Revit names) and feeders listed twice. One undo step |
| Schematics.pushbutton (own zip: Schematics.zip - not in Panel schedule buttons.zip) | Select boards in Revit (panels in a view, panel schedules in the Project Browser, or just open a panel schedule) and run; or Pick boards from a list with a drop-down All boards / SMDB / MDB / DB / Other. Writes summary-schematics-<date>.xlsx - one sheet per board with Equipment/ Feeder Reference, Pole, A, Cable Size (1 x 4c,25 mm² Cu/XLPE/LSZH), ECC SIZE (1c,25 mm² Cu/LSZH, ECC), TCL, MDL, Fed from/ Type of Outgoing (DB / SPARE / SPACE), Location, Fault Duty, SPD Type, Busbar Detail (400A, 400V, 60Hz, TPN 36kA For 1 Sec), Breaker type, MFM, Starter, ELS; first row the board, then every way in schedule order - and a single-line schematic DXF per board for AutoCAD (busbar, MCCB with rating / poles, MFM on ways with MFM = YES, cable + ECC text, isolator or DB symbol, load name + TCL, spares with an arrow; below the busbar the incomer with MFM, MCCB rating / poles / kA, R Y B lamps and FED FROM, the SPD (Type 2), board box with TCL / MDL / FOS / LOC, earth bar and dashed outline; with several boards also schematics-<date>.dxf with all of them stacked; symbols are blocks JR_SCH_MCCB / _ISOLATOR / _DB / _MFM / _SPD / _LAMPS / _EARTH, or YOUR blocks: *Choose my CAD blocks file (DXF)* - your schematic / blocks drawing saved as DXF from AutoCAD; blocks are matched to the symbols by name (any match can be changed), the DXF is then a copy of your file with the schematic below your drawing, your blocks at your drawing's scale, attributes filled where the tag fits (RATING, POLE, TYPE, KA, NAME, TCL, CABLE, ECC, SPD), your text style and dashed line type). Values come from what the schedule shows (columns found by heading), the circuits as fallback. The output window shows a preview of each schematic, also saved as <board> - preview.svg. Nothing in the model is changed |
| Batch Export.pushbutton | JR Tools window with live preview: exports PDF, DWG and prints from many models in the background: pick links to load and saved sheet sets |
| Quick Print.pushbutton | Pick the model(s) and print with the last used printer, print setting and sheet sets (one confirmation) |

`Panel load formulas (starter).csv` is the sample formula sheet for Load
Calcs / the Calculations tab.

These files are generated - edit `PanelTools.extension/lib/panelsched/`
and run `python tools/build_standalone.py`.

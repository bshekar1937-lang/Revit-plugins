# Panel Tools (pyRevit extension)

Panel schedule tools for Revit 2024 (also 2023 - 2027).

## Install

1. Copy the whole `PanelTools.extension` folder somewhere permanent,
   e.g. `C:\pyRevit-extensions\PanelTools.extension`.
2. pyRevit tab -> Settings -> Custom Extension Directories -> add the folder
   that *contains* `PanelTools.extension` (here `C:\pyRevit-extensions`).
3. Save settings and **restart Revit** (after an earlier failed load a
   Reload is not enough). A **Panel Schedules** panel appears on the
   existing **pyRevit** tab.

The panel goes on the pyRevit tab on purpose: Revit allows only about 20
add-in tabs, and when that limit is reached a new tab cannot be created
(pyRevit then reports "UI build error ... Unexpected tab"). If you have room
and prefer an own tab, rename the folder `pyRevit.tab` to e.g.
`Panel Tools.tab`.

## Buttons

| Button | What it does |
|---|---|
| **Panel Tools** | All tools in one window with tabs (start here) |
| Template Editor | Template tools from a menu. Import (.xlsx / .csv) now also adds the rows and columns the file has and the template lacks, and applies the file's merged cells (`<merged>`). With `EXACT` for a section (layout sheet row `EXACT`, section name; or `#EXACT` in a CSV) it also removes trailing rows / columns the file does not have, so the template takes the file's shape |
| Schedule Manager | Switch / create schedules, auto by panel name |
| Bulk Delete Templates | Delete templates, skip or reassign used ones |
| Load Calcs | Your formulas from an Excel sheet, written to panel / circuit parameters |
| MDB Review Fixes | Applies the MDB review mark-up to templates and schedules in one go (settings at the top of lib/panelsched/review.py) |
| Copy Format | One JR Tools window with a live before / after preview. **MDB layout** (approved image): adds the title rows (<Project Name> / <Project Code>, MAIN DISTRIBUTION BOARD SCHEDULE - <Panel Name>), standard TCL / DF / MDL / ODF / TDL and TOTAL LOAD PER PHASE labels and the note row - only where missing - then the JR look; formulas a template lacks are listed (a script cannot create them). Makes DB / SMDB / other panel schedules look like your MDB one: copies fonts, text colours, fills, alignment and borders from one template or schedule to many (matched by heading text, parameter and column heading). Also the JR standard look (black on white, pale blue headings and labels, pale amber key totals, thick outline - for all MDB / SMDB / DB templates), Copy top rows (e.g. the <Project Name> / <Project Code> title rows of the MDB added to the top of DB / SMDB templates, text size of your choice), Tidy text (one size / font / alignment for all labels of a kind, e.g. footer totals), and Fit text: labels that wrap get a wider cell (width borrowed from columns with room), else slightly smaller text or a taller row. Contents and formulas are not changed **Shading**: one fill colour (presets or #RRGGBB) for the header (title rows, panel info, INCOMING, OUTGOING column headings) and the totals block (TCL / DF / MDL / ODF / TDL + note row), every other cell white - only the fill changes. **Units**: number format of the load cells (True Load, Apparent Load, phase loads, TCL / TDL, own kVA parameters) per board type, e.g. kW / kVA with 2 decimals for MDB / SMDB and W / VA for DB / LDB / PDB / EDB - board type from the template / panel name (shown in [ ] in the list); project units stay as they are, only the number format changes (combined-parameter cells keep the project units and are listed). **Column parameters**: makes shared parameters with the same settings as one you already use (default `JAC_EL_LS_CableType`: data type, instance, "group parameter under", categories - plus Electrical Circuits) for template columns whose heading has the given words (default BREAKER RATING -> `JAC_EL_LS_BreakerRating`, NO OF RUNS -> `JAC_EL_LS_NoOfRuns`, NO OF CORES -> `JAC_EL_LS_NoOfCores`, PHASE CABLE SIZE -> `JAC_EL_LS_PhaseCableSize`, ECC CABLE SIZE -> `JAC_EL_LS_ECCCableSize`; a heading matches when it has every word; columns not listed, e.g. FAULT DUTY / ELCB, are not touched), links the column cells, re-applies the template to its schedules and copies what the columns showed before into the new parameters (empty ones only). New definitions go into the model parameter's group of your shared parameter file (read-only file -> `%APPDATA%\JR Tools\JR_Tools_Shared_Parameters.txt`). **Fix lines**: every cell gets its border lines (blank, merged and title cells too; only missing ones by default) with a thick outline round the table; *Tick templates with missing lines* finds the templates that need it, and the preview draws the real lines (pale = missing). **ELS rating (DB / LDB / PDB / EDB)**: writes one value, e.g. `30 mA`, into the circuit parameter shown in the ELS RATING column (default `ELS Rating`) for every circuit of the ticked panel schedules - choose the board types with tick boxes: DB, LDB, PDB, EDB, ELDB, EPDB (recognised by panel name; MDB / SMDB / ESMDB never). Options: spares too, add a spare in empty rows so every row shows the value, spaces too, overwrite or only empty. Text parameters get the text as typed, Electrical Current parameters 0.03 A. If the parameter is missing it is added to Electrical Circuits (an existing project parameter gets the category, else a Text shared parameter from your shared parameter file or `%APPDATA%\JR Tools\JR_Tools_Shared_Parameters.txt`), and an empty ELS RATING column in the template is linked to it |
| Column Parameters | One click for the five columns only: BREAKER RATING, NO OF RUNS, NO OF CORES, PHASE CABLE SIZE, ECC CABLE SIZE get shared parameters with the same settings as `JAC_EL_LS_CableType`, on Electrical Circuits + Electrical Equipment (`JAC_EL_LS_BreakerRating`, `_NoOfRuns`, `_NoOfCores`, `_PhaseCableSize`, `_ECCCableSize`), linked in the ticked templates (headings over one or two rows, e.g. PHASE CABLE / SIZE (mm²); when a heading is not found the report lists the headings each template has, and the parameters can be added without changing any template); what the columns showed is copied into them first, then the templates are re-applied. FAULT DUTY / ELCB and other columns are not touched |
| Cable Data | Excel cable schedule -> circuit parameters. Pick the workbook (.xlsx / .xlsm, or .csv; read directly, Excel need not be installed). Every sheet with a CIRCUIT/FEEDER NO. (or CIRCUIT NO. / FEEDER NO. / LOAD NAME) heading and cable columns below it is found - the heading row may be under title lines; if several sheets qualify you tick which (the "Cable" sheet is ticked first). Columns by heading words (units like (mm²) / (A) ignored): PHASE CABLE SIZE -> `JAC_EL_LS_PhaseCableSize`, ECC CABLE SIZE -> `JAC_EL_LS_ECCCableSize`, CABLE TYPE -> `JAC_EL_LS_CableType`, NO OF RUNS -> `JAC_EL_LS_NoOfRuns`, NO OF CORES -> `JAC_EL_LS_NoOfCores`, BREAKER RATING -> `JAC_EL_LS_BreakerRating`. Each feeder is matched to the circuits whose Load Name is the same (BB-C1-05, MCC-C1-B01-02 ...; case, spaces and dashes ignored; SPARE / SPACE skipped); a name used by several circuits writes to all of them. Text parameters get the text, Integer the number, Number / Current parameters the value in the project units. Empty Excel cells never clear a Revit value. Options: overwrite values already in Revit (off = fill empty ones only), add missing parameters with the settings of `JAC_EL_LS_CableType` on Electrical Circuits + Equipment. Report: every Excel row with the Revit circuits (panel : number), values written / unchanged, problems, feeders not found with the closest Revit names, feeders listed twice in Excel (the lower row wins). The schedules show the values where their columns use these parameters (Column Parameters button). One undo step |
| Batch Export | JR Tools window with live preview; exports PDF, DWG and prints from many models without opening them on screen; choose links to load and saved sheet sets |
| Quick Print | Pick the model(s) and print; all links loaded, last used printer / print setting / sheet sets, one confirmation |

All buttons share the code in `lib/panelsched/`:

- `editor.py` - Excel CSV export/import, column editor, copy layout, bulk
  formatting (incl. borders), grid editor, list available parameters
- `manager.py` - switch schedules, create missing, auto by panel name
- `delete.py` - bulk delete with reassign
- `calc.py` - load calculations from a formula sheet
- `hub.py` - the tabbed Panel Tools window

## Load calculations (diversified load etc.)

Revit cannot create formulas in panel schedules from a script, so Panel
Tools calculates them itself. Start from
`Panel load formulas (starter).csv` (or *New starter sheet* in the
Calculations tab), edit it in Excel and save as CSV UTF-8:

| Enabled | Applies to | Target parameter | Formula | Unit | Decimals |
|---|---|---|---|---|---|
| Yes | Panel | JAC_EL_TCL_kVA | `{Total Connected:kVA}` | kVA | 2 |
| Yes | Panel | JAC_EL_TDL_kVA | `{JAC_EL_MDL_kVA} * {JAC_EL_OverallDiversityFactor}` | kVA | 2 |
| Yes | Circuit | JAC_EL_DesignCurrent_A | `if({Number of Poles} = 3, {Apparent Load:VA} / (sqrt(3) * 400), {Apparent Load:VA} / 230)` | A | 1 |

- `{Parameter}` or `{Parameter:kVA}` (units VA kVA W kW A kA V mm m);
  `{@RBS_ELEC_PANEL_TOTALLOAD_PARAM}` for a built-in parameter in any
  Revit language.
- `+ - * / ^ ( )`, comparisons, `sqrt abs round min max ceil floor`,
  `if(condition, yes, no)`, and for panel rows `sum_circuits(...)`,
  `max_circuits(...)`, `count_circuits()`.
- Rows run top to bottom and can use earlier targets; circuit rows run
  before panel rows.
- Target parameters must exist: add them as shared parameters to
  Electrical Equipment (panel rows) or Electrical Circuits (circuit rows),
  then show them in templates as `{Target parameter}`.
- Never start a formula with `=` in Excel.

Every action shows its changes first and is a single Undo (Ctrl+Z).
Test on a copy of a project first.

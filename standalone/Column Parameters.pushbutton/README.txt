COLUMN PARAMETERS - pick the shared parameter of each column
============================================================
Copy Format 2026-12-17 v57 (stand-alone pyRevit button, IronPython or CPython)

WHAT IT DOES
  For each column of the circuit table of your panel schedule templates
  you choose the parameter it should show. Apply makes it a shared
  parameter with the SAME settings as JAC_EL_LS_CableType (Text, Instance,
  same "group parameter under") on Electrical Circuits + Electrical
  Equipment, and links every circuit cell of that column to it.
  The HEADER gets it too: the row(s) under the column headings (the
  INCOMER row) - the cell under the same column is linked to the same
  parameter, on Electrical Equipment, so it shows the panel's value.
  Rows above the headings (Panel Tag No., Busbar Rating, Fault Rating ...)
  and labels like "INCOMER :" are not touched.
  Two tick boxes (both ticked to start) say where the parameter goes:
    [x] Circuit rows - Electrical Circuits (each circuit's value)
    [x] Header - INCOMER row - Electrical Equipment (the panel's value)
  Untick one to link only the other; the preview follows the ticks.
  Nothing changes until you click Apply. One undo step (Ctrl+Z).

INSTALL
  Copy the folder "Column Parameters.pushbutton" into a panel of your
  pyRevit extension (e.g. ...\PanelTools.extension\pyRevit.tab\
  Panel Schedules.panel) and reload pyRevit. script.py needs no other files.

USE
  Click Column Parameters. A window opens:
    LEFT    every panel schedule template. Ticked = a column gets a new
            parameter. Click one to see it.
    MIDDLE  a drawing of the template:
              amber  the cell gets the parameter you picked
              green  already that parameter
              blue   the column whose list you are in
            Point at a coloured cell: what it shows now and after.
            The header cells (INCOMER row) are coloured the same way.
    RIGHT   every column: "Column 5  NO. CABLES..", what it shows now
            (and "header: ..." = what its INCOMER cell shows now),
            and a list. Pick the parameter, type a new name (it is made
            like JAC_EL_LS_CableType), or "(leave as it is)".
            The lists start with what was found:
              - the parameter its cells already name (<JCB_LS_P1-Name>,
                <JAC_EL_LS_ShortCircuitRating> ...)
              - else the heading:
                  BREAKER RATING                -> JAC_EL_LS_BreakerRating
                  NO OF RUNS / NO. CABLES       -> JAC_EL_LS_NoOfRuns
                  NO OF CORES / CORES           -> JAC_EL_LS_NoOfCores
                  PHASE CABLE SIZE / WIRE SIZE  -> JAC_EL_LS_PhaseCableSize
                  ECC CABLE SIZE / ECCSIZE      -> JAC_EL_LS_ECCCableSize
            Buttons: As found / Leave all / Same in the ticked templates
            (copies your choices to the ticked templates that have the
            same heading in the same column).
  Options under the list:
    - copy what the columns show now (40 A, 4C, 6.00 mm ...) into the new
      parameters - empty ones only
    - re-apply the templates to their schedules (text typed by hand into
      schedule cells is lost)
    - also add the five JAC_EL_LS and the 24 JCB_LS_P1..P8 parameters to
      Electrical Circuits + Equipment where no column uses them
  Click Apply. The output window lists every column: cells linked, and how
  many the saved template really kept.

NOTES
  - Columns left on "(leave as it is)" and unticked templates are not
    touched. Headings are never changed.
  - A parameter already in the project keeps its data type; only Electrical
    Circuits / Equipment are added if missing.
  - New definitions are written to your shared parameter file (the group of
    JAC_EL_LS_CableType); if that file is read-only, to
    %APPDATA%\JR Tools\JR_Tools_Shared_Parameters.txt.
  - If the window cannot open, the older plain lists are used.

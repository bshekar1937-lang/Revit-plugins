LOAD DATA - Excel -> TCL / DEMAND FACTOR / MDL in Revit

Install: copy the "Load Data.pushbutton" folder (script.py + icons) into
your pyRevit panel folder, then pyRevit > Reload.

Run: pick the Excel (.xlsx / .xlsm / .csv; Excel itself is not needed).
The sheet needs a name column and load columns:

  name column : EQUIPMENT/ FEEDER REFERENCE, FEEDER NO., CIRCUIT NO.,
                LOAD NAME, PANEL NAME or BOARD NAME
  TCL (kVA)   -> JAC_EL_TCL_kVA      (a plain "TCL" column counts as kVA)
  TCL (kW)    -> JAC_EL_TCL_kW
  DEMAND FACTOR -> JAC_EL_DemandFactor
  MDL (kVA)   -> JAC_EL_MDL_kVA      (also MAXIMUM DEMAND LOAD; plain MDL = kVA)
  MDL (kW)    -> JAC_EL_MDL_kW

Where the values go:
  * Electrical equipment whose Panel Name is the name -> the board's own
    values (its board row: a row with a value in a BUSBAR / SPD / DEMAND
    FACTOR column; else any row with that name)
  * Circuits whose Load Name is the name -> the feeder's values (a row
    without those, else any row with that name)
Names match ignoring case, spaces and dashes. Spare / space rows are
skipped; empty cells never clear a Revit value; "142.44 kVA" is read as
142.44.

Options in the dialog: write to circuits, write to equipment, overwrite
values already in Revit, add missing parameters (made like
JAC_EL_LS_CableType - text, instance, Electrical Circuits + Equipment). If
you already have number parameters with those names, they are filled as
numbers.

The Schematics summary sheet (summary-schematics-<date>.xlsx) can be read
as it is: correct TCL / MDL there and run Load Data.
One undo step (Ctrl+Z). The output window lists every row and where it
went (and names not found, with the closest Revit names).

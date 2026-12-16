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

The JR Tools window (same look as Batch Export) shows it all on one
screen: 1 the Excel file (... to change it - the last one opens again),
2 the sheets to read, 3 the columns found and the parameter each goes to,
4 write to equipment / circuits, overwrite values already in Revit, add
missing parameters (made like JAC_EL_LS_CableType - text, instance,
Electrical Circuits + Equipment; existing number parameters with those
names are filled as numbers). The preview counts the names and the boards /
circuits found in Revit and lists the names not found - before anything is
written. WRITE TO REVIT writes them. If the window can not open, the plain
pyRevit dialogs are used.

The Schematics summary sheet (summary-schematics-<date>.xlsx) can be read
as it is: correct TCL / MDL there and run Load Data.
One undo step (Ctrl+Z). The output window lists every row and where it
went (and names not found, with the closest Revit names).

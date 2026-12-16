Cable Data - stand-alone pyRevit button (Revit 2024, pyRevit)
================================================================
Copy the folder "Cable Data.pushbutton" into any panel of your pyRevit
extension and pyRevit > Reload. script.py needs no other files.

Excel cable schedule -> JAC_EL_LS_ parameters (PhaseCableSize, CableType,
NoOfRuns, NoOfCores, ECCCableSize, BreakerRating) of the electrical
circuits with that Load Name - and of a board's equipment for its own row
(MDB-C1-B02-01 ... = its INCOMING row).

The JR Tools window (same look as Batch Export):
  1 EXCEL FILE     the last file opens again; ... to pick another
  2 SHEETS         tick the sheets to read (the sheet named CABLE first)
  3 COLUMNS FOUND  each Excel heading and the parameter it goes to
  4 OPTIONS        overwrite values already in Revit / add missing
                   parameters / board rows also to the board's equipment
  PREVIEW          feeders, found in Revit, not found (listed by name)
WRITE TO REVIT writes them - one undo step (Ctrl+Z). The output window lists
every row. If the window can not open, the plain pyRevit dialogs are used.

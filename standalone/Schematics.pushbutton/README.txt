Schematics - stand-alone pyRevit button (Revit 2024, pyRevit)
=================================================================

Install
  Copy the folder "Schematics.pushbutton" into any panel of your pyRevit
  extension, e.g.
    %APPDATA%\pyRevit\Extensions\<Your>.extension\<Tab>.tab\<Panel>.panel\
  then pyRevit > Reload. script.py needs no other files.

Use
  1. Select the boards: panels in a view, their panel schedules in the
     Project Browser, or just open one panel schedule.
  2. Click Schematics. "Pick boards from a list" for others: the drop-down
     at the top shows All boards / SMDB / MDB / DB / Other (board type from
     the name: SMDB, ESMDB | MDB, EMDB, MSB | DB, LDB, PDB, EDB, ELDB, EPDB);
     ticks are kept when you switch it. "Choose folder" for where the files
     go, then Create.
  3. The output window shows a preview of every board's schematic and the
     summary rows. The folder gets:
       summary-schematics-<date>.xlsx   one sheet per board
       <board> - schematic.dxf          AutoCAD single-line schematic
       <board> - preview.svg            the preview (opens in a browser)
       schematics-<date>.dxf            all boards stacked (2+ boards)
  4. Open the DXF in AutoCAD, or Insert / copy-paste it into your drawing.

Nothing in the Revit model is changed.

Symbols are AutoCAD blocks: JR_SCH_MCCB, JR_SCH_ISOLATOR, JR_SCH_DB,
JR_SCH_MFM, JR_SCH_SPD, JR_SCH_LAMPS, JR_SCH_EARTH. When the drawing you
paste into already has blocks with those names, AutoCAD uses your blocks.
Text conventions (60Hz, Cu/XLPE/LSZH, Cu/LSZH ECC, MCCB, Type 2, kW on the
drawing) are settings at the top of script.py.

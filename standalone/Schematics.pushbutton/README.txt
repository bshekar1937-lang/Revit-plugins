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
     go.
  3. Your own blocks (once): "Choose my CAD blocks file (DXF)" and pick
     your schematic / blocks drawing. Revit can not read a DWG, so save it
     once from AutoCAD as DXF: SAVEAS -> file type "AutoCAD 2018 DXF"
     (same folder, same name - if you pick the .dwg, the .dxf next to it is
     used). The tool reads all blocks of the file and matches them to the
     symbols by name:
       MCCB / breaker      MCCB, MCB, ACB, BREAKER, CB ...
       Isolator            ISOLATOR, ISO, SWITCH, DISCONNECT
       DB                  DB, SMDB, PDB, PANEL, BOARD
       MFM meter           MFM, METER, KWH, CT
       SPD                 SPD, SURGE, ARREST
       Indicator lamps     LAMP, INDICATOR, RYB
       Earth bar           EARTH, GROUND, GND, EB
     Click a symbol to change its block (the list shows every block with
     its size, attributes and how often your drawing uses it; the likely
     ones first) or set it back to "(built-in symbol)". The output window
     then shows the symbols side by side. File and choices are remembered;
     "Match my blocks to the symbols" changes them later, the switch
     "Use my CAD blocks" turns them off.
  4. Create. The output window shows a preview of every board's schematic
     and the summary rows. The folder gets:
       summary-schematics-<date>.xlsx   all boards on one sheet (Sheet1):
                                        per board its row (bold) then
                                        its ways, then the next board
       <board> - schematic.dxf          AutoCAD single-line schematic
       <board> - preview.svg            the preview (opens in a browser)
       schematics-<date>.dxf            all boards stacked (2+ boards)
     (switches: "DXF - one file per board", "DXF - all boards in one file")
  5. Open the DXF in AutoCAD.

With your blocks the DXF is a copy of your blocks file with the schematic
placed below your drawing:
  - your blocks, inserted at the scale your drawing uses them; the point on
    the line is found from the block (bottom of the line through an MCCB /
    isolator / DB, top of the SPD / earth bar, centre of the MFM's CT ring,
    left of the lamps), so the base point need not be on the line;
  - their attributes filled where the tag fits: RATING / AMP / TRIP ->
    100A, POLE -> TP, TYPE -> MCCB, KA / FAULT -> 36kA, NAME / LOAD / DESC
    -> load name, TCL / KW / KVA -> 23.41 kW, CABLE -> cable, ECC -> ECC,
    SPD / TYPE on the SPD -> Type 2. Text that went into an attribute is
    not written again; a load name too long for one line is written as
    text above the symbol instead;
  - sized to your drawing's usual text height, in your text style
    (Standard), on layers JR-SCH-*, the outline in your DASHED line type;
  - your file's own drawing, layouts and settings stay as they are, and
    your blocks file itself is not changed.
Tip: a DXF with only the blocks (model space empty) gives clean files.
Symbols without a block of yours are drawn with the built-in symbol.

Nothing in the Revit model is changed.

Without a blocks file the symbols are the built-in AutoCAD blocks:
JR_SCH_MCCB, JR_SCH_ISOLATOR, JR_SCH_DB, JR_SCH_MFM, JR_SCH_SPD,
JR_SCH_LAMPS, JR_SCH_EARTH.
Text conventions (60Hz, Cu/XLPE/LSZH, Cu/LSZH ECC, MCCB, Type 2, kW on the
drawing) are settings at the top of script.py.

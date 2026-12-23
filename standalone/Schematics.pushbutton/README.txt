Schematics - stand-alone pyRevit button (Revit 2024, pyRevit)
=================================================================

Install
  Copy the folder "Schematics.pushbutton" into any panel of your pyRevit
  extension, e.g.
    %APPDATA%\pyRevit\Extensions\<Your>.extension\<Tab>.tab\<Panel>.panel\
  then pyRevit > Reload. script.py needs no other files.

Window (JR Tools - same look as Batch Export)
  One screen: 1 BOARDS (tick list with All boards / SMDB / MDB / DB / Other
  drop-down, filter, "Selected in Revit"), 2 OUTPUT (Excel summary sheet,
  DXF per board, DXF all boards, folder, open the folder), 3 DRAWING (TCL /
  MDL in kVA or kW, demand factor, busbar width), 4 MY CAD BLOCKS (blocks
  DXF, use my blocks, "Match my blocks to the symbols ..."). The PREVIEW on
  the right shows the boards, the files that will be written and what goes
  on the drawing, and what is missing (yellow). CREATE SCHEMATICS runs it.
  Your choices are kept for next time (with nothing selected, the boards of
  last time are ticked). If the window can not open, the plain pyRevit
  dialog below is used.

All boards file in frames (v35)
  "All boards file in frames" (OUTPUT card, on by default): the boards go
  into the frame in rows, left to right; when a row is full the next row,
  when the frame is full the next frame (to the right). Every frame gets
  your table in its top right corner - the rows next to it stay clear of
  it. Frame and table are blocks of your blocks file: "Match my blocks" >
  "Sheet frame" and "Table in each frame" (names with FRAME / BORDER /
  TITLE / A1 and TABLE / LEGEND / NOTES are found by themselves). Is your
  table not a block yet: in AutoCAD select it, BLOCK, name it e.g.
  SCH_TABLE, save the DXF again. Without a frame block an A1 frame is
  drawn. The files per board are not framed.
Long cable texts (fire rated wording): the line between the dashed
outline and the load symbols is made as long as the longest cable / ECC
text of the board, so the text never runs into the isolator / DB symbol.
MCCB and isolator ratings are always written as text (40A) - a RATING
attribute of your MCCB / isolator block is left empty.

From my Excel (no panel schedule needed)
  DRAW FROM card at the top of the window: pick your Excel next to "My
  Excel" (or "Draw from my Excel") - the BOARDS list then shows the boards
  of your Excel; tick them and CREATE SCHEMATICS as usual. "Use the Revit
  panel schedules" goes back. The choice is kept for next time.
  Layout - the same as the summary sheet this button writes (Sheet1):
    Equipment/ Feeder Reference | Pole | A | Cable Size | ECC SIZE | TCL |
    MDL | Fed from/ Type of Outgoing | Location | Fault Duty | SPD Type |
    Busbar Detail | Breaker type | MFM | Starter | ELS
  - the board row: its name, 4P, incomer A, TCL, MDL, fed from, location,
    fault, SPD Type and Busbar Detail (the row with a Busbar Detail / SPD
    Type starts a new board);
  - its ways under it: Pole, A, cable "1 x 4c,10 mm2 Cu/XLPE/LSZH", ECC
    "1c,10 mm2 Cu/LSZH, ECC", TCL, MDL, type of outgoing 3P ISO / ISOLATOR
    (isolator), DB (DB symbol), SPARE (arrow); MFM / Starter / ELS as you
    typed them (empty = the criteria).
  TCL and MDL of the board row are drawn as they are (MDL / TCL = demand
  factor). Columns are found by their headings, in any order, on any sheet;
  without a heading row the A..P order above is assumed. Also read: one
  table per board with BOARD NAME, FED FROM, LOCATION, INCOMER (MCCB 100A
  4P), BUSBAR RATING, VOLTAGE, FAULT RATING, SPD TYPE above it (value after
  ':' or in the next cell) and TOTAL CONNECTED LOAD / DEMAND FACTOR /
  MAXIMUM DEMAND LOAD under it, columns LOAD NAME, BREAKER RATING, POLE,
  TCL (kVA) / (kW), NO OF RUNS, CORES, SIZE, ECC SIZE, ISOLATOR (A).
  "Make an Excel template" writes schematics-excel-template.xlsx (one
  sample board) into the folder and opens it.
  A busbar text "300A, 400V, 60Hz, TPN 35kA For 1 Sec" is drawn without
  the frequency.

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
     symbols by name and by how your drawing uses them (the texts next to
     each block where it is inserted):
       MCCB / breaker      MCCB, MCB, ACB, BREAKER, CB ... / "MCCB" beside it
       Isolator (load end) ISOLATOR, ISO, SWITCH / "TCL" just above it
       DB (load end)       DB, SMDB, PDB, PANEL, BOARD
       MFM meter           MFM, METER, KWH, CT / "MFM", "PMD" beside it
       SPD                 SPD, SURGE, ARREST / "SPD" beside it
       Indicator lamps     LAMP, INDICATOR, RYB
       Earth bar           EARTH, GROUND, GND, EB / "EARTH" beside it
       Incomer group       INCOMER, INCOMING, MAIN / "FED FROM" under it -
                           one block with MFM + MCCB + lamps; used on the
                           incomer in place of the three symbols
     A block with several symbols in it (e.g. your incomer group) is never
     used as a single symbol. Blocks from dynamic blocks count where their
     copies are used.
     The output window shows all blocks of the file as pictures (most used
     first, matched ones in blue). Click a symbol to change its block (the
     list shows every block with its size, attributes and how often your
     drawing uses it; the likely ones first) or set it back to
     "(built-in symbol)". Only what you pick by hand is remembered - the
     rest is matched again each time. "Match my blocks to the symbols"
     changes them later, the switch "Use my CAD blocks" turns them off.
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
    -> load name, TCL / KW / KVA -> 23.41 kVA, CABLE -> cable, ECC -> ECC,
    SPD / TYPE on the SPD -> Type 2. Text that went into an attribute is
    not written again; a load name too long for one line is written as
    text above the symbol instead;
  - drawn like your drawing - taken from a finished schematic in it:
      busbar        the line your breakers sit on: its layer, colour,
                    lineweight and width (a plain line if yours is one;
                    a polyline with its width; an outlined or filled bar
                    drawn the same way)
      feeder lines  the lines going up from your breakers: layer etc.
      board outline the dashed closed polyline around your breakers:
                    layer, linetype, colour
      texts         the layer and colour of your TCL / MCCB / FED FROM
                    texts; the font most used (also a font set inside
                    MTEXT); each text's height (TCL, MCCB, cable, busbar,
                    board box, FED FROM) and width factor
      cable wording e.g. "1 x 4C x 25 SQ.MM CU/XLPE/LSZH CABLE" and
                    "1C x 16 SQ.MM CU ECC" - the same pattern with this
                    way's runs / cores / sizes; "Fire Rated" wording only
                    on emergency boards (EMCC, EMDB, ESMDB, EDB ...)
      labels        your SPD MCB text (e.g. "63A, 3P MCB") and earth bar
                    text (e.g. "TO EARTH BAR", below it)
      symbols       each block on the layer your drawing puts it
      placing       the board outline's bottom where yours crosses your
                    incomer group (e.g. between the lamps and the feed
                    end); the earth bar on the outline's corner as yours
                    (its E end on the right edge, legs through the
                    bottom); texts your SPD block writes itself (63A, 3P
                    MCB, SPD) are not written again - only the rest
                    (Type 2) is added under them
    What was taken is listed in the output window ("Taken from your
    drawing"). Where your drawing has none of it: layers JR-SCH-*, the
    plain dashed line type your drawing uses most (else DASHED / HIDDEN),
    the text style your drawing uses most;
  - your file's own drawing, layouts and settings stay as they are, and
    your blocks file itself is not changed.
Tip: keep one finished schematic of yours in the file - its busbar,
outline, texts and cable wording are what gets copied.
Symbols without a block of yours are drawn with the built-in symbol.

Busbar width: the button "Busbar width (as my drawing)" sets it by hand -
type the width AutoCAD shows for your busbar (Properties > Global width),
in your drawing's units (without a blocks file: mm); 0 = a plain line;
empty = as your drawing again. The output window says what was used
("busbar: ... width ..." or "busbar width ... (your setting)"); when your
drawing's busbar is not found it says so and 0.8 is used.

MDL (Excel and the board box): MDL = TCL x demand factor. The demand
factor is, in this order:
  1. the button "Demand factor (as the schedule)" when you set it - one
     number for all boards (0.8 or 80%), or by the start of the board
     name: SMDB=0.6; DB=0.8; MDB=0.7 (a board matching none of them uses
     2. - 4.); empty = as the schedule again;
  2. what the panel schedule shows next to DEMAND FACTOR / DF (also when a
     ':' or unit cell is between), or else MDL / TCL as it shows them
     (MAXIMUM DEMAND LOAD (MDL), Total Est. Demand / TOTAL CONNECTED LOAD
     (TCL), Total Conn. Load; VA / W turned into kVA / kW);
  3. a demand factor or MDL parameter of the board (JAC_EL_DemandFactor,
     JAC_EL_MDL_kVA ...; not the overall diversity factor);
  4. Revit's own Total Demand Factor (from the load classifications).
When none gives a demand factor below 1, MDL = TCL and the output window
says so. For each board the output window shows "MDL = TCL x 0.6 = ...
(demand factor from ...)".

MFM / Starter / ELS (Excel columns and the schematic) - the outgoing
criteria. A load is recognised by the tags in its name (FAHU-01 -> FAHU;
a tag must match exactly, CSEF is not SEF), else in its REMARKS.
  MFM      YES when TCL > 10 kW. NO on HVAC / MECH loads (FAHU, AHU, fans,
           pumps, CHWP, ACCU ...) and on every way of an MCC panel (MCC in
           the name) or a kitchen SMDB (KITCHEN in its name or location, an
           SMDB named ...-K2, or most of its loads kitchen equipment) -
           those have one MFM at the incomer. Spares / spaces NO. The
           board row says YES (the incomer MFM).
  Starter  what the REMARKS column says (DOL, STAR DELTA, SOFT STARTER,
           VFD), else VFD for FAHU, AHU, MAHU, CHWP, KEU, SPF, HWP; fans
           (SEF, SMF, CSEF, LWPF, GEAF, BEAF, DPEF, FPEF, CMAF, GMAF ...),
           pumps and motors DOL up to 3.7 kW, STAR-DELTA above; NO for
           loads without a motor (ACCU, CRAC, lifts: own controls).
  ELS      ELS1 HVAC (FAHU, AHU, MAHU, KEU, CRAC, ACCU, SMF, CMAF, GMAF),
           ELS2 lifts / elevators, ELS3 CHWP, ELS fire fans (LWPF, SPF,
           CSEF, GEAF, BEAF, SEF, DPEF, FPEF), NO all others.
On the schematic each way shows, upwards from its MCCB: the MFM, a box with
the starter (VFD, DOL ...) and a box with the ELS (ELS1 ...) - each kind at
one height on the board, only where a way has one. The output window shows
per board what the criteria gave. The tag lists and the 10 kW / 3.7 kW
limits are settings at the top of the script (MFM_ABOVE_KW, DOL_UP_TO_KW,
VFD_TAGS, FAN_TAGS, ELS1_TAGS ...).

Names at the top of each way: the schedule's name column
(CIRCUIT/FEEDER/SMDB/DB No. = the circuit's Load Name). The CIRCUIT NO.
column (RYB1, R1, L1-3 ...) is never used as the name. The same name goes
into the Excel "Equipment/ Feeder Reference" column.

Cable text: the cable on the left of each outgoing line, the ECC on the
right (reading upwards), centred on the line between the dashed outline and
the load symbol, from the schedule columns NO OF RUNS / CORES /
PHASE CABLE SIZE / ECC CABLE SIZE - fill them with "Cable Data" first.
When a board's schedule shows no value there (empty cell, or its template
has no such column - e.g. an MCC template), the circuit's own parameters
are read: JAC_EL_LS_PhaseCableSize, JAC_EL_LS_NoOfRuns,
JAC_EL_LS_NoOfCores, JAC_EL_LS_ECCCableSize. Ways that still have no cable
size are listed in the output window with the reason (the schedule column
is empty / missing and the circuit has no value - then the feeder is not
in your Cable Data Excel, or its name there differs from the Load Name).
Breaker rating (A column): what the schedule shows ('1 x 40A' reads 40);
not shown or below 2 A (e.g. 1) -> JAC_EL_LS_BreakerRating, else the
circuit's Rating; the output window lists the ways where that happened.
Spaces are drawn like spares (arrow and their MCCB).
Busbar voltage: from the schedule header (e.g. 400/230V), else the board's
distribution system, else its feeding circuit.
The outgoing MCCBs (with their MFM, starter and ELS boxes) sit in the
middle between the busbar and the dashed outline, all at one height.
The incomer (MFM, MCCB, lamps, FED FROM) and the SPD sit in the middle of
the busbar, between the two middle ways (on small boards to the right of
the board box and the busbar text).
The incomer shows type, rating and poles only (MCCB / 20A / TP) - no kA
(a KA attribute of your incomer block is left empty). The busbar text is
"125A, 400V, TPN 36kA For 1 Sec" - no frequency.

Nothing in the Revit model is changed.

Without a blocks file the symbols are the built-in AutoCAD blocks:
JR_SCH_MCCB, JR_SCH_ISOLATOR, JR_SCH_DB, JR_SCH_MFM, JR_SCH_SPD,
JR_SCH_LAMPS, JR_SCH_EARTH.
TCL / MDL on the drawing (TCL : 9.30 kVA above each load, TCL = / MDL =
in the board box): in kVA - the switch "TCL / MDL on the drawing in kVA
(off: kW)" in the dialog gives kW instead. A load with no kVA value shows
its kW (and the other way round). The Excel sheet is in kVA either way.
A TCL / MDL that the schedule shows in kW (the label, the value or the unit
cell next to it says kW) is not taken as kVA: it is turned into kVA with
the board's power factor (its loads' kW / kVA from Revit) - the output
window says so. When Revit gives the same kVA as kW (power factor 1 on the
loads) the output window says that too: set the loads' power factor in
Revit for a kVA that differs from kW.
The panel schedule always comes first: TOTAL CONNECTED LOAD (TCL), DEMAND
FACTOR and MAXIMUM DEMAND LOAD (MDL) are drawn as the schedule shows them.
The Demand factor setting is only used for boards whose schedule shows no
DEMAND FACTOR / MDL.
TCL / MDL of the board come from the panel schedule in kVA: a value right
of its label (TCL : 36.60 kVA) or under its heading (TCL(KVA) / MDL (KVA) /
TOTAL (kVA) with the number in the row below). A kVA value is used before
a kW one; a TOTAL under a DEMAND / MDL group heading is the MDL.
Schedules whose values sit one row below (or above) their labels (TCL row
empty, 164.73 next to DEMAND FACTOR, 0.62 next to MDL ...) are read right:
the values are matched to the labels where they fit together (demand
factor 0 - 1, MDL = TCL x DF) - here TCL 164.73, DF 0.62, MDL 102.65.
Also when the value cells are merged over two rows and sit half a row
lower than the labels. If DEMAND FACTOR / MDL are still not found, the
output window shows those schedule rows as read - send them.
TCL / DEMAND FACTOR / MDL rows can be anywhere: header, footer, summary or
under the circuits at the bottom of the schedule body. Your own rows come
before Revit's Summary values (Total Demand Factor, Total Est. Demand). A
NOTE row under the circuits (TCL SHALL INCLUDE ...) is not read as a column
heading.
The isolator at each load shows its rating to the right of the symbol
(40A): the circuit's Isolator Rating parameter when it has one, else the
way's breaker rating. Not drawn when your isolator block has a RATING
attribute (it is filled instead) or for DB loads.
Cable columns of the schedule are found by the parameter they show
(JAC_EL_LS_NoOfRuns, JAC_EL_LS_PhaseCableSize, JAC_EL_LS_ECCCableSize,
JAC_EL_LS_NoOfCores ...), whatever the heading says - also headings like
CABLE SIZE / 2/3/4 Core (mm2) and ECC SIZE / 1C (mm2). Without a cores
value the poles give it: TP / TPN -> 4c, SP / DP -> 2c.
Cable / ECC sizes: the schedule's cells, else the circuit's JAC_EL_LS_
parameters (Cable Data), else Revit's own Wire Size of the circuit (metric:
'3-10 mm2, 1-10 mm2, 1-10 mm2' -> 1 x 4c,10 mm2 + ECC 10 mm2; number of sets
as the runs). An AWG Wire Size is turned into the metric size used for it
(next standard mm2): '3-#8, 1-#8, 1-#10' -> 1 x 4c,10 mm2 + ECC 6 mm2
(#14 2.5, #12 4, #10 6, #8 10, #6 16, #4 25, #2 35, 1/0 70, 4/0 120 ...).
The output window lists which ways took which ('(AWG -> mm2)').
The board box (name, TCL, MDL, LOC) sits at the bottom left of the dashed
outline. With your incomer group block the dashed outline crosses the group
just above its cable break ~ (under the R Y B lamps), so the ~ is outside
the board, then FED FROM below it (no extra tick). A group without a ~ at
its end: the outline crosses it where it does in your drawing. When the
board box has no room on the left it goes right of the SPD.
The board box leaves room around its text (also for bigger / Arial fonts);
FED FROM sits below the incoming line's end, clear of the dashed outline.
The circuit line stops at the starter / ELS boxes (VFD, ELS1 ...) and goes
on above them - it no longer runs through the box and its text.
Text conventions (Cu/XLPE/LSZH, Cu/LSZH ECC, MCCB, Type 2) are
settings at the top of script.py.

v36 - USMDB / UPS fed boards
---------------------------
A way feeding a UPS fed board (USMDB, UDB, UPSDB ... in its name, or UPS in
the type of outgoing / remarks) is drawn like your ESMDB drawings:
  * two feeders side by side, each with its MCCB and MFM - the left MFM and
    MCCB text on the left, the right ones on the right
  * a UPS box just above the dashed outline, with its size to the left:
    10kVA / 30 MIN / BACKUP
  * both lines up to the USMDB symbol (box with a bow tie), cable left,
    ECC right, TCL and name on top
Two rows with the same USMDB name one after the other (UPS input + bypass)
give the two feeders their own MCCB ratings; one row gives both the same.
UPS size = the next size at or above TCL x 1.1 (7 kVA -> 10kVA,
44.44 -> 50kVA). Write "UPS 60kVA" in the remarks to give your own size.
Your own USMDB block can be picked in the blocks window (UPS fed board).

v37 - one feeder to a USMDB
---------------------------
DRAWING card: tick "USMDB / UPS fed boards: one feeder only" when only one
MCCB + MFM line goes to the UPS (not ticked: two lines, as v36). The setting
is kept for next time. Excel runner: UPS_FEEDERS = 1 in
schematics_settings.txt.

v38 - pick boards by type
-------------------------
BOARDS card: a tick box per board type found in your boards - ESMDB, SMDB,
EMDB, MDB, MCC, DB, EDB ... (from the board name). Tick a type for all its
boards, untick it to clear them (half ticked = some of them). Or tick
single boards in the list, e.g. one SMDB only. The drop-down shows one type
at a time. From your Excel nothing is ticked the first time; your ticks
are kept for next time.

v39 - USMDB arrangement as the Cluster B3 drawing
-------------------------------------------------
A USMDB / UPS fed way now:
  * two feeders, each in its own way place with its MCCB and MFM as any
    way (texts right)
  * both up to one UPS box above the dashed outline, across both feeders:
    "UPS 50kVA" and the UPS name (UPS-B3-B02-01) inside
  * one line from the box up to the USMDB symbol, cable left / ECC right
  * name, TCL and MDL on top
UPS size = the next size at or above TCL x 1.25 (14 -> 20, 33.56 -> 50,
44.44 -> 60 kVA); "UPS 60kVA" in the remarks gives your own.
UPS name = a UPS-... name in the remarks / type of outgoing (e.g.
UPS-B3-B02-01), else from the board name (USMDB-B3-B01-01 ->
UPS-B3-B01-01).
"One feeder only" (DRAWING card): one MCCB + MFM to the UPS box.

v40 - more than one Excel
-------------------------
DRAW FROM card: the "..." button takes several Excel files at once
(Ctrl + click / Shift + click in the file window). "Add another Excel" adds
files from another folder. The boards of all files are in one list (the
file name next to each board); tick the ones you want - one summary sheet
and one all-boards DXF for them all. A board name that is in two files gets
" (2)" for the second one. Remove a file: delete it from the My Excel box
and press "Read it again".

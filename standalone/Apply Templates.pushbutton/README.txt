APPLY TEMPLATES - panel schedule templates in one shot
=======================================================
Version 2026-12-17 v8 (stand-alone pyRevit button, IronPython or CPython)

INSTALL
  Copy the folder "Apply Templates.pushbutton" into a panel of your pyRevit
  extension (e.g. ...\PanelTools.extension\pyRevit.tab\Panel Schedules.panel)
  and reload pyRevit. script.py needs no other files.

USE
  1. Open the building project and click Apply Templates.
  2. Left: one row per kind of board - the start of the board name
     (SMDB, MDB, DB, LDB, EMCC, ESMDB ...; GF-DB-01 counts as DB), split
     into switchboards and panels. Each row has a template drop-down:
       - guessed from the template names: SMDB -> JAC_SMDB_V1,
         ESMDB -> the SMDB template (unless there is an ESMDB one),
         EMCC -> an MCC template, LDB -> JAC_DB-V01(LIGHTING),
         DB / PDB -> the POWER one;
       - else the template most of that kind already uses;
       - else "(leave as is)" - pick one, or leave those boards alone.
     "(keep its own template - re-apply it)": every board of that kind
     stays on the template it uses now (e.g. some SMDBs on SMDB MANUAL,
     others on SMDB AUTOMATIC) and that template is re-applied, so your
     template edits show - nothing is switched.
     Switchboards are offered only Switchboard templates, other panels
     Branch / Data templates. Your choices are remembered.
     Each kind has a tick box: untick it to leave those boards as they
     are (its drop-down is kept for next time). "Tick all" / "Untick all"
     above the list switch every kind at once - e.g. untick all, then
     tick only the two or three kinds you want to do.
  3. Tick what to do:
       - Create schedules for boards that have none
       - Switch schedules that use another template
       - Re-apply the template to schedules already on it
         (picks up changes made to the template)
       - Keep text typed in the schedules (on by default): text typed
         into a schedule's header, totals or footer - e.g. the TOTAL
         CONNECTED LOAD ... labels or a diversity factor of 1 - is read
         before switch / re-apply and written back afterwards, into the
         same cells, only where the template leaves the cell empty.
         Works the same whatever template is picked.
       - All boards, or Selected boards only (select boards or their panel
         schedules in Revit before you click the button)
  4. Right: the preview lists every board - template now, template after,
     action (green = create, amber = switch, blue = re-apply). Tick
     "Only boards that change" to see just those.
     RE-APPLY? column: one tick box per board, next to "Template now".
     Ticked = re-apply the template that board is on now (picks up your
     template edits, nothing is switched); unticked = leave the board as
     it is. "Show boards with:" lists only matching boards (e.g. SMDB);
     "Re-apply all listed" / "Untick all listed" set every listed board.
     PER BOARD: select boards in the preview (Ctrl / Shift + click),
     pick a template - or "(keep its own template - re-apply it)" - in
     the box above the list and click Set. That board's own pick wins
     over its kind's drop-down and the tick boxes (Kind shows "own
     pick"); "Use the kind's choice" removes it. Picks are remembered.
  5. Click "Apply (N changes)". Everything is done in one transaction:
     one Ctrl+Z undoes it all. The output window lists what was done,
     anything Revit refused (skipped, the rest still done) and the boards
     left as is.

NOTES
  - Switch and re-apply work like Revit's Change Template: the schedule's
    view name and its sheet placements stay; manual edits made inside
    those schedules are replaced by the template.
  - Nothing is changed until you click Apply.
  - The same tool is item 4 of the Schedule Manager menu.

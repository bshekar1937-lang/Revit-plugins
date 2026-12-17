APPLY TEMPLATES - panel schedule templates in one shot
=======================================================
Version 2026-12-17 v11 (stand-alone pyRevit button, IronPython or CPython)

INSTALL
  Copy the folder "Apply Templates.pushbutton" into a panel of your pyRevit
  extension (e.g. ...\PanelTools.extension\pyRevit.tab\Panel Schedules.panel)
  and reload pyRevit. script.py needs no other files.

USE
  1. Open the building project and click Apply Templates.
  2. One list of every board (DB, SMDB, MDB, LDB ... sorted by kind):
       Board | Kind | Template now | Template after | Action
     e.g. all SMDBs together, each with the template it is on now
     (SMDB MANUAL, SMDB AUTOMATIC ...).
     Filters above the list (each with the number of boards):
       - Template applied: all boards / with a template applied /
         without a template (no schedule yet)
       - Template type: Branch Panel / Switchboard / Data Panel
       - Template now: only the boards on one template, e.g.
         JAC_SMDB/MCC/BB-V1(SMDB MANUAL)
  3. Pick "Template after" in each row:
       - (no change)                    - the board is left as it is
       - (re-apply the same template)   - picks up changes made to the
                                          template it is on now
       - a template name                - switch to it (or create the
                                          schedule if it has none)
     Faster for many boards: type e.g. SMDB in "Show boards with:",
     pick a value in "Set 'Template after' to:" and click "for all
     listed boards" (or select rows and click "for selected boards").
     Action shows what will happen (blue = re-apply, amber = switch,
     green = create, red = that template does not fit the board -
     switchboard templates only for switchboards).
  4. Keep text typed in the schedules (on by default): text typed into
     a schedule's header, totals or footer is put back after switch /
     re-apply, where the template leaves the cell empty.
  5. Click "Apply (N changes)". The window stays open: a message shows
     how many boards were done (and any Revit skipped), and the list is
     read again so "Template now" shows the result. Each Apply is one
     transaction - one Ctrl+Z undoes it. The output window lists what was done, anything Revit refused
     and, at the end, any board that is not on its template afterwards
     (with the reason, e.g. held by another user).

NOTES
  - Switch and re-apply work like Revit's Change Template: the schedule's
    view name and its sheet placements stay; manual edits made inside
    those schedules are replaced by the template.
  - Nothing is changed until you click Apply.
  - The same tool is item 4 of the Schedule Manager menu.

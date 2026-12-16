COLUMN PARAMETERS - pick the parameters, see the template, then apply
=====================================================================
Copy Format 2026-12-16 v54 (stand-alone pyRevit button, IronPython or CPython)

WHAT IT DOES
  Adds shared parameters with the SAME settings as JAC_EL_LS_CableType
  (Text, Instance, same "group parameter under") to Electrical Circuits +
  Electrical Equipment, and links them in your panel schedule templates:
    - the five columns BREAKER RATING, NO OF RUNS, NO OF CORES,
      PHASE CABLE SIZE, ECC CABLE SIZE
      -> JAC_EL_LS_BreakerRating, _NoOfRuns, _NoOfCores, _PhaseCableSize,
         _ECCCableSize
    - the 24 parameters JCB_LS_P1-Name / -Count / -Load ... JCB_LS_P8-Load
      (the <JCB_LS_P1-Name> ... cells of the ESDP template)
    - any other parameter or <Name> cell in the circuit rows of a template
      that is not yet on Electrical Circuits + Electrical Equipment
      (e.g. JAC_EL_LS_ShortCircuitRating, JAC_EL_LS_ELCB)
  Nothing changes until you click Apply. One undo step (Ctrl+Z).

INSTALL
  Copy the folder "Column Parameters.pushbutton" into a panel of your
  pyRevit extension (e.g. ...\PanelTools.extension\pyRevit.tab\
  Panel Schedules.panel) and reload pyRevit. script.py needs no other files.

USE
  1. Open the project and click Column Parameters. A window opens:
       LEFT    the templates that have one of these columns or cells
               (all ticked - untick the ones to leave as they are)
       MIDDLE  a drawing of the template picked at the top (or click a
               template on the left). The cells that will change are
               coloured:
                 amber  column cell that gets the new parameter
                 blue   <Name> cell that becomes a parameter
                 green  already that parameter
               Point at a coloured cell: it shows what it is now and after.
       RIGHT   one tick box per parameter, with what happens to it:
                 new shared parameter like JAC_EL_LS_CableType
                 already in the project - Electrical Circuits /
                 Equipment added (data type kept)
               "Tick all", "Untick all", "Only the <Name> ones".
               The drawing follows your ticks.
  2. Options under the list:
       - copy what the five columns show now into the new parameters
         (empty ones only)
       - re-apply the templates to their schedules (text typed by hand into
         schedule cells is lost)
  3. Click Apply. The output window lists each parameter and the cells
     linked per template.

NOTES
  - Unticked parameters and unticked templates are not touched.
  - A ticked parameter that no template uses is still added to Electrical
    Circuits + Equipment ("parameter only").
  - New definitions are written to your shared parameter file (the group of
    JAC_EL_LS_CableType); if that file is read-only, to
    %APPDATA%\JR Tools\JR_Tools_Shared_Parameters.txt.
  - If the window cannot open, the same is asked in plain lists.

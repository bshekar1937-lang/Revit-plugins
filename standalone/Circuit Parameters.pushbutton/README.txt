CIRCUIT PARAMETERS - shared parameters for the <Name> cells of the circuit rows
================================================================================
Copy Format 2026-12-16 v53 (stand-alone pyRevit button, IronPython or CPython)

WHAT IT DOES
  Your panel schedule template (e.g. the ESDP one) has circuit-row cells
  written as <JCB_LS_P1-Name>, <JCB_LS_P1-Count>, <JCB_LS_P1-Load> ...
  <JCB_LS_P8-Load>. This button makes them real parameters, the same way
  Column Parameters / Cable Data did for JAC_EL_LS_CableType:
    - shared parameters with the SAME settings as JAC_EL_LS_CableType
      (Text, Instance, same "group parameter under"),
    - on Electrical Circuits + Electrical Equipment,
    - the template cells linked to them,
    - the templates re-applied to their schedules.
  One undo step (Ctrl+Z).

INSTALL
  Copy the folder "Circuit Parameters.pushbutton" into a panel of your
  pyRevit extension (e.g. ...\PanelTools.extension\pyRevit.tab\
  Panel Schedules.panel) and reload pyRevit. script.py needs no other files.

USE
  1. Open the project and click Circuit Parameters.
  2. The list shows every name found in the circuit rows of the templates
     and what happens to it (all ticked):
       - new shared parameter like JAC_EL_LS_CableType
       - in the project - Electrical Circuits / Equipment added
         (its data type stays as it is)
       - built-in parameter (e.g. Number of Elements) - only linked
     Untick any you do not want, click Next, then Yes.
  3. The output window lists each parameter, the shared parameter file it
     went into and the cells linked per template.

NOTES
  - The names are read from the templates, so the spelling is exactly as in
    the template. If no template has such cells, it offers to make the 24
    parameters JCB_LS_P1-Name ... JCB_LS_P8-Load anyway.
  - New definitions are written to your shared parameter file (the group of
    JAC_EL_LS_CableType); if that file is read-only, to
    %APPDATA%\JR Tools\JR_Tools_Shared_Parameters.txt. Use the same file in
    other projects to get the same parameters (same GUIDs).
  - The new parameters are empty until filled; the cells show nothing until
    then.
  - Parameter cells that already work are not touched. Type parameters
    cannot be used in circuit rows - they are listed and left.
  - The same is in Copy Format > Column parameters (tick "Also cells
    written as <Name> in the circuit rows").

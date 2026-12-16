Schematics Tools - ONE stand-alone pyRevit button (Revit 2024, pyRevit)
=========================================================================
Cable Data + Load Data + Schematics in one script.py - the separate
Schematics, Cable Data and Load Data buttons are not needed with it.

Install
  Copy the folder "Schematics Tools.pushbutton" into any panel of your
  pyRevit extension, e.g.
    %APPDATA%\pyRevit\Extensions\<Your>.extension\<Tab>.tab\<Panel>.panel\
  then pyRevit > Reload. script.py needs no other files.
  (Or put this script.py into your existing Schematics.pushbutton folder.)

Use
  Click it: the JR Tools start window shows the three steps and what each
  used last:
    1 CABLE DATA   Excel cable schedule -> JAC_EL_LS_ parameters of the
                   circuits (by Load Name) and boards (their INCOMING row)
    2 LOAD DATA    Excel TCL / DEMAND FACTOR / MDL -> boards / circuits
    3 SCHEMATICS   panel schedules -> summary sheet (Excel) + DXF per board
  "Open ..." on a card opens that step's own JR Tools window;
  CREATE SCHEMATICS goes straight to the schematics. When a step is done
  the start window comes back - Cancel closes it.
  The settings are kept for next time (separate from the old buttons, so
  the first time you choose the files / folder once more).

Details of each step: see the README of Schematics, Cable Data and Load
Data. If a window can not open, the plain pyRevit dialogs are used and the
error is shown in the output window.

MEP Tools for pyRevit  -  version 1.0.0
=======================================

Tools (ribbon tab "MEP Tools"):
  Electrical panel
    - Duplicate Panel Names   find panels sharing a name, 3D preview
    - Uncircuited Fixtures    fixtures / devices not on a circuit
    - Panel Name from Room    name DB panels from rooms, e.g. DB-A2-L03-04
    - Panel Dimensions        length x width x height + Panel Name, batch mode
  Cable Tray panel
    - Cable Tray Auto Route   trays from detail lines with tee junctions

Requirements
  - Autodesk Revit 2023 - 2027
  - pyRevit  (free: https://github.com/pyrevitlabs/pyRevit/releases)

Install - option A (MSI)
  1. Close Revit.
  2. Double-click MEPTools-1.0.0.msi (no admin rights needed).
  3. Start Revit - the "MEP Tools" tab appears.
     If Revit was open: click pyRevit > Reload.

Install - option B (ZIP)
  1. Unzip the whole package.
  2. Right-click install.ps1 > Run with PowerShell.
  3. Start Revit or click pyRevit > Reload.

Files go to  %APPDATA%\pyRevit\Extensions\MEPTools.extension

Uninstall
  MSI: Windows Settings > Apps > "MEP Tools for pyRevit" > Uninstall
  ZIP: powershell -ExecutionPolicy Bypass -File install.ps1 -Uninstall

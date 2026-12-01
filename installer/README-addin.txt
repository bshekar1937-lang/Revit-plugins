MEP Tools for Revit  -  standalone add-in, version 2.1.0
========================================================

No pyRevit needed. Works in Revit 2023, 2024, 2025, 2026 and 2027.

Ribbon tab "MEP Tools" > Electrical panel:
  - Duplicate Panel Names   find panels sharing a name; coloured, isolated 3D view
  - Uncircuited Fixtures    fixtures / devices not on a circuit
  - Panel Name from Room    name DB panels from rooms, e.g. room 304 -> DB-A2-L03-04
  - Panel Dimensions        length x width x height + Panel Name; batch mode for many models

Install - option A (MSI, recommended)
  1. Close Revit.
  2. Double-click MEPTools-Revit-2.1.0.msi (installs for your Windows user, no admin rights).
  3. Start Revit and click "Always Load" when Revit asks about the MEP Tools add-in.

Install - option B (ZIP)
  1. Unzip the whole package.
  2. Right-click install-addin.ps1 > Run with PowerShell.
  3. Start Revit and click "Always Load".

Files go to  %APPDATA%\Autodesk\Revit\Addins\<year>\MEPTools.addin  and  ...\<year>\MEPTools\MEPTools.dll

Uninstall
  MSI: Windows Settings > Apps > "MEP Tools for Revit" > Uninstall
  ZIP: powershell -ExecutionPolicy Bypass -File install-addin.ps1 -Uninstall

Licence
  MEP Tools works free for 30 days. After that every tool asks for an activation key:
  click MEP Tools > About > Licence, copy your request code, send it to your
  administrator and paste the key you receive. A key is valid for one PC and
  Windows user (unless the administrator makes a key for any PC).

Settings each tool remembers are kept in %APPDATA%\MEPTools.

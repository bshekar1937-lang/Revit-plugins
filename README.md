# MEP Tools for Revit

A standalone Revit add-in (no pyRevit, no Dynamo) for Revit 2023 – 2027.
It adds a **MEP Tools** ribbon tab with an **Electrical** panel:

| Tool | What it does |
|---|---|
| **Duplicate Panel Names** | Finds panels sharing a Panel Name (or any text parameter); filters; coloured, isolated 3D view; table with Select & zoom and CSV |
| **Uncircuited Fixtures** | Fixtures / devices whose connectors are not on a circuit (power, data, fire alarm ...) |
| **Panel Name from Room** | Names DB panels from the room they are in, e.g. room 304 -> `DB-A2-L03-04`; Short Name filter; preview of existing vs new names |
| **Panel Dimensions** | Length x width x height of every panel with its Panel Name; batch mode reads many models in the background |

## Install

- **MSI**: run `dist/MEPTools-Revit-2.0.0.msi` (per-user, no admin rights), start Revit, click *Always Load*.
- **ZIP**: unzip `dist/MEPTools-Revit-2.0.0.zip`, right-click `install-addin.ps1` > *Run with PowerShell*.

Files go to `%APPDATA%\Autodesk\Revit\Addins\<year>\MEPTools.addin` and `...\<year>\MEPTools\MEPTools.dll`.

## Build

Needs the .NET 8 and .NET 10 SDKs (the Revit API comes from NuGet), and `wixl` (msitools) for the MSI.

```
dotnet build addin/MEPTools -c Release -p:RevitVersion=2025   # one Revit version
python installer/build_addin_installer.py                      # all versions + dist/*.msi and *.zip
```

| Revit | Framework |
|---|---|
| 2023, 2024 | .NET Framework 4.8 |
| 2025, 2026 | .NET 8 |
| 2027 | .NET 10 |

## Layout

```
addin/
  MEPTools.addin          Revit manifest (Assembly path is relative)
  MEPTools/
    App.cs                ribbon tab, panel and buttons
    Common/               Revit helpers, UI helpers, shared results window
    Tools/                one command per tool
    Resources/            dialog layouts (XAML) and ribbon icons
installer/                build scripts, install-addin.ps1, README
dist/                     built MSI and ZIP
website/                  product page
MEPTools.extension/       the original pyRevit scripts (incl. Cable Tray Auto Route)
```

The **Cable Tray Auto Route** tool is still only in the pyRevit form
(`MEPTools.extension/MEP Tools.tab/Cable Tray.panel`); it has not been ported to the
standalone add-in yet.

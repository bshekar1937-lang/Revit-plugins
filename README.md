# MEP Tools for pyRevit

Revit MEP productivity tools (Revit 2023 - 2027, pyRevit / IronPython).

| Tool | What it does |
|---|---|
| **Duplicate Panel Names** | Finds panels sharing a Panel Name; filters; coloured, isolated 3D preview; report and CSV |
| **Uncircuited Fixtures** | Fixtures / devices whose connectors are not on a circuit (power, data, fire alarm ...) |
| **Panel Name from Room** | Names DB panels from the room they are in, e.g. room 304 -> `DB-A2-L03-04`; Short Name filter; preview table |
| **Panel Dimensions** | Length x width x height of every panel with its Panel Name; batch mode reads many models in the background |
| **Cable Tray Auto Route** | Multi-size, multi-tier cable trays from detail lines with clash-free tee junctions |

## Install

Requires [pyRevit](https://github.com/pyrevitlabs/pyRevit/releases).

- **MSI**: run `dist/MEPTools-1.0.0.msi` (per-user, no admin rights), then start Revit or click *pyRevit > Reload*.
- **ZIP**: unzip `dist/MEPTools-1.0.0.zip`, right-click `install.ps1` > *Run with PowerShell*.

Files are installed to `%APPDATA%\pyRevit\Extensions\MEPTools.extension`.

## Build the installers

```
python installer/make_icons.py      # ribbon icons (Pillow)
python installer/build_installer.py # dist/*.msi (needs wixl / msitools) and dist/*.zip
```

## Layout

```
MEPTools.extension/
  MEP Tools.tab/
    Electrical.panel/   Duplicate Panel Names, Uncircuited Fixtures,
                        Panel Name from Room, Panel Dimensions
    Cable Tray.panel/   Cable Tray Auto Route
installer/              icon + installer build scripts, install.ps1
dist/                   built MSI and ZIP
```

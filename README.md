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

- **Setup (recommended)**: run `dist/MEPTools-Revit-Setup-2.1.0.exe` - a wizard, per-user, no admin rights; start Revit, click *Always Load*.
- **MSI**: `dist/MEPTools-Revit-2.1.0.msi` (silent - it shows no screens, only a short progress box).
- **ZIP**: unzip `dist/MEPTools-Revit-2.1.0.zip`, right-click `install-addin.ps1` > *Run with PowerShell*.

Files go to `%APPDATA%\Autodesk\Revit\Addins\<year>\MEPTools.addin` and `...\<year>\MEPTools\MEPTools.dll`.

## Licence (30-day trial)

Every user gets a 30-day trial (counted from the first time a tool is used). After that each tool
asks for an activation key (*MEP Tools > About > Licence*):

1. The user copies their **request code** (identifies their PC + Windows user) and sends it to the admin.
2. The admin opens the same Licence window on a PC that has the private key file at
   `%APPDATA%\MEPTools\MEPTools.private.key`; an extra *Administrator* section appears there.
   Enter the request code (or `*` for any PC), the name and the number of days (0 = no expiry) and click *Create key*.
3. The user pastes the key and clicks *Activate*.

Keys are signed with ECDSA P-256; only the public key is in the add-in (`Common/LicenseCore.cs`),
so keys cannot be made without the private key file. **Never commit or share the private key file.**
The trial start date is kept in the registry and in `%LOCALAPPDATA%\MEPTools\license.dat`.

## Build

Needs the .NET 8 and .NET 10 SDKs (the Revit API comes from NuGet), `wixl` (msitools) for the MSI and `makensis` (NSIS) for Setup.exe.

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

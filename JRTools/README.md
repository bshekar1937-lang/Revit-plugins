# JR Tools for Revit (C# add-in + installer)

A compiled Revit add-in for Revit 2024, 2025 and 2026, with a Windows
installer and product keys. It's a C# version of the pyRevit Batch Export
and Quick Print tools in `PanelTools.extension`.

| Ribbon tab **JR Tools** | What it does |
|---|---|
| **Batch Export** | One window with models (ACC or .rvt), links, sheet sets, PDF / DWG / print, file names from parameters and a live preview. Models open in the background and close without saving. |
| **Quick Print** | Tick models and print them with the last used printer, print setting, copies, sheet sets and links. |
| **Licence** | Enter the product key and see the days left and this PC's Machine ID. |

## For the team: installing

1. Run `JRTools-Setup-1.0.2.exe`. It needs administrator rights and Revit closed.
   - It ticks the Revit versions it finds on the PC.
   - It installs to `C:\Program Files\JR Tools\<year>\JRTools.dll`.
   - The add-in manifest goes to `C:\ProgramData\Autodesk\Revit\Addins\<year>\JRTools.addin`.
2. Start Revit. Click **Always Load** if Revit asks about the add-in.
3. Click **JR Tools > Batch Export**. On first use it asks for the product key: paste the whole key (it starts with `JRT-`).

To uninstall, use Windows Settings > Apps > **JR Tools for Revit**. The
licence state stays on the PC, so reinstalling doesn't restart a trial.

The installer is not code-signed, so Windows SmartScreen may show
"Windows protected your PC". Click **More info > Run anyway**. To remove
the warning, sign `JRTools-Setup-*.exe` and the DLLs with a code-signing
certificate (`signtool sign /fd sha256 /tr http://timestamp.digicert.com /td sha256 /f cert.pfx ...`).

## Product keys

- A key is 16 bytes of data plus an ECDSA P-256 signature, written as
  `JRT-XXXXXXXX-...`.
- The add-in holds only the **public** key (`src/JRTools/Licence.cs`).
- Keys can only be made with the **private** key, `jrtools-private-key.txt`.
  It is never committed (see `.gitignore`). Keep it, and a backup, somewhere safe.

| Key type | Key generator | Meaning |
|---|---|---|
| Trial | `JRTools-KeyGen.exe trial 30` | 30 days from the day it is activated on each PC. Must be activated within 60 days (`--activate-by 90` to change). |
| Until a date | `JRTools-KeyGen.exe until 2027-12-31` | Works on any PC until that date |
| Permanent | `JRTools-KeyGen.exe permanent` | Never expires |
| One PC only | add `--machine 1A2B-3C4D` | The Machine ID is shown in JR Tools > Licence |

Running `JRTools-KeyGen.exe` with no arguments asks the questions instead.
Every key is logged in `issued-keys.csv` next to the private key.

**What's stored on a PC.** The licence state is kept in
`HKCU\Software\JR Tools` and `%LOCALAPPDATA%\JR Tools\licence.dat`.
Each record is sealed so it can't be edited. A key's first activation day
is remembered, so re-entering a trial key doesn't restart it. Setting the
PC clock back is detected.

**Limits.** Like any offline licence check, someone who decompiles and
patches the DLL can get round it. They still can't make keys without the
private key. For stronger protection, add an obfuscator or an online
activation server.

**New key pair.** Run `JRTools-KeyGen.exe new-keypair`, put the printed X/Y
values into `Licence.cs`, then rebuild. All old keys stop working with the
new build.

## Building

You need the .NET 8 SDK and NSIS 3 (`makensis`). The build works on Linux
or Windows (Git Bash):

```
./build.sh                  # or VERSION=1.0.1 ./build.sh
```

It writes `dist/JRTools-Setup-<version>.exe`, `dist/<year>/JRTools.dll`
and `dist/KeyGen (keep private)/JRTools-KeyGen.exe`.

- Revit 2024 builds for .NET Framework 4.8. Revit 2025 and 2026 build for
  .NET 8.
- The Revit API references come from the `Nice3point.Revit.Api.*` NuGet
  packages, which are reference-only. No Autodesk files are shipped.
- Windows are XAML that WPF loads at runtime (`Resources/BatchWindow.xaml`
  and the strings in `UI.cs`), so no WPF build tools are needed.

To add a Revit version, add a `RevitSection` and `Detect` line in
`installer/JRTools.nsi` and the year in `build.sh`.

## Source

```
src/Shared/LicenceKey.cs   key format, signing (key generator) and checking (add-in)
src/JRTools/App.cs         ribbon tab, commands, licence check, report
src/JRTools/BatchWindow.cs the Batch Export window
src/JRTools/QuickPrint.cs  the Quick Print window
src/JRTools/Models.cs      ACC / .rvt models, opening in the background, links
src/JRTools/Export.cs      sheet sets, file names, PDF / DWG export, printing
src/JRTools/Licence.cs     licence state on the PC
src/JRTools/UI.cs          small windows (progress, ACC link, report, licence)
src/JRTools/Settings.cs    remembered choices (%APPDATA%\JR Tools\settings.txt)
src/KeyGen/                product key generator (owner only)
installer/                 NSIS installer script, icon, bitmaps, licence text
```

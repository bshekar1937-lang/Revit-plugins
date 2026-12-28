@echo off
rem Removes the add-in. Jobs, history and exported files are kept.
echo Turn off the schedule of each job in Revit Jobs before you uninstall.
echo Close Revit too, then press a key to remove the add-in.
if not "%~1"=="/quiet" pause
set "ADDINS=%APPDATA%\Autodesk\Revit\Addins"
for %%Y in (2023 2024 2025 2026 2027) do (
  if exist "%ADDINS%\%%Y\RevitJobs.addin" del "%ADDINS%\%%Y\RevitJobs.addin"
  if exist "%ADDINS%\%%Y\RevitJobs\RevitJobs.Addin.dll" del "%ADDINS%\%%Y\RevitJobs\RevitJobs.Addin.dll"
  if exist "%ADDINS%\%%Y\RevitJobs" rmdir "%ADDINS%\%%Y\RevitJobs"
)
echo Done.
if not "%~1"=="/quiet" pause

@echo off
rem Copies the add-in into Revit's own add-ins folder, for this user only.
rem No administrator rights needed. Run it again to update.
setlocal
cd /d "%~dp0"
if not exist "files\RevitJobs.addin" (
  echo Extract the whole zip file first, then run Install.bat from the extracted folder.
  goto :failed
)
set "ADDINS=%APPDATA%\Autodesk\Revit\Addins"
for %%Y in (2023 2024) do call :copy %%Y net48 || goto :failed
for %%Y in (2025 2026 2027) do call :copy %%Y net8 || goto :failed
echo.
echo Revit Jobs is installed for Revit 2023 to 2027.
echo Start Revit, choose Always Load, and look on the Add-Ins tab.
if not "%~1"=="/quiet" pause
exit /b 0

:copy
if not exist "%ADDINS%\%1\RevitJobs" mkdir "%ADDINS%\%1\RevitJobs" || exit /b 1
copy /y "files\%2\RevitJobs.Addin.dll" "%ADDINS%\%1\RevitJobs\" >nul || exit /b 1
copy /y "files\RevitJobs.addin" "%ADDINS%\%1\" >nul || exit /b 1
rem Windows marks downloaded files, and Revit refuses to load marked ones.
powershell -NoProfile -Command "Get-ChildItem -LiteralPath (Join-Path $env:ADDINS '%1\RevitJobs') | Unblock-File" || exit /b 1
powershell -NoProfile -Command "Unblock-File -LiteralPath (Join-Path $env:ADDINS '%1\RevitJobs.addin')" || exit /b 1
exit /b 0

:failed
echo.
echo NOT installed. If Revit is open, close it and try again.
if not "%~1"=="/quiet" pause
exit /b 1

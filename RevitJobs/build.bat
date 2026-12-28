@echo off
rem Builds dist\RevitJobs (the app and its Revit add-in) on Windows.
rem Needs Python 3.9+ and the .NET SDK 8 or later.
cd /d "%~dp0"
python -m pip install pyinstaller || goto :failed
python -m PyInstaller --noconfirm --clean --windowed --name RevitJobs revit_jobs.py || goto :failed
dotnet build addin -c Release -p:RevitYear=2023 -o dist\RevitJobs\addin\net48 || goto :failed
dotnet build addin -c Release -p:RevitYear=2025 -o dist\RevitJobs\addin\net8 || goto :failed
copy /y README.md dist\RevitJobs >nul || goto :failed
echo Done: dist\RevitJobs\RevitJobs.exe
exit /b 0
:failed
echo The build FAILED - see the messages above.
exit /b 1

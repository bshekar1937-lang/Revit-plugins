<#
  MEP Tools for Revit - standalone add-in, installer without MSI.
  Right-click > "Run with PowerShell", or:  powershell -ExecutionPolicy Bypass -File install-addin.ps1
  Remove again:                             powershell -ExecutionPolicy Bypass -File install-addin.ps1 -Uninstall
#>
param([switch]$Uninstall)
$ErrorActionPreference = "Stop"
$addins = Join-Path $env:APPDATA "Autodesk\Revit\Addins"
$source = Join-Path $PSScriptRoot "Addins"
$years  = "2023","2024","2025","2026","2027"

foreach ($year in $years) {
    $target = Join-Path $addins $year
    if ($Uninstall) {
        Remove-Item (Join-Path $target "MEPTools.addin") -Force -ErrorAction SilentlyContinue
        Remove-Item (Join-Path $target "MEPTools") -Recurse -Force -ErrorAction SilentlyContinue
        continue
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $target "MEPTools") | Out-Null
    Copy-Item (Join-Path $source "$year\MEPTools.addin") $target -Force
    Copy-Item (Join-Path $source "$year\MEPTools\MEPTools.dll") (Join-Path $target "MEPTools") -Force
    # Files from a downloaded ZIP are blocked by Windows; Revit will not load a blocked DLL.
    Get-ChildItem $target -Recurse -Filter "MEPTools*" | Unblock-File
}
if ($Uninstall) { Write-Host "MEP Tools removed. Restart Revit." -ForegroundColor Green }
else { Write-Host "MEP Tools installed for Revit 2023 - 2027. Start Revit - the 'MEP Tools' tab appears." -ForegroundColor Green }

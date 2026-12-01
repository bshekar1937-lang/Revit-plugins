<#
  MEP Tools for pyRevit - installer without MSI.
  Right-click > "Run with PowerShell", or:  powershell -ExecutionPolicy Bypass -File install.ps1
  Remove again:                             powershell -ExecutionPolicy Bypass -File install.ps1 -Uninstall
#>
param([switch]$Uninstall)

$ErrorActionPreference = "Stop"
$name   = "MEPTools.extension"
$target = Join-Path $env:APPDATA "pyRevit\Extensions\$name"
$source = Join-Path $PSScriptRoot $name

if ($Uninstall) {
    if (Test-Path $target) { Remove-Item $target -Recurse -Force; Write-Host "MEP Tools removed." -ForegroundColor Green }
    else { Write-Host "MEP Tools is not installed." }
    Write-Host "In Revit click pyRevit > Reload."
    exit 0
}

if (-not (Test-Path $source)) { throw "Folder $name not found next to install.ps1 - unzip the whole package first." }

$pyrevit = Get-Command pyrevit -ErrorAction SilentlyContinue
if (-not $pyrevit) {
    Write-Warning "pyRevit was not found on this PC. Install it first from https://github.com/pyrevitlabs/pyRevit/releases"
}

New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
if (Test-Path $target) { Remove-Item $target -Recurse -Force }
Copy-Item $source $target -Recurse
Write-Host "MEP Tools installed to $target" -ForegroundColor Green
Write-Host "Open Revit (or click pyRevit > Reload) - the 'MEP Tools' tab appears on the ribbon."

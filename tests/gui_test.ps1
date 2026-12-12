# Runs tests/gui_test.py in the QGIS window, with an empty profile, and prints its log.
#
#   .\tests\gui_test.ps1 -Catalogues <OpenS100>\ProgramData -Dataset <OpenS100>\SampleData\101KR005X01NE.000
#   .\tests\gui_test.ps1 ... -Qgis "C:\Program Files\QGIS 3.26.3"
param(
    [Parameter(Mandatory)][string]$Catalogues,
    [Parameter(Mandatory)][string]$Dataset,
    [string]$Qgis = "C:\Program Files\QGIS 4.0.0",
    [string]$Out = "",
    [int]$Seconds = 120
)
$ErrorActionPreference = "Stop"
$repo = Split-Path $PSScriptRoot -Parent
if (-not $Out) { $Out = Join-Path $PSScriptRoot ("out\gui-" + (Split-Path $Qgis -Leaf).Replace(" ", "-")) }
Remove-Item -Recurse -Force $Out -ErrorAction Ignore
New-Item -ItemType Directory -Force $Out | Out-Null

$launcher = @("qgis.bat", "qgis-ltr.bat") | ForEach-Object { Join-Path $Qgis "bin\$_" } |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $launcher) { throw "no bin\qgis.bat in $Qgis" }

$env:QGIS_PLUGINPATH = Join-Path $repo "plugin"
$env:OPENS100_GUI_ROOT = (Resolve-Path $Catalogues).Path
$env:OPENS100_GUI_DATASET = (Resolve-Path $Dataset).Path
$env:OPENS100_GUI_OUT = $Out
$profiles = Join-Path $Out "profile"
& $launcher --nologo --noversioncheck --profiles-path $profiles --code (Join-Path $PSScriptRoot "gui_test.py") 2>$null

$log = Join-Path $Out "log.txt"
$deadline = (Get-Date).AddSeconds($Seconds)
$last = ""
while ((Get-Date) -lt $deadline) {
    if (Test-Path $log) { $last = Get-Content $log -Tail 1 }
    if ($last -match "^(PASSED|FAILED)$") { break }
    Start-Sleep -Milliseconds 500
}
if (Test-Path $log) { Get-Content $log } else { Write-Host "QGIS wrote no log" }
if ($last -ne "PASSED") { exit 1 }

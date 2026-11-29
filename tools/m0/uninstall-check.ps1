<#
.SYNOPSIS
  M0-T9 uninstall/disable check: prove a suppressed session never persists a disabled built-in
  feature, and that NVDA runs normally once the add-on directory is removed.
#>
param(
  [string]$Scenario = "suppress-all",
  [int]$WaitSeconds = 12
)
$ErrorActionPreference = "Stop"
$root = "C:\Users\jirka\AppData\Local\Temp\opencode\nvda-m0"
$cfg = Join-Path $root "config-$Scenario"
$log = Join-Path $cfg "nvda.log"
$nvdaExe = "C:\Program Files\NVDA\nvda.exe"

& (Join-Path $PSScriptRoot "run.ps1") -Scenario $Scenario -Fresh -WaitSeconds 15 | Out-Host

"--- config after suppressed session ---"
$ini = Get-Content (Join-Path $cfg "nvda.ini") -Raw
$checks = @{
  "magnifier enabled = True" = ($ini -match "(?ms)^\[magnifier\]\s*\r?\n\s*enabled = True")
  "NVDAHighlighter enabled = True" = ($ini -match "(?ms)\[\[NVDAHighlighter\]\]\s*\r?\n\s*enabled = True")
}
$checks.GetEnumerator() | ForEach-Object { "$($_.Key): $($_.Value)" }

"--- remove add-on directory ---"
Remove-Item (Join-Path $cfg "addons\nvdaVisualTools") -Recurse -Force
if (Test-Path $log) { Remove-Item $log -Force }

$proc = Start-Process -FilePath $nvdaExe -ArgumentList @("-c", $cfg, "-m", "-n", "en", "-f", $log, "-l", "10") -PassThru
Start-Sleep -Seconds $WaitSeconds
Start-Process -FilePath $nvdaExe -ArgumentList "-q" -Wait | Out-Null
Start-Sleep -Seconds 3
Get-Process nvda -ErrorAction SilentlyContinue | Stop-Process -Force

"--- no-add-on run ---"
if (Test-Path $log) {
  $addonLoaded = Select-String -Path $log -Pattern "Loading add-on from .*nvdaVisualTools" -Quiet
  $initialized = Select-String -Path $log -Pattern "NVDA initialized" -Quiet
  "add-on loaded: $addonLoaded (expected False)"
  "NVDA initialized: $initialized (expected True)"
} else {
  "NO LOG FILE"
}

$pass = (-not $addonLoaded) -and $initialized -and ($checks.Values -notcontains $false)
"RESULT: " + $(if ($pass) { "PASS" } else { "FAIL" })

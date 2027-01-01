# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Live scroll-drift magnifier tracking probe.

.DESCRIPTION
  Starts NVDA with an isolated config containing the current add-on sources (magnifier enabled)
  plus a test-only probe add-on. The probe focuses a scrollable list, wheel-scrolls it without
  moving the mouse, and verifies that the magnified view stays still while the tracked position
  stays inside it; it then injects poll-only review drift in and out of the view to verify
  absorption and the minimal-pan follow. The JSON report is validated by check_drift_probe.py.
#>
param(
  [string]$NvdaExe = "C:\Program Files\NVDA\nvda.exe",
  [int]$WaitSeconds = 30
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")
Assert-NvdaExecutable $NvdaExe
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$root = Join-Path $env:TEMP "opencode\vt-verify"
$cfg = Join-Path $root "drift"
$log = Join-Path $cfg "nvda.log"
$resultPath = Join-Path $cfg "drift-probe.json"
Stop-RunningNvda -NvdaExe $NvdaExe
if (Test-Path $cfg) { Remove-Item $cfg -Recurse -Force }
$addonDir = Join-Path $cfg "addons\nvdaVisualTools"
New-Item -ItemType Directory -Force $addonDir | Out-Null
foreach ($item in @("manifest.ini", "globalPlugins", "visionEnhancementProviders", "installTasks.py", "locale", "doc")) {
  $src = Join-Path (Join-Path $repo "addon") $item
  if (Test-Path $src) { Copy-Item $src (Join-Path $addonDir $item) -Recurse -Force }
}
Update-StagedAddonCatalog -AddonDir $addonDir
$po = Join-Path $addonDir "locale\cs\LC_MESSAGES\nvda.po"
Remove-Item $po -ErrorAction SilentlyContinue
$probeSrc = Join-Path $PSScriptRoot "drift_probe"
$probeDir = Join-Path $cfg "addons\vtDriftProbe"
Copy-Item $probeSrc $probeDir -Recurse -Force
$ini = @"
schemaVersion = 25
[general]
showWelcomeDialogAtStartup = False
[update]
autoCheck = False
allowUsageStats = False
askedAllowUsageStats = True
[magnifier]
enabled = True
[vision]
	[[NVDAHighlighter]]
		enabled = False
	[[nvdaVisualToolsHighlighter]]
		enabled = False
[nvdaVisualTools]
	[[magnifier]]
		enabled = True
		zoomLevel = 200
		zoomStep = 50
		colorFilter = "normal"
		followMouse = True
		followFocus = True
		followReview = True
		followNavigator = True
		preferCaret = True
		trackingMode = center
		panStepPercent = 10
		updateIntervalMs = 50
		overviewIdleMs = 5000
		announceTrackingFailure = True
		conflictCheck = window
		lastError = ""
	[[coordinator]]
		builtInMagnifierSnapshot = False
		builtInHighlighterSnapshot = False
		snapshotTimestamp = ""
		suppressBuiltIn = False
"@
Set-Content -Path (Join-Path $cfg "nvda.ini") -Value $ini -Encoding UTF8
$env:VT_DRIFT_PROBE_OUT = $resultPath
$nvdaStarted = $false
try {
  # Debug logging: the checker also verifies the new drift log lines appear in a live run.
  $proc = Start-Process -FilePath $NvdaExe -ArgumentList @("-c", $cfg, "-f", $log, "-l", "10") -PassThru
  $nvdaStarted = $true
  $deadline = (Get-Date).AddSeconds($WaitSeconds + 30)
  while ((Get-Date) -lt $deadline) {
    if (Test-Path -LiteralPath $resultPath) { break }
    if ((Get-Process -Id $proc.Id -ErrorAction SilentlyContinue) -eq $null) { break }
    Start-Sleep -Milliseconds 500
  }
} finally {
  # Always stop the NVDA instance this probe started, even if a cmdlet fails mid-run.
  if ($nvdaStarted) {
    Start-Sleep -Seconds 2
    Stop-RunningNvda -NvdaExe $NvdaExe
    Start-Sleep -Seconds 1
  }
}
$failures = New-Object System.Collections.Generic.List[string]
if (-not (Test-Path -LiteralPath $resultPath)) {
  $failures.Add("drift probe did not produce a result file (see $log)")
  if (Test-Path -LiteralPath $log) {
    $tail = @(Get-Content -LiteralPath $log -Tail 15) -join "`n"
    Write-Host $tail
  }
} else {
  $checker = Join-Path $PSScriptRoot "check_drift_probe.py"
  $checkOut = & python $checker --result $resultPath --log $log 2>&1
  $checkCode = $LASTEXITCODE
  $checkOut | ForEach-Object { $_.ToString() }
  if ($checkCode -ne 0) { $failures.Add("drift probe checker failed") }
}
[void](Assert-NvdaLogClean -LogPath $log -Failures $failures -Label "drift")
$passed = Write-VerifySummary -Failures $failures -Name "Magnifier drift probe"
if (-not $passed) { exit 1 }

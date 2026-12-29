# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Live settings-panel construction and localization probe.

.DESCRIPTION
  Starts NVDA with an isolated config containing the current add-on sources plus a test-only
  probe add-on that constructs the Visual Tools settings panel (with the embedded highlighter
  section), the Vision redirect stub, and the rule dialog inside the real NVDA process. The
  JSON report is validated against English or Czech expectations from the add-on catalog.
#>
param(
  [ValidateSet("en", "cs")]
  [string]$Lang = "en",
  [string]$NvdaExe = "C:\Program Files\NVDA\nvda.exe",
  [int]$WaitSeconds = 20
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")
Assert-NvdaExecutable $NvdaExe
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$root = Join-Path $env:TEMP "opencode\vt-verify"
$cfg = Join-Path $root "panel-$Lang"
$log = Join-Path $cfg "nvda.log"
$resultPath = Join-Path $cfg "panel-probe.json"
Stop-RunningNvda -NvdaExe $NvdaExe
if (Test-Path $cfg) { Remove-Item $cfg -Recurse -Force }
$addonDir = Join-Path $cfg "addons\nvdaVisualTools"
New-Item -ItemType Directory -Force $addonDir | Out-Null
foreach ($item in @("manifest.ini", "globalPlugins", "visionEnhancementProviders", "installTasks.py", "locale", "doc")) {
  $src = Join-Path (Join-Path $repo "addon") $item
  if (Test-Path $src) { Copy-Item $src (Join-Path $addonDir $item) -Recurse -Force }
}
# Compile the Czech catalog into the staged add-on so localized strings are loaded by NVDA.
$msgfmt = "C:\Program Files\NVDA\miscDeps\tools\msgfmt.exe"
if (-not (Test-Path -LiteralPath $msgfmt)) {
  $msgfmt = $null
  foreach ($candidate in @(
    "C:\Program Files\gettext-iconv\bin\msgfmt.exe",
    "C:\Program Files (x86)\gettext-iconv\bin\msgfmt.exe"
  )) {
    if (Test-Path -LiteralPath $candidate) { $msgfmt = $candidate; break }
  }
}
if (-not $msgfmt) {
  $msgfmt = (Get-Command msgfmt.exe -ErrorAction SilentlyContinue | Select-Object -First 1).Source
}
if (-not $msgfmt) { throw "msgfmt.exe not found (needed to stage the Czech catalog)" }
$po = Join-Path $addonDir "locale\cs\LC_MESSAGES\nvda.po"
$mo = Join-Path $addonDir "locale\cs\LC_MESSAGES\nvda.mo"
& $msgfmt --check $po -o $mo
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $mo)) { throw "msgfmt failed while staging the Czech catalog" }
Remove-Item $po -ErrorAction SilentlyContinue
$probeSrc = Join-Path $PSScriptRoot "panel_probe"
$probeDir = Join-Path $cfg "addons\vtPanelProbe"
Copy-Item $probeSrc $probeDir -Recurse -Force
$ini = @"
schemaVersion = 25
[general]
language = $Lang
showWelcomeDialogAtStartup = False
[update]
autoCheck = False
allowUsageStats = False
askedAllowUsageStats = True
[magnifier]
enabled = False
[vision]
	[[NVDAHighlighter]]
		enabled = False
	[[nvdaVisualToolsHighlighter]]
		enabled = False
		defaultColor = "#FF0000"
		defaultWidth = 4
		defaultStyle = "solid"
		defaultMargin = 6
[nvdaVisualTools]
	[[magnifier]]
		enabled = False
		zoomLevel = 200
		zoomStep = 50
		colorFilter = "normal"
		updateIntervalMs = 50
	[[coordinator]]
		builtInMagnifierSnapshot = False
		builtInHighlighterSnapshot = False
		snapshotTimestamp = ""
		suppressBuiltIn = False
"@
Set-Content -Path (Join-Path $cfg "nvda.ini") -Value $ini -Encoding UTF8
$env:VT_PANEL_PROBE_OUT = $resultPath
$proc = Start-Process -FilePath $NvdaExe -ArgumentList @("-c", $cfg, "-f", $log, "-l", "20") -PassThru
$deadline = (Get-Date).AddSeconds($WaitSeconds + 20)
while ((Get-Date) -lt $deadline) {
  if (Test-Path -LiteralPath $resultPath) { break }
  if ((Get-Process -Id $proc.Id -ErrorAction SilentlyContinue) -eq $null) { break }
  Start-Sleep -Milliseconds 500
}
Start-Sleep -Seconds 2
Stop-RunningNvda -NvdaExe $NvdaExe
Start-Sleep -Seconds 1
$failures = New-Object System.Collections.Generic.List[string]
if (-not (Test-Path -LiteralPath $resultPath)) {
  $failures.Add("panel probe did not produce a result file (see $log)")
  if (Test-Path -LiteralPath $log) {
    $tail = @(Get-Content -LiteralPath $log -Tail 15) -join "`n"
    Write-Host $tail
  }
} else {
  $checker = Join-Path $PSScriptRoot "check_panel_probe.py"
  $poFile = Join-Path $repo "addon\locale\cs\LC_MESSAGES\nvda.po"
  $checkOut = & python $checker --result $resultPath --lang $Lang --po $poFile 2>&1
  $checkCode = $LASTEXITCODE
  $checkOut | ForEach-Object { $_.ToString() }
  if ($checkCode -ne 0) { $failures.Add("panel probe checker failed for language $Lang") }
}
[void](Assert-NvdaLogClean -LogPath $log -Failures $failures -Label "panel/$Lang")
$passed = Write-VerifySummary -Failures $failures -Name "Panel probe ($Lang)"
if (-not $passed) { exit 1 }

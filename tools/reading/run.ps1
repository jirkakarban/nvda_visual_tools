# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  M7 Read from Here (A) live verification runner (dev tooling; never bundled).

.DESCRIPTION
  Stages the current add-on and the test-only vtReadingM7Probe add-on into an isolated NVDA
  configuration, starts the WinForms text fixture, runs one scenario on the live NVDA process,
  stops NVDA/fixture, and validates the JSON result plus privacy-safe log markers.
#>
param(
  [Parameter(Mandatory = $true)]
  [ValidateSet(
    "smoke", "finish", "follow-caret", "protected", "speech-unavailable",
    "curtain", "magnifier", "leases", "privacy", "soak", "debugmap",
    "espeak", "sapi5", "speech-events", "synth-switch", "removal"
  )]
  [string]$Scenario,
  [int]$WaitSeconds = 25,
  [int]$SoakSeconds = 1800,
  [int]$LogLevel = 20,
  [switch]$KeepRunning,
  [string]$NvdaExe = "C:\Program Files\NVDA\nvda.exe"
)
$ErrorActionPreference = "Stop"
. (Join-Path (Split-Path $PSScriptRoot -Parent) "verify\common.ps1")
Assert-NvdaExecutable $NvdaExe
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$root = Join-Path $env:TEMP "opencode\nvda-m7"
$cfg = Join-Path $root "config-$Scenario"
$log = Join-Path $cfg "nvda.log"
$resultPath = Join-Path $cfg "m7-result.json"
$fixtureReady = Join-Path $cfg "fixture-ready.txt"

function Stop-M7Fixture {
  Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
    Where-Object {
      ($_.CommandLine -like "*tools\reading\text_fixture.ps1*" -or $_.CommandLine -like "*text_fixture.ps1*") -and
      ($_.ProcessId -ne $PID)
    } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

Stop-RunningNvda -NvdaExe $NvdaExe
Stop-M7Fixture
if (Test-Path $cfg) { Remove-Item $cfg -Recurse -Force }
New-Item -ItemType Directory -Force $cfg | Out-Null
New-Item -ItemType Directory -Force $root | Out-Null

$speechSynth = "oneCore"
$magnifierEnabled = "False"
$addonHighlighterEnabled = "False"
$builtinHighlighterEnabled = "False"
$readingRate = 100
$readingCaretMode = "virtual"
$fixtureVariant = "edit"
$selectStart = 0
$selectLength = 0
$marker = ""
$logLevelToUse = $LogLevel
switch ($Scenario) {
  "finish" { $selectLength = 23 }
  "leases" {
    $selectLength = 23
    $addonHighlighterEnabled = "True"
    $builtinHighlighterEnabled = "True"
  }
  "magnifier" { $magnifierEnabled = "True" }
  "follow-caret" { $readingCaretMode = "follow" }
  "protected" { $fixtureVariant = "password"; $selectLength = 0 }
  "privacy" {
    $suffix = -join ((48..57) + (97..122) | Get-Random -Count 8 | ForEach-Object { [char]$_ })
    $marker = "M7SECRET_$suffix"
    $logLevelToUse = 10
  }
  "soak" {
    $readingRate = 200
    $logLevelToUse = 20
  }
  "espeak" { $speechSynth = "espeak" }
  "sapi5" { $speechSynth = "sapi5" }
  "removal" {
    $addonHighlighterEnabled = "True"
    $builtinHighlighterEnabled = "True"
  }
}

$ini = @"
schemaVersion = 25
[general]
language = en
showWelcomeDialogAtStartup = False
[update]
autoCheck = False
allowUsageStats = False
askedAllowUsageStats = True
[speech]
synth = $speechSynth
[magnifier]
enabled = False
[vision]
	[[NVDAHighlighter]]
		enabled = $builtinHighlighterEnabled
	[[nvdaVisualToolsHighlighter]]
		enabled = $addonHighlighterEnabled
		defaultColor = "#FF0000"
		defaultWidth = 4
		defaultStyle = "solid"
		defaultMargin = 6
[nvdaVisualTools]
	[[magnifier]]
		enabled = $magnifierEnabled
		zoomLevel = 200
		zoomStep = 50
		colorFilter = "normal"
		updateIntervalMs = 50
		followMouse = False
		followFocus = True
		followReview = False
		followNavigator = False
		trackingMode = "center"
	[[coordinator]]
		suppressBuiltIn = False
	[[reading]]
		schemaVersion = 1
		followMagnifier = true
		sourceCaretMode = "$readingCaretMode"
		returnToSourceOnStop = false
		maxSnapshotCharacters = 250000
		speechRatePercent = $readingRate
		[[[inPlace]]]
			highlightGranularity = "word"
			highlightColor = "#FFFF00"
			highlightWidth = 3
"@
Set-Content -Path (Join-Path $cfg "nvda.ini") -Value $ini -Encoding UTF8

$addonDir = Join-Path $cfg "addons\nvdaVisualTools"
New-Item -ItemType Directory -Force $addonDir | Out-Null
foreach ($item in @("manifest.ini", "globalPlugins", "visionEnhancementProviders", "installTasks.py", "locale", "doc")) {
  $src = Join-Path (Join-Path $repo "addon") $item
  if (Test-Path $src) { Copy-Item $src (Join-Path $addonDir $item) -Recurse -Force }
}
Get-ChildItem $addonDir -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Update-StagedAddonCatalog -AddonDir $addonDir
$probeDir = Join-Path $cfg "addons\vtReadingM7Probe"
Copy-Item (Join-Path $PSScriptRoot "reading_probe") $probeDir -Recurse -Force
Get-ChildItem $probeDir -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

$fixtureArgs = @(
  "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
  (Join-Path $PSScriptRoot "text_fixture.ps1"),
  "-Variant", $fixtureVariant,
  "-SelectStart", "$selectStart",
  "-SelectLength", "$selectLength",
  "-ReadyFile", $fixtureReady
)
if ($marker) { $fixtureArgs += @("-Marker", $marker) }
Remove-Item -LiteralPath $fixtureReady -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $resultPath -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $log -Force -ErrorAction SilentlyContinue

Set-Content -Path (Join-Path $cfg "m7-scenario.txt") -Value $Scenario -Encoding ASCII
Set-Content -Path (Join-Path $cfg "m7-soak-seconds.txt") -Value "$SoakSeconds" -Encoding ASCII

"=== M7 scenario $Scenario ==="
"config: $cfg"
$fixture = $null
try {
  $fixture = Start-Process -FilePath powershell -ArgumentList $fixtureArgs -PassThru
  $fixtureDeadline = (Get-Date).AddSeconds(20)
  while ((Get-Date) -lt $fixtureDeadline -and -not (Test-Path -LiteralPath $fixtureReady)) {
    Start-Sleep -Milliseconds 250
  }
  if (-not (Test-Path -LiteralPath $fixtureReady)) {
    throw "text fixture did not become ready"
  }
  Start-Sleep -Seconds 1
  $nvdaArgs = @("-c", $cfg, "-m", "-n", "en", "-f", $log, "-l", "$logLevelToUse")
  $proc = Start-Process -FilePath $NvdaExe -ArgumentList $nvdaArgs -PassThru
  $timeoutSeconds = if ($Scenario -eq "soak") { $WaitSeconds + $SoakSeconds + 30 } else { $WaitSeconds + 25 }
  $deadline = (Get-Date).AddSeconds($timeoutSeconds)
  while ((Get-Date) -lt $deadline) {
    if (Test-Path -LiteralPath $resultPath) { break }
    if ((Get-Process -Id $proc.Id -ErrorAction SilentlyContinue) -eq $null) { break }
    Start-Sleep -Milliseconds 500
  }
  Start-Sleep -Seconds 1
} finally {
  if (-not $KeepRunning) {
    Stop-RunningNvda -NvdaExe $NvdaExe
    Start-Sleep -Milliseconds 500
  }
  if ($null -ne $fixture) {
    Stop-Process -Id $fixture.Id -Force -ErrorAction SilentlyContinue
  }
  Stop-M7Fixture
}

if (Test-Path -LiteralPath $log) {
  "--- M7PROBE lines ---"
  Select-String -Path $log -Pattern "M7PROBE\|" | Select-Object -Last 20 | ForEach-Object { $_.Line.Trim() }
}

$failures = New-Object System.Collections.Generic.List[string]
if (-not (Test-Path -LiteralPath $resultPath)) {
  $failures.Add("probe result missing (see $log)")
  if (Test-Path -LiteralPath $log) {
    $tail = @(Get-Content -LiteralPath $log -Tail 20) -join "`n"
    Write-Host $tail
  }
} else {
  $checkArgs = @(
    (Join-Path $PSScriptRoot "check_result.py"),
    "--scenario", $Scenario,
    "--result", $resultPath,
    "--log", $log,
    "--config", (Join-Path $cfg "nvda.ini"),
    "--soak-seconds", "$SoakSeconds"
  )
  if ($Scenario -eq "privacy") {
    $checkArgs += @("--marker", $marker)
  }
  $checkOut = & python @checkArgs 2>&1
  $checkCode = $LASTEXITCODE
  $checkOut | ForEach-Object { $_.ToString() }
  if ($checkCode -ne 0) { $failures.Add("M7 probe result checker failed") }
}
if ($Scenario -ne "privacy") {
  [void](Assert-NvdaLogClean -LogPath $log -Failures $failures -Label "m7/$Scenario")
}
$passed = Write-VerifySummary -Failures $failures -Name "M7 probe ($Scenario)"
if (-not $passed) { exit 1 }
exit 0

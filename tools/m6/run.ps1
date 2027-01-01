# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  M6 reading compatibility spike runner (dev tooling; never bundled).

.DESCRIPTION
  Stages the current add-on and the test-only vtReadingProbe add-on into an isolated NVDA
  configuration, runs one probe scenario on the live NVDA process, and validates the JSON
  result plus privacy-safe log markers. Requires explicit user approval before running:
  it installs a test add-on into an isolated config and restarts NVDA.
#>
param(
  [Parameter(Mandatory = $true)]
  [ValidateSet(
    "imports", "text", "password", "password-native",
    "speech-espeak", "speech-oneCore", "speech-sapi5", "speech-silence",
    "speech-modes", "speech-pause", "speech-cancel", "speech-external",
    "speech-rate", "speech-synth-change", "speech-input", "render", "wx",
    "gestures", "gestures-binding", "measure", "soak"
  )]
  [string]$Scenario,
  [int]$WaitSeconds = 15,
  [int]$SoakSeconds = 600,
  [switch]$Fresh,
  [switch]$KeepRunning,
  [int]$LogLevel = 20,
  [string]$NvdaExe = "C:\Program Files\NVDA\nvda.exe"
)
$ErrorActionPreference = "Stop"
. (Join-Path (Split-Path $PSScriptRoot -Parent) "verify\common.ps1")
Assert-NvdaExecutable $NvdaExe
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$root = Join-Path $env:TEMP "opencode\nvda-m6"
$cfg = Join-Path $root "config-$Scenario"
$log = Join-Path $cfg "nvda.log"
$resultPath = Join-Path $cfg "m6-result-$Scenario.json"

function Stop-M6Fixture {
  Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
    Where-Object {
      (($_.CommandLine -like "*text_fixture.ps1*" -or $_.CommandLine -like "*speech_fixture.ps1*") -and ($_.ProcessId -ne $PID))
    } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

Stop-RunningNvda -NvdaExe $NvdaExe
Stop-M6Fixture
if ($Fresh -and (Test-Path $cfg)) { Remove-Item $cfg -Recurse -Force }
New-Item -ItemType Directory -Force $cfg | Out-Null
New-Item -ItemType Directory -Force $root | Out-Null

$speechSynth = $null
switch ($Scenario) {
  "speech-espeak" { $speechSynth = "espeak" }
  "speech-oneCore" { $speechSynth = "oneCore" }
  "speech-sapi5" { $speechSynth = "sapi5" }
  "speech-silence" { $speechSynth = "silence" }
  "speech-synth-change" { $speechSynth = "espeak" }
  "speech-modes" { $speechSynth = "oneCore" }
  "speech-pause" { $speechSynth = "oneCore" }
  "speech-cancel" { $speechSynth = "oneCore" }
  "speech-external" { $speechSynth = "oneCore" }
  "speech-rate" { $speechSynth = "oneCore" }
  "speech-input" { $speechSynth = "oneCore" }
}
$speechSection = ""
if ($speechSynth) {
  $speechSection = "`n[speech]`n`tsynth = $speechSynth`n"
}
$ini = @"
schemaVersion = 25
[general]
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
[nvdaVisualTools]
	[[magnifier]]
		enabled = False
	[[coordinator]]
		suppressBuiltIn = False
"@ + $speechSection
Set-Content -Path (Join-Path $cfg "nvda.ini") -Value $ini -Encoding UTF8

$addonDir = Join-Path $cfg "addons\nvdaVisualTools"
if (Test-Path $addonDir) { Remove-Item $addonDir -Recurse -Force }
New-Item -ItemType Directory -Force $addonDir | Out-Null
foreach ($item in @("manifest.ini", "globalPlugins", "visionEnhancementProviders", "installTasks.py", "locale", "doc")) {
  $src = Join-Path (Join-Path $repo "addon") $item
  if (Test-Path $src) { Copy-Item $src (Join-Path $addonDir $item) -Recurse -Force }
}
Update-StagedAddonCatalog -AddonDir $addonDir

$probeDir = Join-Path $cfg "addons\vtReadingProbe"
if (Test-Path $probeDir) { Remove-Item $probeDir -Recurse -Force }
$gestureProbeDir = Join-Path $cfg "addons\vtGestureProbe"
if (Test-Path $gestureProbeDir) { Remove-Item $gestureProbeDir -Recurse -Force }
if ($Scenario -eq "gestures-binding") {
  Copy-Item (Join-Path $PSScriptRoot "gesture_probe") $gestureProbeDir -Recurse -Force
} else {
  Copy-Item (Join-Path $PSScriptRoot "reading_probe") $probeDir -Recurse -Force
}

Set-Content -Path (Join-Path $cfg "m6-scenario.txt") -Value $Scenario -Encoding ASCII
Set-Content -Path (Join-Path $cfg "m6-soak-seconds.txt") -Value $SoakSeconds -Encoding ASCII
Remove-Item $resultPath -ErrorAction SilentlyContinue
Remove-Item $log -ErrorAction SilentlyContinue
$readyPath = Join-Path $root "text-fixture-ready.txt"
Remove-Item $readyPath -ErrorAction SilentlyContinue
$speechReadyPath = Join-Path $root "speech-fixture-ready.txt"
Remove-Item $speechReadyPath -ErrorAction SilentlyContinue

"=== M6 scenario $Scenario ==="
"config: $cfg"
$fixture = $null
try {
  if ($Scenario -in @("text", "password", "password-native", "measure")) {
    $fixtureMode = if ($Scenario -eq "text") { "edit" } else { $Scenario }
    $fixture = Start-Process -FilePath powershell -ArgumentList @(
      "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
      (Join-Path $PSScriptRoot "text_fixture.ps1"), "-Mode", $fixtureMode
    ) -PassThru
    $fixtureDeadline = (Get-Date).AddSeconds(20)
    while ((Get-Date) -lt $fixtureDeadline -and -not (Test-Path -LiteralPath $readyPath)) {
      Start-Sleep -Milliseconds 250
    }
    if (-not (Test-Path -LiteralPath $readyPath)) {
      throw "text fixture did not become ready"
    }
    Start-Sleep -Seconds 1
  } elseif ($Scenario -like "speech-*" -or $Scenario -like "gestures-*") {
    $fixture = Start-Process -FilePath powershell -ArgumentList @(
      "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
      (Join-Path $PSScriptRoot "speech_fixture.ps1")
    ) -PassThru
    $fixtureDeadline = (Get-Date).AddSeconds(20)
    while ((Get-Date) -lt $fixtureDeadline -and -not (Test-Path -LiteralPath $speechReadyPath)) {
      Start-Sleep -Milliseconds 250
    }
    if (-not (Test-Path -LiteralPath $speechReadyPath)) {
      throw "speech fixture did not become ready"
    }
    Start-Sleep -Seconds 1
  }
  $nvdaArgs = @("-c", $cfg, "-m", "-n", "en", "-f", $log, "-l", "$LogLevel")
  $proc = Start-Process -FilePath $NvdaExe -ArgumentList $nvdaArgs -PassThru
  $timeoutSeconds = if ($Scenario -eq "soak") { $WaitSeconds + $SoakSeconds + 20 } else { $WaitSeconds + 20 }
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
  Stop-M6Fixture
}

if (Test-Path -LiteralPath $log) {
  "--- M6PROBE lines ---"
  Select-String -Path $log -Pattern "M6PROBE\|" | ForEach-Object { $_.Line.Trim() }
}

$failures = New-Object System.Collections.Generic.List[string]
if (-not (Test-Path -LiteralPath $resultPath)) {
  $failures.Add("probe result missing (see $log)")
  if (Test-Path -LiteralPath $log) {
    $tail = @(Get-Content -LiteralPath $log -Tail 15) -join "`n"
    Write-Host $tail
  }
} else {
  $checkOut = & python (Join-Path $PSScriptRoot "check_result.py") `
    --scenario $Scenario --result $resultPath --log $log 2>&1
  $checkCode = $LASTEXITCODE
  $checkOut | ForEach-Object { $_.ToString() }
  if ($checkCode -ne 0) { $failures.Add("M6 probe result checker failed") }
}

$passed = Write-VerifySummary -Failures $failures -Name "M6 probe ($Scenario)"
if (-not $passed) { exit 1 }
exit 0

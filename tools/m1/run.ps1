<#
.SYNOPSIS
  M1 magnifier runner (dev tooling; not bundled). Starts NVDA with an isolated config, waits, quits,
  and prints add-on log lines.
#>
param(
  [Parameter(Mandatory = $true)]
  [ValidateSet("start", "start-relative", "start-filter", "start-250", "off", "soak", "fuzz", "idle", "curtain")]
  [string]$Scenario,
  [int]$WaitSeconds = 12,
  [int]$SoakSeconds = 0,
  [switch]$Fresh,
  [switch]$KeepConfig,
  [switch]$KeepRunning,
  [string]$Lang = "en",
  [int]$LogLevel = 20
)
$ErrorActionPreference = "Stop"
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$root = Join-Path $env:TEMP "opencode\nvda-m1"
$cfg = Join-Path $root "config-$Scenario"
$log = Join-Path $cfg "nvda.log"
$nvdaExe = "C:\Program Files\NVDA\nvda.exe"

function Stop-Nvda {
  if (Get-Process nvda -ErrorAction SilentlyContinue) {
    Start-Process -FilePath $nvdaExe -ArgumentList "-q" -Wait | Out-Null
    for ($i = 0; $i -lt 30; $i++) {
      if (-not (Get-Process nvda -ErrorAction SilentlyContinue)) { return }
      Start-Sleep -Milliseconds 500
    }
    Get-Process nvda -ErrorAction SilentlyContinue | Stop-Process -Force
  }
}

function Write-ScenarioConfig {
  param([string]$Path, [string]$Name)
  $addonEnabled = $true
  $builtinMag = $true
  $mode = "center"
  $filter = "normal"
  $zoom = 200
  $interval = 50
  $curtain = $false
  switch ($Name) {
    "start" { }
    "start-relative" { $mode = "relative" }
    "start-filter" { $filter = "inverted" }
    "start-250" { $zoom = 250 }
    "off" { $addonEnabled = $false }
    "idle" { $addonEnabled = $false; $builtinMag = $false }
    "curtain" { $curtain = $true }
    "soak" { $interval = 30 }
    "fuzz" {
      $zoom = "not-a-number"
      $filter = "bogus"
      $mode = "sideways"
      $interval = -5
    }
  }
  $bool = { param($v) if ($v) { "True" } else { "False" } }
  $ini = @"
schemaVersion = 25
[general]
showWelcomeDialogAtStartup = False
[update]
autoCheck = False
allowUsageStats = False
askedAllowUsageStats = True
[magnifier]
enabled = $(& $bool $builtinMag)
[vision]
	[[NVDAHighlighter]]
		enabled = False
[nvdaVisualTools]
	[[magnifier]]
		enabled = $(& $bool $addonEnabled)
		zoomLevel = $zoom
		zoomStep = 50
		colorFilter = $filter
		followMouse = True
		followFocus = True
		followReview = True
		followNavigator = True
		preferCaret = True
		trackingMode = $mode
		panStepPercent = 10
		updateIntervalMs = $interval
		overviewIdleMs = 5000
		announceTrackingFailure = True
		conflictCheck = all
		lastError = ""
	[[coordinator]]
		builtInMagnifierSnapshot = False
		builtInHighlighterSnapshot = False
		snapshotTimestamp = ""
		suppressBuiltIn = False
		restoreOnStartup = False
"@
  if ($curtain) {
    $ini += @"

[screenCurtain]
enabled = True
warnOnLoad = False
playToggleSounds = False
"@
  }
  Set-Content -Path (Join-Path $Path "nvda.ini") -Value $ini -Encoding UTF8
}

Stop-Nvda
if ($Fresh -and (Test-Path $cfg)) { Remove-Item $cfg -Recurse -Force }
New-Item -ItemType Directory -Force $cfg | Out-Null
if (-not $KeepConfig) { Write-ScenarioConfig -Path $cfg -Name $Scenario }

$addonDir = Join-Path $cfg "addons\nvdaVisualTools"
if (Test-Path $addonDir) { Remove-Item $addonDir -Recurse -Force }
New-Item -ItemType Directory -Force $addonDir | Out-Null
foreach ($item in @("manifest.ini", "globalPlugins", "visionEnhancementProviders", "installTasks.py", "locale", "doc")) {
  $src = Join-Path (Join-Path $repo "addon") $item
  if (Test-Path $src) { Copy-Item $src (Join-Path $addonDir $item) -Recurse -Force }
}
if (Test-Path $log) { Remove-Item $log -Force }

"=== M1 scenario $Scenario ==="
$proc = Start-Process -FilePath $nvdaExe -ArgumentList @("-c", $cfg, "-m", "-n", $Lang, "-f", $log, "-l", "$LogLevel") -PassThru
"nvda pid: $($proc.Id)"

$deadline = (Get-Date).AddSeconds($WaitSeconds + 20)
while ((Get-Date) -lt $deadline) {
  Start-Sleep -Milliseconds 500
  if (Test-Path $log) {
    if (Select-String -Path $log -Pattern "Visual Tools magnifier started|Visual Tools: post-startup" -Quiet) { break }
  }
}
Start-Sleep -Seconds 4
if ($SoakSeconds -gt 0) {
  "soaking for $SoakSeconds s"
  Start-Sleep -Seconds $SoakSeconds
}
if (-not $KeepRunning) { Stop-Nvda }
Start-Sleep -Seconds 2

"--- Visual Tools / errors ---"
if (Test-Path $log) {
  Select-String -Path $log -Pattern "Visual Tools|Traceback|ERROR - external:globalPlugins.nvdaVisualTools" | ForEach-Object { $_.Line.Trim() }
} else { "NO LOG FILE" }
"--- config after exit ---"
$ini = Get-Content (Join-Path $cfg "nvda.ini") -Raw
[regex]::Match($ini, "(?ms)^\[magnifier\]\s*\r?\n\s*enabled = \w+").Value

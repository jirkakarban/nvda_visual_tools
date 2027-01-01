# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  M1 magnifier runner (dev tooling; not bundled). Starts NVDA with an isolated config, waits, quits,
  and prints add-on log lines.
#>
param(
  [Parameter(Mandatory = $true)]
  [ValidateSet("start", "start-relative", "start-filter", "start-250", "off", "soak", "fuzz", "idle", "curtain", "conflict")]
  [string]$Scenario,
  [int]$WaitSeconds = 12,
  [int]$SoakSeconds = 0,
  [switch]$Fresh,
  [switch]$KeepConfig,
  [switch]$KeepRunning,
  [string]$Lang = "en",
  [int]$LogLevel = 20,
  [string]$NvdaExe = "C:\Program Files\NVDA\nvda.exe",
  [double]$MaxSoakCpuPercent = 15.0
)
$ErrorActionPreference = "Stop"
. (Join-Path (Split-Path $PSScriptRoot -Parent) "verify\common.ps1")
Assert-NvdaExecutable $NvdaExe
$script:failures = New-Object System.Collections.Generic.List[string]
$script:soakCpuPercent = $null
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$root = Join-Path $env:TEMP "opencode\nvda-m1"
$cfg = Join-Path $root "config-$Scenario"
$log = Join-Path $cfg "nvda.log"
$nvdaExe = $NvdaExe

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
		conflictCheck = window
		lastError = ""
	[[coordinator]]
		builtInMagnifierSnapshot = False
		builtInHighlighterSnapshot = False
		snapshotTimestamp = ""
		suppressBuiltIn = False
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
Update-StagedAddonCatalog -AddonDir $addonDir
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
  # Let startup/tracking settle, then measure steady-state NVDA CPU while soaking.
  Start-Sleep -Seconds 3
  $soakProcess = Get-Process -Name nvda -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($null -eq $soakProcess) {
    $script:failures.Add("soak: NVDA process is not running")
  } else {
    $soakProcess.Refresh()
    $cpuStart = $soakProcess.TotalProcessorTime
    $timeStart = Get-Date
    "soaking for $SoakSeconds s"
    Start-Sleep -Seconds $SoakSeconds
    $soakProcess.Refresh()
    if ($soakProcess.HasExited) {
      $script:failures.Add("soak: NVDA exited during the soak period")
    } else {
      $cpuEnd = $soakProcess.TotalProcessorTime
      $elapsed = ((Get-Date) - $timeStart).TotalSeconds
      if ($elapsed -gt 0) {
        $script:soakCpuPercent = (($cpuEnd - $cpuStart).TotalSeconds / $elapsed) * 100.0
        "soak CPU: {0:N2}% of one core over {1:N1}s (limit {2:N1}%)" -f $script:soakCpuPercent, $elapsed, $MaxSoakCpuPercent
      }
    }
  }
}
if (-not $KeepRunning) { Stop-Nvda }
Start-Sleep -Seconds 2

"--- Visual Tools / errors ---"
if (Test-Path $log) {
  Select-String -Path $log -Pattern "Visual Tools|Traceback|ERROR - external:globalPlugins.nvdaVisualTools" | ForEach-Object { $_.Line.Trim() }
} else { "NO LOG FILE" }
"--- config after exit ---"
$ini = if (Test-Path (Join-Path $cfg "nvda.ini")) { Get-Content (Join-Path $cfg "nvda.ini") -Raw } else { "" }
[regex]::Match($ini, "(?ms)^\[magnifier\]\s*\r?\n\s*enabled = \w+").Value

if (-not $KeepRunning) {
  $logText = if (Test-Path $log) { Get-Content -LiteralPath $log -Raw -Encoding UTF8 } else { "" }
  $allowPatterns = @()
  $expectedStarted = @{
    "start" = "Visual Tools magnifier started: zoom=200 mode=center filter=normal"
    "start-relative" = "Visual Tools magnifier started: zoom=200 mode=relative filter=normal"
    "start-filter" = "Visual Tools magnifier started: zoom=200 mode=center filter=inverted"
    "start-250" = "Visual Tools magnifier started: zoom=250 mode=center filter=normal"
    "fuzz" = "Visual Tools magnifier started: zoom=200 mode=center filter=normal"
    "soak" = "Visual Tools magnifier started: zoom=200 mode=center filter=normal"
  }
  if ($expectedStarted.ContainsKey($Scenario)) {
    if ($logText -notmatch [regex]::Escape($expectedStarted[$Scenario])) {
      $script:failures.Add("missing expected start log: $($expectedStarted[$Scenario])")
    }
    if ($logText -notmatch "Visual Tools: built-in magnifier suppression cleared") {
      $script:failures.Add("built-in magnifier suppression was not cleared on exit")
    }
    if ($ini -notmatch "(?ms)^\[magnifier\]\s*\r?\n\s*enabled = True") {
      $script:failures.Add("built-in magnifier config was not preserved as enabled")
    }
    if ($logText -notmatch "Visual Tools: MagInitialize OK") {
      $script:failures.Add("expected MagInitialize log missing")
    }
  } elseif ($Scenario -eq "off") {
    if ($logText -match "Visual Tools magnifier started:") {
      $script:failures.Add("add-on magnifier started while disabled")
    }
    if ($ini -notmatch "(?ms)^\[magnifier\]\s*\r?\n\s*enabled = True") {
      $script:failures.Add("built-in magnifier config should remain enabled when add-on magnifier is off")
    }
  } elseif ($Scenario -eq "idle") {
    if ($logText -match "Visual Tools magnifier started:") {
      $script:failures.Add("magnifier started while both features are disabled")
    }
    if ($ini -notmatch "(?ms)^\[magnifier\]\s*\r?\n\s*enabled = False") {
      $script:failures.Add("built-in magnifier config should remain disabled")
    }
  } elseif ($Scenario -eq "curtain") {
    $allowPatterns += "Cannot start the magnifier while the screen curtain is active"
    if ($logText -notmatch "Visual Tools magnifier start failed: Cannot start the magnifier while the screen curtain is active") {
      $script:failures.Add("missing expected screen-curtain start refusal")
    }
    if ($logText -match "Visual Tools magnifier started:") {
      $script:failures.Add("magnifier started while Screen Curtain is active")
    }
    if ($ini -notmatch "(?ms)^\[magnifier\]\s*\r?\n\s*enabled = True") {
      $script:failures.Add("built-in magnifier config was not restored under Screen Curtain")
    }
  } elseif ($Scenario -eq "conflict") {
    $allowPatterns += "Cannot start the magnifier\. Another magnifier application may already be running\."
    $allowPatterns += "Windows Magnifier is running; not starting the built-in magnifier"
    if ($logText -notmatch "Visual Tools magnifier start failed: Cannot start the magnifier\. Another magnifier application may already be running\.") {
      $script:failures.Add("missing expected Windows Magnifier conflict refusal")
    }
    if ($logText -match "Visual Tools magnifier started:") {
      $script:failures.Add("magnifier started while Windows Magnifier is running")
    }
    if ($logText -match "Visual Tools: MagInitialize OK") {
      $script:failures.Add("magnification API was initialized while Windows Magnifier is running")
    }
    if ($ini -notmatch "(?ms)^\[magnifier\]\s*\r?\n\s*enabled = True") {
      $script:failures.Add("built-in magnifier config was not restored after conflict")
    }
  }
  if ($null -ne $script:soakCpuPercent -and $script:soakCpuPercent -gt $MaxSoakCpuPercent) {
    $script:failures.Add(("soak CPU {0:N2}% of one core exceeds limit {1:N1}%" -f $script:soakCpuPercent, $MaxSoakCpuPercent))
  }
  [void](Assert-NvdaLogClean -LogPath $log -Failures $script:failures -AllowPatterns $allowPatterns -Label "m1/$Scenario")
  $passed = Write-VerifySummary -Failures $script:failures -Name "M1 scenario $Scenario"
  if (-not $passed) { exit 1 }
}

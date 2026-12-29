# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Live lifecycle checks with an isolated NVDA configuration.

.DESCRIPTION
  Scenarios:
    restart       Start with both add-on features enabled, quit, verify built-in values and the
                  add-on highlighter setting persist, then restart on the same config and verify
                  both features start again.
    stale-repair  Start with suppression flags left behind by an interrupted session and disabled
                  built-ins; verify startup repair restores built-in config and clears flags.

  Works with the installed NVDA or with a portable copy passed via -NvdaExe.
#>
param(
  [ValidateSet("restart", "stale-repair")]
  [string]$Scenario = "restart",
  [string]$NvdaExe = "C:\Program Files\NVDA\nvda.exe",
  [int]$WaitSeconds = 12
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")
Assert-NvdaExecutable $NvdaExe
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$root = Join-Path $env:TEMP "opencode\vt-verify"
$cfg = Join-Path $root "lifecycle-$Scenario"
$log = Join-Path $cfg "nvda.log"
$failures = New-Object System.Collections.Generic.List[string]

function Stop-TestNvda {
  Stop-RunningNvda -NvdaExe $NvdaExe
}

function Set-UpAddon {
  param([string]$Path)
  $addonDir = Join-Path $Path "addons\nvdaVisualTools"
  if (Test-Path $addonDir) { Remove-Item $addonDir -Recurse -Force }
  New-Item -ItemType Directory -Force $addonDir | Out-Null
  foreach ($item in @("manifest.ini", "globalPlugins", "visionEnhancementProviders", "installTasks.py", "locale", "doc")) {
    $src = Join-Path (Join-Path $repo "addon") $item
    if (Test-Path $src) { Copy-Item $src (Join-Path $addonDir $item) -Recurse -Force }
  }
  Update-StagedAddonCatalog -AddonDir $addonDir
}

function Wait-ForLogPattern {
  param([string]$LogPath, [string]$Pattern, [int]$TimeoutSeconds)
  $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
  while ((Get-Date) -lt $deadline) {
    if (Test-Path -LiteralPath $LogPath) {
      try {
        $text = Get-Content -LiteralPath $LogPath -Raw -Encoding UTF8
        if ($text -match $Pattern) { return $true }
      } catch {
        # Log may be mid-write; retry.
      }
    }
    Start-Sleep -Milliseconds 500
  }
  return $false
}

function Start-TestSession {
  param([string]$Path, [string]$LogPath, [int]$TimeoutSeconds, [string]$Label)
  if (Test-Path -LiteralPath $LogPath) { Remove-Item -LiteralPath $LogPath -Force }
  $proc = Start-Process -FilePath $NvdaExe -ArgumentList @("-c", $Path, "-m", "-n", "en", "-f", $LogPath, "-l", "20") -PassThru
  $ok = Wait-ForLogPattern -LogPath $LogPath -Pattern "Visual Tools: post-startup" -TimeoutSeconds $TimeoutSeconds
  if (-not $ok) { $failures.Add("$Label`: NVDA did not reach post-startup") }
  return $proc
}

function Assert-Pattern {
  param([string]$Text, [string]$Pattern, [string]$Message)
  if ($Text -notmatch $Pattern) { $failures.Add($Message) }
}

function Test-ConfigEnabled {
  param([string]$Ini, [string]$Pattern, [string]$Message)
  if ($Ini -notmatch $Pattern) { $failures.Add($Message) }
}

Stop-TestNvda
if (Test-Path $cfg) { Remove-Item $cfg -Recurse -Force }
New-Item -ItemType Directory -Force $cfg | Out-Null
Set-UpAddon $cfg

if ($Scenario -eq "restart") {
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
		enabled = True
	[[nvdaVisualToolsHighlighter]]
		enabled = True
		defaultColor = "#FF0000"
		defaultWidth = 4
		defaultStyle = "solid"
		defaultMargin = 6
[nvdaVisualTools]
	[[magnifier]]
		enabled = True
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
		builtInMagnifierSnapshot = False
		builtInHighlighterSnapshot = False
		snapshotTimestamp = ""
		suppressBuiltIn = False
"@
  Set-Content -Path (Join-Path $cfg "nvda.ini") -Value $ini -Encoding UTF8
  foreach ($pass in @(1, 2)) {
    $label = "restart pass $pass"
    [void](Start-TestSession -Path $cfg -LogPath $log -TimeoutSeconds ($WaitSeconds + 20) -Label $label)
    $started = Wait-ForLogPattern -LogPath $log -Pattern "Visual Tools magnifier started:" -TimeoutSeconds ($WaitSeconds + 15)
    if (-not $started) { $failures.Add("$label`: add-on magnifier did not start") }
    $providerStarted = Wait-ForLogPattern -LogPath $log -Pattern "Visual Tools: starting highlighter provider" -TimeoutSeconds 15
    if (-not $providerStarted) { $failures.Add("$label`: add-on highlighter provider did not start") }
    Start-Sleep -Seconds 2
    Stop-TestNvda
    Start-Sleep -Seconds 2
    $logText = if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Raw -Encoding UTF8 } else { "" }
    Assert-Pattern $logText "Visual Tools: startup suppression magnifier=True\(True\) highlighter=True\(True\)" "$label`: startup did not record both built-in snapshots"
    Assert-Pattern $logText "Visual Tools magnifier started:" "$label`: missing magnifier start log"
    Assert-Pattern $logText "Visual Tools: starting highlighter provider" "$label`: missing provider start log"
    Assert-Pattern $logText "Visual Tools: built-in magnifier suppression cleared" "$label`: built-in magnifier suppression not cleared on exit"
    Assert-Pattern $logText "Visual Tools: built-in highlighter suppression cleared" "$label`: built-in highlighter suppression not cleared on exit"
    [void](Assert-NvdaLogClean -LogPath $log -Failures $failures -Label $label)
    $configText = if (Test-Path (Join-Path $cfg "nvda.ini")) { Get-Content (Join-Path $cfg "nvda.ini") -Raw } else { "" }
    Test-ConfigEnabled $configText "(?ms)^\[magnifier\]\s*\r?\n\s*enabled = True" "$label`: built-in magnifier config not preserved as enabled"
    Test-ConfigEnabled $configText "(?ms)\[\[NVDAHighlighter\]\]\s*\r?\n\s*enabled = True" "$label`: built-in highlighter config not preserved as enabled"
    Test-ConfigEnabled $configText "(?ms)\[\[nvdaVisualToolsHighlighter\]\]\s*\r?\n\s*enabled = True" "$label`: add-on highlighter setting was lost"
    Test-ConfigEnabled $configText "(?ms)\[\[magnifier\]\]\s*\r?\n\s*enabled = True" "$label`: add-on magnifier setting was lost"
  }
} else {
  # Simulate an interrupted session: suppression flags survive, add-on features are off, and
  # the built-in config values were left disabled.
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
		builtInMagnifierSnapshot = True
		builtInHighlighterSnapshot = True
		suppressMagnifier = True
		suppressHighlighter = True
		suppressBuiltIn = True
"@
  Set-Content -Path (Join-Path $cfg "nvda.ini") -Value $ini -Encoding UTF8
  [void](Start-TestSession -Path $cfg -LogPath $log -TimeoutSeconds ($WaitSeconds + 20) -Label "stale-repair")
  Start-Sleep -Seconds 3
  Stop-TestNvda
  Start-Sleep -Seconds 2
  $logText = if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Raw -Encoding UTF8 } else { "" }
  Assert-Pattern $logText "Visual Tools: repaired stale built-in suppression" "stale-repair`: repair log line missing"
  [void](Assert-NvdaLogClean -LogPath $log -Failures $failures -Label "stale-repair")
  $configText = if (Test-Path (Join-Path $cfg "nvda.ini")) { Get-Content (Join-Path $cfg "nvda.ini") -Raw } else { "" }
  Test-ConfigEnabled $configText "(?ms)^\[magnifier\]\s*\r?\n\s*enabled = True" "stale-repair`: built-in magnifier config not restored from snapshot"
  Test-ConfigEnabled $configText "(?ms)\[\[NVDAHighlighter\]\]\s*\r?\n\s*enabled = True" "stale-repair`: built-in highlighter config not restored from snapshot"
  Test-ConfigEnabled $configText "(?ms)\[\[nvdaVisualToolsHighlighter\]\]\s*\r?\n\s*enabled = False" "stale-repair`: add-on highlighter should remain disabled"
  Test-ConfigEnabled $configText "(?ms)\[\[coordinator\]\]\s*\r?\n(?:\s+\w+ = .*\r?\n)*?\s*?suppressMagnifier = False" "stale-repair`: magnifier suppression flag was not cleared"
  Test-ConfigEnabled $configText "(?ms)\[\[coordinator\]\]\s*\r?\n(?:\s+\w+ = .*\r?\n)*?\s*?suppressHighlighter = False" "stale-repair`: highlighter suppression flag was not cleared"
  Test-ConfigEnabled $configText "(?ms)\[\[coordinator\]\]\s*\r?\n(?:\s+\w+ = .*\r?\n)*?\s*?suppressBuiltIn = False" "stale-repair`: legacy suppression flag was not cleared"
}

$passed = Write-VerifySummary -Failures $failures -Name "Lifecycle $Scenario"
if (-not $passed) { exit 1 }

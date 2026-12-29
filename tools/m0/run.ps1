# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  M0 compatibility-spike runner (throwaway dev tooling; not part of the add-on bundle).
.DESCRIPTION
  Prepares an isolated NVDA config for a scenario, copies the current add-on sources into its
  addons directory, starts NVDA with debug logging, waits for probes, quits NVDA, and prints all
  M0PROBE lines from the log.
#>
param(
  [Parameter(Mandatory = $true)]
  [ValidateSet(
    "imports", "suppress-magnifier", "nosuppress-magnifier",
    "suppress-highlighter", "nosuppress-highlighter", "suppress-all",
    "fail-provider", "routing-active", "routing-inactive",
    "detect", "render", "soak", "config", "profile", "swap"
  )]
  [string]$Scenario,
  [int]$WaitSeconds = 12,
  [int]$SoakSeconds = 0,
  [switch]$KeepRunning,
  [switch]$Fresh,
  [switch]$KeepConfig,
  [string]$NvdaExe = "C:\Program Files\NVDA\nvda.exe"
)

$ErrorActionPreference = "Stop"
. (Join-Path (Split-Path $PSScriptRoot -Parent) "verify\common.ps1")
Assert-NvdaExecutable $NvdaExe
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$root = Join-Path $env:TEMP "opencode\nvda-m0"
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
  $builtinMag = $false; $builtinHl = $false; $addonMag = $false; $addonHl = $false
  switch ($Name) {
    "imports" { }
    "suppress-magnifier" { $builtinMag = $true; $addonMag = $true }
    "nosuppress-magnifier" { $builtinMag = $true }
    "suppress-highlighter" { $builtinHl = $true; $addonHl = $true }
    "nosuppress-highlighter" { $builtinHl = $true }
    "suppress-all" { $builtinMag = $true; $builtinHl = $true; $addonMag = $true; $addonHl = $true }
    "fail-provider" { $builtinHl = $true; $addonHl = $true }
    "routing-active" { $addonMag = $true }
    "routing-inactive" { }
    "detect" { }
    "render" { }
    "soak" { $builtinMag = $true; $addonMag = $true }
    "config" { $addonMag = $true }
    "profile" { $builtinHl = $true; $addonHl = $true }
    "swap" { $builtinHl = $true }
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
		enabled = $(& $bool $builtinHl)
	[[nvdaVisualToolsHighlighter]]
		enabled = $(& $bool $addonHl)
[nvdaVisualTools]
	[[magnifier]]
		enabled = $(& $bool $addonMag)
	[[coordinator]]
		suppressBuiltIn = false
"@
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

$env:NVT_M0_SCENARIO = $Scenario
if ($Scenario -eq "fail-provider") { $env:NVT_M0_FAIL_PROVIDER = "1" } else { Remove-Item Env:\NVT_M0_FAIL_PROVIDER -ErrorAction SilentlyContinue }
Set-Content -Path (Join-Path $cfg "m0-scenario.txt") -Value $Scenario -Encoding ASCII
Remove-Item (Join-Path $cfg "m0-fail-provider") -ErrorAction SilentlyContinue
if ($Scenario -eq "fail-provider") { Set-Content -Path (Join-Path $cfg "m0-fail-provider") -Value "1" -Encoding UTF8 }

"=== scenario $Scenario ==="
"config: $cfg"
"addon:  $addonDir"
$proc = Start-Process -FilePath $nvdaExe -ArgumentList @("-c", $cfg, "-m", "-n", "en", "-f", $log, "-l", "10") -PassThru
"nvda pid: $($proc.Id)"

$deadline = (Get-Date).AddSeconds($WaitSeconds + 20)
$done = $false
while ((Get-Date) -lt $deadline) {
  Start-Sleep -Milliseconds 500
  if (Test-Path $log) {
    if (Select-String -Path $log -Pattern "M0PROBE\|probes-done" -Quiet) { $done = $true; break }
  }
}

if ($SoakSeconds -gt 0) {
  "soaking for $SoakSeconds s"
  Start-Sleep -Seconds $SoakSeconds
}
Start-Sleep -Seconds 2

if (-not $KeepRunning) { Stop-Nvda }

"=== probes-done marker: $done ==="
if (Test-Path $log) {
  "--- M0PROBE lines ---"
  Select-String -Path $log -Pattern "M0PROBE\|" | ForEach-Object { $_.Line.Trim() }
  "--- error/traceback summary ---"
  Select-String -Path $log -Pattern "ERROR|Traceback|CRITICAL" | Select-Object -First 20 | ForEach-Object { $_.Line.Trim() }
} else {
  "NO LOG FILE"
}

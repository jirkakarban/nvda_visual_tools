# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Automated release/regression verification for NVDA Visual Tools.

.DESCRIPTION
  Runs the automated unit/release suite and, unless -SkipLive is given, the live NVDA
  integration checks using either the installed NVDA (default) or a portable copy passed via
  -NvdaExe. Each step runs as a child process with an isolated configuration; per-step logs are
  saved under -OutDir (default under the temp directory). Exits non-zero if any step fails.

  Examples:
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1 -SkipLive
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1 -NvdaExe "D:\NVDA\nvda.exe"
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1 -IncludeSoak
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1 -IncludeSoak -SoakSeconds 300
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1 -IncludeBrowseProbe
#>
param(
  [string]$NvdaExe = "C:\Program Files\NVDA\nvda.exe",
  [switch]$SkipUnit,
  [switch]$SkipLive,
  [switch]$IncludeSoak,
  [switch]$IncludeBrowseProbe,
  [int]$SoakSeconds = 0,
  [double]$MaxSoakCpuPercent = 15.0,
  [int]$WaitSeconds = 10,
  [string]$OutDir = ""
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
if (-not $OutDir) {
  $OutDir = Join-Path $env:TEMP ("opencode\vt-verify-run-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
}
New-Item -ItemType Directory -Force $OutDir | Out-Null
$results = New-Object System.Collections.Generic.List[object]
$powershell = (Get-Command powershell -ErrorAction SilentlyContinue).Source
if (-not $powershell) { $powershell = (Get-Command pwsh -ErrorAction SilentlyContinue).Source }
if (-not $powershell) { throw "PowerShell host not found" }

function Save-Output {
  param([string]$Name, [object[]]$Output)
  $safeName = ($Name -replace '[^\w\.-]', '_')
  $path = Join-Path $OutDir "$safeName.log"
  $lines = @()
  if ($null -ne $Output) {
    $lines = @($Output | ForEach-Object {
      if ($null -eq $_) { return }
      $_.ToString()
    })
  }
  if ($lines.Count -gt 0) {
    $lines | Set-Content -LiteralPath $path -Encoding UTF8
  } else {
    Set-Content -LiteralPath $path -Value "" -Encoding UTF8
  }
  return $path
}

function Add-Result {
  param([string]$Name, [bool]$Passed, [string]$LogPath)

  $status = if ($Passed) { "PASS" } else { "FAIL" }
  $results.Add([pscustomobject]@{
    Name = $Name
    Status = $status
    Log = $LogPath
  })
  Write-Host ("{0,-4} {1}" -f $status, $Name)
}

function Invoke-ChildStep {
  param([string]$Name, [string]$FilePath, [string[]]$Arguments)
  Write-Host "--- $Name ---"
  $oldPreference = $ErrorActionPreference
  $ErrorActionPreference = "Continue"
  try {
    $output = & $FilePath @Arguments 2>&1
    $code = $LASTEXITCODE
  } finally {
    $ErrorActionPreference = $oldPreference
  }
  $logPath = Save-Output -Name $Name -Output $output
  Add-Result -Name $Name -Passed ($code -eq 0) -LogPath $logPath
  return [int]$code
}

function Clear-LiveArtifacts {
  Stop-RunningNvda -NvdaExe $NvdaExe
  # A failed M3 run can leave the WinForms fixture behind; it is identifiable by button.ps1.
  Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*button.ps1*" -and $_.ProcessId -ne $PID } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

$python = (Get-Command python -ErrorAction SilentlyContinue)
if (-not $python) { throw "python was not found on PATH" }
$pythonExe = $python.Source

if (-not $SkipUnit) {
  $oldPreference = $ErrorActionPreference
  $ErrorActionPreference = "Continue"
  try {
    $unitOut = & $pythonExe -m unittest discover -s tests -v 2>&1
    $unitCode = $LASTEXITCODE
  } finally {
    $ErrorActionPreference = $oldPreference
  }
  $unitLog = Save-Output -Name "unit-tests" -Output $unitOut
  Add-Result -Name "unit/static/release tests" -Passed ($unitCode -eq 0) -LogPath $unitLog

  Write-Host "--- py_compile ---"
  $pyFiles = @(Get-ChildItem -Path (Join-Path $repo "addon") -Recurse -Filter "*.py" |
    Where-Object { $_.FullName -notmatch '__pycache__' } |
    ForEach-Object { $_.FullName })
  $oldPreference = $ErrorActionPreference
  $ErrorActionPreference = "Continue"
  try {
    $compileOut = & $pythonExe -m py_compile @pyFiles 2>&1
    $compileCode = $LASTEXITCODE
  } finally {
    $ErrorActionPreference = $oldPreference
  }
  $compileLog = Save-Output -Name "py-compile" -Output $compileOut
  Add-Result -Name "py_compile" -Passed ($compileCode -eq 0) -LogPath $compileLog
}

if (-not $SkipLive) {
  Assert-NvdaExecutable $NvdaExe
  Write-Host "NVDA executable: $NvdaExe"
  if (Test-Path -LiteralPath $NvdaExe) {
    $versionInfo = (Get-Item -LiteralPath $NvdaExe).VersionInfo
    Write-Host "NVDA version: $($versionInfo.ProductVersion)"
  }
  Clear-LiveArtifacts

  $logAudit = Join-Path $repo "tools\logaudit\run.ps1"
  [void](Invoke-ChildStep -Name "live-logaudit" -FilePath $powershell -Arguments @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $logAudit, "-NvdaExe", $NvdaExe
  ))
  Clear-LiveArtifacts

  $m1 = Join-Path $repo "tools\m1\run.ps1"
  foreach ($scenario in @("start", "start-relative", "start-filter", "start-250", "off", "fuzz", "idle", "curtain")) {
    [void](Invoke-ChildStep -Name "m1-$scenario" -FilePath $powershell -Arguments @(
      "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $m1,
      "-Scenario", $scenario, "-WaitSeconds", "$WaitSeconds", "-NvdaExe", $NvdaExe
    ))
    Clear-LiveArtifacts
  }
  $soakToRun = $SoakSeconds
  if ($IncludeSoak -and $soakToRun -le 0) { $soakToRun = 1800 }
  if ($soakToRun -gt 0) {
    [void](Invoke-ChildStep -Name "m1-soak" -FilePath $powershell -Arguments @(
      "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $m1,
      "-Scenario", "soak", "-WaitSeconds", "$WaitSeconds", "-SoakSeconds", "$soakToRun",
      "-MaxSoakCpuPercent", "$MaxSoakCpuPercent", "-NvdaExe", $NvdaExe
    ))
    Clear-LiveArtifacts
  }

  $m3 = Join-Path $repo "tools\m3\run.ps1"
  foreach ($scenario in @("suppress", "off", "rules", "contexts", "follow", "none")) {
    [void](Invoke-ChildStep -Name "m3-$scenario" -FilePath $powershell -Arguments @(
      "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $m3,
      "-Scenario", $scenario, "-WaitSeconds", "$WaitSeconds", "-NvdaExe", $NvdaExe
    ))
    Clear-LiveArtifacts
  }

  # Post-M10 live scenarios: live settings application, synthesizer switch mid-utterance,
  # and removal while reading is active (the remaining M7/M8/M9 scenarios run in the
  # separate reading/ticker/reader loops documented in docs/M10_RELEASE_REPORT.md).
  $readingLive = Join-Path $repo "tools\reading\run.ps1"
  foreach ($scenario in @("synth-switch", "removal")) {
    [void](Invoke-ChildStep -Name "reading-$scenario" -FilePath $powershell -Arguments @(
      "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $readingLive,
      "-Scenario", $scenario, "-WaitSeconds", "$WaitSeconds", "-NvdaExe", $NvdaExe
    ))
    Clear-LiveArtifacts
  }
  $tickerLive = Join-Path $repo "tools\ticker\run.ps1"
  [void](Invoke-ChildStep -Name "ticker-settings-live" -FilePath $powershell -Arguments @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $tickerLive,
    "-Scenario", "settings-live", "-WaitSeconds", "$WaitSeconds", "-NvdaExe", $NvdaExe
  ))
  Clear-LiveArtifacts
  $readerLive = Join-Path $repo "tools\reader\run.ps1"
  [void](Invoke-ChildStep -Name "reader-settings-live" -FilePath $powershell -Arguments @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $readerLive,
    "-Scenario", "settings-live", "-WaitSeconds", "$WaitSeconds", "-NvdaExe", $NvdaExe
  ))
  Clear-LiveArtifacts

  $lifecycle = Join-Path $repo "tools\verify\lifecycle-check.ps1"
  foreach ($scenario in @("restart", "stale-repair")) {
    [void](Invoke-ChildStep -Name "lifecycle-$scenario" -FilePath $powershell -Arguments @(
      "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $lifecycle,
      "-Scenario", $scenario, "-WaitSeconds", "$WaitSeconds", "-NvdaExe", $NvdaExe
    ))
    Clear-LiveArtifacts
  }

  $uninstallCheck = Join-Path $repo "tools\m0\uninstall-check.ps1"
  [void](Invoke-ChildStep -Name "uninstall-check" -FilePath $powershell -Arguments @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $uninstallCheck,
    "-WaitSeconds", "$WaitSeconds", "-NvdaExe", $NvdaExe
  ))
  Clear-LiveArtifacts

  $conflictCheck = Join-Path $repo "tools\verify\magnifier-conflict.ps1"
  [void](Invoke-ChildStep -Name "magnifier-conflict" -FilePath $powershell -Arguments @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $conflictCheck,
    "-WaitSeconds", "$WaitSeconds", "-NvdaExe", $NvdaExe
  ))
  Clear-LiveArtifacts

  $driftProbe = Join-Path $repo "tools\verify\magnifier-drift.ps1"
  [void](Invoke-ChildStep -Name "magnifier-drift" -FilePath $powershell -Arguments @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $driftProbe, "-NvdaExe", $NvdaExe
  ))
  Clear-LiveArtifacts

  $panelProbe = Join-Path $repo "tools\verify\panel-probe.ps1"
  foreach ($lang in @("en", "cs")) {
    [void](Invoke-ChildStep -Name "panel-probe-$lang" -FilePath $powershell -Arguments @(
      "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $panelProbe,
      "-Lang", $lang, "-NvdaExe", $NvdaExe
    ))
    Clear-LiveArtifacts
  }

  # Optional browser-based check: needs Microsoft Edge and opens a temporary browser window.
  if ($IncludeBrowseProbe) {
    $browseProbe = Join-Path $repo "tools\verify\browse-probe.ps1"
    foreach ($mode in @("addon", "builtin")) {
      [void](Invoke-ChildStep -Name "browse-probe-$mode" -FilePath $powershell -Arguments @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $browseProbe,
        "-Mode", $mode, "-NvdaExe", $NvdaExe
      ))
      Clear-LiveArtifacts
    }
  }
}

Write-Host ""
Write-Host "=== Verification summary ==="
$failed = @($results | Where-Object { $_.Status -ne "PASS" })
foreach ($result in $results) {
  Write-Host ("{0,-4} {1}" -f $result.Status, $result.Name)
}
Write-Host "Logs: $OutDir"
Write-Host ("Total: {0}  Passed: {1}  Failed: {2}" -f $results.Count, ($results.Count - $failed.Count), $failed.Count)
if ($failed.Count -gt 0) { exit 1 }
exit 0

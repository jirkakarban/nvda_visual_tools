# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Live Windows Magnifier conflict check.

.DESCRIPTION
  Starts Windows Magnifier (unless it is already running), runs the M1 "conflict" scenario with
  the add-on magnifier configured, verifies that NVDA refuses to start and restores built-in
  config, then closes the Magnifier process started by this script.

  If Windows Magnifier cannot be started on this system the check is reported as SKIPPED and
  exits 0; the caller still sees the SKIPPED line in the output.
#>
param(
  [string]$NvdaExe = "C:\Program Files\NVDA\nvda.exe",
  [int]$WaitSeconds = 10
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")
Assert-NvdaExecutable $NvdaExe
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$m1Script = Join-Path $repo "tools\m1\run.ps1"
$script:exitCode = 0

function Stop-NewMagnifier {
  param([int[]]$KeepIds)
  foreach ($proc in @(Get-Process magnify -ErrorAction SilentlyContinue)) {
    if ($KeepIds -contains $proc.Id) { continue }
    try {
      $proc.Kill()
      [void]$proc.WaitForExit(3000)
    } catch {
      Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
    }
  }
}

Stop-RunningNvda -NvdaExe $NvdaExe
$beforeIds = @(Get-Process magnify -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
$usedExisting = $beforeIds.Count -gt 0
if (-not $usedExisting) {
  try {
    Start-Process -FilePath "magnify.exe" -ErrorAction Stop
  } catch {
    Write-Host "SKIPPED: Windows Magnifier could not be started: $($_.Exception.Message)"
    exit 0
  }
  $deadline = (Get-Date).AddSeconds(5)
  $newProcesses = @()
  while ((Get-Date) -lt $deadline) {
    $newProcesses = @(Get-Process magnify -ErrorAction SilentlyContinue | Where-Object { $beforeIds -notcontains $_.Id })
    if ($newProcesses.Count -gt 0) { break }
    Start-Sleep -Milliseconds 250
  }
  if ($newProcesses.Count -eq 0) {
    Write-Host "SKIPPED: Windows Magnifier did not start in this environment"
    exit 0
  }
  Start-Sleep -Seconds 1
}

try {
  $output = & powershell -NoProfile -ExecutionPolicy Bypass -File $m1Script -Scenario conflict -NvdaExe $NvdaExe -WaitSeconds $WaitSeconds 2>&1
  $code = $LASTEXITCODE
  $output | ForEach-Object { $_.ToString() }
  if ($code -ne 0) {
    Write-Host "Windows Magnifier conflict check FAILED"
    $script:exitCode = 1
  } else {
    Write-Host "Windows Magnifier conflict check PASS"
  }
} finally {
  Stop-RunningNvda -NvdaExe $NvdaExe
  if (-not $usedExisting) {
    Stop-NewMagnifier -KeepIds $beforeIds
  }
}
exit $script:exitCode

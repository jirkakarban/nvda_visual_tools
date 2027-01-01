# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Live Windows Magnifier conflict check.

.DESCRIPTION
  Starts Windows Magnifier (unless it is already running), runs the M1 "conflict" scenario with
  the add-on magnifier configured, verifies that NVDA refuses to start and restores built-in
  config, then switches the Windows Magnifier started by this script off again (graceful window
  close first, then its toggle hotkey as a test-only fallback, then force termination) and
  verifies that it exited.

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

Add-Type @"
using System;
using System.Runtime.InteropServices;
public class VtWindowsMagnifier {
  [DllImport("user32.dll")] public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);
  public static void ToggleOff() {
    keybd_event(0x5B, 0, 0, UIntPtr.Zero);
    keybd_event(0x1B, 0, 0, UIntPtr.Zero);
    keybd_event(0x1B, 0, 2, UIntPtr.Zero);
    keybd_event(0x5B, 0, 2, UIntPtr.Zero);
  }
}
"@

function Get-NewMagnifierProcesses {
  param([int[]]$KeepIds)
  @(Get-Process magnify -ErrorAction SilentlyContinue | Where-Object { $KeepIds -notcontains $_.Id })
}

function Stop-NewMagnifier {
  param([int[]]$KeepIds)
  if (@(Get-NewMagnifierProcesses -KeepIds $KeepIds).Count -eq 0) { return $true }
  # First try a graceful window close; this needs no input synthesis.
  foreach ($proc in @(Get-NewMagnifierProcesses -KeepIds $KeepIds)) {
    try { [void]$proc.CloseMainWindow() } catch { }
  }
  $deadline = (Get-Date).AddSeconds(2)
  while ((Get-Date) -lt $deadline) {
    if (@(Get-NewMagnifierProcesses -KeepIds $KeepIds).Count -eq 0) { return $true }
    Start-Sleep -Milliseconds 200
  }
  # Windows Magnifier runs with UIAccess and may reject forceful termination from a normal
  # process; its own toggle hotkey (Windows logo key + Esc) switches it off cleanly and
  # resets the ScreenMagnifier running state. Only send it while the process we started
  # is still alive. This is a bounded test-tooling exception recorded in SECURITY_AUDIT.md.
  try {
    [VtWindowsMagnifier]::ToggleOff()
  } catch {
    Write-Host "WARNING: could not send the Windows Magnifier toggle hotkey: $($_.Exception.Message)"
  }
  $deadline = (Get-Date).AddSeconds(5)
  while ((Get-Date) -lt $deadline) {
    if (@(Get-NewMagnifierProcesses -KeepIds $KeepIds).Count -eq 0) { return $true }
    Start-Sleep -Milliseconds 200
  }
  # Fallback: force termination of the process started by this script.
  foreach ($proc in @(Get-NewMagnifierProcesses -KeepIds $KeepIds)) {
    try {
      $proc.Kill()
      [void]$proc.WaitForExit(2000)
    } catch {
      Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
    }
  }
  return @(Get-NewMagnifierProcesses -KeepIds $KeepIds).Count -eq 0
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
    [void](Stop-NewMagnifier -KeepIds $beforeIds)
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
    if (-not (Stop-NewMagnifier -KeepIds $beforeIds)) {
      Write-Host "Windows Magnifier did not switch off; turn it off manually (Windows logo key + Esc)."
      $script:exitCode = 1
    }
  }
}
exit $script:exitCode

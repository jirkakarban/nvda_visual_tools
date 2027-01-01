# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Log-privacy audit: verify the add-on never writes application content to NVDA's log or config.

.DESCRIPTION
  Stages the add-on from addon/ into an isolated configuration, opens and focuses a dedicated
  WinForms text fixture whose title/body contain unique markers, starts NVDA at the most verbose
  log level, exercises Read from Here (A), Ticker (C), and Document Reader (B) over those markers
  with a test-only probe add-on, quits NVDA, and then checks the log and config.

  Pass criteria:
    * no marker appears in any add-on log line ("Visual Tools ...");
    * no marker appears in the add-on configuration;
    * the marker window was actually focused (positive control: NVDA core's verbose speech log
      must contain the marker title, proving the test exercised a real application window);
    * each reading mode started and its retained source/snapshot contained all unique markers
      (probe report stores only booleans and numeric counts, never content);
    * the add-on produced log lines (features started).

  Note: NVDA core itself logs speech output (including window titles) at IO/debug levels. Those
  lines are outside the add-on and are printed as informational; at the default INFO log level
  they are not written.

  Run after changing anything that logs. Exits non-zero on failure.
#>
param(
  [string]$Repo = "",
  [int]$WaitSeconds = 10,
  [string]$NvdaExe = "C:\Program Files\NVDA\nvda.exe"
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "..\verify\common.ps1")
Assert-NvdaExecutable $NvdaExe
if (-not $Repo) { $Repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent }
$nvdaExe = $NvdaExe
$root = Join-Path $env:TEMP "opencode\nvda-logaudit"
$cfg = Join-Path $root "config"
$suffix = -join ((48..57) + (97..122) | Get-Random -Count 8 | ForEach-Object { [char]$_ })
$markerTitle = "SECRETMARK_TITLE_$suffix"
$markerBody = "SECRETMARK_BODY_$suffix"
$markerA = "SECRETMARK_A_$suffix"
$markerC = "SECRETMARK_C_$suffix"
$markerB = "SECRETMARK_B_$suffix"
$handleFile = Join-Path $root "fixture-handle.txt"
$boxHandleFile = Join-Path $root "fixture-box-handle.txt"
$probeStartFile = Join-Path $root "reading-probe-start.txt"
$probeReport = Join-Path $root "reading-probe.json"
$probeControl = Join-Path $root "reading-probe-control.json"
$fixtureScript = Join-Path $PSScriptRoot "fixture.ps1"
$probeSource = Join-Path $PSScriptRoot "probe"
$log = Join-Path $cfg "nvda.log"
$script:failures = 0
function Fail([string]$Message) {
  $script:failures++
  "FAIL: $Message"
}

function Stop-Nvda {
  if (Get-Process nvda -ErrorAction SilentlyContinue) {
    Start-Process -FilePath $nvdaExe -ArgumentList "-q" -Wait -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 3
  }
  Get-Process nvda -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
}

Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
  Where-Object { $_.CommandLine -like "*logaudit*fixture.ps1*" } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Stop-Nvda
Start-Sleep -Seconds 2
Remove-Item -LiteralPath $handleFile -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $boxHandleFile -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $probeStartFile -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $probeReport -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $probeControl -Force -ErrorAction SilentlyContinue

if (Test-Path $cfg) { Remove-Item $cfg -Recurse -Force }
New-Item -ItemType Directory -Force (Join-Path $cfg "addons\nvdaVisualTools") | Out-Null
New-Item -ItemType Directory -Force (Join-Path $cfg "addons\vtLogAuditProbe") | Out-Null

$src = Join-Path $Repo "addon"
if (-not (Test-Path (Join-Path $src "manifest.ini"))) { throw "addon\manifest.ini not found under $src" }
foreach ($item in @("manifest.ini", "globalPlugins", "visionEnhancementProviders", "installTasks.py", "locale", "doc")) {
  Copy-Item (Join-Path $src $item) (Join-Path (Join-Path $cfg "addons\nvdaVisualTools") $item) -Recurse -Force
}
Update-StagedAddonCatalog -AddonDir (Join-Path $cfg "addons\nvdaVisualTools")
foreach ($item in @("manifest.ini", "globalPlugins")) {
  Copy-Item (Join-Path $probeSource $item) (Join-Path (Join-Path $cfg "addons\vtLogAuditProbe") $item) -Recurse -Force
}
Get-ChildItem -Path (Join-Path $cfg "addons") -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
  Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

$ini = @"
schemaVersion = 25
[general]
language = en
showWelcomeDialogAtStartup = False
[speech]
synth = oneCore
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
		updateIntervalMs = 30
		followMouse = False
		followFocus = True
		followReview = True
		followNavigator = True
		trackingMode = "center"
	[[coordinator]]
		builtInMagnifierSnapshot = False
		builtInHighlighterSnapshot = False
		snapshotTimestamp = ""
		suppressBuiltIn = False
"@
Set-Content -Path (Join-Path $cfg "nvda.ini") -Value $ini -Encoding UTF8
if (Test-Path $log) { Remove-Item $log -Force }

Add-Type @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public class LogAuditWin32 {
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
  [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint attach, uint attachTo, bool fAttach);
  [DllImport("user32.dll")] public static extern IntPtr SetFocus(IntPtr hWnd);
  [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder text, int count);
  public static string Title(IntPtr h) {
    var sb = new StringBuilder(512);
    GetWindowText(h, sb, 512);
    return sb.ToString();
  }
  public static bool ForceFocus(IntPtr hwnd) {
    ShowWindow(hwnd, 9);
    IntPtr fg = GetForegroundWindow();
    uint pid;
    uint fgThread = GetWindowThreadProcessId(fg, out pid);
    uint me = GetCurrentThreadId();
    AttachThreadInput(me, fgThread, true);
    BringWindowToTop(hwnd);
    bool ok = SetForegroundWindow(hwnd);
    AttachThreadInput(me, fgThread, false);
    return ok;
  }
  public static bool ForceFocusControl(IntPtr hwnd, IntPtr control) {
    if (control == IntPtr.Zero) { return ForceFocus(hwnd); }
    ShowWindow(hwnd, 9);
    IntPtr fg = GetForegroundWindow();
    uint pid;
    uint fgThread = GetWindowThreadProcessId(fg, out pid);
    uint targetThread = GetWindowThreadProcessId(hwnd, out pid);
    uint me = GetCurrentThreadId();
    AttachThreadInput(me, fgThread, true);
    AttachThreadInput(me, targetThread, true);
    BringWindowToTop(hwnd);
    bool ok = SetForegroundWindow(hwnd);
    SetFocus(control);
    AttachThreadInput(me, fgThread, false);
    AttachThreadInput(me, targetThread, false);
    return ok;
  }
}
"@
function Get-ForegroundTitle {
  return [LogAuditWin32]::Title([LogAuditWin32]::GetForegroundWindow())
}

$fixtureBody = "$markerA $markerC $markerB`r`n`r`n$markerBody`r`n"
$fixtureBodyBase64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($fixtureBody))
$fixtureProc = Start-Process -FilePath powershell -ArgumentList @(
  "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $fixtureScript,
  "-Title", $markerTitle, "-BodyBase64", $fixtureBodyBase64, "-HandleFile", $handleFile,
  "-BoxHandleFile", $boxHandleFile
) -PassThru
$fixtureHwnd = [IntPtr]::Zero
$boxHwnd = [IntPtr]::Zero
for ($i = 0; $i -lt 40 -and ($fixtureHwnd -eq [IntPtr]::Zero -or $boxHwnd -eq [IntPtr]::Zero); $i++) {
  Start-Sleep -Milliseconds 500
  if (Test-Path -LiteralPath $handleFile) {
    $rawHandle = (Get-Content -LiteralPath $handleFile -Raw).Trim()
    if ($rawHandle) { $fixtureHwnd = [IntPtr][int64]$rawHandle }
  }
  if (Test-Path -LiteralPath $boxHandleFile) {
    $rawBox = (Get-Content -LiteralPath $boxHandleFile -Raw).Trim()
    if ($rawBox) { $boxHwnd = [IntPtr][int64]$rawBox }
  }
}
"fixture window handle: $fixtureHwnd box: $boxHwnd"
$focused = $false
if ($fixtureHwnd -ne [IntPtr]::Zero) {
  for ($i = 0; $i -lt 10; $i++) {
    [void][LogAuditWin32]::ForceFocusControl($fixtureHwnd, $boxHwnd)
    Start-Sleep -Milliseconds 700
    if ((Get-ForegroundTitle) -like "*$markerTitle*") { $focused = $true; break }
  }
}
"target window focused: $focused ($(Get-ForegroundTitle))"
if ($focused) {
  Start-Sleep -Seconds 2
  # Start NVDA after the fixture is foreground so its initial focus is the marker text control.
  Start-Process -FilePath $nvdaExe -ArgumentList @("-c", $cfg, "-f", $log, "-l", "10") | Out-Null
  Start-Sleep -Seconds $WaitSeconds
  # Re-assert focus on the fixture text control immediately before the probe runs.
  [void][LogAuditWin32]::ForceFocusControl($fixtureHwnd, $boxHwnd)
  Start-Sleep -Milliseconds 500
  $probeControlData = @{
    handleFile = $handleFile
    boxHandleFile = $boxHandleFile
    startFile = $probeStartFile
    reportPath = $probeReport
    markers = @($markerA, $markerC, $markerB)
  } | ConvertTo-Json -Depth 3
  Set-Content -LiteralPath $probeControl -Value $probeControlData -Encoding UTF8
  Set-Content -LiteralPath $probeStartFile -Value "start" -Encoding ASCII
  $deadline = (Get-Date).AddSeconds(60)
  while (-not (Test-Path -LiteralPath $probeReport) -and (Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 250
  }
} else {
  Set-Content -LiteralPath $probeStartFile -Value "start" -Encoding ASCII
}

Stop-Nvda
if ($fixtureProc -and -not $fixtureProc.HasExited) { Stop-Process -Id $fixtureProc.Id -Force -ErrorAction SilentlyContinue }
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
  Where-Object { $_.CommandLine -like "*logaudit*fixture.ps1*" } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Remove-Item -LiteralPath $handleFile -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $boxHandleFile -Force -ErrorAction SilentlyContinue

if (-not (Test-Path $log)) { throw "NVDA did not write $log" }
$addonLines = @(Select-String -Path $log -Pattern "Visual Tools")
$addonMarkers = @($addonLines | Where-Object { $_.Line -match "SECRETMARK|424242|confidential" })
$allMarkers = @(Select-String -Path $log -Pattern "SECRETMARK|424242|confidential")
$coreMarkers = @($allMarkers | Where-Object { $_.Line -notmatch "Visual Tools" })
$configMarkers = @(Select-String -Path (Join-Path $cfg "nvda.ini") -Pattern "SECRETMARK|424242|confidential")

"addon log lines: $($addonLines.Count)"
"marker lines in addon log lines: $($addonMarkers.Count)"
"marker lines in config: $($configMarkers.Count)"
"marker lines from NVDA core (informational): $($coreMarkers.Count)"
if (-not $focused) { Fail "could not focus the marker window; the test did not exercise a real application" }
if ($addonMarkers.Count -gt 0) {
  Fail "application content appeared in add-on log lines:"
  $addonMarkers | Select-Object -First 5 | ForEach-Object { "  " + $_.Line.Trim() }
}
if ($configMarkers.Count -gt 0) { Fail "application content appeared in the add-on configuration" }
if (-not ($addonLines | Where-Object { $_.Line -match "highlight contexts=.*FOCUS" })) {
  Fail "positive control missing: the add-on did not log a FOCUS highlight during the test"
}
if (-not (Test-Path -LiteralPath $probeReport)) {
  Fail "positive control missing: reading probe did not produce a report"
} else {
  try {
    $probe = Get-Content -LiteralPath $probeReport -Raw | ConvertFrom-Json
    if (-not $probe.ok) { Fail "reading probe reported failure" }
    foreach ($modeName in @("A", "C", "B")) {
      $step = $probe.steps.$modeName
      if ($null -eq $step) { Fail "reading probe missing mode $modeName"; continue }
      if (-not $step.started) { Fail "reading probe mode $modeName did not start" }
      if (-not $step.markersConsumed) { Fail "reading probe mode $modeName did not consume all unique markers" }
    }
    if ([int]$probe.steps.A.boundaries -lt 1) { Fail "reading probe A produced no speech boundaries" }
    if ([int]$probe.steps.C.words -lt 1) { Fail "reading probe C produced no visual words" }
    if ([int]$probe.steps.B.snapshots -lt 1 -or [int]$probe.steps.B.chunks -lt 1) {
      Fail "reading probe B produced no snapshot chunks"
    }
  } catch {
    Fail "reading probe report is invalid: $_"
  }
}
if ($addonLines.Count -eq 0) { Fail "no add-on log lines found (features did not start?)" }
$logProblems = @(Get-AddonLogProblems -LogPath $log)
if ($logProblems.Count -gt 0) {
  foreach ($problem in $logProblems) {
    Fail "add-on warning/error in log: $problem"
  }
}
if ($coreMarkers.Count -gt 0) {
  "--- marker lines from NVDA core (expected at verbose level, outside the add-on) ---"
  $coreMarkers | Select-Object -First 5 | ForEach-Object { $_.Line.Trim().Substring(0, [Math]::Min(150, $_.Line.Trim().Length)) }
}
"--- add-on log lines ---"
$addonLines | ForEach-Object { $_.Line.Trim() }
if ($script:failures -gt 0) {
  "logaudit FAILED ($script:failures)"
  exit 1
}
"logaudit PASS"

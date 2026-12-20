# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Log-privacy audit: verify the add-on never writes application content to NVDA's log or config.

.DESCRIPTION
  Stages the add-on from addon/ into an isolated configuration, starts NVDA at the most verbose
  log level, opens a dedicated WinForms fixture whose title and body contain unique markers,
  focuses the window, changes focus a few times, quits NVDA, and then checks the log.

  Pass criteria:
    * no marker appears in any add-on log line ("Visual Tools ...");
    * no marker appears in the add-on configuration;
    * the marker window was actually focused (positive control: NVDA core's verbose speech log
      must contain the marker title, proving the test exercised a real application window);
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
$handleFile = Join-Path $root "fixture-handle.txt"
$fixtureScript = Join-Path $PSScriptRoot "fixture.ps1"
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

if (Test-Path $cfg) { Remove-Item $cfg -Recurse -Force }
New-Item -ItemType Directory -Force (Join-Path $cfg "addons\nvdaVisualTools") | Out-Null

$src = Join-Path $Repo "addon"
if (-not (Test-Path (Join-Path $src "manifest.ini"))) { throw "addon\manifest.ini not found under $src" }
foreach ($item in @("manifest.ini", "globalPlugins", "visionEnhancementProviders", "installTasks.py", "locale", "doc")) {
  Copy-Item (Join-Path $src $item) (Join-Path (Join-Path $cfg "addons\nvdaVisualTools") $item) -Recurse -Force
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

# -l 10 is the most verbose level ("debug, unredacted"); speech text appears in this log, so
# redaction is not masking anything and an add-on leak would be visible too.
Start-Process -FilePath $nvdaExe -ArgumentList @("-c", $cfg, "-f", $log, "-l", "10") | Out-Null
Start-Sleep -Seconds $WaitSeconds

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
}
"@
function Get-ForegroundTitle {
  return [LogAuditWin32]::Title([LogAuditWin32]::GetForegroundWindow())
}

$fixtureProc = Start-Process -FilePath powershell -ArgumentList @(
  "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $fixtureScript,
  "-Title", $markerTitle, "-Body", $markerBody, "-HandleFile", $handleFile
) -PassThru
$fixtureHwnd = [IntPtr]::Zero
for ($i = 0; $i -lt 40 -and $fixtureHwnd -eq [IntPtr]::Zero; $i++) {
  Start-Sleep -Milliseconds 500
  if (Test-Path -LiteralPath $handleFile) {
    $rawHandle = (Get-Content -LiteralPath $handleFile -Raw).Trim()
    if ($rawHandle) { $fixtureHwnd = [IntPtr][int64]$rawHandle }
  }
}
"fixture window handle: $fixtureHwnd"
$focused = $false
if ($fixtureHwnd -ne [IntPtr]::Zero) {
  for ($i = 0; $i -lt 10; $i++) {
    [void][LogAuditWin32]::ForceFocus($fixtureHwnd)
    Start-Sleep -Milliseconds 700
    if ((Get-ForegroundTitle) -like "*$markerTitle*") { $focused = $true; break }
  }
}
"target window focused: $focused ($(Get-ForegroundTitle))"
if ($focused) {
  Start-Sleep -Seconds 4
  # Second focus change: show the desktop, then return to the fixture window.
  (New-Object -ComObject Shell.Application).ToggleDesktop()
  Start-Sleep -Seconds 2
  [void][LogAuditWin32]::ForceFocus($fixtureHwnd)
  Start-Sleep -Seconds 3
}

Stop-Nvda
if ($fixtureProc -and -not $fixtureProc.HasExited) { Stop-Process -Id $fixtureProc.Id -Force -ErrorAction SilentlyContinue }
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
  Where-Object { $_.CommandLine -like "*logaudit*fixture.ps1*" } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Remove-Item -LiteralPath $handleFile -Force -ErrorAction SilentlyContinue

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

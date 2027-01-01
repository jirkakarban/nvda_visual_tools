# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Live browse-mode highlighting probe (local HTML page in Edge).

.DESCRIPTION
  Opens a local HTML fixture with two headings in Edge (isolated incognito profile), starts NVDA
  with an isolated config and a test-only probe add-on, moves to the first and second heading
  through the same quick navigation path as the "h" key, and records what NVDA's built-in
  contexts and the add-on highlighter report after each move. Two modes:
    addon   - the add-on outline highlighter is enabled (built-in suppressed by the coordinator)
    builtin - NVDA's built-in Visual Highlight is enabled (add-on highlighter off)
  The JSON report is validated by check_browse_probe.py. -ScreenshotPath saves a PNG of the
  primary screen while the first heading is selected (the probe pauses briefly after the first
  heading move so both the built-in outlines and the add-on overlay have painted); the image
  is opt-in and can contain unrelated desktop content.

  Requires Microsoft Edge. If Edge is missing the check is reported as SKIPPED and exits 0.
#>
param(
  [ValidateSet("addon", "builtin")]
  [string]$Mode = "addon",
  [string]$NvdaExe = "C:\Program Files\NVDA\nvda.exe",
  [string]$EdgeExe = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
  [string]$ScreenshotPath = "",
  [int]$WaitSeconds = 35
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")
Assert-NvdaExecutable $NvdaExe
if (-not (Test-Path -LiteralPath $EdgeExe -PathType Leaf)) {
  Write-Host "SKIPPED: Microsoft Edge was not found at $EdgeExe"
  exit 0
}
Add-Type @"
using System;
using System.Runtime.InteropServices;
using System.Text;
public class VtBrowseWin32 {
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
function Remove-EdgeProfile {
  # Best-effort cleanup: security products can protect browser profile data stores, so delete
  # every removable file individually and ignore what stays locked.
  param([string]$Path)
  if (-not (Test-Path -LiteralPath $Path)) { return }
  $files = @([IO.Directory]::GetFiles($Path, '*', 'AllDirectories'))
  foreach ($file in $files) {
    try { [IO.File]::Delete($file) } catch {}
  }
  $subdirs = @([IO.Directory]::GetDirectories($Path, '*', 'AllDirectories'))
  [array]::Sort($subdirs, [StringComparer]::OrdinalDescending)
  foreach ($subdir in $subdirs) {
    try { [IO.Directory]::Delete($subdir, $false) } catch {}
  }
  try { [IO.Directory]::Delete($Path, $false) } catch {}
}
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$root = Join-Path $env:TEMP "opencode\vt-verify"
$cfg = Join-Path $root "browse-$Mode"
$log = Join-Path $cfg "nvda.log"
$resultPath = Join-Path $cfg "browse-probe.json"
$profileDir = Join-Path $root ("edge-profile-" + [guid]::NewGuid().ToString("N"))
Stop-RunningNvda -NvdaExe $NvdaExe
if (Test-Path $cfg) { Remove-Item $cfg -Recurse -Force }
$addonDir = Join-Path $cfg "addons\nvdaVisualTools"
New-Item -ItemType Directory -Force $addonDir | Out-Null
foreach ($item in @("manifest.ini", "globalPlugins", "visionEnhancementProviders", "installTasks.py", "locale", "doc")) {
  $src = Join-Path (Join-Path $repo "addon") $item
  if (Test-Path $src) { Copy-Item $src (Join-Path $addonDir $item) -Recurse -Force }
}
Update-StagedAddonCatalog -AddonDir $addonDir
$probeSrc = Join-Path $PSScriptRoot "browse_probe"
$probeDir = Join-Path $cfg "addons\vtBrowseProbe"
Copy-Item $probeSrc $probeDir -Recurse -Force
$fixturePath = Join-Path $cfg "fixture.html"
$fixtureHtml = @"
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>VT browse probe page</title>
<style>
body { font-family: sans-serif; font-size: 20px; margin: 40px; }
h1 { font-size: 32px; }
p { margin: 24px 0; }
</style>
</head>
<body>
<p>Introductory paragraph with filler text before the first heading.</p>
<h1>First heading title spans several words</h1>
<p>Paragraph after the first heading.</p>
<h2>Second heading title here</h2>
<p>Paragraph after the second heading.</p>
</body>
</html>
"@
Set-Content -Path $fixturePath -Value $fixtureHtml -Encoding UTF8
$bool = { param($v) if ($v) { "True" } else { "False" } }
$addonEnabled = $Mode -eq "addon"
$builtinEnabled = $Mode -eq "builtin"
$ini = @"
schemaVersion = 25
[general]
language = en
showWelcomeDialogAtStartup = False
[update]
autoCheck = False
allowUsageStats = False
askedAllowUsageStats = True
[magnifier]
enabled = False
[vision]
	[[NVDAHighlighter]]
		enabled = $(& $bool $builtinEnabled)
		highlightFocus = True
		highlightNavigator = True
		highlightBrowseMode = True
	[[nvdaVisualToolsHighlighter]]
		enabled = $(& $bool $addonEnabled)
		defaultColor = "#FF0000"
		defaultWidth = 3
		defaultStyle = "solid"
		defaultMargin = 5
		suppressCaretOutlineInEditableFields = True
[nvdaVisualTools]
	[[magnifier]]
		enabled = False
		zoomLevel = 200
	[[coordinator]]
		builtInMagnifierSnapshot = False
		builtInHighlighterSnapshot = False
		snapshotTimestamp = ""
		suppressBuiltIn = False
"@
Set-Content -Path (Join-Path $cfg "nvda.ini") -Value $ini -Encoding UTF8

$beforeEdge = @(Get-Process msedge -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
$fixtureUrl = "file:///" + ($fixturePath -replace '\\', '/')
$edgeArgs = @(
  "--user-data-dir=`"$profileDir`"",
  "--incognito",
  "--no-first-run",
  "--no-default-browser-check",
  "--disable-features=msEdgeFirstRunExperience,msEdgeOnRamp,Translate",
  "--disable-sync",
  "--disable-extensions",
  "--disable-component-update",
  "--disable-background-networking",
  "--disable-default-apps",
  "--disable-gpu-shader-disk-cache",
  "--disk-cache-size=1",
  "--media-cache-size=1",
  "--new-window",
  $fixtureUrl
)
$edgeProc = $null
$edgeWindow = $null
$skipReason = ""
$nvdaStarted = $false
try {
  $edgeProc = Start-Process -FilePath $EdgeExe -ArgumentList $edgeArgs -PassThru
  $deadline = (Get-Date).AddSeconds(20)
  while ((Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 300
    $newWindows = @(Get-Process msedge -ErrorAction SilentlyContinue | Where-Object {
      $beforeEdge -notcontains $_.Id -and $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle -like "*VT browse probe page*"
    })
    if ($newWindows.Count -gt 0) { $edgeWindow = $newWindows[0]; break }
    if ($edgeProc.HasExited) { break }
  }
  if ($null -eq $edgeWindow) {
    $skipReason = "SKIPPED: the browse probe page could not be opened in Edge"
  } else {
    $pauseMarker = Join-Path $cfg "pause-heading1"
    if ($ScreenshotPath) {
      Remove-Item -LiteralPath $pauseMarker, "$pauseMarker.ready" -ErrorAction SilentlyContinue
    }
    $paramsPath = Join-Path $cfg "browse-probe-params.json"
    $params = @{
      mode = $Mode
      pauseMarker = $(if ($ScreenshotPath) { $pauseMarker } else { "" })
    } | ConvertTo-Json
    Set-Content -Path $paramsPath -Value $params -Encoding UTF8
    $nvdaProc = Start-Process -FilePath $NvdaExe -ArgumentList @("-c", $cfg, "-m", "-n", "en", "-f", $log, "-l", "10") -PassThru
    $nvdaStarted = $true
    $deadline = (Get-Date).AddSeconds($WaitSeconds + 25)
    $lastFocusCheck = [DateTime]::MinValue
    $screenshotTaken = $false
    while ((Get-Date) -lt $deadline) {
      if ($ScreenshotPath -and -not $screenshotTaken -and (Test-Path -LiteralPath "$pauseMarker.ready")) {
        # Heading 1 is now selected and the probe is paused; give the highlighter a moment to
        # paint, then capture the primary screen and let the probe continue. This opt-in PNG
        # captures the whole primary screen and may contain unrelated desktop content.
        Start-Sleep -Milliseconds 600
        try {
          Add-Type -AssemblyName System.Windows.Forms
          Add-Type -AssemblyName System.Drawing
          $bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
          $bitmap = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height
          $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
          $graphics.CopyFromScreen($bounds.X, $bounds.Y, 0, 0, $bitmap.Size)
          $bitmap.Save($ScreenshotPath, [System.Drawing.Imaging.ImageFormat]::Png)
          $graphics.Dispose()
          $bitmap.Dispose()
        } catch {
          Write-Host "WARNING: could not capture screenshot: $($_.Exception.Message)"
        }
        $screenshotTaken = $true
        New-Item -ItemType File -Path $pauseMarker -Force | Out-Null
      }
      if (Test-Path -LiteralPath $resultPath) { break }
      if ((Get-Process -Id $nvdaProc.Id -ErrorAction SilentlyContinue) -eq $null) { break }
      if (((Get-Date) - $lastFocusCheck).TotalSeconds -ge 1) {
        $lastFocusCheck = Get-Date
        if ([VtBrowseWin32]::Title([VtBrowseWin32]::GetForegroundWindow()) -notlike "*VT browse probe page*") {
          [void][VtBrowseWin32]::ForceFocus($edgeWindow.MainWindowHandle)
        }
      }
      Start-Sleep -Milliseconds 400
    }
  }
} finally {
  # Always clean up processes and the isolated profile, including when a cmdlet fails
  # mid-session (only Edge processes started after the baseline are touched).
  if ($nvdaStarted) {
    Start-Sleep -Seconds 1
    Stop-RunningNvda -NvdaExe $NvdaExe
  }
  foreach ($proc in @(Get-Process msedge -ErrorAction SilentlyContinue | Where-Object { $beforeEdge -notcontains $_.Id })) {
    Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
  }
  Start-Sleep -Seconds 1
  Remove-EdgeProfile -Path $profileDir
}
if ($skipReason) {
  Write-Host $skipReason
  exit 0
}

$failures = New-Object System.Collections.Generic.List[string]
if (-not (Test-Path -LiteralPath $resultPath)) {
  $failures.Add("browse probe did not produce a result file (see $log)")
  if (Test-Path -LiteralPath $log) {
    $tail = @(Get-Content -LiteralPath $log -Tail 20) -join "`n"
    Write-Host $tail
  }
} else {
  $checker = Join-Path $PSScriptRoot "check_browse_probe.py"
  $checkOut = & python $checker --result $resultPath --mode $Mode --log $log 2>&1
  $checkCode = $LASTEXITCODE
  $checkOut | ForEach-Object { $_.ToString() }
  if ($checkCode -ne 0) { $failures.Add("browse probe checker failed for mode $Mode") }
}
[void](Assert-NvdaLogClean -LogPath $log -Failures $failures -Label "browse/$Mode")
$passed = Write-VerifySummary -Failures $failures -Name "Browse probe ($Mode)"
if (-not $passed) { exit 1 }

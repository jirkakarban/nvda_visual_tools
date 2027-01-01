# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  M3 highlighter runner (dev tooling; not bundled).
#>
param(
  [Parameter(Mandatory = $true)]
  [ValidateSet("suppress", "off", "rules", "contexts", "follow", "none")]
  [string]$Scenario,
  [int]$WaitSeconds = 12,
  [switch]$Fresh,
  [switch]$KeepRunning,
  [int]$LogLevel = 10,
  [string]$NvdaExe = "C:\Program Files\NVDA\nvda.exe"
)
$ErrorActionPreference = "Stop"
. (Join-Path (Split-Path $PSScriptRoot -Parent) "verify\common.ps1")
Assert-NvdaExecutable $NvdaExe
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class VtDpiAwareness {
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
}
"@
[VtDpiAwareness]::SetProcessDPIAware() | Out-Null
$script:failures = New-Object System.Collections.Generic.List[string]
$script:followPassed = $false
$script:clickThroughPassed = $false
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$root = Join-Path $env:TEMP "opencode\nvda-m3"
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
  $builtin = $true
  $addon = $true
  $rules = ""
  switch ($Name) {
    "suppress" { }
    "off" { $addon = $false }
    "rules" {
      $rules = @"

	[[[rules]]]
		[[[[rule1]]]]
			priority = 10
			role = "BUTTON"
			appName = ""
			windowClassName = ""
			color = "#00FF00"
			width = 5
			style = "dash"
			margin = 8
			enabled = True
"@
    }
    "contexts" {
      $rules = @"

	[[[rules]]]
		[[[[rule1]]]]
			priority = 10
			context = "focus"
			role = ""
			appName = ""
			windowClassName = ""
			color = "#0000FF"
			width = 4
			style = "solid"
			margin = 6
			enabled = True
		[[[[rule2]]]]
			priority = 20
			context = "navigator"
			role = ""
			appName = ""
			windowClassName = ""
			color = "#00FF00"
			width = 3
			style = "dash"
			margin = 10
			enabled = True
"@
    }
    "follow" {
      $rules = @"

	[[[rules]]]
		[[[[rule1]]]]
			priority = 10
			context = "focus"
			role = ""
			appName = ""
			windowClassName = ""
			color = "#0000FF"
			width = 4
			style = "solid"
			margin = 6
			enabled = True
"@
    }
    "none" { $builtin = $false; $addon = $false }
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
enabled = False
[vision]
	[[NVDAHighlighter]]
		enabled = $(& $bool $builtin)
	[[nvdaVisualToolsHighlighter]]
		enabled = $(& $bool $addon)
		defaultColor = "#FF0000"
		defaultWidth = 4
		defaultStyle = "solid"
		defaultMargin = 6
$rules
[nvdaVisualTools]
	[[coordinator]]
		builtInMagnifierSnapshot = False
		builtInHighlighterSnapshot = False
		snapshotTimestamp = ""
		suppressBuiltIn = False
"@
  Set-Content -Path (Join-Path $Path "nvda.ini") -Value $ini -Encoding UTF8
}

Stop-Nvda
# Remove leftover test forms from earlier runs (their hidden consoles defeat title-based cleanup).
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
  Where-Object { $_.CommandLine -like "*button.ps1*" } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
if ($Fresh -and (Test-Path $cfg)) { Remove-Item $cfg -Recurse -Force }
New-Item -ItemType Directory -Force $cfg | Out-Null
Write-ScenarioConfig -Path $cfg -Name $Scenario

$addonDir = Join-Path $cfg "addons\nvdaVisualTools"
if (Test-Path $addonDir) { Remove-Item $addonDir -Recurse -Force }
New-Item -ItemType Directory -Force $addonDir | Out-Null
foreach ($item in @("manifest.ini", "globalPlugins", "visionEnhancementProviders", "installTasks.py", "locale", "doc")) {
  $src = Join-Path (Join-Path $repo "addon") $item
  if (Test-Path $src) { Copy-Item $src (Join-Path $addonDir $item) -Recurse -Force }
}
Update-StagedAddonCatalog -AddonDir $addonDir
Remove-Item (Join-Path $cfg "m3-fail-provider") -ErrorAction SilentlyContinue
if (Test-Path $log) { Remove-Item $log -Force }
# Always start with clean fixture result files; stale files from an earlier scenario must not
# affect screenshots or focus checks.
foreach ($staleFile in @("buttonrect.txt", "windowhandle.txt")) {
  Remove-Item (Join-Path $root $staleFile) -ErrorAction SilentlyContinue
}
Remove-Item (Join-Path $PSScriptRoot "clicked.txt") -ErrorAction SilentlyContinue
Remove-Item (Join-Path $PSScriptRoot "mousedown.txt") -ErrorAction SilentlyContinue

"=== M3 scenario $Scenario ==="
$target = $null
if ($Scenario -in @("suppress", "rules", "contexts", "follow", "none")) {
  Remove-Item (Join-Path $env:TEMP "opencode\nvda-m3\buttonrect.txt") -ErrorAction SilentlyContinue
  Remove-Item (Join-Path $env:TEMP "opencode\nvda-m3\windowhandle.txt") -ErrorAction SilentlyContinue
  $target = Start-Process powershell -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $PSScriptRoot "button.ps1")) -PassThru
  Start-Sleep -Seconds 4
}
Start-Process -FilePath $nvdaExe -ArgumentList @("-c", $cfg, "-m", "-n", "en", "-f", $log, "-l", "$LogLevel") | Out-Null
Start-Sleep -Seconds $WaitSeconds

"--- screenshot ---"
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Windows.Forms
if (-not ("VtWin32" -as [type])) {
  Add-Type @"
using System;
using System.Runtime.InteropServices;
public class VtWin32 {
  public delegate bool EnumProc(IntPtr hWnd, IntPtr lParam);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr lParam);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, System.Text.StringBuilder lpString, int nMaxCount);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr FindWindow(string lpClassName, string lpWindowName);
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr hWnd, IntPtr hWndInsertAfter, int X, int Y, int cx, int cy, uint uFlags);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);
  public struct RECT { public int Left, Top, Right, Bottom; }
}
"@
}

function Get-ColorStats {
  param([int]$Left, [int]$Top, [int]$Width, [int]$Height, [string]$Path)
  $bmp = New-Object System.Drawing.Bitmap($Width, $Height)
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $g.CopyFromScreen($Left, $Top, 0, 0, $bmp.Size)
  $bmp.Save($Path, [System.Drawing.Imaging.ImageFormat]::Png)
  $red = 0; $green = 0; $blue = 0
  $minX = 999999; $minY = 999999; $maxX = -1; $maxY = -1
  for ($y = 0; $y -lt $Height; $y += 1) {
    for ($x = 0; $x -lt $Width; $x += 1) {
      $c = $bmp.GetPixel($x, $y)
      if ($c.R -gt 200 -and $c.G -lt 80 -and $c.B -lt 80) { $red++ }
      elseif ($c.G -gt 200 -and $c.R -lt 80 -and $c.B -lt 80) { $green++ }
      elseif ($c.B -gt 200 -and $c.R -lt 80 -and $c.G -lt 80) {
        $blue++
        if ($x -lt $minX) { $minX = $x }
        if ($y -lt $minY) { $minY = $y }
        if ($x -gt $maxX) { $maxX = $x }
        if ($y -gt $maxY) { $maxY = $y }
      }
    }
  }
  $bmp.Dispose()
  return [pscustomobject]@{
    Red = $red; Green = $green; Blue = $blue
    BlueLeft = $(if ($maxX -ge 0) { $Left + $minX } else { -1 })
    BlueTop = $(if ($maxY -ge 0) { $Top + $minY } else { -1 })
    BlueRight = $(if ($maxX -ge 0) { $Left + $maxX } else { -1 })
    BlueBottom = $(if ($maxY -ge 0) { $Top + $maxY } else { -1 })
  }
}

$buttonRect = $null
$rectFile = Join-Path $env:TEMP "opencode\nvda-m3\buttonrect.txt"
if (Test-Path $rectFile) {
  $parts = (Get-Content $rectFile -Raw).Trim().Split(",")
  $buttonRect = @{ X = [int]$parts[0]; Y = [int]$parts[1]; W = [int]$parts[2]; H = [int]$parts[3] }
}

try {
  if ($buttonRect) {
    $pad = 30
    $region = @{
      X = $buttonRect.X - $pad; Y = $buttonRect.Y - $pad
      W = $buttonRect.W + 2 * $pad; H = $buttonRect.H + 2 * $pad
    }
    $before = Get-ColorStats -Left $region.X -Top $region.Y -Width $region.W -Height $region.H -Path (Join-Path $cfg "screen-before.png")
    "button rect: $($buttonRect.X),$($buttonRect.Y),$($buttonRect.W),$($buttonRect.H)"
    "before: red=$($before.Red) green=$($before.Green) blue=$($before.Blue) blueBox=$($before.BlueLeft),$($before.BlueTop)-$($before.BlueRight),$($before.BlueBottom)"
    if ($Scenario -eq "follow") {
      $expectedLeft = $buttonRect.X - 8
      $expectedTop = $buttonRect.Y - 8
      if ($before.Blue -eq 0 -or [math]::Abs($before.BlueLeft - $expectedLeft) -gt 12 -or [math]::Abs($before.BlueTop - $expectedTop) -gt 12) {
        "follow SKIPPED: target window is not focused (outline at $($before.BlueLeft),$($before.BlueTop), expected $expectedLeft,$expectedTop)"
        $script:failures.Add("follow skipped: target window is not focused")
      } else {
      $handle = [IntPtr]::Zero
      $handleFile = Join-Path $env:TEMP "opencode\nvda-m3\windowhandle.txt"
      for ($i = 0; $i -lt 20 -and $handle -eq [IntPtr]::Zero; $i++) {
        if (Test-Path $handleFile) {
          $handle = [IntPtr][int64]((Get-Content $handleFile -Raw).Trim())
        }
        if ($handle -eq [IntPtr]::Zero) { Start-Sleep -Milliseconds 250 }
      }
      $title = New-Object System.Text.StringBuilder 256
      [void][VtWin32]::GetWindowText($handle, $title, 256)
      "moving window: handle=$handle title=$($title.ToString())"
      $dx = 150; $dy = 100
      $wr = New-Object VtWin32+RECT
      [void][VtWin32]::GetWindowRect($handle, [ref]$wr)
      [void][VtWin32]::SetWindowPos($handle, [IntPtr]::Zero, $wr.Left + $dx, $wr.Top + $dy, 0, 0, 0x0015)
      Start-Sleep -Seconds 2
      $wrAfter = New-Object VtWin32+RECT
      [void][VtWin32]::GetWindowRect($handle, [ref]$wrAfter)
      "window rect after move: $($wrAfter.Left),$($wrAfter.Top),$($wrAfter.Right),$($wrAfter.Bottom)"
      $afterRegion = @{ X = $region.X + $dx; Y = $region.Y + $dy }
      $after = Get-ColorStats -Left $afterRegion.X -Top $afterRegion.Y -Width $region.W -Height $region.H -Path (Join-Path $cfg "screen-after.png")
      "after move (+$dx,+$dy): red=$($after.Red) green=$($after.Green) blue=$($after.Blue) blueBox=$($after.BlueLeft),$($after.BlueTop)-$($after.BlueRight),$($after.BlueBottom)"
      if ($before.Blue -gt 0 -and $after.Blue -gt 0) {
        $deltaX = $after.BlueLeft - $before.BlueLeft
        $deltaY = $after.BlueTop - $before.BlueTop
        if ([math]::Abs($deltaX - $dx) -le 4 -and [math]::Abs($deltaY - $dy) -le 4) {
          "follow PASS: dx=$deltaX dy=$deltaY"
          $script:followPassed = $true
        } else {
          "follow FAILED: dx=$deltaX dy=$deltaY (expected $dx,$dy)"
          $script:failures.Add("follow failed: dx=$deltaX dy=$deltaY (expected $dx,$dy)")
        }
      } else {
        "follow FAILED: outline missing before=$($before.Blue) after=$($after.Blue)"
        $script:failures.Add("follow failed: outline missing before=$($before.Blue) after=$($after.Blue)")
      }
      }
    }
  } else {
    "button rect file missing; skipped color checks"
    if ($Scenario -in @("rules", "contexts", "follow", "none")) {
      $script:failures.Add("fixture button rectangle file missing; color checks did not run")
    }
  }
} catch {
  "screenshot failed: $($_.Exception.Message)"
  $script:failures.Add("screenshot/color check failed: $($_.Exception.Message)")
}

if ($Scenario -eq "suppress" -and $buttonRect) {
  if (-not ("VtMouse" -as [type])) {
    Add-Type @"
using System;
using System.Runtime.InteropServices;
public class VtMouse {
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int X, int Y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint dwFlags, uint dx, uint dy, uint dwData, UIntPtr dwExtraInfo);
  public static void Click(int x, int y) {
    SetCursorPos(x, y);
    mouse_event(0x0002, 0, 0, 0, UIntPtr.Zero);
    mouse_event(0x0004, 0, 0, 0, UIntPtr.Zero);
  }
}
"@
  }
  $clickedPath = Join-Path $PSScriptRoot "clicked.txt"
  Remove-Item $clickedPath -ErrorAction SilentlyContinue
  $clickX = $buttonRect.X + [int]($buttonRect.W / 2)
  $clickY = $buttonRect.Y + [int]($buttonRect.H / 2)
  [VtMouse]::Click($clickX, $clickY)
  for ($i = 0; $i -lt 10 -and -not (Test-Path -LiteralPath $clickedPath); $i++) {
    Start-Sleep -Milliseconds 200
  }
  if (Test-Path -LiteralPath $clickedPath) {
    "click-through PASS: underlying button received click at $clickX,$clickY"
    $script:clickThroughPassed = $true
  } else {
    "click-through FAILED: click at $clickX,$clickY did not reach the underlying button"
  }
}

if (-not $KeepRunning) { Stop-Nvda }
Start-Sleep -Seconds 2
if ($target) {
  Stop-Process -Id $target.Id -Force -ErrorAction SilentlyContinue
}
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
  Where-Object { $_.CommandLine -like "*button.ps1*" } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Remove-Item (Join-Path $PSScriptRoot "clicked.txt") -ErrorAction SilentlyContinue
Remove-Item (Join-Path $PSScriptRoot "mousedown.txt") -ErrorAction SilentlyContinue
Remove-Item (Join-Path $root "buttonrect.txt") -ErrorAction SilentlyContinue
Remove-Item (Join-Path $root "windowhandle.txt") -ErrorAction SilentlyContinue

"--- Visual Tools / provider / errors ---"
Select-String -Path $log -Pattern "Visual Tools|nvdaVisualToolsHighlighter|ERROR - external|Traceback" | Select-Object -First 40 | ForEach-Object { $_.Line.Trim() }
"--- config after exit ---"
$ini = if (Test-Path (Join-Path $cfg "nvda.ini")) { Get-Content (Join-Path $cfg "nvda.ini") -Raw } else { "" }
[regex]::Matches($ini, "(?ms)\[\[(NVDAHighlighter|nvdaVisualToolsHighlighter)\]\]\s*\r?\n\s*enabled = \w+") | ForEach-Object { $_.Value }

if (-not $KeepRunning) {
  $logText = if (Test-Path $log) { Get-Content -LiteralPath $log -Raw -Encoding UTF8 } else { "" }
  $builtinMatch = [regex]::Match($ini, "(?ms)\[\[NVDAHighlighter\]\]\s*\r?\n\s*enabled = (\w+)")
  $addonMatch = [regex]::Match($ini, "(?ms)\[\[nvdaVisualToolsHighlighter\]\]\s*\r?\n\s*enabled = (\w+)")
  $builtinEnabled = $builtinMatch.Success -and $builtinMatch.Groups[1].Value -eq "True"
  $addonEnabled = $addonMatch.Success -and $addonMatch.Groups[1].Value -eq "True"
  if (-not $builtinMatch.Success) { $script:failures.Add("built-in NVDAHighlighter enabled value missing from config") }
  if (-not $addonMatch.Success) { $script:failures.Add("add-on highlighter enabled value missing from config") }

  if ($Scenario -in @("suppress", "rules", "contexts", "follow")) {
    if (-not ($builtinEnabled -and $addonEnabled)) {
      $script:failures.Add("expected both highlighters enabled in config after exit (builtin=$builtinEnabled addon=$addonEnabled)")
    }
    if ($logText -notmatch "Visual Tools: starting highlighter provider") {
      $script:failures.Add("add-on highlighter provider did not start")
    }
    if ($logText -notmatch "Visual Tools: built-in highlighter suppression cleared") {
      $script:failures.Add("built-in highlighter suppression was not cleared on exit")
    }
  } elseif ($Scenario -eq "off") {
    if (-not $builtinEnabled -or $addonEnabled) {
      $script:failures.Add("expected built-in enabled and add-on disabled after exit (builtin=$builtinEnabled addon=$addonEnabled)")
    }
    if ($logText -match "Visual Tools: starting highlighter provider") {
      $script:failures.Add("add-on highlighter provider started while disabled")
    }
  } elseif ($Scenario -eq "none") {
    if ($builtinEnabled -or $addonEnabled) {
      $script:failures.Add("expected both highlighters disabled after exit (builtin=$builtinEnabled addon=$addonEnabled)")
    }
    if ($logText -match "Visual Tools: starting highlighter provider") {
      $script:failures.Add("add-on highlighter provider started while disabled")
    }
  }

  if ($buttonRect) {
    if ($Scenario -eq "suppress") {
      if (-not ($before.Red -gt 0 -and $before.Green -eq 0 -and $before.Blue -eq 0)) {
        $script:failures.Add("suppress: expected red default outline (red=$($before.Red) green=$($before.Green) blue=$($before.Blue))")
      }
      if (-not $script:clickThroughPassed) {
        $script:failures.Add("suppress: click-through check failed")
      }
    } elseif ($Scenario -eq "rules") {
      if (-not ($before.Green -gt 0 -and $before.Red -eq 0)) {
        $script:failures.Add("rules: expected green button rule outline (red=$($before.Red) green=$($before.Green))")
      }
    } elseif ($Scenario -eq "contexts") {
      if (-not ($before.Blue -gt 0 -and $before.Red -eq 0 -and $before.Green -eq 0)) {
        $script:failures.Add("contexts: expected blue focus outline (red=$($before.Red) green=$($before.Green) blue=$($before.Blue))")
      }
    } elseif ($Scenario -eq "follow") {
      if (-not $script:followPassed) {
        $script:failures.Add("follow: outline did not follow the moved window")
      }
    } elseif ($Scenario -eq "none") {
      if (-not ($before.Red -eq 0 -and $before.Green -eq 0 -and $before.Blue -eq 0)) {
        $script:failures.Add("none: unexpected highlight colors appeared (red=$($before.Red) green=$($before.Green) blue=$($before.Blue))")
      }
    }
  }
  [void](Assert-NvdaLogClean -LogPath $log -Failures $script:failures -Label "m3/$Scenario")
  $passed = Write-VerifySummary -Failures $script:failures -Name "M3 scenario $Scenario"
  if (-not $passed) { exit 1 }
}

<#
.SYNOPSIS
  M3 highlighter runner (dev tooling; not bundled).
#>
param(
  [Parameter(Mandatory = $true)]
  [ValidateSet("suppress", "off", "rules", "none")]
  [string]$Scenario,
  [int]$WaitSeconds = 12,
  [switch]$Fresh,
  [switch]$KeepRunning,
  [int]$LogLevel = 10
)
$ErrorActionPreference = "Stop"
$repo = "F:\projects\nvda_visual_tools"
$root = "C:\Users\jirka\AppData\Local\Temp\opencode\nvda-m3"
$cfg = Join-Path $root "config-$Scenario"
$log = Join-Path $cfg "nvda.log"
$nvdaExe = "C:\Program Files\NVDA\nvda.exe"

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
		restoreOnStartup = False
"@
  Set-Content -Path (Join-Path $Path "nvda.ini") -Value $ini -Encoding UTF8
}

Stop-Nvda
if ($Fresh -and (Test-Path $cfg)) { Remove-Item $cfg -Recurse -Force }
New-Item -ItemType Directory -Force $cfg | Out-Null
Write-ScenarioConfig -Path $cfg -Name $Scenario

$addonDir = Join-Path $cfg "addons\nvdaVisualTools"
if (Test-Path $addonDir) { Remove-Item $addonDir -Recurse -Force }
New-Item -ItemType Directory -Force $addonDir | Out-Null
foreach ($item in @("manifest.ini", "globalPlugins", "visionEnhancementProviders", "installTasks.py", "locale", "doc")) {
  $src = Join-Path $repo $item
  if (Test-Path $src) { Copy-Item $src (Join-Path $addonDir $item) -Recurse -Force }
}
Remove-Item (Join-Path $cfg "m3-fail-provider") -ErrorAction SilentlyContinue
if (Test-Path $log) { Remove-Item $log -Force }

"=== M3 scenario $Scenario ==="
$target = $null
if ($Scenario -in @("suppress")) {
  $target = Start-Process notepad -PassThru
  Start-Sleep -Seconds 3
} elseif ($Scenario -eq "rules" -or $Scenario -eq "none") {
  $target = Start-Process powershell -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $PSScriptRoot "button.ps1")) -PassThru
  Start-Sleep -Seconds 4
}
Start-Process -FilePath $nvdaExe -ArgumentList @("-c", $cfg, "-m", "-n", "en", "-f", $log, "-l", "$LogLevel") | Out-Null
Start-Sleep -Seconds $WaitSeconds

"--- screenshot ---"
try {
  Add-Type -AssemblyName System.Drawing
  Add-Type -AssemblyName System.Windows.Forms
  $bounds = [System.Windows.Forms.SystemInformation]::VirtualScreen
  $bmp = New-Object System.Drawing.Bitmap($bounds.Width, $bounds.Height)
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $g.CopyFromScreen($bounds.Left, $bounds.Top, 0, 0, $bmp.Size)
  $png = Join-Path $cfg "screen.png"
  $bmp.Save($png, [System.Drawing.Imaging.ImageFormat]::Png)
  $red = 0
  for ($y = 0; $y -lt $bounds.Height; $y += 2) {
    for ($x = 0; $x -lt $bounds.Width; $x += 2) {
      $c = $bmp.GetPixel($x, $y)
      if ($c.R -gt 200 -and $c.G -lt 80 -and $c.B -lt 80) { $red++ }
    }
  }
  "screen saved: $png"
  "red-ish pixels (sampled every 2px): $red"
} catch {
  "screenshot failed: $($_.Exception.Message)"
}

if (-not $KeepRunning) { Stop-Nvda }
Start-Sleep -Seconds 2
if ($target) {
  $target.CloseMainWindow() | Out-Null
  Start-Sleep -Seconds 1
  Get-Process notepad,powershell -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -like "*Visual Tools M3*" } | Stop-Process -Force
}

"--- Visual Tools / provider / errors ---"
Select-String -Path $log -Pattern "Visual Tools|nvdaVisualToolsHighlighter|ERROR - external|Traceback" | Select-Object -First 40 | ForEach-Object { $_.Line.Trim() }
"--- config after exit ---"
$ini = Get-Content (Join-Path $cfg "nvda.ini") -Raw
[regex]::Matches($ini, "(?ms)\[\[(NVDAHighlighter|nvdaVisualToolsHighlighter)\]\]\s*\r?\n\s*enabled = \w+") | ForEach-Object { $_.Value }

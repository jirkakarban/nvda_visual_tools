<#
.SYNOPSIS
  Build a clean .nvda-addon bundle (repo-only tooling).
#>
param(
  [string]$Version = "1.0.0",
  [string]$Output = ""
)
$ErrorActionPreference = "Stop"
$repo = Split-Path $PSScriptRoot -Parent
if (-not $Output) { $Output = Join-Path $repo "nvdaVisualTools-$Version.nvda-addon" }
$stage = Join-Path $env:TEMP "nvdaVisualTools-build"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force $stage | Out-Null

Copy-Item (Join-Path $repo "manifest.ini") $stage
Copy-Item (Join-Path $repo "installTasks.py") $stage
foreach ($dir in @("globalPlugins", "visionEnhancementProviders", "locale", "doc")) {
  Copy-Item (Join-Path $repo $dir) (Join-Path $stage $dir) -Recurse
}
Get-ChildItem $stage -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Get-ChildItem $stage -Recurse -File -Include "*.pyc", ".gitkeep", "*.po" | Remove-Item -Force

$msgfmt = "C:\Program Files\NVDA\miscDeps\tools\msgfmt.exe"
$po = Join-Path $repo "locale\cs\LC_MESSAGES\nvda.po"
$mo = Join-Path $stage "locale\cs\LC_MESSAGES\nvda.mo"
& $msgfmt $po -o $mo
if ($LASTEXITCODE -ne 0) { throw "msgfmt failed" }

if (Test-Path $Output) { Remove-Item $Output -Force }
python -m zipfile -c $Output (Join-Path $stage "manifest.ini") (Join-Path $stage "globalPlugins") (Join-Path $stage "visionEnhancementProviders") (Join-Path $stage "installTasks.py") (Join-Path $stage "locale") (Join-Path $stage "doc")
"Built $Output ($((Get-Item $Output).Length) bytes)"

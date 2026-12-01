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
$src = Join-Path $repo "addon"
if (-not (Test-Path (Join-Path $src "manifest.ini"))) { throw "addon\manifest.ini not found under $src" }
if (-not $Output) { $Output = Join-Path $repo "nvdaVisualTools-$Version.nvda-addon" }
$stage = Join-Path $env:TEMP "nvdaVisualTools-build"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force $stage | Out-Null

Copy-Item (Join-Path $src "manifest.ini") $stage
Copy-Item (Join-Path $src "installTasks.py") $stage
foreach ($dir in @("globalPlugins", "visionEnhancementProviders", "locale", "doc")) {
  Copy-Item (Join-Path $src $dir) (Join-Path $stage $dir) -Recurse
}
Get-ChildItem $stage -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Get-ChildItem $stage -Recurse -File -Include "*.pyc", ".gitkeep", "*.po" | Remove-Item -Force

$msgfmt = "C:\Program Files\NVDA\miscDeps\tools\msgfmt.exe"
$po = Join-Path $src "locale\cs\LC_MESSAGES\nvda.po"
$mo = Join-Path $stage "locale\cs\LC_MESSAGES\nvda.mo"

# Guard against BOM and double-encoded catalogs (UTF-8 bytes re-read as cp1250).
# Such a file still passes msgfmt but renders mojibake in NVDA.
$poBytes = [System.IO.File]::ReadAllBytes($po)
if ($poBytes.Length -ge 3 -and $poBytes[0] -eq 0xEF -and $poBytes[1] -eq 0xBB -and $poBytes[2] -eq 0xBF) {
  throw "$po starts with a UTF-8 BOM; save it as UTF-8 without BOM"
}
$poText = [System.Text.UTF8Encoding]::new($false, $true).GetString($poBytes)
if ($poText.IndexOf([char]0x0102) -ge 0 -or $poText.IndexOf([char]0x02C7) -ge 0) {
  throw "$po looks double-encoded (cp1250 re-encoded as UTF-8); re-save it from a clean source"
}

Remove-Item $mo -ErrorAction SilentlyContinue
$repoMo = Join-Path $src "locale\cs\LC_MESSAGES\nvda.mo"
Remove-Item $repoMo -ErrorAction SilentlyContinue
& $msgfmt --check $po -o $repoMo
if ($LASTEXITCODE -ne 0) { throw "msgfmt failed" }
Copy-Item $repoMo $mo -Force

if (Test-Path $Output) { Remove-Item $Output -Force }
python -m zipfile -c $Output (Join-Path $stage "manifest.ini") (Join-Path $stage "globalPlugins") (Join-Path $stage "visionEnhancementProviders") (Join-Path $stage "installTasks.py") (Join-Path $stage "locale") (Join-Path $stage "doc")
"Built $Output ($((Get-Item $Output).Length) bytes)"

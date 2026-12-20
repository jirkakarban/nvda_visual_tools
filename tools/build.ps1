# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Build a clean .nvda-addon bundle (repo-only tooling).
#>
param(
  [string]$Version = "",
  [string]$Output = ""
)
$ErrorActionPreference = "Stop"
$repo = Split-Path $PSScriptRoot -Parent
$src = Join-Path $repo "addon"
$manifestPath = Join-Path $src "manifest.ini"
if (-not (Test-Path $manifestPath)) { throw "addon\manifest.ini not found under $src" }

$manifest = Get-Content $manifestPath -Raw
if ($manifest -notmatch '(?m)^\s*version\s*=\s*"([^"]+)"') {
  throw "manifest.ini has no quoted version field"
}
$manifestVersion = $Matches[1]
if (-not $Version) { $Version = $manifestVersion }
if ($Version -ne $manifestVersion) {
  throw "Requested version $Version does not match manifest version $manifestVersion"
}
if (-not $Output) { $Output = Join-Path $repo "nvdaVisualTools-$Version.nvda-addon" }
$stage = Join-Path ([System.IO.Path]::GetTempPath()) ("nvdaVisualTools-build-" + [guid]::NewGuid().ToString("N"))
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force $stage | Out-Null

Copy-Item $manifestPath $stage
Copy-Item (Join-Path $src "installTasks.py") $stage
$copying = Join-Path $repo "COPYING.txt"
if (Test-Path $copying) { Copy-Item $copying $stage }
foreach ($dir in @("globalPlugins", "visionEnhancementProviders", "locale", "doc")) {
  Copy-Item (Join-Path $src $dir) (Join-Path $stage $dir) -Recurse
}
Get-ChildItem $stage -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
Get-ChildItem $stage -Recurse -File -Include "*.pyc", ".gitkeep", "*.po", "*.pot", "*.po~", "*.mo~", "*.bak", "*.orig" | Remove-Item -Force

$msgfmt = "C:\Program Files\NVDA\miscDeps\tools\msgfmt.exe"
if (-not (Test-Path $msgfmt)) {
  $msgfmt = ""
  foreach ($candidate in @(
    "C:\Program Files\gettext-iconv\bin\msgfmt.exe",
    "C:\Program Files (x86)\gettext-iconv\bin\msgfmt.exe"
  )) {
    if (Test-Path $candidate) { $msgfmt = $candidate; break }
  }
}
if (-not $msgfmt) {
  $msgfmt = (Get-Command msgfmt.exe -ErrorAction SilentlyContinue | Select-Object -First 1).Source
}
if (-not $msgfmt) { throw "msgfmt.exe not found (install NVDA or GNU gettext)" }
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

try {
	if (Test-Path $Output) { Remove-Item $Output -Force }
	$zipItems = @(
		(Join-Path $stage "manifest.ini"),
		(Join-Path $stage "globalPlugins"),
		(Join-Path $stage "visionEnhancementProviders"),
		(Join-Path $stage "installTasks.py"),
		(Join-Path $stage "locale"),
		(Join-Path $stage "doc")
	)
	if (Test-Path (Join-Path $stage "COPYING.txt")) { $zipItems += (Join-Path $stage "COPYING.txt") }
	python -m zipfile -c $Output @zipItems
	if ($LASTEXITCODE -ne 0) { throw "bundle creation failed" }
	"Built $Output ($((Get-Item $Output).Length) bytes)"
} finally {
	if (Test-Path $stage) { Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue }
}

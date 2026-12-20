# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Refresh the gettext template and merge the Czech catalog.
#>
param(
  [string]$Language = "cs"
)
$ErrorActionPreference = "Stop"
$repo = Split-Path $PSScriptRoot -Parent
$addon = Join-Path $repo "addon"
$pot = Join-Path $addon "locale\nvda.pot"
$po = Join-Path $addon "locale\$Language\LC_MESSAGES\nvda.po"
$files = Get-ChildItem $addon -Recurse -Filter *.py |
  Where-Object { $_.FullName -notmatch "__pycache__" } |
  ForEach-Object { $_.FullName }
if (-not $files) { throw "no add-on Python sources found" }
& xgettext --language=Python --keyword=_ --keyword=ngettext:1,2 --keyword=pgettext:1c,2 --keyword=npgettext:1c,2,3 --add-comments=Translators: --from-code=UTF-8 --no-location --package-name=nvdaVisualTools --package-version=1.0.0 --msgid-bugs-address=https://github.com/jirkakarban/nvda_visual_tools/issues -o $pot @files
if ($LASTEXITCODE -ne 0) { throw "xgettext failed" }
& msgmerge --backup=none -U $po $pot
if ($LASTEXITCODE -ne 0) { throw "msgmerge failed" }
& msgfmt --check $po -o ($po -replace '\.po$', '.mo')
if ($LASTEXITCODE -ne 0) { throw "msgfmt failed" }
"Updated $pot and $po"

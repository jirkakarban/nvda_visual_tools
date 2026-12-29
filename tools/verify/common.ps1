# SPDX-License-Identifier: GPL-2.0-or-later
# Shared helpers for the live NVDA verification scripts (dev tooling; never bundled).

function Assert-NvdaExecutable {
  param([string]$Path)
  if ([string]::IsNullOrWhiteSpace($Path)) {
    throw "NVDA executable path is empty"
  }
  if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
    throw "NVDA executable not found: $Path"
  }
}

function Resolve-MsgfmtPath {
  $msgfmt = "C:\Program Files\NVDA\miscDeps\tools\msgfmt.exe"
  if (Test-Path -LiteralPath $msgfmt -PathType Leaf) { return $msgfmt }
  foreach ($candidate in @(
    "C:\Program Files\gettext-iconv\bin\msgfmt.exe",
    "C:\Program Files (x86)\gettext-iconv\bin\msgfmt.exe"
  )) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
  }
  $command = Get-Command msgfmt.exe -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($command) { return $command.Source }
  throw "msgfmt.exe not found (install NVDA or GNU gettext)"
}

function Update-StagedAddonCatalog {
  <#
    Compile the Czech catalog of a staged add-on copy (.po -> .mo). The generated nvda.mo is
    gitignored; staging without compiling would let live tests run against a stale or missing
    catalog and report untranslated strings.
  #>
  param([Parameter(Mandatory = $true)][string]$AddonDir)
  $po = Join-Path $AddonDir "locale\cs\LC_MESSAGES\nvda.po"
  if (-not (Test-Path -LiteralPath $po -PathType Leaf)) { return }
  $msgfmt = Resolve-MsgfmtPath
  $mo = Join-Path $AddonDir "locale\cs\LC_MESSAGES\nvda.mo"
  Remove-Item -LiteralPath $mo -Force -ErrorAction SilentlyContinue
  & $msgfmt --check $po -o $mo
  if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $mo -PathType Leaf)) {
    throw "msgfmt failed while compiling the staged Czech catalog"
  }
}

function Stop-RunningNvda {
  param([string]$NvdaExe = "C:\Program Files\NVDA\nvda.exe")
  if (-not (Get-Process nvda -ErrorAction SilentlyContinue)) { return }
  if (Test-Path -LiteralPath $NvdaExe -PathType Leaf) {
    try {
      Start-Process -FilePath $NvdaExe -ArgumentList "-q" -Wait -ErrorAction SilentlyContinue | Out-Null
    } catch {
      # Fall through to forced cleanup.
    }
    for ($i = 0; $i -lt 30; $i++) {
      if (-not (Get-Process nvda -ErrorAction SilentlyContinue)) { return }
      Start-Sleep -Milliseconds 500
    }
  }
  Get-Process nvda -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
  Start-Sleep -Milliseconds 500
}

function Get-AddonLogProblems {
  <#
    Parse an NVDA log and return WARNING/ERROR/CRITICAL entries attributable to this add-on.
    Entries matching an allow-list regex are ignored. Application content is never printed.
  #>
  param(
    [Parameter(Mandatory = $true)][string]$LogPath,
    [string[]]$AllowPatterns = @()
  )
  $problems = New-Object System.Collections.Generic.List[string]
  if (-not (Test-Path -LiteralPath $LogPath)) {
    $problems.Add("log file missing: $LogPath")
    return $problems.ToArray()
  }
  $lines = @(Get-Content -LiteralPath $LogPath -Encoding UTF8)
  $entryRegex = '^(DEBUGWARNING|WARNING|ERROR|CRITICAL|INFO|DEBUG|IO) - (.*)$'
  $entries = New-Object System.Collections.Generic.List[object]
  $current = $null
  foreach ($line in $lines) {
    $match = [regex]::Match($line, $entryRegex)
    if ($match.Success) {
      if ($null -ne $current) { $entries.Add($current) }
      $current = [pscustomobject]@{
        Level = $match.Groups[1].Value
        Header = $match.Groups[2].Value
        Body = (New-Object System.Collections.Generic.List[string])
      }
    } elseif ($null -ne $current) {
      $current.Body.Add($line)
    }
  }
  if ($null -ne $current) { $entries.Add($current) }
  foreach ($entry in $entries) {
    if ($entry.Level -notin @("WARNING", "ERROR", "CRITICAL")) { continue }
    $bodyText = ($entry.Body -join "`n")
    $headerText = [string]$entry.Header
    $text = $headerText + "`n" + $bodyText
    if ($text -notmatch 'nvdaVisualTools|Visual Tools') { continue }
    $allowed = $false
    foreach ($pattern in $AllowPatterns) {
      if ($text -match $pattern) { $allowed = $true; break }
    }
    if ($allowed) { continue }
    $firstBodyLine = ""
    if ($entry.Body.Count -gt 0) { $firstBodyLine = $entry.Body[0].Trim() }
    $problems.Add("$($entry.Level) $headerText :: $firstBodyLine")
  }
  return $problems.ToArray()
}

function Assert-NvdaLogClean {
  <#
    Adds failures for add-on warning/error entries in the log. Returns the number of problems.
  #>
  param(
    [Parameter(Mandatory = $true)][string]$LogPath,
    [System.Collections.Generic.List[string]]$Failures,
    [string[]]$AllowPatterns = @(),
    [string]$Label = ""
  )
  $problems = @(Get-AddonLogProblems -LogPath $LogPath -AllowPatterns $AllowPatterns)
  foreach ($problem in $problems) {
    $prefix = if ($Label) { "${Label}: " } else { "" }
    $Failures.Add("${prefix}$problem")
  }
  return $problems.Count
}

function Write-VerifySummary {
  param(
    [System.Collections.Generic.List[string]]$Failures,
    [string]$Name
  )
  if ($Failures.Count -gt 0) {
    foreach ($failure in $Failures) { Write-Host "FAIL: $failure" }
    Write-Host "$Name FAILED ($($Failures.Count) failure(s))"
    return $false
  }
  Write-Host "$Name PASS"
  return $true
}

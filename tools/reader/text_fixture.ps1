# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Synthetic text fixture for M9 Document Reader live verification (test-only; never bundled).
#>
param(
  [ValidateSet("edit", "password")]
  [string]$Variant = "edit",
  [string]$Marker = "",
  [int]$SelectStart = 0,
  [int]$SelectLength = 0,
  [string]$ReadyFile = "",
  [int]$Repeat = 1
)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public class M7Focus {
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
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
  public static void ForceFocus(IntPtr hwnd) {
    ShowWindow(hwnd, 9);
    IntPtr fg = GetForegroundWindow();
    uint pid;
    uint fgThread = GetWindowThreadProcessId(fg, out pid);
    uint me = GetCurrentThreadId();
    AttachThreadInput(me, fgThread, true);
    BringWindowToTop(hwnd);
    SetForegroundWindow(hwnd);
    AttachThreadInput(me, fgThread, false);
  }
}
"@
[M7Focus]::SetProcessDPIAware() | Out-Null

if (-not $ReadyFile) {
  $root = Join-Path $env:TEMP "opencode\nvda-m9"
  New-Item -ItemType Directory -Force $root | Out-Null
  $ReadyFile = Join-Path $root "text-fixture-ready.txt"
}
New-Item -ItemType Directory -Force (Split-Path -Parent $ReadyFile) | Out-Null
if (Test-Path -LiteralPath $ReadyFile) { Remove-Item -LiteralPath $ReadyFile -Force }

$form = New-Object System.Windows.Forms.Form
$form.Text = "Visual Tools M9 text fixture"
$form.StartPosition = "Manual"
$form.Location = New-Object System.Drawing.Point(80, 80)
$form.ClientSize = New-Object System.Drawing.Size(560, 420)
$box = New-Object System.Windows.Forms.TextBox
$box.Multiline = $true
$box.WordWrap = $true
$box.ScrollBars = [System.Windows.Forms.ScrollBars]::Vertical
$box.SetBounds(16, 16, 528, 388)
$box.Font = New-Object System.Drawing.Font("Segoe UI", 11)
if ($Variant -eq "password") {
  $box.UseSystemPasswordChar = $true
  $box.Text = "M7PASSWORD_SECRET_VALUE"
  $SelectStart = 0
  $SelectLength = 0
} else {
  $encoded = "QWxwaGEgYmV0YSBnYW1tYSBkZWx0YS4NClDFmcOtbGnFoSDFvmx1xaVvdcSNa8O9IGvFr8WIIMO6cMSbbCDEj8OhYmVsc2vDqSDDs2R5Lg0KRW1vamkg8J+YgCBjb21iaW5pbmcgZcyBIFJUTCDXqdec15XXnSDXoteV15zXnS4NCuKAoglJdGVtIG9uZQ0K4oCiCUl0ZW0gdHdvDQpXcmFwcGVkIGxpbmU6IFJlYWRhYmxlIHRleHQgZm9yIG11bHRpLXJlY3RhbmdsZSBib3VuZHMuIFJlYWRhYmxlIHRleHQgZm9yIG11bHRpLXJlY3RhbmdsZSBib3VuZHMuIFJlYWRhYmxlIHRleHQgZm9yIG11bHRpLXJlY3RhbmdsZSBib3VuZHMu"
  $text = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($encoded))
  if ($Repeat -gt 1) { $text = (($text + "`r`n") * $Repeat).TrimEnd() }
  if ($Marker) { $text = "$Marker $text" }
  $box.Text = $text
}
$form.Controls.Add($box)
$keepFocus = New-Object System.Windows.Forms.Timer
$keepFocus.Interval = 700
$keepFocus.Add_Tick({
  if (-not $form.Visible) { return }
  $fg = [M7Focus]::GetForegroundWindow()
  $title = [M7Focus]::Title($fg)
  if ($title -like "*Visual Tools Reading*" -or $title -like "*Visual Tools Document Reader*" -or $title -like "*Visual Tools Ticker*") { return }
  if ($fg -ne $form.Handle) { [M7Focus]::ForceFocus($form.Handle) }
  if (-not $form.ContainsFocus) { $box.Focus() }
})
$form.Add_Shown({
  [M7Focus]::ForceFocus($form.Handle)
  $box.Focus()
  if ($SelectStart -ge 0 -and $SelectLength -ge 0) {
    try { $box.Select($SelectStart, $SelectLength) } catch { }
  }
  Set-Content -Path $ReadyFile -Value ("{0},{1}" -f $Variant, $form.Handle.ToInt64()) -Encoding ASCII
  $keepFocus.Start()
})
[System.Windows.Forms.Application]::Run($form)

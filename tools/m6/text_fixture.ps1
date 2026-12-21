# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Synthetic text fixture for M6-T2 text-source and password probes.

.DESCRIPTION
  Opens a small WinForms form with a multiline edit control (mode -Mode edit) or a password
  edit control (mode -Mode password), forces it to the foreground, and writes a ready marker
  containing the window handle. The fixture is test-only and never bundled.
#>
param(
  [ValidateSet("edit", "password", "password-native", "measure")]
  [string]$Mode = "edit"
)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class M6Focus {
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
  [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint attach, uint attachTo, bool fAttach);
  [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
  [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)] public static extern IntPtr CreateWindowExW(int exStyle, string className, string windowName, uint style, int x, int y, int w, int h, IntPtr parent, IntPtr menu, IntPtr instance, IntPtr param);
  [DllImport("user32.dll")] public static extern IntPtr SetFocus(IntPtr hWnd);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr SendMessageW(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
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

$out = Join-Path $env:TEMP "opencode\nvda-m6"
New-Item -ItemType Directory -Force $out | Out-Null
$ready = Join-Path $out "text-fixture-ready.txt"
if (Test-Path -LiteralPath $ready) { Remove-Item -LiteralPath $ready -Force }

$form = New-Object System.Windows.Forms.Form
$form.Text = "Visual Tools M6 text fixture"
$form.StartPosition = "Manual"
$form.Location = New-Object System.Drawing.Point(80, 80)
$form.ClientSize = New-Object System.Drawing.Size(560, 420)
$box = New-Object System.Windows.Forms.TextBox
$box.Multiline = $true
$box.WordWrap = $true
$box.ScrollBars = [System.Windows.Forms.ScrollBars]::Vertical
$box.SetBounds(16, 16, 528, 388)
$box.Font = New-Object System.Drawing.Font("Segoe UI", 11)
if ($Mode -eq "edit") {
  $encoded = "QWxwaGEgYmV0YSBnYW1tYSBkZWx0YS4NClDFmcOtbGnFoSDFvmx1xaVvdcSNa8O9IGvFr8WIIMO6cMSbbCDEj8OhYmVsc2vDqSDDs2R5Lg0KRW1vamkg8J+YgCBjb21iaW5pbmcgZcyBIFJUTCDXqdec15XXnSDXoteV15zXnS4NCuKAoglJdGVtIG9uZQ0K4oCiCUl0ZW0gdHdvDQpXcmFwcGVkIGxpbmU6IFJlYWRhYmxlIHRleHQgZm9yIG11bHRpLXJlY3RhbmdsZSBib3VuZHMuIFJlYWRhYmxlIHRleHQgZm9yIG11bHRpLXJlY3RhbmdsZSBib3VuZHMuIFJlYWRhYmxlIHRleHQgZm9yIG11bHRpLXJlY3RhbmdsZSBib3VuZHMu"
  $box.Text = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($encoded))
} elseif ($Mode -eq "password") {
  $box.UseSystemPasswordChar = $true
  $box.Text = "synthetic-password-value"
} elseif ($Mode -eq "measure") {
  $box.MaxLength = 0
  $box.WordWrap = $false
  $builder = New-Object System.Text.StringBuilder
  $line = "Measure line 0123456789 abcdefghijklmnopqrstuvwxyz ABCDEFGHIJKLMNOPQRSTUVWXYZ.`r`n"
  while ($builder.Length -lt 300000) { [void]$builder.Append($line) }
  $box.Text = $builder.ToString(0, 300000)
} else {
  $box.Visible = $false
}
$form.Controls.Add($box)
$script:nativeEdit = [IntPtr]::Zero
$keepFocus = New-Object System.Windows.Forms.Timer
$keepFocus.Interval = 700
$keepFocus.Add_Tick({
  if ($form.Visible) {
    [M6Focus]::ForceFocus($form.Handle)
    if ($Mode -eq "password-native") {
      [void][M6Focus]::SetFocus($script:nativeEdit)
    } elseif (-not $form.ContainsFocus) {
      $box.Focus()
    }
  }
})
$form.Add_Shown({
  if ($Mode -eq "password-native") {
    # WS_CHILD | WS_VISIBLE | WS_TABSTOP | WS_BORDER | ES_PASSWORD | ES_AUTOHSCROLL
    $style = 0x508100A0
    $script:nativeEdit = [M6Focus]::CreateWindowExW(0x200, "EDIT", "synthetic-password-native", $style, 16, 16, 300, 28, $form.Handle, [IntPtr]::Zero, [IntPtr]::Zero, [IntPtr]::Zero)
    [void][M6Focus]::SendMessageW($script:nativeEdit, 0x0030, $form.Font.ToHfont(), [IntPtr]1)
    [M6Focus]::ForceFocus($form.Handle)
    [void][M6Focus]::SetFocus($script:nativeEdit)
  } else {
    [M6Focus]::ForceFocus($form.Handle)
    $box.Focus()
    if ($Mode -eq "edit") { $box.Select(6, 4) }
  }
  Set-Content -Path $ready -Value ("{0},{1}" -f $Mode, $form.Handle.ToInt64()) -Encoding ASCII
  $keepFocus.Start()
})
[System.Windows.Forms.Application]::Run($form)

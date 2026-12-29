# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Inert foreground window fixture for M6-T3 speech probes.
#>
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class M6SpeechFocus {
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
  [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint attach, uint attachTo, bool fAttach);
  [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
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
$ready = Join-Path $out "speech-fixture-ready.txt"
if (Test-Path -LiteralPath $ready) { Remove-Item -LiteralPath $ready -Force }
$form = New-Object System.Windows.Forms.Form
$form.Text = "Visual Tools M6 speech fixture"
$form.StartPosition = "Manual"
$form.Location = New-Object System.Drawing.Point(100, 100)
$form.ClientSize = New-Object System.Drawing.Size(360, 160)
$label = New-Object System.Windows.Forms.Label
$label.Text = "Inert speech fixture"
$label.SetBounds(20, 20, 300, 60)
$form.Controls.Add($label)
$form.Add_Shown({
  [M6SpeechFocus]::ForceFocus($form.Handle)
  Set-Content -Path $ready -Value ("{0}" -f $form.Handle.ToInt64()) -Encoding ASCII
})
[System.Windows.Forms.Application]::Run($form)

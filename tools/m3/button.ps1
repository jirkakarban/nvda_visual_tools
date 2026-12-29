# SPDX-License-Identifier: GPL-2.0-or-later
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class M3Focus {
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
  [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint attach, uint attachTo, bool fAttach);
  [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
  // Activate()/SetForegroundWindow alone can be ignored while another process holds the
  // foreground; attaching to the foreground thread's input queue makes the switch reliable.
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
[M3Focus]::SetProcessDPIAware() | Out-Null
$clicked = Join-Path $PSScriptRoot "clicked.txt"
if (Test-Path $clicked) { Remove-Item $clicked -Force }
$out = Join-Path $env:TEMP "opencode\nvda-m3"
New-Item -ItemType Directory -Force $out | Out-Null
$form = New-Object System.Windows.Forms.Form
$form.Text = "Visual Tools M3 rule test"
$form.Width = 420
$form.Height = 260
$form.StartPosition = "Manual"
$form.Location = New-Object System.Drawing.Point(100, 100)
$button = New-Object System.Windows.Forms.Button
$button.Text = "Focus me"
$button.SetBounds(60, 60, 260, 60)
$button.Add_Click({ Set-Content -Path $clicked -Value "clicked" -Encoding ASCII })
$button.Add_MouseDown({ Set-Content -Path (Join-Path $PSScriptRoot "mousedown.txt") -Value "down" -Encoding ASCII })
$form.Controls.Add($button)
$keepFocus = New-Object System.Windows.Forms.Timer
$keepFocus.Interval = 700
$keepFocus.Add_Tick({
  if ($form.Visible) {
    [M3Focus]::ForceFocus($form.Handle)
    if (-not $form.ContainsFocus) { $button.Focus() }
  }
})
$form.Add_Shown({
  [M3Focus]::ForceFocus($form.Handle)
  $button.Focus()
  $r = $button.RectangleToScreen($button.ClientRectangle)
  Set-Content -Path (Join-Path $out "buttonrect.txt") -Value "$($r.Left),$($r.Top),$($r.Width),$($r.Height)" -Encoding ASCII
  Set-Content -Path (Join-Path $out "windowhandle.txt") -Value $form.Handle.ToInt64() -Encoding ASCII
  $keepFocus.Start()
})
[System.Windows.Forms.Application]::Run($form)

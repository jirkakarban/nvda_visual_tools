# SPDX-License-Identifier: GPL-2.0-or-later
# Test-only WinForms window used by the log-privacy audit. Its title and text body contain unique
# markers so the audit can prove the window was really focused and no marker leaked to the log.
param(
  [Parameter(Mandatory = $true)][string]$Title,
  [string]$Body = "",
  [string]$BodyBase64 = "",
  [Parameter(Mandatory = $true)][string]$HandleFile,
  [string]$BoxHandleFile = ""
)
if ($BodyBase64) {
  $Body = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($BodyBase64))
}
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class LogAuditFixtureFocus {
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
  [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint attach, uint attachTo, bool fAttach);
  [DllImport("user32.dll")] public static extern IntPtr SetFocus(IntPtr hWnd);
  [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, System.Text.StringBuilder text, int count);
  public static string Title(IntPtr h) {
    var sb = new System.Text.StringBuilder(512);
    GetWindowText(h, sb, 512);
    return sb.ToString();
  }
  public static uint ForegroundProcessId() {
    uint pid = 0;
    GetWindowThreadProcessId(GetForegroundWindow(), out pid);
    return pid;
  }
  public static bool IsNvdaForeground() {
    uint pid = ForegroundProcessId();
    if (pid == 0) return false;
    try {
      return string.Equals(
        System.Diagnostics.Process.GetProcessById((int)pid).ProcessName,
        "nvda",
        StringComparison.OrdinalIgnoreCase);
    } catch {
      return false;
    }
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
  public static void ForceFocusControl(IntPtr hwnd, IntPtr control) {
    if (control == IntPtr.Zero) { ForceFocus(hwnd); return; }
    ShowWindow(hwnd, 9);
    IntPtr fg = GetForegroundWindow();
    uint pid;
    uint fgThread = GetWindowThreadProcessId(fg, out pid);
    uint targetThread = GetWindowThreadProcessId(hwnd, out pid);
    uint me = GetCurrentThreadId();
    AttachThreadInput(me, fgThread, true);
    AttachThreadInput(me, targetThread, true);
    BringWindowToTop(hwnd);
    SetForegroundWindow(hwnd);
    SetFocus(control);
    AttachThreadInput(me, fgThread, false);
    AttachThreadInput(me, targetThread, false);
  }
}
"@
[LogAuditFixtureFocus]::SetProcessDPIAware() | Out-Null
$form = New-Object System.Windows.Forms.Form
$form.Text = $Title
# Wide enough that all unique markers remain on one physical line after DPI awareness
# and font scaling, so the first Read from Here sentence chunk covers every marker.
$form.Width = 1100
$form.Height = 320
$form.StartPosition = "CenterScreen"
$box = New-Object System.Windows.Forms.TextBox
$box.Multiline = $true
$box.WordWrap = $true
$box.ScrollBars = [System.Windows.Forms.ScrollBars]::Vertical
$box.Dock = "Fill"
$box.Font = New-Object System.Drawing.Font("Segoe UI", 12)
$box.Text = $Body
$form.Controls.Add($box)
$keepFocus = New-Object System.Windows.Forms.Timer
$keepFocus.Interval = 700
$keepFocus.Add_Tick({
  # Never steal focus from an NVDA-owned window such as Document Reader.
  if ([LogAuditFixtureFocus]::IsNvdaForeground()) { return }
  if ([LogAuditFixtureFocus]::GetForegroundWindow() -ne $form.Handle) {
    $form.Activate()
  }
  if (-not $box.Focused) { $box.Focus() }
})
$form.Add_Shown({
  [LogAuditFixtureFocus]::ForceFocusControl($form.Handle, $box.Handle)
  $form.Activate()
  $box.Focus()
  try { $box.Select(0, 0) } catch { }
  Set-Content -Path $HandleFile -Value $form.Handle.ToInt64() -Encoding ASCII
  if ($BoxHandleFile) {
    Set-Content -Path $BoxHandleFile -Value $box.Handle.ToInt64() -Encoding ASCII
  }
  $keepFocus.Start()
})
[System.Windows.Forms.Application]::Run($form)

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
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
  if ($form.Visible -and -not $form.ContainsFocus) {
    $form.Activate()
    $button.Focus()
  }
})
$form.Add_Shown({
  $button.Focus()
  $r = $button.RectangleToScreen($button.ClientRectangle)
  Set-Content -Path (Join-Path $out "buttonrect.txt") -Value "$($r.Left),$($r.Top),$($r.Width),$($r.Height)" -Encoding ASCII
  Set-Content -Path (Join-Path $out "windowhandle.txt") -Value $form.Handle.ToInt64() -Encoding ASCII
  $keepFocus.Start()
})
[System.Windows.Forms.Application]::Run($form)

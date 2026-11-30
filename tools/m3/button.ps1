Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$clicked = Join-Path $PSScriptRoot "clicked.txt"
if (Test-Path $clicked) { Remove-Item $clicked -Force }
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
$form.Add_Shown({
  $button.Focus()
  $r = $button.RectangleToScreen($button.ClientRectangle)
  Set-Content -Path (Join-Path $PSScriptRoot "buttonrect.txt") -Value "$($r.Left),$($r.Top),$($r.Width),$($r.Height)" -Encoding ASCII
})
[System.Windows.Forms.Application]::Run($form)

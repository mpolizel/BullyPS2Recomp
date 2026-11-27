# Captura o conteudo de uma janela (o ps2EntryRunner por padrao) em PNG.
# Usa PrintWindow com PW_RENDERFULLCONTENT: pega a janela certa mesmo com outra por cima
# (copiar a area da tela pegou a janela de outra sessao que estava na frente).
# Uso: powershell -File tools\capture_window.ps1 runs\shots\x.png [-Process ps2EntryRunner]
param([string]$Out = "runs\shots\shot.png", [string]$Process = "ps2EntryRunner")
Add-Type -AssemblyName System.Drawing
Add-Type @'
using System; using System.Runtime.InteropServices;
public class CapW {
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out R r);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint flags);
  public struct R { public int L, T, Rr, B; }
}
'@
$p = Get-Process $Process -ErrorAction Stop | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
$h = $p.MainWindowHandle
$r = New-Object CapW+R; [CapW]::GetWindowRect($h, [ref]$r) | Out-Null
$bmp = New-Object System.Drawing.Bitmap ($r.Rr - $r.L), ($r.B - $r.T)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$hdc = $g.GetHdc()
[CapW]::PrintWindow($h, $hdc, 2) | Out-Null   # 2 = PW_RENDERFULLCONTENT (inclui OpenGL/DirectX)
$g.ReleaseHdc($hdc); $g.Dispose()
$dir = Split-Path $Out -Parent
if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force $dir | Out-Null }
$bmp.Save((Resolve-Path -LiteralPath $dir).Path + "\" + (Split-Path $Out -Leaf))
$p.MainWindowTitle

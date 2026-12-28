# AI 巡場用的 ADB 小工具(只操作 MuMu 127.0.0.1:16384;2026-12-08 BLUE 帳號從 BlueStacks 轉到 MuMu)
# 截圖:  .\ai_adb.ps1 shot [輸出路徑]      → 900x1600 PNG,預設 captures\ai_shot.png
# 點擊:  .\ai_adb.ps1 tap X Y               → 座標用 900x1600 截圖的像素
# 滑動:  .\ai_adb.ps1 swipe X1 Y1 X2 Y2 [ms]
# 返回鍵:.\ai_adb.ps1 back
param([string]$cmd, [string]$a, [string]$b, [string]$c, [string]$d, [string]$e)
$adb = "C:\Program Files\BlueStacks_polar\HD-Adb.exe"
if (-not (Test-Path $adb)) { $adb = "C:\Program Files\Netease\MuMuPlayer\nx_main\adb.exe" }
$dev = "127.0.0.1:16384"
& $adb connect $dev | Out-Null
switch ($cmd) {
  "shot" {
    # 2026-12-09 省 token:原圖存 ai_shot_full.png(圖鑑裁切、看小字用),ai_shot.png 縮成 450x800(圖上座標 ×2 = 點擊座標)
    $full = Join-Path $PSScriptRoot "captures\ai_shot_full.png"
    if (-not $a) { $a = Join-Path $PSScriptRoot "captures\ai_shot.png" }
    cmd /c "`"$adb`" -s $dev exec-out screencap -p > `"$full`""
    Add-Type -AssemblyName System.Drawing
    $src = [System.Drawing.Image]::FromFile($full)
    $dst = New-Object System.Drawing.Bitmap 450, 800
    $g = [System.Drawing.Graphics]::FromImage($dst); $g.InterpolationMode = 'HighQualityBilinear'
    $g.DrawImage($src, 0, 0, 450, 800); $g.Dispose(); $src.Dispose()
    $dst.Save($a, [System.Drawing.Imaging.ImageFormat]::Png); $dst.Dispose()
    Write-Output "$a (450x800: x2 = tap coords; full size: $full)"
  }
  "tap"   { & $adb -s $dev shell input tap $a $b }
  "swipe" { if (-not $e) { $e = 300 }; & $adb -s $dev shell input swipe $a $b $c $d $e }
  "back"  { & $adb -s $dev shell input keyevent 4 }
  default { Write-Output "usage: shot [path] | tap X Y | swipe X1 Y1 X2 Y2 [ms] | back" }
}

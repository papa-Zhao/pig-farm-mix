# Windows 內建 OCR,每行輸出「x,y,w,h<TAB>文字」(座標是圖檔像素)。用法: powershell -File ocr_boxes.ps1 -img 圖檔 [-lang zh-Hant-TW]
# 週任務(weekly_missions.py)用它讀任務頁;ocr_win.ps1 只印文字、沒有位置。
param([string]$img, [string]$lang = "zh-Hant-TW")
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime]
function Await($op, [Type]$t) {
  $m = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
  $task = $m.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result
}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($img)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($lang))
if (-not $eng) { Write-Output "NO_ENGINE $lang"; exit 2 }
$res = Await ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
foreach ($l in $res.Lines) {
  $x0 = 99999; $y0 = 99999; $x1 = 0; $y1 = 0
  foreach ($w in $l.Words) {
    $r = $w.BoundingRect
    if ($r.X -lt $x0) { $x0 = $r.X }
    if ($r.Y -lt $y0) { $y0 = $r.Y }
    if ($r.X + $r.Width -gt $x1) { $x1 = $r.X + $r.Width }
    if ($r.Y + $r.Height -gt $y1) { $y1 = $r.Y + $r.Height }
  }
  "{0},{1},{2},{3}`t{4}" -f [int]$x0, [int]$y0, [int]($x1 - $x0), [int]($y1 - $y0), $l.Text
}

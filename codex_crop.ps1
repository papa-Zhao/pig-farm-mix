# 從遊戲「豬豬圖鑑」截圖切出某一格的豬圖(背景去成透明、裁到豬的範圍)
# 用法: .\codex_crop.ps1 -slot 1..6 -out 路徑.png [-shot captures\ai_shot.png]
#   slot 依遊戲圖鑑一頁 6 格:左到右、上到下(1 2 / 3 4 / 5 6)
#   截圖必須是 ai_adb.ps1 shot 拍的 900x1600 圖鑑頁
param([int]$slot, [string]$out, [string]$shot = (Join-Path $PSScriptRoot "captures\ai_shot_full.png"))
Add-Type -AssemblyName System.Drawing
if (-not ("CodexCrop" -as [type])) {
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @"
using System; using System.Drawing; using System.Collections.Generic;
public static class CodexCrop {
  public static Bitmap Run(Bitmap src, Rectangle box, int tol) {
    Bitmap b = src.Clone(box, System.Drawing.Imaging.PixelFormat.Format32bppArgb);
    int w = b.Width, h = b.Height; Color bg = b.GetPixel(3, 3);
    bool[,] seen = new bool[w, h]; var q = new Queue<Point>();
    for (int x = 0; x < w; x++) { q.Enqueue(new Point(x, 0)); q.Enqueue(new Point(x, h - 1)); }
    for (int y = 0; y < h; y++) { q.Enqueue(new Point(0, y)); q.Enqueue(new Point(w - 1, y)); }
    while (q.Count > 0) {
      Point p = q.Dequeue(); if (p.X < 0 || p.Y < 0 || p.X >= w || p.Y >= h || seen[p.X, p.Y]) continue;
      Color c = b.GetPixel(p.X, p.Y);
      if (Math.Abs(c.R - bg.R) + Math.Abs(c.G - bg.G) + Math.Abs(c.B - bg.B) > tol) continue;
      seen[p.X, p.Y] = true; b.SetPixel(p.X, p.Y, Color.Transparent);
      q.Enqueue(new Point(p.X + 1, p.Y)); q.Enqueue(new Point(p.X - 1, p.Y)); q.Enqueue(new Point(p.X, p.Y + 1)); q.Enqueue(new Point(p.X, p.Y - 1));
    }
    int x0 = w, y0 = h, x1 = -1, y1 = -1;
    for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) if (!seen[x, y]) { if (x < x0) x0 = x; if (y < y0) y0 = y; if (x > x1) x1 = x; if (y > y1) y1 = y; }
    if (x1 < 0) return b;
    Bitmap o = b.Clone(new Rectangle(x0, y0, x1 - x0 + 1, y1 - y0 + 1), b.PixelFormat); b.Dispose(); return o;
  }
}
"@
}
if ($slot -lt 1 -or $slot -gt 6) { throw "slot must be 1..6" }
$col = ($slot - 1) % 2; $row = [math]::Floor(($slot - 1) / 2)
$xs = @(115, 465); $ys = @(370, 648, 925)
$box = New-Object System.Drawing.Rectangle($xs[$col], $ys[$row], 345, 222)
$src = [System.Drawing.Bitmap]::FromFile((Resolve-Path $shot))
$res = [CodexCrop]::Run($src, $box, 40)
$src.Dispose()
$res.Save($out, [System.Drawing.Imaging.ImageFormat]::Png)
"{0}x{1} -> {2}" -f $res.Width, $res.Height, $out
$res.Dispose()

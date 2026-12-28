# MuMu 廣告開關(2026-12-08):家裡路由器 ZenWiFi_XD4 的 DNS 會擋廣告網域,導致「看影片進貨」播放錯誤。
# 平常保持 off(走路由器 DNS,廣告全擋);只在要看影片前 on(私人 DNS = dns.google),看完立刻 off。
# 用法:.\ad_dns.ps1 on | off | status [blue|money]
#   第二個參數不填 = blue(127.0.0.1:16384,AI 巡場用);money = 賺錢號(127.0.0.1:16416)
param([string]$cmd = "status", [string]$target = "blue")
$adb = "C:\Program Files\BlueStacks_polar\HD-Adb.exe"
if (-not (Test-Path $adb)) { $adb = "C:\Program Files\Netease\MuMuPlayer\nx_main\adb.exe" }
switch ($target) {
  "blue"  { $dev = "127.0.0.1:16384" }
  "money" { $dev = "127.0.0.1:16416" }
  default { Write-Output "target 只能是 blue 或 money"; exit 1 }
}
& $adb connect $dev | Out-Null
switch ($cmd) {
  "on" {
    & $adb -s $dev shell "settings put global private_dns_specifier dns.google; settings put global private_dns_mode hostname"
  }
  "off" {
    # 2026-12-16:路由器不再擋廣告了 → off 改用擋廣告的私人 DNS(AdGuard)
    & $adb -s $dev shell "settings put global private_dns_specifier dns.adguard-dns.com; settings put global private_dns_mode hostname"
  }
  "status" { }
  default { Write-Output "usage: on | off | status"; exit 1 }
}
Start-Sleep -Seconds 2
$mode = (& $adb -s $dev shell "settings get global private_dns_mode").Trim()
$ping = (& $adb -s $dev shell "ping -c1 -W2 ms.applovin.com 2>&1 | head -1")
$ads = if ($ping -match '127\.0\.0\.1|0\.0\.0\.0|unknown host') { "blocked" } else { "open" }
Write-Output "private_dns_mode=$mode ads=$ads"

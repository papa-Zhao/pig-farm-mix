# 養豬場的 Windows 排程,定義都在這裡(2026-12-28)。換電腦、重灌、排程不見或被改掉時,用這支重建。
#   powershell -ExecutionPolicy Bypass -File windows_tasks.ps1          只比對,列出和這裡不一樣的
#   powershell -ExecutionPolicy Bypass -File windows_tasks.ps1 -Apply   照這裡建立 / 改正
#   powershell -ExecutionPolicy Bypass -File windows_tasks.ps1 -Pause / -Resume   全部暫停 / 恢復(正在跑的那輪會自己跑完)
# 時間錯開是故意的(兩台巡場差 8 分鐘、避開日報 / 週任務 / 每小時 :45 的拍賣);巡場的週期和時刻寫在 patrol_times.py,兩邊要一起改(selftest 會比對)。
# 巡場不設「錯過就補跑」:剛開機時模擬器還沒好,補跑一定失敗,等下一輪就好。
param([switch]$Apply, [switch]$Pause, [switch]$Resume)
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$py = "$env:LOCALAPPDATA\Programs\Python312\pythonw.exe"
function Every([datetime]$at, $min) { New-ScheduledTaskTrigger -Once -At $at -RepetitionInterval (New-TimeSpan -Minutes $min) }
function Weekly([string]$mon, [string]$day) { (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At $mon), (New-ScheduledTaskTrigger -Daily -At $day) }
$patrol = '每 48 分鐘巡場一次,不用 AI(hourly.py --auto):出貨、餵食、進貨、狩獵、配種;結果由每天的日報整理。40 分鐘強制結束'
$week = '每週一更新週任務並領獎;每天 21:00 再領一次當天完成的(weekly_missions.py)'
$tasks = @(
  @{ name = '養豬場 BLUE 自動巡場'; arg = 'hourly.py --auto'; limit = 40; catchup = $false; trig = @(Every '2026-12-29T00:38:00' 48); note = $patrol }
  @{ name = '養豬場 賺錢號 自動巡場'; arg = 'hourly.py money --auto'; limit = 40; catchup = $false; trig = @(Every '2026-12-29T00:46:00' 48); note = $patrol }
  @{ name = '養豬場 BLUE 週任務'; arg = 'weekly_missions.py'; limit = 30; catchup = $true; trig = @(Weekly '08:00' '21:00'); note = $week }
  @{ name = '養豬場 賺錢號 週任務'; arg = 'weekly_missions.py money'; limit = 30; catchup = $true; trig = @(Weekly '08:10' '21:10'); note = $week }
  @{ name = '養豬場 拍賣體重'; arg = 'auction_weight.py --notify'; limit = 50; catchup = $true; trig = @(Every '2026-12-26T21:45:00' 60); note = '每小時找拍賣場快結束、小於 23kg 或大於 41kg 的小豬,有找到就用 Google 日曆提醒。只看不出價。' }
  @{ name = 'pig-sweeper-blue'; arg = 'sweeper.py'; limit = 10; catchup = $true; trig = @(Every '2026-12-14T22:48:46' 5); note = '每 5 分鐘確認便便掃除機還在,壞了就買' }
  @{ name = 'pig-sweeper-money'; arg = 'sweeper.py money'; limit = 10; catchup = $true; trig = @(Every '2026-12-14T22:53:16' 5); note = '每 5 分鐘確認便便掃除機還在,壞了就買' }
)
if ($Pause -or $Resume) {
  foreach ($d in $tasks) {
    if ($Pause) { $t = Disable-ScheduledTask -TaskName $d.name -TaskPath '\' -ErrorAction Stop } else { $t = Enable-ScheduledTask -TaskName $d.name -TaskPath '\' -ErrorAction Stop }
    "$($d.name):$(if ($t.State -eq 'Disabled') { '暫停了' } else { '恢復了' })"
  }
  exit 0
}
function Show-Def($t) {
  $trig = $t.Triggers | ForEach-Object { '{0}@{1}/{2}' -f ($_.CimClass.CimClassName -replace 'MSFT_Task|Trigger', ''), ([datetime]$_.StartBoundary).ToString('HH:mm:ss'), $_.Repetition.Interval }
  [ordered]@{ '程式' = $t.Actions[0].Execute; '參數' = $t.Actions[0].Arguments; '資料夾' = $t.Actions[0].WorkingDirectory; '時間' = ($trig -join ' + ')
    '強制結束' = $t.Settings.ExecutionTimeLimit; '錯過補跑' = [string]$t.Settings.StartWhenAvailable; '重疊' = [string]$t.Settings.MultipleInstances
    '用電池也跑' = [string](-not $t.Settings.DisallowStartIfOnBatteries -and -not $t.Settings.StopIfGoingOnBatteries); '啟用' = [string]$t.Settings.Enabled; '說明' = $t.Description }
}
$bad = 0
foreach ($d in $tasks) {
  $set = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes $d.limit) -StartWhenAvailable:$d.catchup -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
  $new = New-ScheduledTask -Action (New-ScheduledTaskAction -Execute $py -Argument $d.arg -WorkingDirectory $PSScriptRoot) -Trigger $d.trig -Settings $set -Description $d.note
  $cur = Get-ScheduledTask -TaskName $d.name -TaskPath '\' -ErrorAction SilentlyContinue
  if (-not $cur) {
    $bad++; "$($d.name):沒有這個排程"
    if ($Apply) { Register-ScheduledTask -TaskName $d.name -InputObject $new -ErrorAction Stop | Out-Null; '  → 建好了' }
    continue
  }
  $want = Show-Def $new; $have = Show-Def $cur
  $diff = @($want.Keys | Where-Object { "$($want[$_])" -ne "$($have[$_])" })
  if (-not $diff) { "$($d.name):一樣"; continue }
  $bad++; "$($d.name):"; $diff | ForEach-Object { "  ${_}:現在「$($have[$_])」→ 應該「$($want[$_])」" }
  if ($Apply) {
    $cur.Description = $d.note
    Set-ScheduledTask -InputObject $cur -ErrorAction Stop | Out-Null
    Set-ScheduledTask -TaskName $d.name -TaskPath '\' -Action $new.Actions -Trigger $new.Triggers -Settings $set -ErrorAction Stop | Out-Null
    '  → 改好了'
  }
}
if ($bad -and -not $Apply) { "有 $bad 個不一樣,加 -Apply 改正"; exit 1 }

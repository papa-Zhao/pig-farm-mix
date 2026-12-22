"""清便便程式狀態,只印一行(省 token,2026-12-09)。
用法: python cleaner_status.py            # BLUE
      python cleaner_status.py money      # 賺錢號
      加 --restart:心跳過期就自動在新視窗重啟該台的 clean.py
輸出:「清便便:正常」/「清便便:⚠ ...」;卡住時印出 clean_stuck 內容(含截圖路徑),由 AI 處理。
"""
import os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.join(os.environ["LOCALAPPDATA"], "Programs", "Python312", "python.exe")


def start_cleaner(money=False):
    """由 Windows 工作排程器啟動 clean.py(2026-12-11):直接從 Claude 開的話,Claude 自動更新時會一起被關掉。
    工作沒有觸發時間,只在這裡手動啟動;每次重新註冊,路徑改了也不用另外處理。失敗丟例外。"""
    name = "pig-clean-money" if money else "pig-clean-blue"
    dev = "$env:MUMU_DEV='127.0.0.1:16416'" if money else "Remove-Item Env:MUMU_DEV -EA 0"
    q = lambda s: "'" + s.replace("'", "''") + "'"          # PowerShell 單引號字串
    arg = f'-NoProfile -Command "{dev}; & {q(PY)} clean.py"'
    script = "; ".join([
        "$ErrorActionPreference = 'Stop'",
        f"Stop-ScheduledTask -TaskName {name} -EA SilentlyContinue",   # 卡死(還在跑但沒心跳)的先停掉
        f"$a = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument {q(arg)} -WorkingDirectory {q(HERE)}",
        # 預設 3 天後會強制停止、用電池時不啟動,都關掉
        "$s = New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0 -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries",
        f"Register-ScheduledTask -TaskName {name} -Action $a -Settings $s -Force | Out-Null",
        f"Start-ScheduledTask -TaskName {name}",
    ])
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True, capture_output=True, timeout=60)


def status(money=False, restart=False, since_min=70, clear_stuck=False):
    """warn = True 只代表要 AI 處理的事(2026-12-09 晚上起):
    心跳過期但已重啟、偶爾 1~2 行讀記憶體失敗都只記在文字裡;clear_stuck=True(routine 剛確認畫面是乾淨小屋)
    → 直接刪掉卡住標記。"""
    if True:           # 2026-12-14:兩台都改用便便掃除機(sweeper.py 每 5 分鐘確認),清便便程式停用,不再重啟
        return "清便便:" + ("賺錢號" if money else "BLUE") + "用掃除機(clean.py 已停用)", False
    suf = "_money" if money else ""
    alive = os.path.join(HERE, "logs", f"clean{suf}.alive")
    log = os.path.join(HERE, "logs", f"clean{suf}.log")
    stuck = os.path.join(HERE, "clean_stuck" + suf)
    parts, warn = [], False
    age = time.time() - os.path.getmtime(alive) if os.path.exists(alive) else 1e9
    if age > 180:
        warn = not restart
        if restart:
            try:
                start_cleaner(money)
                parts.append(f"心跳過期 {int(age // 60)} 分 → 已重啟")
            except (subprocess.SubprocessError, OSError) as e:
                warn = True
                err = (getattr(e, "stderr", None) or b"").decode("mbcs", "replace").strip()
                parts.append(f"心跳過期 {int(age // 60)} 分,重啟失敗:{err[:200] or e}")
        else:
            parts.append(f"心跳過期 {int(age // 60)} 分(沒在跑)")
    if os.path.exists(stuck):
        txt = open(stuck, encoding="utf-8", errors="ignore").read().strip()
        if clear_stuck:
            os.remove(stuck)
            parts.append(f"卡住過({txt[:40]}…)→ 畫面已回乾淨小屋,自動解除")
        else:
            warn = True
            parts.append("卡住:" + txt + f" → 關掉畫面上的視窗後刪 {os.path.basename(stuck)}")
    if os.path.exists(log):
        cutoff = time.strftime("%m-%d %H:%M:%S", time.localtime(time.time() - since_min * 60))
        bad = cleaned = 0
        with open(log, encoding="utf-8", errors="ignore") as f:
            f.seek(max(0, os.path.getsize(log) - 60000))
            for line in f:
                if line[:14] < cutoff:
                    continue
                if "讀記憶體失敗" in line or "⚠ 連續" in line:
                    bad += 1
                m = re.search(r"點了 (\d+) 坨", line)
                if m:
                    cleaned += int(m.group(1))
        if bad:
            warn = warn or bad >= 3
            parts.append(f"近 {since_min} 分 log 有 {bad} 行讀記憶體失敗/連續沒效果")
        parts.append(f"近 {since_min} 分點了 {cleaned} 坨")
    return ("清便便:⚠ " if warn else "清便便:正常 ") + ";".join(parts), warn


if __name__ == "__main__":
    s, _ = status("money" in sys.argv[1:], "--restart" in sys.argv)
    print(s)

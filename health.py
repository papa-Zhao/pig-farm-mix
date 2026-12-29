r"""系統健康檢查(2026-12-28):每天日報跑一次,平常全部正常;有問題才寫進日報。不碰遊戲、不用 AI 額度。

  python health.py        印出檢查結果

看什麼:
- Claude CLI 登入期限:過期後叫醒 AI、拍賣提醒、行事曆通知全部停,只有使用者能登入 → 提早 7 天放進「今天要你做的」
- 遊戲有沒有停在強制更新(只有使用者能去商店更新,game_guard.py)
- 兩台巡場:24 小時內跑幾輪、有沒有中斷、跳過、跑太久、畫面卡住自己恢復幾次(hourly.py 每輪記一行 logs\patrol_runs.jsonl)
- 餵食準時率:餓了有沒有當輪就吃到
- Windows 排程:有沒有被停用、不見、太久沒跑、上次結果不是 0,設定和 windows_tasks.ps1 的定義一不一樣
- 行事曆通知送不出去的次數、磁碟空間、圖鑑網站兩頁是否一致、使用者自己的進度有沒有每天備份(logs\my_codex)、程式改了超過一天沒 commit、有沒有還沒 push 的、日報說明和專案裡的副本一不一樣
check() → (todo, warn, info):todo = 只有使用者能做(HTML);warn = 有問題,日報的 AI 要寫一行;info = 參考數字。
"""
import datetime, html, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CLAUDE = os.path.join(os.path.expanduser("~"), ".local", "bin", "claude.exe")
RUNS = os.path.join(HERE, "logs", "patrol_runs.jsonl")
LOGIN_CMD = r'& "$env:USERPROFILE\.local\bin\claude.exe" auth login'
LOGIN_DAYS = 7                              # 剩幾天開始提醒
LOGIN_EARLY = 3                             # CLI 說「最早」會在到期日前 3 天就失效
SLOW_SCANS = 3                              # 24 小時內幾輪退回慢的記憶體讀法 → 警告(偶爾一次是 adb 閃斷)
GAP_MIN, SLOW_MIN = 70, 30                  # 分鐘:兩輪開始時間差超過 → 中斷;一輪跑超過 → 太久
TASKS = {"養豬場 BLUE 自動巡場": 60, "養豬場 賺錢號 自動巡場": 60, "pig-sweeper-blue": 20, "pig-sweeper-money": 20,
         "養豬場 拍賣體重": 80, "養豬場 BLUE 週任務": 25 * 60, "養豬場 賺錢號 週任務": 25 * 60}      # 幾分鐘內該跑過
OK_RESULT = {0, 267009, 267011}             # 成功、正在跑、還沒跑過
TASK_NOTE = {267014: "跑太久被強制結束"}
FREE_GB = 30


def run(cmd, timeout=60):
    r = subprocess.run(cmd, cwd=HERE, capture_output=True, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL, timeout=timeout)
    return r.stdout.decode("utf-8", "replace")


def login(now):
    d = json.loads(run([CLAUDE, "auth", "status", "--json"]))
    how = f'用 PowerShell 執行 <code>{html.escape(LOGIN_CMD)}</code> 重新登入'
    stops = "叫醒 AI、拍賣提醒、行事曆通知都會停"
    if not d.get("loggedIn"):
        return [f"Claude CLI 已經登出({stops}):{how}"], [], []
    if not d.get("loginExpiresAt"):
        return [], [], ["Claude CLI 已登入(沒寫期限)"]
    end = datetime.datetime.fromisoformat(d["loginExpiresAt"].replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
    first = end - datetime.timedelta(days=LOGIN_EARLY)
    days = (first - now).total_seconds() / 86400
    if days <= LOGIN_DAYS:
        return [f"Claude CLI 的登入 {first:%m/%d}~{end:%m/%d} 之間會到期({stops}):{how}"], [], []
    return [], [], [f"Claude CLI 登入到 {end:%Y-%m-%d}"]


def game(now):
    """遊戲出新版 → 停在更新畫面的那台不能巡場;另一台更新前不能重開,連開約 75 小時會自己當掉。"""
    import game_guard as G
    wait = {w: G.store_pending(w) for w in ("blue", "money")}
    names = {"blue": "BLUE", "money": "賺錢號"}
    if not any(wait.values()):
        return [], [], []
    return [f"{names[w]} 的遊戲要更新才能進去({t[5:]} 起停住,更新前不會巡場):{G.STORE_HOW[w]}" if t else
            f"{names[w]} 也要更新遊戲(現在還能玩,但一重開或當掉就進不去,連開約 75 小時會當掉):{G.STORE_HOW[w]}" for w, t in wait.items()], [], []


def patrols(now):
    since = now - datetime.timedelta(hours=24)
    rows = []
    try:
        for x in open(RUNS, encoding="utf-8"):
            try:
                r = json.loads(x)
                r["at"] = datetime.datetime.strptime(r["t"], "%Y-%m-%d %H:%M")
                rows.append(r)
            except (ValueError, KeyError):      # 寫到一半的行
                pass
    except OSError:
        return [], [], ["還沒有巡場統計(logs\\patrol_runs.jsonl)"]
    warn, info = [], []
    for acc, name in (("blue", "BLUE"), ("money", "賺錢號")):
        mine = [r for r in rows if r["acc"] == acc]
        day = [r for r in mine if r["at"] >= since]
        done = [r for r in day if r["mode"] != "SKIP"]
        old = [r["at"] for r in mine if r["mode"] != "SKIP" and r["at"] < since]
        times = old[-1:] + [r["at"] for r in done] + [now]
        gaps = [(a, b) for a, b in zip(times, times[1:]) if (b - a).total_seconds() / 60 > GAP_MIN]
        for a, b in gaps:
            warn.append(f"{name} {a:%m/%d %H:%M}~{b:%H:%M} 沒有巡場({(b - a).total_seconds() / 60:.0f} 分鐘)")
        slow = [r for r in done if r["min"] > SLOW_MIN]
        if slow:
            warn.append(f"{name} 有 {len(slow)} 輪跑超過 {SLOW_MIN} 分鐘:" + "、".join(f"{r['at']:%H:%M}({r['min']:.0f} 分)" for r in slow[:4]))
        if (n := sum(bool(r.get("slow")) for r in done)) >= SLOW_SCANS:
            warn.append(f"{name} 有 {n} 輪掃記憶體退回慢的讀法,一輪會多好幾分鐘(mumu_mem.read_many;多半是 MuMu 更新後 dd 或 gzip 不一樣)")
        skip, healed = [r for r in day if r["mode"] == "SKIP"], [r for r in done if r.get("healed")]
        mins = sorted(r["min"] for r in done)
        info.append(f"{name} 24 小時 {len(done)} 輪" + (f",一輪中位數 {mins[len(mins) // 2]:.0f} 分、最久 {mins[-1]:.0f} 分" if mins else "")
                    + (f",跳過 {len(skip)} 輪({'、'.join(sorted({r.get('why', '?') for r in skip}))})" if skip else "")
                    + (f",畫面卡住自己恢復 {len(healed)} 次({'、'.join(sorted({r['healed'][:40] for r in healed}))})" if healed else "")
                    + (f",等使用者更新遊戲、沒巡 {n} 輪" if (n := sum(r["mode"] == "WAIT" for r in done)) else "")
                    + (f",使用者在用、提早收手 {n} 輪" if (n := sum(bool(r.get("user")) for r in done)) else ""))
    return [], warn, info


def feeding(now, hours=24):
    """餓了有沒有準時吃到(用歷史紀錄算)。晚超過 20 分鐘 = 錯過一整輪。2026-12-29 改成 48 分一輪以前約 70~85%。"""
    import mumu_pig_state as M
    gap = {b["name"]: M.hunger_min(b["interval_min"]) for b in M.breeds().values() if b.get("interval_min")}      # 兩台一直鋪著木屑地板
    since, info = now - datetime.timedelta(hours=hours), []
    for f, name in (("farm_history.md", "BLUE"), ("money_history.md", "賺錢號")):
        ate, kind = {}, {}
        for x in open(os.path.join(HERE, f), encoding="utf-8"):
            m = re.match(r"- (\d{4}-\d\d-\d\d \d\d:\d\d) (?:\(自動\))?(.*)", x)
            if not m or (t := datetime.datetime.strptime(m[1], "%Y-%m-%d %H:%M")) < since - datetime.timedelta(hours=4):
                continue
            for seg in m[2].split(";"):
                if seg.startswith("餵 "):
                    for pig, no, thief in re.findall(r"([^\s、][^、]*?) no(\d+) [^\s、(:]+(?:\([^)]*\))?(?::被 no(\d+))?", seg[2:]):
                        kind[no] = pig
                        ate.setdefault(thief or no, set()).add(t)      # 被搶吃的那份算在搶的豬身上
        late = [(b - a).total_seconds() / 60 - gap[kind[no]] for no, ts in ate.items() if kind.get(no) in gap
                for a, b in zip(sorted(ts), sorted(ts)[1:]) if b >= since]
        if late:
            info.append(f"{name} 餵食準時 {sum(x <= 20 for x in late) / len(late):.0%}({len(late)} 次;其餘是餓了卻錯過一整輪)")
    return [], [], info


def tasks(now):
    ps = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-ScheduledTask | Where-Object { $_.TaskName -like '養豬場*' -or $_.TaskName -like 'pig-*' } | "
          "ForEach-Object { $i = $_ | Get-ScheduledTaskInfo; [pscustomobject]@{ name=$_.TaskName; state=[string]$_.State; result=$i.LastTaskResult; "
          "last=$i.LastRunTime.ToString('s') } } | ConvertTo-Json")
    d = json.loads(run(["powershell", "-NoProfile", "-Command", ps]))
    have = {x["name"]: x for x in (d if isinstance(d, list) else [d])}
    warn = []
    for name, limit in TASKS.items():
        x = have.get(name)
        if not x:
            warn.append(f"Windows 排程「{name}」不見了")
            continue
        late = (now - datetime.datetime.fromisoformat(x["last"])).total_seconds() / 60
        if x["state"] == "Disabled":
            warn.append(f"Windows 排程「{name}」被停用")
        elif late > limit:
            warn.append(f"Windows 排程「{name}」{late / 60:.1f} 小時沒跑")
        elif x["result"] not in OK_RESULT:
            warn.append(f"Windows 排程「{name}」上次結果 {x['result']}{TASK_NOTE.get(x['result'], '')}")
    name, odd = "", []
    for x in run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "windows_tasks.ps1"]).splitlines():
        if not x.startswith("  "):
            name = x.split(":")[0]
        elif not x.startswith("  啟用"):           # 被停用上面已經說了
            odd.append(f"{name} 的{x.strip()}")
    if odd:
        warn.append(f"Windows 排程和定義不一樣:{';'.join(odd)[:300]}(該改的是排程 → windows_tasks.ps1 -Apply;該改的是定義 → 改那個檔)")
    return [], warn, [f"Windows 排程 {len(TASKS)} 個" + ("正常" if not warn else f",{len(warn)} 個問題")]


def notices(now):
    since, t, bad, n = now - datetime.timedelta(hours=24), None, [], 0
    for x in open(os.path.join(HERE, "logs", "notify.log"), encoding="utf-8", errors="replace"):
        if m := re.match(r"===== (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) 通知:(.*)", x):
            t, title = datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"), m.group(2).strip()
            n += t >= since
        elif x.startswith("===== 通知沒送出") and t and t >= since:
            bad.append(f"{t:%H:%M} {title[:30]}")
    return [], ([f"行事曆通知 {len(bad)} 則沒送出:" + "、".join(bad[:3])] if bad else []), [f"行事曆通知 24 小時 {n} 則"]


def disk(now):
    free, used = shutil.disk_usage(HERE).free / 2 ** 30, 0
    for d in ("captures", "debug", "logs"):
        for folder, _, files in os.walk(os.path.join(HERE, d)):
            used += sum(os.path.getsize(os.path.join(folder, f)) for f in files if os.path.exists(os.path.join(folder, f)))
    return ([f"硬碟只剩 {free:.0f} GB,請清出空間"] if free < FREE_GB else []), [], [f"截圖和紀錄 {used / 2 ** 20:,.0f} MB,硬碟剩 {free:,.0f} GB"]


def site(now):
    import event_new as E
    got = [{x["no"]: x for x in json.loads(re.search(r"^const D=(\{.*\});$", open(p, encoding="utf-8").read(), re.M).group(1))["p"]} for p in E.pages()]
    diff = sorted({n for g in got for n in g.keys() | got[0].keys() if g.get(n) != got[0].get(n)})
    d = os.path.join(HERE, "logs", "my_codex")           # codex_web_sync.py --mine 每天留一份
    last = max((x[:10] for x in os.listdir(d)), default="") if os.path.isdir(d) else ""
    late = not last or (now.date() - datetime.date.fromisoformat(last)).days > 2
    pics = [n for n in E.pics_todo() if now.timestamp() - os.path.getmtime(os.path.join(E.IMG, f"{n}.png")) > 30 * 3600]
    return [], ([f"圖鑑網站首頁和 V3 頁的豬不一樣:{diff[:8]}(python event_new.py page)"] if diff else []) + (
        [f"使用者在圖鑑網站的進度{last + ' 之後就' if last else ''}沒有備份(日報步驟 3a-1)"] if late else []) + (
        [f"圖鑑網站還有 {len(pics)} 張新圖沒換上:{pics[:8]}(python event_new.py page)"] if pics else []), [f"使用者進度備份到 {last}"] if last else []


def code(now):
    old = time.time() - 86400
    lines = run(["git", "-c", "core.quotepath=off", "status", "--porcelain"]).splitlines()
    left = [x[3:] for x in lines if x[3:].endswith((".py", ".md", ".ps1")) and os.path.exists(p := os.path.join(HERE, x[3:])) and os.path.getmtime(p) < old]
    ahead = run(["git", "rev-list", "--count", "origin/main..main"]).strip()
    skill = os.path.join("scheduled-tasks", "pig-farm-ai-checkin", "SKILL.md")
    a, b = (open(os.path.join(d, skill), encoding="utf-8").read() for d in (HERE, os.path.join(os.path.expanduser("~"), ".claude")))
    return [], ([f"程式改了超過一天還沒 commit:{'、'.join(left[:5])}"] if left else []) + ([f"有 {ahead} 個 commit 還沒 push"] if ahead not in ("", "0") else []) + (
        ["日報說明(~/.claude/scheduled-tasks)和專案裡的副本不一樣,要同步"] if a != b else []), []


def check(now=None):
    now = now or datetime.datetime.now()
    todo, warn, info = [], [], []
    for name, f in (("Claude 登入", login), ("遊戲更新", game), ("巡場", patrols), ("餵食", feeding), ("Windows 排程", tasks), ("通知", notices), ("硬碟", disk), ("圖鑑網站", site), ("程式", code)):
        try:
            a, b, c = f(now)
            todo += a
            warn += b
            info += c
        except Exception as e:                  # noqa: BLE001  一項壞了不要連累另一項
            warn.append(f"健康檢查「{name}」出錯:{type(e).__name__} {str(e)[:100]}")
    return todo, warn, info


def lines(res=None):
    todo, warn, info = res or check()
    return ["--- 系統健康(沒有「問題」就不用寫進日報)"] + [f"問題:{x}" for x in warn] + [f"要使用者做:{re.sub('<[^>]+>', '', html.unescape(x))}" for x in todo] + info


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(lines()))

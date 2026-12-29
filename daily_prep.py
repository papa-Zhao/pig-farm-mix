"""日報前置檢查(2026-12-14,取代日報步驟 1、2 的 hourly.py / hourly.py money)。

日報不再自己巡場(進出貨、餵食、進貨每 48 分鐘由自動巡場做)。這支只做 hourly.py 原本替日報做、而自動巡場做不了的事:
  python daily_prep.py            檢查兩個帳號:自動巡場是否正常、有沒有待 AI 處理的事,印出結論。
  python daily_prep.py site       圖鑑網站要用的(2026-12-29):兩個帳號同時補裁圖鑑圖(codex_sync.py)、讀獎章和活動豬(codex_medal.py),
                                  最後把網頁改好(event_new.py page),印 SITE_CHECK、SITE_PUBLISH。等自動巡場結束才開始,lock 自己拿、自己還。
  python daily_prep.py codex [money] [pNo ...] [--dry-run]   只補裁圖鑑圖

檢查結果的關鍵字(日報 SKILL 照這些做):
  FALLBACK_HOURLY=blue|money  → 該帳號最近一次自動巡場帶「需要AI」、停擺超過 2 小時或 STOP:
                                 改走舊流程(hourly.py [money] → FULL 規則 → --done),不要略過。
  BUSY=blue|money             → 另一個 AI(CLI 叫醒)正在處理該帳號,日報不碰它。
結束代碼:0 = 檢查完成(不代表沒事,看關鍵字);codex 子命令:0 = 成功或沒事做、1 = 被占用 / 有格子失敗、2 = 不在遊戲。
"""
import concurrent.futures, datetime, json, os, re, subprocess, sys, time

import codex_missing, event_board, gamelock

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.stdout.reconfigure(encoding="utf-8")

ACC = {
    "blue": dict(name="BLUE", hist="farm_history.md", log="hourly_auto.log", lock="busy.lock"),
    "money": dict(name="賺錢號", hist="money_history.md", log="hourly_auto_money.log", lock="busy_money.lock"),
}
STALL_MIN = 120          # 同 hourly.check_other:自動巡場 2 小時沒動 = 停擺
LOCK_FRESH_MIN = 30      # 同 hourly / rank_info:lock 超過 30 分鐘視為殘留


def read(path):
    try:
        return open(os.path.join(HERE, path), encoding="utf-8-sig", errors="replace").read()
    except OSError:
        return ""


def load_json(path, default):
    try:
        return json.loads(read(path))
    except ValueError:
        return default


def lock_info(lock):
    """新鮮的 lock → (內容, 幾分鐘前);沒有或殘留超過 30 分鐘 → None。"""
    p = os.path.join(HERE, lock)
    try:
        age = (time.time() - os.path.getmtime(p)) / 60
        if age < LOCK_FRESH_MIN:
            return open(p, encoding="utf-8").read().strip(), age
    except OSError:
        pass
    return None


def last_auto_run(c):
    """最近一次自動巡場:(開始時間, MODE 或 None=沒看到收尾)。沒有 log → (None, None)。"""
    text = read(os.path.join("logs", c["log"]))
    blocks = re.split(r"(?m)^(?====== )", text)
    blocks = [b for b in blocks if b.startswith("===== ")]
    if not blocks:
        return None, None
    def parse(b):
        m = re.match(r"===== (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", b)
        mode = re.search(r"(?m)^MODE=(\w+)", b)
        skipped = "跳過" in b and not mode
        t = datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S") if m else None
        return t, ("SKIP" if skipped else (mode.group(1) if mode else None))
    # 被 lock 跳過(SKIP)的不算跑過:找最近一次真的跑完的;都沒有 → 用最後一筆
    for b in reversed(blocks):
        t, mode = parse(b)
        if mode != "SKIP":
            return t, mode
    return parse(blocks[-1])


def hist_lines(c):
    return [x for x in read(c["hist"]).splitlines() if re.match(r"- \d{4}-\d\d-\d\d \d\d:\d\d", x)]


def last_hist_line(c):
    lines = hist_lines(c)
    return lines[-1] if lines else ""


def unhandled_need(c, hours=24):
    """近 hours 小時最後一筆帶「需要AI」的紀錄,之後如果沒有任何 AI 巡場紀錄(沒有「(自動)」的行)= 沒人處理過。
    回傳那一行或 None。(只看最新一行會漏掉:需要AI 之後又跑了幾次沒事的自動巡場,叫醒卻在冷卻/被 lock 擋掉。)"""
    since = (datetime.datetime.now() - datetime.timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M")
    recent = [x for x in hist_lines(c) if x[2:18] >= since]
    idx = [i for i, x in enumerate(recent) if "需要AI:" in x]
    if not idx:
        return None
    i = idx[-1]
    ai_runs = [x for x in recent[i + 1:] if not any(k in x for k in ("(自動)", "(週任務)", "需要AI:"))]
    if ai_runs:
        return None
    return recent[i]


def last_auto_extra(c):
    """最近一次自動巡場 log 裡的「已呼叫 wake_ai」/「另一台停擺」行(FULL 的原因)。"""
    text = read(os.path.join("logs", c["log"]))
    blocks = [b for b in re.split(r"(?m)^(?====== )", text) if b.startswith("===== ")]
    if not blocks:
        return []
    return [x.strip() for x in blocks[-1].splitlines() if x.startswith(("已呼叫 wake_ai", "另一台停擺"))]


def wake_skips(key, hours=24):
    """wake_ai 近 hours 小時「沒叫醒」(冷卻中 / lock 存在)的次數。"""
    log = os.path.join("logs", "wake_ai_money.log" if key == "money" else "wake_ai.log")
    since = (datetime.datetime.now() - datetime.timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M")
    n = 0
    for x in read(log).splitlines():
        m = re.match(r"===== (\d{4}-\d\d-\d\d \d\d:\d\d)", x)
        if m and m.group(1) >= since and "沒叫醒" in x:
            n += 1
    return n


def codex_todo(key="blue"):
    """BLUE:同 hourly.codex_todo,codex_pending.json 裡還沒有 codex_img 的 pNo。
    賺錢號(2026-12-15 起):codex_pending_money.json 裡不在 codex_done_money.json 的 pNo
    (done 檔還沒有 → 以 codex_money.json 已收錄當作做過)。
    2026-12-24:兩帳號都再加上圖鑑已收錄但沒有圖的(手動出貨、拍賣的豬沒登記到)。"""
    lost = codex_missing.missing(key)
    if key == "money":
        done = load_json("codex_done_money.json", None)
        if done is None:
            done = [x.get("pNo") for x in load_json("codex_money.json", {}).get("collected", [])]
        have = {int(x) for x in done if x is not None}
        todo = [int(p) for p in load_json("codex_pending_money.json", []) if int(p) not in have]
        return todo + [n for n in lost if n not in todo]
    have = {int(x) for x in load_json("farm_state.json", {}).get("codex_img", [])}
    todo = [int(p) for p in load_json("codex_pending.json", []) if int(p) not in have]
    return todo + [n for n in lost if n not in todo]


def check(key):
    c = ACC[key]
    out, fallback = [], []
    info = lock_info(c["lock"])
    busy = bool(info) and "(自動)" not in info[0]
    t, mode = last_auto_run(c)
    now = datetime.datetime.now()
    if t is None:
        out.append(f"[{c['name']}] 讀不到自動巡場紀錄 logs\\{c['log']}")
        fallback.append("沒有自動巡場紀錄")
    else:
        age = int((now - t).total_seconds() // 60)
        out.append(f"[{c['name']}] 最近一次自動巡場 {t:%m/%d %H:%M}({age} 分前),結果 {mode or '進行中/未收尾'}")
        if age > STALL_MIN:
            fallback.append(f"自動巡場已 {age} 分鐘沒動")
        if mode == "STOP":
            fallback.append("最近一次自動巡場 STOP")
        if mode is None and age > LOCK_FRESH_MIN:
            fallback.append("最近一次自動巡場沒有收尾(可能當掉)")
    line = last_hist_line(c)
    if "需要AI:" in line:
        need = line.split("需要AI:", 1)[1].strip()
        out.append(f"[{c['name']}] 最新紀錄帶需要AI:{need[:200]}")
        fallback.append("最新一筆紀錄帶需要AI")
    elif (old := unhandled_need(c)):
        out.append(f"[{c['name']}] 24 小時內有需要AI 之後沒有 AI 處理過:{old[2:18]} {old.split('需要AI:', 1)[1].strip()[:200]}")
        fallback.append("較早的需要AI 沒人處理")
    if mode == "FULL":
        for x in last_auto_extra(c):
            out.append(f"[{c['name']}] FULL 原因:{x[:220]}")
    if (n := wake_skips(key)):
        out.append(f"[{c['name']}] 24 小時內 wake_ai 有 {n} 次沒叫醒(冷卻中/lock 存在)")
    out.append(f"[{c['name']}] 最新紀錄:{line[:160]}")
    if busy:
        out.append(f"[{c['name']}] 另一個 AI 巡場進行中({info[0]},{int(info[1])} 分鐘前開始)")
    return out, fallback, busy


def cmd_check():
    for key in ("blue", "money"):
        out, fallback, busy = check(key)
        print("\n".join(out))
        if busy:
            print(f"BUSY={key}")
        elif fallback:
            print(f"FALLBACK_HOURLY={key}  原因:" + "、".join(fallback))
        else:
            print(f"OK={key}  不用跑 hourly.py")
    for x in event_board.news():
        print(x)
    return 0


def cmd_codex(args):
    key = "money" if "money" in args else "blue"
    c = ACC[key]
    nos = [a for a in args if a.isdigit()]
    todo = codex_todo(key)
    if not todo and not nos:
        print(f"{c['name']} 圖鑑沒有待處理的 pNo,不用跑。")
        return 0
    path, me = os.path.join(HERE, c["lock"]), "日報圖鑑(自動)"
    if (who := gamelock.take(path, me, wait=600)) is not None:      # 自動巡場還在跑 → 等它(最多 10 分鐘)
        print(f"{c['name']}:{who} 在用遊戲,這次不裁圖,留給下次。")
        return 1
    env = dict(os.environ)
    if key == "money":
        env["MUMU_DEV"] = "127.0.0.1:16416"
    else:
        env.pop("MUMU_DEV", None)               # BLUE 用預設裝置
    try:
        cmd = ([sys.executable, "codex_sync.py", "--acct", key]
               + [a for a in args if a.isdigit() or a.startswith("--")])
        return subprocess.run(cmd, cwd=HERE, env=env).returncode
    finally:
        gamelock.drop(path, me)


def cmd_site():
    """兩台各自:補裁圖鑑圖 → 讀獎章、活動豬;兩台都好了才改網頁。被占用、讀不到的明天會再做。"""
    def one(key):
        out = []
        for cmd in (["daily_prep.py", "codex"] + ["money"] * (key == "money"), ["codex_medal.py", key]):
            r = subprocess.run([sys.executable, *cmd], cwd=HERE, capture_output=True, encoding="utf-8", errors="replace")
            out += [x for x in (r.stdout + r.stderr[-600:]).splitlines() if x.strip() and "不用跑" not in x]
        return out
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        for key, out in zip(ACC, pool.map(one, ACC)):
            print("\n".join(f"[{ACC[key]['name']}] {x}" for x in out))
    import event_new
    return event_new.cmd_page()


if __name__ == "__main__":
    a = sys.argv[1:]
    sys.exit(cmd_codex(a[1:]) if a and a[0] == "codex" else cmd_site() if a and a[0] == "site" else cmd_check())

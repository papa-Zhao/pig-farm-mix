"""每輪巡場(patrol_times.py:48 分鐘一輪)的開頭和收尾(2026-12-09 省 token):把固定步驟合成一支,AI 只要看輸出。

開頭(AI 巡場):  python hourly.py [money]
  建 lock → routine.py(出貨、病豬自動出貨、餵食)→ 清便便狀態(過期自動重啟)
  → 更新狀態檔 → 存頂部截圖 captures\\top_ai.png / top_money.png(450x200)
  → 印出 自動巡場紀錄、摘要、報告頁 base_version 和建議的報告條目。
  最後一行 MODE=QUICK / FULL / STOP(routine 失敗,lock 保留)/ WAIT(遊戲強制更新,等使用者更新;什麼都不用做)。
自動(Windows 工作排程器每 48 分,不用 AI):  pythonw hourly.py [money] --auto
  同上,但不印到螢幕(寫 logs\\hourly_auto*.log),結束直接收尾刪 lock,
  把這次的結果存進 pending_*.json,下次 AI 巡場一起寫進報告。AI 巡場正在跑(lock 30 分鐘內)就跳過。
  另一個帳號的自動巡場超過 STALL_HOURS 小時沒紀錄(而自己一直有在跑)→ 叫醒 AI 查那一台。
  MODE=FULL/STOP 時呼叫 wake_ai.py 用 Claude CLI 直接叫醒 AI(90 分鐘冷卻)。
收尾:  python hourly.py [money] --done --pt N [--ver 新版本id] [--log "一行紀錄"]
  存 pt / report_version,log 行加到 *_history.md、更新 last_log,刪 lock;有 --ver(報告已寫)就清掉 pending。
"""
import argparse, datetime, json, os, re, subprocess, sys, time

import gamelock
import strategy
import weekly_goal

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.join(os.environ["LOCALAPPDATA"], "Programs", "Python312", "python.exe")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
T0 = time.time()                           # 這個程式開始的時間
AUTO_WAIT = 300                            # 秒:別的自動程式(拍賣體重、週任務…)在用就等它,以前是整輪跳過
LATE_MIN = 25                              # 自動巡場跑超過幾分鐘就不再開始配種(工作排程器 40 分鐘會強制結束)
STAY_MIN = 10                              # 自動巡場留在小屋等快餓的豬,等到這輪開始後第幾分鐘(routine.py --stay);加長時 auction_weight.py 的 SLACK 也要加。
                                           # 48 分一輪時牠們大多一進小屋就餓了,只有剛進貨、上一輪被耽誤的要等;模擬:等到 10 分 99% 準時,14 分只多 1%、每天多佔遊戲 50 分鐘
RERUN_MIN = 12                             # 自己恢復後,這輪開始不到幾分鐘才重跑一次
USER_RE = re.compile(r"^使用者在用遊戲", re.M)                # routine.py 等豬時發現使用者在用 → 後面不碰畫面
HEAL_RE = r"回不到(?:豬豬)?小屋|不在乾淨的豬豬小屋|畫面不乾淨|^routine 失敗\(代碼 (?:2|逾時)\)"      # 叫醒 AI 的原因是「畫面被擋住」或小屋那一步太久被中斷(下一輪再做就好)
HEAL_AI = 3                                # 連續幾輪都要自己恢復 → 還是叫醒 AI 查原因

# pythonw 沒有主控台,在這個程序裡直接叫 adb(game_guard 等)會每次閃一個黑視窗:讓所有子程序預設不開視窗(2026-12-22,同 sweeper.py)
_popen_init = subprocess.Popen.__init__
def _no_window_init(self, *a, **k):
    k["creationflags"] = k.get("creationflags", 0) | NO_WINDOW
    _popen_init(self, *a, **k)
subprocess.Popen.__init__ = _no_window_init

if sys.stdout is not None:
    sys.stdout.reconfigure(encoding="utf-8")


def dump_state(path, obj):
    """精簡格式:最上層一行一個鍵,pigs 一頭一行。"""
    lines = ["{"]
    items = list(obj.items())
    for i, (k, v) in enumerate(items):
        if k == "pigs" and isinstance(v, list) and v:
            inner = ",\n    ".join(json.dumps(p, ensure_ascii=False) for p in v)
            s = f'"pigs": [\n    {inner}\n  ]'
        else:
            s = f"{json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}"
        lines.append("  " + s + ("," if i < len(items) - 1 else ""))
    lines.append("}")
    tmp = path + ".tmp"
    open(tmp, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    os.replace(tmp, path)


def load(path, default):
    try:
        return json.load(open(os.path.join(HERE, path), encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def cfg(money):
    if money:
        return dict(name="賺錢號", state="money_state.json", hist="money_history.md", lock="busy_money.lock",
                    lock_text="賺錢號巡場", dev="127.0.0.1:16416", shot="routine_money.png", top="top_money.png",
                    last="hourly_last_money.json", pending="pending_money.json", autolog="hourly_auto_money.log",
                    wake="wake_report_money.html")
    return dict(name="BLUE", state="farm_state.json", hist="farm_history.md", lock="busy.lock",
                lock_text="AI巡場", dev=None, shot="routine_ai.png", top="top_ai.png", last="hourly_last_ai.json",
                pending="pending_ai.json", autolog="hourly_auto.log", wake="wake_report_ai.html")


ROUTINE_MAX = 28                           # 小屋那一步(routine.py)最多跑到這輪開始後第幾分鐘,超過就中斷;要比 STAY_MIN + routine.FEED_TAIL 多一頭難餵的時間


def stay_min(now=None):
    """這輪還要留在小屋等快餓的豬幾分鐘(0 = 不多等)。週一 08:00 週任務、每天 08:15 日報要用遊戲 → 那之前的一輪不多等。"""
    t = now or time.localtime()
    if (7, 45) <= (t.tm_hour, t.tm_min) <= (8, 30):
        return 0
    return max(0, round(STAY_MIN - (time.time() - T0) / 60, 1))


def run_routine(c, stay=0):
    env = dict(os.environ)
    env.pop("MUMU_DEV", None)
    if c["dev"]:
        env["MUMU_DEV"] = c["dev"]
    env["PYTHONIOENCODING"] = "utf-8"
    fix = lambda b: (b or b"").decode("utf-8", "ignore").replace("\r", "")
    try:
        r = subprocess.run([PY, "routine.py"] + (["--stay", str(stay)] if stay > 0 else []), cwd=HERE, env=env, capture_output=True,
                           timeout=ROUTINE_MAX * 60 - (time.time() - T0) if stay > 0 else 1500,
                           creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired as e:
        try:                                   # routine 被殺掉時畫面可能卡在放牧場/視窗:請它回小屋
            run_py(c, ["routine.py", "--ensure-pen"], timeout=180)
        except Exception:                      # noqa: BLE001
            pass
        return "逾時", fix(e.stdout), fix(e.stderr)
    return r.returncode, fix(r.stdout), fix(r.stderr)


LAST_ERR = {}                              # {腳本: 錯誤輸出的最後一行}


def crash_note(st, script, code):
    """2026-12-23:收尾的配種腳本沒跑完(當掉、逾時)以前沒人知道 → 印出來;連續 3 輪才叫醒 AI。回傳要給 need_ai 的行。"""
    d = st.setdefault("script_fail", {})
    if code == 0:
        d.pop(script, None)
        return []
    d[script] = d.get(script, 0) + 1
    print(f"{script} 沒跑完({code},連續第 {d[script]} 次){LAST_ERR.get(script, '')}")
    return [f"{script} 連續 {d[script]} 次沒跑完({code}),請看原因"] if d[script] % 3 == 0 else []


def run_py(c, args, timeout=900):
    """在同一台模擬器跑子腳本(buy / equip / missions),回傳 (代碼, 輸出)。"""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env.pop("MUMU_DEV", None)
    if c["dev"]:
        env["MUMU_DEV"] = c["dev"]
    r = subprocess.run([PY] + args, cwd=HERE, env=env, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
    LAST_ERR[args[0]] = (r.stderr.decode("utf-8", "ignore").strip().splitlines() or [""])[-1][:120]
    return r.returncode, r.stdout.decode("utf-8", "ignore").replace("\r", "")


PRICE = {"雜糧": 0, "素食MIX": 100, "紅薯": 100, "玉米": 300, "草本飼料": 400, "橡子": 400, "高級MIX": 800, "松露": 1000}
EXP_PRICE = {4: 10000, 5: 30000, 6: 50000}
EXP_MAX = 7                                # ④ 之後沒有擴張
STALL_HOURS = 2                            # 另一台超過這麼久沒紀錄 = 停擺
SPEND_ALERT = 500                          # 點數比紀錄少這麼多才提醒(小於它多半是辨識誤差)
SOW_KEEP = 2000                  # 買母豬用地板後至少留的點數
SHIP_RE = r"^出貨 (.+?) no(\S+) (?:\([^)]*\))?(?: \+(\d+)pt)?"   # (名字, no, 收入)


def picky_cost(out):
    """挑食豬還要花的飼料錢:(最少次數 − 已餵) × 最便宜的喜歡食物(取 routine 現況行)。
    再加上體重還沒到養成門檻的豬要花的增重飼料錢(routine「體重目標」行)。"""
    cost = sum(int(x) for x in re.findall(r"^體重目標 .*還要約 (\d+)pt", out, re.M))
    for likes, fed, need in re.findall(r"^  no\d+ .*? \(-?\d+,-?\d+\) (\S+) 餵(\d+)/(\d+) ", out, re.M):
        if likes == "不挑食":
            continue
        prices = [PRICE[f] for f in likes.split("/") if f in PRICE]
        if prices and int(fed) < int(need):
            cost += (int(need) - int(fed)) * min(prices)
    return cost


def last_pt(text):
    m = re.findall(r"^點數 (\d+)", text, re.M)
    return int(m[-1]) if m else None


def food_cost(out):
    """routine 這次花掉的飼料錢:有吃掉的(-Npt),加上買了但還在地上的。"""
    cost = sum(int(x) for x in re.findall(r"^餵 .*?\(-(\d+)pt\)", out, re.M))
    # 2026-12-15:餵不到先記「餵食延後」(連續 3 輪才變 需要AI:餵),兩種都算買了還在地上
    for line in re.findall(r"^(?:需要AI:餵|餵食延後) (.*飼料可能還在地上.*)$", out, re.M):
        m = re.search(r" no\d+ (\S+?):", line)
        cost += PRICE.get(m.group(1), 0) if m else 0
    return cost


def unexplained_spend(st, out, shipped):
    """上次記的點數 + 這次出貨收入 − 飼料,比現在多很多 = 有沒記到的支出。回傳少掉的金額或 0。
    任務獎勵等只會讓點數變多,所以只看變少。"""
    prev, now = st.get("pt"), last_pt(out)
    if st.pop("pt_unsure", False) or prev is None or now is None:
        return 0
    gap = prev + sum(int(g or 0) for _, _, g in shipped) - food_cost(out) - now
    return gap if gap >= SPEND_ALERT else 0


def last_time(hist):
    """歷史紀錄裡最新的時間;沒有 → None。"""
    try:
        text = open(os.path.join(HERE, hist), encoding="utf-8-sig", errors="replace").read()
    except OSError:
        return None
    found = re.findall(r"^- (\d{4}-\d{2}-\d{2} \d{2}:\d{2})", text, re.M)
    return datetime.datetime.strptime(max(found), "%Y-%m-%d %H:%M") if found else None


def check_other(money, mine_before, now=None):
    """另一個帳號停擺 → 回傳說明(同一次停擺只回一次);沒事 → None。
    自己上一筆也很舊 = 電腦剛睡醒/剛開機,兩台都沒跑,不算。"""
    now = now or datetime.datetime.now()
    limit = datetime.timedelta(hours=STALL_HOURS)
    other = cfg(not money)
    theirs = last_time(other["hist"])
    if not mine_before or not theirs or now - mine_before > limit or now - theirs <= limit:
        return None
    mark = os.path.join(HERE, "stall_" + ("blue" if money else "money") + ".txt")
    key = f"{theirs:%Y-%m-%d %H:%M}"
    try:
        if open(mark, encoding="utf-8").read() == key:
            return None
    except OSError:
        pass
    open(mark, "w", encoding="utf-8").write(key)
    return f"{other['name']} 自動巡場從 {key} 之後超過 {STALL_HOURS} 小時沒有紀錄(查工作排程器、模擬器、lock)"


def record(account, kind, names, have, **extra):
    """進出貨紀錄寫不進去也不能讓巡場停下來。"""
    try:
        strategy.record(account, kind, names, have, **extra)
    except Exception as e:                  # noqa: BLE001
        print(f"進出貨紀錄寫入失敗:{e}")


def pen_pigs(out):
    """routine 現況行 → {no: 品種名}。"""
    return {int(no): name for no, name in re.findall(r"^  no(\d+) \S+ (.+?)★\d p\d+ ", out, re.M)}


def pen_now(out):
    """routine 現況行 → [[no, "♂"/"♀", 品種名, bType, 長成時間或「可出貨」]](配種程式要知道小屋裡有哪些公母)。
    2026-12-29:以前照整理過的 log 的欄位順序寫,跟 routine 真正印的不同,從 12-24 起每次都是空的。"""
    return [[int(n), s, nm.strip(), int(b), t or "可出貨"] for n, s, nm, b, t in re.findall(
        r"^  no(\d+) ([♂♀]) (.+?)★\d p(\d+) .*?(?:預計(\d\d-\d\d \d\d:\d\d)|【可出貨】)", out, re.M)]


def apply_shipped(money, st, shipped):
    """出貨寫進狀態檔(routine 失敗時,已經出掉的也要寫)。"""
    if not shipped:
        return
    st["shipped_total"] = st.get("shipped_total", 0) + len(shipped)
    gone = {int(s[1]) for s in shipped if s[1].isdigit()}
    st["pigs"] = [p for p in st.get("pigs", []) if p.get("no") not in gone]
    if money:
        have = st.setdefault("已出貨品種", [])
        for name, *_ in shipped:
            if name != "病豬" and name not in have:
                have.append(name)


GONE_FILE = "farm_pigs_gone.jsonl"      # 已離開的豬的資料(從 farm_state 的 pigs 搬過來,不刪)
GONE_KEEP_DAYS = 3                      # 離開的豬先在 pigs 留幾天:hunt_daily.backfill 要用補記時間對品種


def track_gone(account, st, here, left, have):
    """2026-12-22:豬也會不經過巡場就離開(使用者自己出貨、拍賣…),以前完全沒紀錄,
    出貨數對不起來、pigs 也一直留著舊豬。here = 這輪現況 {no: 品種名};left = 這輪巡場出貨/放廣場的 no。
    連續 2 輪都沒看到才算離開(記憶體偶爾少讀一輪)→ events.jsonl 記 kind="gone"。只記錄,不提醒、不進日報。"""
    if not here:                               # 現況整個讀不到 → 這輪不判斷,但這輪賣掉/放廣場的要先拿掉
        st["pen_watch"] = {no: v for no, v in (st.get("pen_watch") or {}).items() if int(no) not in left}
        return []
    watch = {int(no): v for no, v in (st.get("pen_watch") or {}).items()}
    gone = []
    for no, (name, miss) in list(watch.items()):
        if no in left or no in here:
            del watch[no]
        elif miss + 1 >= 2:
            del watch[no]
            gone.append((no, name))
        else:
            watch[no] = [name, miss + 1]
    watch.update({no: [name, 0] for no, name in here.items() if no not in left})
    st["pen_watch"] = {str(no): v for no, v in sorted(watch.items())}
    for no, name in gone:
        record(account, "gone", [name], have, no=no)
    return gone


def archive_pigs(st, today=None):
    """pigs 裡已經離開、補記超過 GONE_KEEP_DAYS 天的搬到 GONE_FILE。parent_for(配種親代)有值、
    補記時間看不懂的不動。寫檔成功才從 pigs 拿掉。回傳搬走幾頭。"""
    if not st.get("pen_watch"):
        return 0
    today = today or datetime.datetime.now()
    keep, old = [], []
    for p in st.get("pigs", []):
        m = re.match(r"(\d\d-\d\d \d\d:\d\d) hourly\.py 補記", p.get("note") or "")
        if str(p.get("no")) in st["pen_watch"] or p.get("parent_for") or not m:
            keep.append(p)
            continue
        t = datetime.datetime.strptime(f"{today.year}-{m.group(1)}", "%Y-%m-%d %H:%M")
        if t > today + datetime.timedelta(days=1):         # 跨年:12 月的紀錄在 1 月看
            t = t.replace(year=t.year - 1)
        (old if today - t > datetime.timedelta(days=GONE_KEEP_DAYS) else keep).append(p)
    if old:
        with open(os.path.join(HERE, GONE_FILE), "a", encoding="utf-8") as f:
            f.writelines(json.dumps(dict(p, archived=today.strftime("%Y-%m-%d %H:%M")), ensure_ascii=False) + "\n" for p in old)
        st["pigs"] = keep
    return len(old)


def stock_order_lines(opts):
    """進貨順序:一行一個選項(2026-12-16 排版)。"""
    import stock_plan
    if not opts:
        return ["進貨順序:沒有可用的選項"]
    return (["進貨順序(有地區唯一圖鑑的狩獵先,依唯一值排;其餘看排序值;括號 = 新圖鑑分數 / 佔欄小時 / 花費):"]
            + [f"  {i}. {stock_plan.line(o)}" for i, o in enumerate(opts, 1)])


def hunt_plan_lines(pick):
    """狩獵選項的說明與規則,分段排版給人看(格式只用在 log;hunt_plan.describe 給 hunt_auto 用,不動)。"""
    tag, why = (re.split(r":(?!\d\d)", pick["why"], maxsplit=1) + [""])[:2]      # 「12:00」的冒號不算
    lines = [f"──── 狩獵:{tag}" + (f"(分數 {pick['p']:.3f})" if pick["p"] else "") + "────"]
    lines += ["  ・" + s for s in re.split("[,;]", why) if s]
    try:
        import hunt_plan
        plan = pick["plan"]
        pad = lambda s: s + "　" * max(0, 3 - len(s))       # 顏色名 2~3 字,用全形空白對齊
        lines.append("  瞄準順序:")
        lines += [f"    {i}. {pad(o['color'])}  {'活動要的' if plan.get('want') else '新圖鑑'} {o['new']}/{o['n']}"
                  + (f"(地區唯一:{'、'.join(o['uniq_names'])})" if o.get("uniq") else "") for i, o in enumerate(plan["colors"], 1)]
        lines.append("  " + hunt_plan.AIM_RULE)
        lines.append("  " + hunt_plan.keep_rule(plan))
        lines += ["    " + x for x in hunt_plan.keep_lines(plan)]
    except Exception as e:              # noqa: BLE001
        lines.append(f"  (規則摘要失敗:{e})")
    return lines


TEST_QUEUE = "hunt_test_queue.json"


def test_pick(free_pt, hunted, owned=None):
    """2026-12-21 使用者:「BLUE 有空位時實測在每個地區狩獵」→ hunt_test_queue.json([{"field","ticket"}…])
    有東西時,空位先拿來狩獵佇列第一個(普通券沒券就用 pt 買);跑過(不論結果)就移除,佇列空了恢復正常排序。
    佇列裡的池子不能用(沒新圖鑑/點數不夠買券)也移除並印原因。回傳狩獵選項或 None。"""
    import hunt_daily as HD
    q = load(TEST_QUEUE, [])
    while q and len(hunted) < HD.PER_RUN:
        f, t = q[0]["field"], q[0]["ticket"]
        opts, why = HD.options("blue", free_pt, hunted, owned)
        o = next((x for x in opts if x["field"] == f and x["ticket"] == t), None)
        if o:
            o["why"] = f"{f}{t}券(實測佇列,還剩 {len(q) - 1} 個):" + o["why"].partition(":")[2]
            o["test"] = True
            return o
        print(f"實測佇列 {f}{t}券 不能用,略過:" + (";".join(w for w in why if w.startswith(f)) or "?"))
        q.pop(0)
        json.dump(q, open(os.path.join(HERE, TEST_QUEUE), "w", encoding="utf-8"), ensure_ascii=False)
    return None


TEST_MAX_FAILS = 2                              # 2026-12-21 使用者:出錯不要馬上移出,失敗 2 次才移除


def test_done(pick, failed=False):
    """跑完(代碼 0)→ 移出佇列;出錯(代碼 2)→ fails +1,滿 TEST_MAX_FAILS 次才移出。"""
    q = load(TEST_QUEUE, [])
    key = (pick["field"], pick["ticket"])
    for x in q:
        if failed and (x["field"], x["ticket"]) == key:
            x["fails"] = int(x.get("fails", 0)) + 1
    q = [x for x in q if (x["field"], x["ticket"]) != key or (failed and x["fails"] < TEST_MAX_FAILS)]
    json.dump(q, open(os.path.join(HERE, TEST_QUEUE), "w", encoding="utf-8"), ensure_ascii=False)
    if not q:                                   # 5 區跑完 → 寫 hunt_test_report.md(使用者要回報各區結果)
        try:
            subprocess.run([sys.executable, os.path.join(HERE, "hunt_test_report.py")], capture_output=True, timeout=60,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception:                       # noqa: BLE001
            pass


def run_hunt(c, pick, did, need):
    """跑一次 hunt_auto(pick 來自 stock_plan.rank 的狩獵選項)。回傳 (留下豬?, 買券花的 pt, 這次巡場還能再狩獵?)。
    失敗只記「狩獵失敗」不叫醒 AI;只有回不到豬豬小屋(PEN=LOST / 逾時後 --ensure-pen 失敗)才加需要AI。
    hunt_auto 自己寫「(狩獵)」那行 history(含狩獵規則摘要)。"""
    import hunt_daily as HD
    acc = "money" if c["dev"] else "blue"
    HD.count_run(acc, pick["btn"])
    args = ["hunt_auto.py", acc, pick["field"], pick["ticket"], "--in-lock", "--max-min", str(HD.MAX_MIN)]
    if pick.get("buy"):
        args += ["--buy-special" if pick["btn"] == "SPECIAL" else "--buy-normal"]
    if pick.get("mushroom"):
        args += ["--mushroom", pick["mushroom"]["color"]]
    if pick.get("apple"):
        args += ["--apple", pick["apple"]]
    if pick.get("want"):                        # 集章活動指定的豬:只留這幾種
        args += ["--want", ",".join(str(n) for n in pick["want"])]
    try:
        code, o = run_py(c, args, timeout=HD.MAX_MIN * 60 + 300)
    except subprocess.TimeoutExpired:
        pick["rc"] = "2"
        did.append("狩獵失敗:逾時")
        try:
            run_py(c, ["routine.py", "--ensure-pen"], timeout=180)
        except Exception:               # noqa: BLE001
            need.append("狩獵逾時後回不到豬豬小屋")
        return False, 0, False
    res = re.findall(r"^RESULT=(\d+) (.*)$", o, re.M)
    pick["rc"], pick["said"] = res[-1] if res else ("2", "")     # 實測佇列用:0 完成 / 2 出錯 → 移出佇列
    if res:
        rc, text = res[-1]
        print("  結果:" + ("" if rc == "0" else f"(代碼 {rc})"))
        for part in text.split(";"):
            print("    " + part)
    else:
        print(f"  結果:代碼 {code}(沒有 RESULT)")
    spent = sum(int(x) for x in re.findall(r"^BOUGHT=(\d+)pt", o, re.M))
    if "PEN=LOST" in o:
        need.append("狩獵後回不到豬豬小屋")
        return False, spent, False
    if not res:
        did.append(f"狩獵失敗:hunt_auto 代碼 {code}")
        return False, spent, False
    if res[-1][0] == "4" and pick["btn"] == "SPECIAL":
        HD.uncount_run(acc, pick["btn"])  # 2026-12-22:沒真的用券 → 不佔當天 2 次;券數已記成 0,重排後會改選別的
        return False, spent, True
    if res[-1][0] != "0":
        return False, spent, False         # 1 被占用 / 2 出錯 / 3 小屋滿 / 4 沒普通券 → 這次巡場不再狩獵
    return "留 " in res[-1][1], spent, True


def auto_steps(money, c, out, st, pen_n, did, need, have=frozenset(), auto=False, fed=None, fresh=0):
    """2026-12-09 晚上起不用 AI 的固定決定:進貨、木屑地板、小屋擴張(任務 2026-12-14 起改由 weekly_missions.py)。
    做了的事加進 did、需要AI 加進 need、進貨後順便餵的加進 fed(2026-12-28 以前沒記進歷史),回傳 (新點數, 進貨後的頭數)。
    fresh = 還沒吃第一餐的新豬數(配種生的自己進了小屋);狩獵抓到的在這裡加上去。規則同 blue_full.md / money_full.md。"""
    pt = last_pt(out)
    if pt is None:
        need.append("點數讀不出,這次沒自動進貨/買設備")
        return None, pen_n
    eq = st.get("equipment") or {}
    cap = int(eq.get("小屋上限") or 0)
    account = "money" if money else "blue"
    plan = strategy.get(account)             # 2026-12-11:進貨等級 / 保留點數改由 strategy.json 決定
    reserve = plan["reserve_pt"]
    # 2026-12-10:賺錢號 margin 1500 讓 11425pt 買不了擴張②(10000)→ 改 0;挑食飼料錢兩邊都扣
    margin = 0 if money else 1000
    free = lambda: pt - picky_cost(out) - reserve

    # 空調機(2026-12-11):壞了就重買,排在進貨前面,免得錢先被花掉。正常時 equip.py 只看小屋、不開商店
    code, o = run_py(c, ["equip.py"] + (["money"] if money else [])
                     + ["--item", "空調機", "--keep", str(reserve + picky_cost(out))], timeout=300)
    m = re.search(r"^買了 (.+?)(\(\d+pt).*?→ (\d+)\)", o, re.M)
    if m:
        did.append(f"買 {m.group(1)}{m.group(2)})(原本的壞了)")
        pt = int(m.group(3))
    notes = re.findall(r"^需要AI:(.*)$", o, re.M)
    wait = re.findall(r"^空調機待買:(.*)$", o, re.M)
    if code != 0 and not notes:
        notes = ["空調機檢查失敗(equip.py --item 空調機)"]
    since = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 12 * 3600))
    if (notes or wait) and (st.get("aircon_notice") or "") < since:    # 同一件事 12 小時只提一次
        st["aircon_notice"] = time.strftime("%Y-%m-%d %H:%M")
        need += notes
        did += wait

    # 進貨:最高等級看 strategy.json;點數不夠那一級就往下一級(A→B→C),C 也不夠才不進貨(使用者 2026-12-11)
    top = strategy.GRADE_PRICE[plan["buy_grade"]]

    def buy(grade, n):
        """buy.py 買 n 頭 grade 級。回傳買到幾頭(同時更新 pt / pen_n / out / did / need)。"""
        nonlocal pt, pen_n, out, fresh
        price = strategy.GRADE_PRICE[grade]
        code, o = run_py(c, ["buy.py"] + (["money"] if money else []) + ["--grade", grade, "--n", str(n)])
        need.extend(re.findall(r"^需要AI:(.*)$", o, re.M))
        if fed is not None:
            fed.extend(re.findall(r"^餵 (.+)$", o, re.M))
        full = re.search(r"^小屋已滿:.*$", o, re.M)      # 2026-12-22:頭數讀錯而已,不叫醒 AI,這輪不再進貨
        k = len(re.findall(r"^進貨 .* OK", o, re.M))
        if k:
            did.append(f"進貨 {grade}級 ×{k}(-{price * k}pt)")
            pen_n += k
            fresh = 0                       # buy.py 買完會餵所有餓的豬
            before, after = pen_pigs(out), pen_pigs(o)
            names = [after[no] for no in sorted(set(after) - set(before))][-k:]
            record(account, "buy", names + [None] * (k - len(names)), have, grade=grade)
        if full:
            print(full.group(0))
            pen_n = cap
        pt = last_pt(o) if last_pt(o) is not None else pt - price * k
        if "現況:" in o:
            out = o                         # 含新豬的現況(挑食飼料錢要算進去)
        if USER_RE.search(o):
            st["user_here"] = True          # 等快餓的豬時使用者來了 → 後面不再碰畫面
        return k

    slots = lambda: 0 if hold else max(0, cap - pen_n) if cap and pen_n is not None else 0
    t0, hunted, hunt_kept, can_hunt, ev_ok, later = time.strftime("%Y-%m-%d %H:%M"), [], set(), True, True, []      # ev_ok:活動場這輪沒出過錯;later:要叫醒 AI、但不擋這輪進貨的事
    plan_ok, stamp_n = auto, 0                  # 這輪還可以為當期活動進貨、已經為集章活動打了幾場狩獵(event_first_slot)
    # 2026-12-22:在養的品種看這一輪的現況(買到新豬會更新),不用狀態檔裡早就離開的豬
    # 2026-12-26:現況不含這一輪狩獵剛留下的豬 → 另外加(hunt_kept),同一輪第二次狩獵才不會再瞄同一種
    owned = lambda: {int(x) for x in re.findall(r"^  no\d+ \S+ .+?★\d p(\d+) ", out, re.M)} | hunt_kept
    hold = None                                 # 期間限定狩獵場快開了 → 空位先留著(hunt_daily.limited_hold)
    if auto and slots() > 0:
        try:
            import hunt_daily
            n, hold = slots(), hunt_daily.limited_hold(account)
            if hold:
                did.append(f"空 {n} 格先留著,等 {hold:%m-%d %H:%M} 開的期間限定狩獵場")
        except Exception as e:                  # noqa: BLE001
            print(f"期間限定狩獵場判斷失敗,照常進貨:{str(e)[:60]}")

    def event_pick():
        """現在該打的活動狩獵(BLUE 平常一天 2 張;期間限定狩獵場開著的兩天,兩個帳號都打);沒有 → None。"""
        nonlocal ev_ok
        try:
            return hunt_daily.event_option(account, hunted, owned()) if can_hunt and ev_ok else None
        except Exception as e:                  # noqa: BLE001
            print(f"活動狩獵判斷失敗,略過:{str(e)[:60]}")
            ev_ok = False

    def event_hunt(ev):
        """打一場活動狩獵、記成敗。沒留下豬 → 那一格照平常補。"""
        nonlocal pen_n, fresh, can_hunt, ev_ok
        lim = ev["limited"]
        print("\n".join(hunt_plan_lines(ev)))
        hunted.append(ev["btn"])
        kept, _, can_hunt = run_hunt(c, ev, did, need)
        if lim and "地圖上找不到" in ev.get("said", "") and not any("回不到" in x for x in need):
            import game_guard
            if r := game_guard.refresh(money, lim[0]):      # 遊戲是開場前打開的 → 重開,再找一次
                print(f"期間限定狩獵場不在地圖上 → 重開遊戲再找:{r[1]}")
                if r[0]:
                    kept, _, can_hunt = run_hunt(c, ev, did, need)
                else:                           # 遊戲沒回來 → 不是場地的問題,不算進失敗次數
                    ev["rc"] = ""
                    need.append(f"期間限定狩獵場不在地圖上,重開遊戲後回不到豬豬小屋:{r[1]}")
        if ev.get("rc") in ("0", "2"):
            fails = hunt_daily.event_result(account, ev["rc"] == "0", bool(lim))
            if lim and fails == 1:
                later.append(f"期間限定狩獵場進不去或中途出錯,只開到 {lim[1]:%m-%d %H:%M}(照 rules_full.md「期間限定狩獵場」做)")
            elif fails == (hunt_daily.LIMITED_STOP if lim else hunt_daily.EVENT_STOP):
                did.append(f"{ev['field']}連續失敗 {fails} 次,先停用")
        can_hunt = can_hunt or ev.get("rc") in ("2", "4")      # 活動場出問題不影響平常的狩獵
        ev_ok = ev.get("rc") == "0"
        if kept:
            pen_n, fresh = pen_n + 1, fresh + 1
            hunt_kept.update(event_kept() if lim and slots() > 0 else ())

    def event_kept():
        """這一輪狩獵剛留下的豬是什麼品種(下一場別再抓同一種);讀不到 → 空的。"""
        try:
            import hunt_daily
            return hunt_daily.kept_since(account, t0)
        except Exception as e:                  # noqa: BLE001
            print(f"讀剛留下的豬品種失敗:{str(e)[:60]}")
            return ()

    def event_first_slot():
        """當期活動還沒拿滿最高獎 → 空位先買最快能變成進度的那一級(event_plan.py,兩帳號;使用者 2027-01-01:「優先完成當期活動」)。
        集章活動還差指定的豬 → 先去狩獵場抓(event_stamps.py,一輪最多 PER_RUN 場)。
        回傳 None = 不用(沒有活動、已經夠了、這輪買不成過),True = 買到了 / 打完一場狩獵,False = 買到一半失敗、狩獵後回不到小屋(這輪別再進貨)。"""
        nonlocal plan_ok, stamp_n, pt, pen_n, fresh
        o = b = None
        try:
            import event_plan, event_stamps
            have = owned() | event_stamps.coming(out)
            o = event_stamps.option(account, free(), have) if plan_ok and can_hunt and stamp_n < event_stamps.PER_RUN else None
            b = (event_plan.buy(account, [x[4] for x in pen_now(out)], free()) or event_stamps.buy(account, have, free())) if plan_ok and not o else None
        except Exception as e:                  # noqa: BLE001  活動判斷壞了 → 照平常進貨
            print(f"活動進貨判斷失敗,照平常進貨:{str(e)[:80]}")
        if o:
            print("\n".join(hunt_plan_lines(o)))
            stamp_n += 1
            hunted.append(o["btn"])             # 平常的狩獵一輪最多幾次,連這幾場一起算
            kept, spent, _ = run_hunt(c, o, did, need)
            event_stamps.hunted(account, o)
            if o.get("rc") != "0":
                stamp_n = event_stamps.PER_RUN  # 進不去、沒券、出錯 → 這輪不再試;空位照樣買,平常的狩獵不受影響
            if spent:
                pt -= spent
                did.append(f"買 NORMAL 狩獵券(-{spent}pt)")
            if kept:
                pen_n, fresh = pen_n + 1, fresh + 1
                hunt_kept.update(event_kept() if slots() > 0 else ())
            return not any("回不到" in x for x in need)
        plan_ok = False                         # 一輪問一次就好:一次買到夠
        if not b:
            return None
        grade, most, why = b
        n = min(slots(), most, max(0, free() // strategy.GRADE_PRICE[grade]))
        did.append(why)
        return buy(grade, n) == n

    def buy_mission():
        """BLUE 週任務「從養殖中心進貨 N 隻」(2026-12-29):平常空位都拿去狩獵,有這個任務時每天先用幾格進貨。回傳有沒有買到。"""
        try:
            if not weekly_goal.due("blue", "buy"):
                return False
            best = stock_plan.best_buy(stock_plan.rank("blue", free(), ["x"] * 99, owned())[0])
        except Exception as e:                  # noqa: BLE001
            print(f"週任務進貨判斷失敗,略過:{str(e)[:60]}")
            return False
        if best:
            print(f"週任務進貨 → 這一格買 {best['grade']}級")
        return bool(best) and buy(best["grade"], 1) == 1

    def hunt_mission():
        """賺錢號週任務「從小豬狩獵中獲取 N 隻」(2026-12-29):平常不狩獵,有這個任務時照天數每天幾次,一輪一次。"""
        nonlocal pt, pen_n, fresh
        try:
            o = hunt_daily.mission_option("money", free(), owned()) if weekly_goal.due("money", "hunt") else None
        except Exception as e:                  # noqa: BLE001
            print(f"週任務狩獵判斷失敗,略過:{str(e)[:60]}")
            return
        if o:
            print("\n".join(hunt_plan_lines(o)))
            kept, spent, _ = run_hunt(c, o, did, need)
            if spent:
                pt -= spent
                did.append(f"買 NORMAL 狩獵券(-{spent}pt)")
            if kept:
                pen_n, fresh = pen_n + 1, fresh + 1

    legacy = not (auto and not money)
    if not legacy:
        # 2026-12-16 使用者:狩獵和 A/B/C 進貨同一層,每一格依「每欄位每天拿到未收集圖鑑的機率」排(stock_plan.rank,12-22 改)。
        # 第一名是進貨 → 那一級把空位買完;第一名是狩獵 → hunt_auto,沒留下豬就用排名最高的進貨等級補那一格。
        # buy_grade 不再當上限(reserve_pt 照用,在 free() 裡)。
        import stock_plan
        try:                                    # 2026-12-22:補狩獵留下但當時讀不到品種的紀錄(hunt_state kept)
            import hunt_daily
            for t, no, nm in hunt_daily.backfill("blue"):
                print(f"補讀狩獵品種:{t} 留下的是 no{no} {nm}")
        except Exception as e:                  # noqa: BLE001
            print(f"補讀狩獵品種失敗:{str(e)[:60]}")
        first = True
        while slots() > 0 and not st.get("user_here"):
            # 2026-12-22 使用者:用活動狩獵券(平常每天最多 2 張,一輪 1 張)。沒留下豬 → 下一圈照平常的排序補那一格
            # 2026-12-29:期間限定狩獵場只開兩天 → 那兩天排第一,連週任務的進貨都等它
            # 2027-01-01:再來是當期活動要的進貨;活動還沒做完時,平常的狩獵(含活動券)都等它
            ev = event_pick()
            if not (ev and ev["limited"]):
                if (got := event_first_slot()) is not None:
                    if got:
                        continue
                    break
                if buy_mission():
                    continue
            if ev:
                event_hunt(ev)
                if any("回不到" in x for x in need):
                    break
                continue
            try:
                opts, _ = stock_plan.rank("blue", free(), hunted if can_hunt else ["x"] * 99, owned())
            except Exception as e:          # noqa: BLE001
                did.append(f"進貨排序失敗,改照 strategy {plan['buy_grade']} 級:{str(e)[:60]}")
                legacy = True
                break
            if first:
                print("\n".join(stock_order_lines(opts)))
                first = False
            tp = test_pick(free(), hunted, owned()) if can_hunt else None
            if not opts and not tp:
                break
            top_opt = tp or opts[0]
            if top_opt["kind"] == "buy":
                g = top_opt["grade"]
                n = min(slots(), max(0, free() // top_opt["price"]))
                if n <= 0 or buy(g, n) < n:
                    break                       # 買到一半失敗 → 這次不再進貨
                continue
            print("\n".join(hunt_plan_lines(top_opt)))
            hunted.append(top_opt["btn"])
            kept, spent, can_hunt = run_hunt(c, top_opt, did, need)
            if top_opt.get("test") and top_opt.get("rc") in ("0", "2"):
                test_done(top_opt, failed=top_opt["rc"] == "2")   # 完成移除;出錯 2 次才移除;小屋滿/沒券/被占用 → 留著
            if spent:
                pt -= spent                     # 用 pt 買了普通券
                did.append(f"買 {top_opt['btn']} 狩獵券(-{spent}pt)")
            if kept:
                pen_n, fresh = pen_n + 1, fresh + 1
                try:
                    hunt_kept.update(hunt_daily.kept_since("blue", t0) if slots() > 0 else ())
                except Exception as e:          # noqa: BLE001
                    print(f"讀剛留下的豬品種失敗:{str(e)[:60]}")
                continue
            if can_hunt and top_opt.get("rc") == "4":
                print("  稀有券其實用完了 → 這一格重新排序")     # hunted 已 +1,最多 PER_RUN 次,不會無限重來
                continue
            try:
                fb = stock_plan.best_buy(stock_plan.rank("blue", free(), ["x"] * 99, owned())[0])
            except Exception as e:              # noqa: BLE001
                did.append(f"進貨排序失敗:{str(e)[:60]}")
                legacy = True
                break
            if not fb:
                print("狩獵沒留下豬,也沒有買得起的進貨等級")
                break
            print(f"狩獵沒留下豬 → 改買 {fb['grade']}級 1 頭")
            if buy(fb["grade"], 1) < 1:
                break
    if legacy:                                  # 賺錢號 / 非 --auto / 排序失敗:舊規則(strategy buy_grade 為上限,A→B→C)
        if money and auto:
            # 2026-12-29 使用者:期間限定狩獵場開著的兩天,賺錢號也先用活動券收活動圖鑑;平常 event_pick 不會給賺錢號
            while slots() > 0 and not st.get("user_here") and (ev := event_pick()):      # 打輸(進不去、回不到小屋)的那輪 event_pick 不再給
                event_hunt(ev)
            if slots() > 0 and not any("回不到" in x for x in need):
                hunt_mission()
        ok = None                               # 當期活動要的先抓、先買,剩下的空位照平常
        while slots() > 0 and not st.get("user_here") and not any("回不到" in x for x in need) and (ok := event_first_slot()):
            pass
        for grade, price in sorted(strategy.GRADE_PRICE.items(), key=lambda x: -x[1]) if ok is not False and not st.get("user_here") else ():
            n = min(slots(), max(0, free() // price)) if price <= top and not any("回不到" in x for x in need) else 0
            if n <= 0:
                continue
            if buy(grade, n) < n or st.get("user_here"):
                break                           # 買到一半失敗 → 不再換等級按
    need += later

    # 2026-12-29:狩獵抓到的、配種生的新豬當輪就吃第一餐(用點數買的 buy.py 已經餵了);以前要等 48 分鐘後的下一輪
    if fresh and not st.get("user_here") and not any("回不到" in x for x in need):
        try:
            _, o = run_py(c, ["routine.py", "--no-ship", "--stay", "0.1"])      # 0.1:只等 3 分鐘內會餓的,6 分鐘後不再開始餵
        except subprocess.TimeoutExpired:       # 不叫醒 AI:下一輪本來就會餵
            print("新豬第一餐沒餵完(逾時),下一輪再餵")
            _, o = run_py(c, ["routine.py", "--ensure-pen"], timeout=180)
        need.extend(re.findall(r"^需要AI:(.*)$", o, re.M))
        if fed is not None:
            fed.extend(re.findall(r"^餵 (.+)$", o, re.M))
        pt = last_pt(o) if last_pt(o) is not None else pt
        out = o if "現況:" in o else out
        if USER_RE.search(o):
            st["user_here"] = True
    if st.get("user_here"):
        return pt, pen_n

    # 設備:一次最多一樣
    wood = eq.get("木屑地板到期")
    item = None
    if (not wood or wood < time.strftime("%Y-%m-%d %H:%M")) and free() >= 5000 + margin:
        item = "木屑地板"
    elif cap in EXP_PRICE and pen_n is not None and pen_n >= cap and free() >= EXP_PRICE[cap] + margin:
        item = "擴張"
    elif (not money and load("plaza_state.json", {}).get("count", 0) >= load("breed_keep.json", {}).get("plaza_cap", 4)
          and int(eq.get("廣場上限") or 4) in (4,) and free() >= 10000 + margin):
        item = "廣場擴張"          # 2026-12-12:BLUE 留種母豬把廣場放滿(4/4)才買擴張②(10000pt → 上限 6)
    elif cap >= EXP_MAX and not eq.get("放牧場") and free() >= 10000 + margin:
        need.append("點數夠買 放牧場(10000)了(自動只買木屑地板/擴張)")
    if item:
        code, o = run_py(c, ["equip.py"] + (["money"] if money else []) + ["--item", item])
        need += re.findall(r"^需要AI:(.*)$", o, re.M)
        m = re.search(r"^買了 (.+?)(\(\d+pt).*?→ (\d+)\)", o, re.M)
        if m:
            did.append(f"買 {m.group(1)}{m.group(2)})")
            pt = int(m.group(3))
        elif "仍有效" in o and item == "木屑地板" and wood and wood < time.strftime("%Y-%m-%d %H:%M"):
            need.append("木屑地板遊戲裡仍有效,但狀態檔的到期日已過 → 看設備頁剩幾天,改 equipment.木屑地板到期")

    # 任務:2026-12-14 起不在巡場處理 → weekly_missions.py(每週一 08:00 更新、每天 21:00 領獎,工作排程器)
    return pt, pen_n


def buy_sow_floor(c, money, st, pt, did, more_ai):
    """回傳買完的點數(沒買就原樣)。買完至少留 SOW_KEEP。"""
    pigs = load("codex_breed_state_money.json" if money else "codex_breed_state.json", {}).get("pigs", [])
    if not money:
        pigs = pigs + load("breed_state.json", {}).get("pigs", [])
    until = (load(c["state"], {}).get("equipment") or {}).get("母豬用地板到期") or ""
    if (not any(p.get("paired") and p.get("sex") == "♀" and not p.get("born") and not p.get("user") and not p.get("mission")
                for p in pigs)                    # 使用者自己配的、只為週任務配的不花 5000pt
            or until > time.strftime("%Y-%m-%d %H:%M") or pt is None or pt < 5000 + SOW_KEEP
            or any("回不到" in x for x in more_ai)):
        return pt
    _, o = run_py(c, ["equip.py"] + (["money"] if money else []) + ["--item", "母豬用地板"])
    print(o.strip())
    more_ai += re.findall(r"^需要AI:(.*)$", o, re.M)
    m = re.search(r"^買了 (.+?)(\(\d+pt).*?→ (\d+)\)", o, re.M)
    if not m:
        return pt
    did.append(f"買 {m.group(1)}{m.group(2)})")
    return int(m.group(3))


def lock_owner(c):
    """lock 的內容(誰在用遊戲);沒有 lock 或已超過 30 分鐘(殘留)→ None。"""
    try:
        if time.time() - os.path.getmtime(c["lock"]) >= 1800:
            return None
        return open(c["lock"], encoding="utf-8").read().strip()
    except OSError:
        return None


def unlock(c):
    """2026-12-15:只刪自己(AI 巡場)的 lock。週任務、場主資訊、圖鑑掃描、掃除機檢查的 lock 不刪,
    以前 STOP 後 AI 直接刪 busy.lock,曾和 21:00 週任務搶畫面。"""
    who = lock_owner(c)
    if who is None or who == c["lock_text"]:     # 「…(自動)」是自動巡場的,它自己會刪
        if os.path.exists(c["lock"]):
            os.remove(c["lock"])
        return "lock 已刪"
    return f"lock 是「{who}」的,沒有刪(它結束時自己會刪)"


def event_look(money, c):
    """點一次活動看板(event_board.py:報名、領獎、讀預告)→ (「自動:」的行, 「需要AI:」的行)。
    看板的視窗關不掉 → 重開遊戲回小屋;試兩次沒成 → 重開遊戲(讓它重新讀活動資料)再試一次,還是不行才叫醒 AI。"""
    import datetime, event_board, game_guard

    def once():
        _, o = run_py(c, ["event_board.py"] + (["money"] if money else []) + ["--in-lock"], timeout=300)
        print(o.strip())
        return re.findall(r"^自動:(.*)$", o, re.M), re.findall(r"^需要AI:(.*)$", o, re.M)
    did, need = once()
    shut = [x for x in need if "回不到" in x]
    since = datetime.datetime.now() if shut else event_board.stuck(event_board.load().get("money" if money else "blue", {}))
    if since and (r := game_guard.refresh(money, since)):
        print(f"{'看板的視窗關不掉' if shut else '看板試兩次沒成'} → 重開遊戲:{r[1]}")
        if not r[0]:
            need.append(f"活動看板沒弄好,重開遊戲後回不到豬豬小屋:{r[1]}")
        elif shut:
            need = [x for x in need if x not in shut]      # 已經回到小屋;這一場下一輪再試
        else:
            a, b = once()
            did, need = did + a, need + b
    return did, need


def event_first(money, c):
    """出貨之前(2027-01-01,使用者:「將之後每次活動加入自動化流程內」):活動日期半天讀一次;活動開始了還沒報名 → 先報名,報名前出的貨不算。
    快開始的(賺錢號 11:58 那輪)等它開。有問題只印出來,照常巡場。"""
    did, need = [], []
    try:
        import event_dates
        did += event_dates.refresh()
    except Exception as e:                  # noqa: BLE001
        print(f"活動日期沒讀到,用記過的:{str(e)[:80]}")
    try:
        import event_board
        if left := event_board.opening():
            print(f"活動再 {left:.0f} 秒開始 → 等它開、報名了再出貨")
            time.sleep(left)
        if event_board.urgent(event_board.load().get("money" if money else "blue", {})):
            a, b = event_look(money, c)
            did, need = did + a, need + b
    except Exception as e:                  # noqa: BLE001
        print(f"活動報名失敗,先照常巡場:{str(e)[:80]}")
    return did, need


def start(money, auto=False):
    c = cfg(money)
    os.chdir(HERE)
    for _ in range(60):                    # 自動巡場 / 週任務等(自動)程式還在跑 → 等它結束(最多 10 分鐘)
        who = lock_owner(c)
        busy = bool(who) and "(自動)" in who
        if not busy or auto:
            break
        time.sleep(10)
    if busy and not auto:                  # 2026-12-15:等了 10 分鐘還沒放 → 不搶,這次當 BUSY
        return dict(mode="BUSY", who=who)
    if not auto:                           # 自動巡場的 lock 在 main_auto 拿好了
        open(c["lock"], "w", encoding="utf-8").write(c["lock_text"])
    account = "money" if money else "blue"
    if c["dev"]:                            # game_guard 在這個程序裡直接連模擬器(clean.py 匯入時看 MUMU_DEV)→ 要先設成這個帳號的
        os.environ["MUMU_DEV"] = c["dev"]
    else:
        os.environ.pop("MUMU_DEV", None)
    import game_guard                       # 2026-12-22:遊戲連開約 75 小時會當掉 → 太久先重開、當掉自動開回小屋(game_guard.json auto)
    g = game_guard.ensure(money)
    for x in g["msgs"]:
        print("遊戲:" + x)
    if g.get("wait"):                       # 2026-12-29:遊戲強制更新 → 更新前每輪只留一行,不碰畫面、不叫醒 AI
        return dict(mode="WAIT", time=time.strftime("%m/%d %H:%M"), shipped=[], fed=[], need_ai=[],
                    log=f"{time.strftime('%Y-%m-%d %H:%M')} " + ("(自動)" if auto else "") + g["wait"] + ",這輪沒巡")
    if g["fail"]:
        return dict(mode="STOP", time=time.strftime("%m/%d %H:%M"), shipped=[], fed=[], need_ai=[g["fail"]],
                    log=f"{time.strftime('%Y-%m-%d %H:%M')} " + ("(自動)" if auto else "") + g["fail"])
    ev_did, ev_need = event_first(money, c)
    had = strategy.owned(account)           # 要在 routine 之前取,出貨後就算「已收集」了
    code, out, err = run_routine(c, stay_min() if auto else 0)
    print(out.strip())
    shipped = re.findall(SHIP_RE, out, re.M)
    sold = [s[0] for s in shipped]
    income = sum(int(s[2] or 0) for s in shipped)
    gain = f"出貨收入 +{income};" if income else ""      # 不加 pt 字尾,免得被當成持有點數
    for name, _, got in shipped:            # routine 中途失敗,已經出掉的也要記
        record(account, "ship", [name], had, income=int(got) if got else None)
    if m := re.search(r"^看板 (.+)$", out, re.M):       # 2027-01-01:活動看板的官方進度(要在上面的出貨寫進紀錄之後)
        try:
            import event_plan
            event_plan.note(account, m[1])
        except Exception as e:              # noqa: BLE001  記不進去就照自己的出貨紀錄算
            print(f"活動進度沒記成:{str(e)[:80]}")
    now = time.strftime("%m/%d %H:%M")
    if code != 0:
        if err.strip():
            print("routine 錯誤:" + err.strip().splitlines()[-1])
        print(f"routine 結束代碼 {code} → 看 captures\\{c['shot']},處理後跑 hourly.py{' money' if money else ''} --unlock 再重跑 hourly.py")
        st = load(c["state"], {})
        apply_shipped(money, st, shipped)
        st["pt_unsure"] = True              # 失敗那輪花了多少不知道,下次不對帳
        dump_state(c["state"], st)
        fed = re.findall(r"^餵 (.+)$", out, re.M)      # 中斷前已經餵到的也要記(2026-12-29;以前漏記,餵食準時率會算錯)
        log = (f"{time.strftime('%Y-%m-%d %H:%M')} " + ("(自動)" if auto else "")
               + "".join(x + ";" for x in ev_did) + ("出貨 " + "、".join(sold) + ";" if sold else "") + gain + ("餵 " + "、".join(fed) + ";" if fed else "") + f"routine 失敗(代碼 {code})")
        return dict(mode="STOP", time=now, shipped=shipped, fed=fed, need_ai=[f"routine 失敗(代碼 {code})"] + ev_need, log=log)
    slow = "掃記憶體退回慢的讀法" in out
    user = bool(USER_RE.search(out))       # 2026-12-28:等豬時使用者切到別頁 → 後面要碰畫面的都留到下一輪
    import cleaner_status
    cs, cwarn = cleaner_status.status(money, restart=True, clear_stuck=True)   # routine 成功 = 畫面是乾淨小屋
    print(cs)

    st = load(c["state"], {})
    status = re.findall(r"^  no(\d+) \S+ (.+?)★(\d) p(\d+) ", out, re.M)      # 名字可能有空格:活動豬(沒資料 #1222)
    pen_n = int(m.group(1)) if (m := re.search(r"小屋 (\d+) 頭", out)) else None
    joined = 0                             # 小屋那一步結束後才自己進來的小豬(配種生的);現況裡有的都已經餵過
    if pen_n is not None:
        moved = len(re.findall(r"^留種:.+? 放進豬豬廣場", out, re.M))   # 放進廣場的豬也離開小屋了
        left = len(shipped) + moved
        pen_n = max(0, pen_n - left)           # 開頭那行是出貨/放廣場前的頭數,要扣掉,否則算不出空位
        if m := re.search(r"^放牧場 (\d+) 頭", out, re.M):
            pen_n += int(m.group(1))           # 放牧中的豬仍占小屋名額
        # 2026-12-12:出貨後配種的小豬會自動進小屋 → 重新數實際頭數,有缺才進貨
        # 2026-12-22:記憶體偶爾少數(7 頭讀成 0 或 6)→ 只要覺得有空位,進貨前都先看畫面上的「飼養頭數 N/M」
        cap = int((st.get("equipment") or {}).get("小屋上限") or 0)
        if (left or pen_n < cap) and not user:
            try:
                code2, o2 = run_py(c, ["pen_count.py"] + ([] if left else ["0"]), timeout=300)
                if m2 := re.search(r"^飼養頭數 (\d+)/\d+", o2, re.M):
                    if int(m2.group(1)) != pen_n:
                        print(f"出貨後實際小屋 {m2.group(1)} 頭(畫面上的飼養頭數;原本算成 {pen_n})")
                    joined = max(0, int(m2.group(1)) - max(pen_n, len(status)))
                    pen_n = int(m2.group(1))
                elif m2 := re.search(r"^小屋 (\d+) 頭", o2, re.M):
                    rm = re.search(r"^放牧場 (\d+) 頭", o2, re.M) or re.search(r"^放牧場 (\d+) 頭", out, re.M)
                    pen_n = int(m2.group(1)) + (int(rm.group(1)) if rm else 0)
                    print(f"出貨後實際小屋 {pen_n} 頭(含放牧)")
                else:
                    print("出貨後頭數讀不出,沿用推算值:" + o2.strip()[-80:])
            except Exception as e:             # noqa: BLE001
                print(f"出貨後重數頭數失敗,沿用推算值:{e}")
    need_ai =re.findall(r"^需要AI:(.*)$", out, re.M)
    fed = re.findall(r"^餵 (.+)$", out, re.M)

    gap = unexplained_spend(st, out, shipped)
    if gap:
        print(f"點數少了 {gap}(紀錄裡沒有對應支出;多半是使用者拍賣,不查不警告)")
    apply_shipped(money, st, shipped)
    if not money:                          # BLUE:記每頭豬(新豬補上 name/no/bType)
        known = {p.get("no") for p in st.get("pigs", [])}
        btype = {int(no): int(bt) for no, _, _, bt in status}
        if status:
            st["pen_nos"] = sorted(btype)      # 2026-12-22:現在真的在小屋/放牧場的(pigs 會留著舊的,見 hunt_daily.owned_now)
            st["pen_herd"] = [[q[3], q[1]] for q in pen_now(out)]      # 手上有哪些公母(配種目標還缺哪一半,codex_watch.herd)
        for p in st.get("pigs", []):
            if p.get("bType") is None and p.get("no") in btype:
                p["bType"] = btype[p["no"]]
        for no, name, star, bt in status:
            if int(no) not in known:
                st.setdefault("pigs", []).append({"name": name, "no": int(no), "bType": int(bt), "where": "小屋",
                                                  "adopted": False, "food": None, "fed_by_food": None,
                                                  "parent_for": None, "note": f"{time.strftime('%m-%d %H:%M')} hourly.py 補記 ★{star}"})
    try:                                   # 只是紀錄,出錯不能影響後面的進貨
        left_nos = {int(x) for x in re.findall(r"^留種:.+? no(\d+) .*放進豬豬廣場", out, re.M)} | {
            int(s[1]) for s in shipped if s[1].isdigit()}
        for no, name in track_gone(account, st, {int(no): name for no, name, _, _ in status}, left_nos, had):
            print(f"離開(不是巡場出貨):{name} no{no}")
        if n := archive_pigs(st):
            print(f"已離開的豬資料搬到 {GONE_FILE}:{n} 頭")
    except Exception as e:                  # noqa: BLE001
        print(f"離開紀錄沒寫成(不影響巡場):{e}")
    # 2026-12-09 晚上:進貨 / 木屑地板 / 小屋擴張 都由腳本決定(auto_steps),不再是 AI 的到期步驟
    did, more_ai, pt = ([g["done"]] if g["done"] else []) + ev_did, [x for x in ev_need if "回不到" not in x], None      # routine 做完 = 已經在小屋
    try:
        if user:
            st["pt_unsure"] = True          # 點數沒讀,下一輪不對帳
        else:
            pt, pen_n = auto_steps(money, c, out, st, pen_n, did, more_ai, had | set(sold), auto=auto, fed=fed, fresh=joined)     # 以前歷史寫的是進貨前的頭數
    except Exception as e:                  # noqa: BLE001  出貨和已買的東西照樣要記下來
        more_ai.append(f"自動進貨/設備中途出錯:{e}")
        st["pt_unsure"] = True
    user = st.pop("user_here", False) or user
    try:                                    # 2026-12-22:小屋的活動看板,每天看一次、領獎期間自動領(event_board.py)
        import event_board
        if not user and not any("回不到" in x for x in more_ai) and event_board.due(event_board.load().get(account, {})):
            a, b = event_look(money, c)
            did, more_ai = did + a, more_ai + b
        if not user:
            more_ai += event_board.remind(account)      # 骰子、寶箱活動:免費的要去看板用掉(程式沒看過那個畫面)
    except Exception as e:                  # noqa: BLE001  看板有問題不影響巡場
        print(f"活動看板失敗:{str(e)[:80]}")
    late = lambda: user or auto and time.time() - T0 > LATE_MIN * 60       # 兩支配種各自開始前都看一次(各最多 10 分鐘,工作排程器 40 分鐘強制結束)
    if late() and not user:
        print(f"這輪已經跑了 {(time.time() - T0) / 60:.0f} 分鐘,配種留到下一輪")
    try:                                    # 2026-12-22:廣場裡自動配種、配完的爸媽從廣場出貨(breed.py,只有 BLUE)
        if not late() and not money and load("breed_state.json", {}).get("pigs") and not any("回不到" in x for x in more_ai):
            code_, o = run_py(c, ["breed.py", "--in-lock", "--pen=" + json.dumps(pen_now(out), ensure_ascii=False)], timeout=600)
            print(o.strip())
            more_ai += crash_note(st, "breed.py", code_)
            more_ai += re.findall(r"^需要AI:(.*)$", o, re.M)
            did += re.findall(r"^(自動配種:.*(?:配對成功|沒配成|沒看過|沒成功|使用者|沒有對象|滿了|收集到|生產藥).*)$", o, re.M)
            extra = re.findall("^廣場" + SHIP_RE[1:], o, re.M)      # 廣場的豬不佔小屋格子 → 只記進出貨,不動 pen_n
            for name, _, got in extra:
                record(account, "ship", [name], had, income=int(got) if got else None)
            apply_shipped(money, st, extra)
            shipped, sold = shipped + extra, sold + [s[0] for s in extra]
            income = sum(int(s[2] or 0) for s in shipped)
            gain = f"出貨收入 +{income};" if income else ""
            if last_pt(o) is not None:
                pt = last_pt(o)
    except Exception as e:                  # noqa: BLE001  配種有問題不影響巡場
        print(f"自動配種失敗:{str(e)[:80]}")
        more_ai += crash_note(st, "breed.py", type(e).__name__)
    try:                                    # 2026-12-23:借公豬配新圖鑑(BLUE)/ 配滿 25 次(賺錢號)(codex_breed.py,兩帳號)
        if not late() and not any("回不到" in x for x in more_ai):
            code_, o = run_py(c, ["codex_breed.py"] + (["money"] if money else []) + ["--in-lock"], timeout=600)
            print(o.strip())
            more_ai += crash_note(st, "codex_breed.py", code_)
            more_ai += re.findall(r"^需要AI:(.*)$", o, re.M)
            did += re.findall(r"^(自動配種:.*(?:配對成功|生了小豬|沒成功|扣了|生產藥|接手).*)$", o, re.M)
            extra = re.findall("^廣場" + SHIP_RE[1:], o, re.M)
            for name, _, got in extra:
                record(account, "ship", [name], had, income=int(got) if got else None)
            apply_shipped(money, st, extra)
            shipped, sold = shipped + extra, sold + [s[0] for s in extra]
            income = sum(int(s[2] or 0) for s in shipped)
            gain = f"出貨收入 +{income};" if income else ""
            if last_pt(o) is not None:
                pt = last_pt(o)
    except Exception as e:                  # noqa: BLE001  配種有問題不影響巡場
        print(f"借公豬配種失敗:{str(e)[:80]}")
        more_ai += crash_note(st, "codex_breed.py", type(e).__name__)
        st["pt_unsure"] = True
    try:                                    # 2027-01-01:集章活動指定哪 9 種豬,開始前 6 天起從遊戲的活動表讀(event_stamps.py;只有賺錢號讀得到整張表)
        import event_stamps
        if money and not late() and not any("回不到" in x for x in more_ai) and event_stamps.due():
            _, o = run_py(c, ["event_stamps.py", "money", "--read"], timeout=120)
            print(o.strip())
            did += re.findall(r"^自動:(.*)$", o, re.M)
            more_ai += re.findall(r"^需要AI:(.*)$", o, re.M)
    except Exception as e:                  # noqa: BLE001  名單沒讀到不影響巡場
        print(f"集章名單沒讀到:{str(e)[:80]}")
    try:                                    # 2026-12-23(使用者要求):有母豬懷孕、母豬用地板到期 → 買(5000pt,一週,生產時間減半)
        pt = buy_sow_floor(c, money, st, pt, did, more_ai)
    except Exception as e:                  # noqa: BLE001  地板沒買到不影響巡場
        print(f"母豬用地板失敗:{str(e)[:80]}")
        st["pt_unsure"] = True
    lost = []
    if not money and not user:              # 2026-12-25 使用者同意:未收錄的豬不是巡場出貨就不見了 → 收尾後重掃圖鑑
        try:
            import codex_watch
            lost = codex_watch.check({int(no): (name.strip(), int(bt)) for no, name, _, bt in status})
        except Exception as e:              # noqa: BLE001  不影響巡場
            print(f"未收錄豬的檢查失敗:{str(e)[:80]}")
    for x in did:
        print("自動:" + x)
    need_ai += more_ai
    if pt is not None:
        st["pt"] = pt
    st2 = load(c["state"], {})               # equip.py 可能改了 equipment
    st["equipment"] = st2.get("equipment", st.get("equipment"))
    dump_state(c["state"], st)

    if cwarn:
        need_ai.append(cs)

    log = (f"{time.strftime('%Y-%m-%d %H:%M')} " + ("(自動)" if auto else "")
           + ("出貨 " + "、".join(sold) + ";" if sold else "") + gain
           + (f"點數少了 {gap}(紀錄裡沒有對應支出);" if gap else "")
           + ("餵 " + "、".join(fed) + ";" if fed else "")
           + ("".join(x + ";" for x in re.findall(r"^((?:放牧|拉回小屋|留著再餵|\S*延後) .+|新豬資料:.+)$", out, re.M)))
           + ("".join(x + ";" for x in did))
           + ("使用者在用遊戲,這輪提早收手;" if user else "")
           + f"小屋 {pen_n}" + (f";{pt}pt" if pt is not None else "")
           + (";需要AI:" + " / ".join(need_ai) if need_ai else ""))
    return dict(mode="FULL" if need_ai else "QUICK", time=now, shipped=shipped, fed=fed, did=did,
                need_ai=need_ai, log=log, pt=pt, wake=bool(need_ai), rescan=lost, user=user, slow=slow)


def entries(runs, pt_now):
    """報告條目:有事的每次一條,沒事的合成一條。最後一條(這次 AI 巡場)帶點數。"""
    out, quiet = [], []
    for i, r in enumerate(runs):
        last = i == len(runs) - 1
        tag = "巡場" if last else "自動巡場"
        span = f"<span>{pt_now} pt</span>" if last else ""
        lis = [f"<li>出貨 {s[0]}</li>" for s in r.get("shipped", [])]
        lis += [f"<li>{x}</li>" for x in r.get("did") or []]
        lis += [f'<li class="warn">{x[:120]}</li>' for x in r.get("need_ai", []) if not last]
        if lis:
            out.append(f'<article class="r"><h2>{r["time"]} {tag}{span}</h2><ul>{"".join(lis)}</ul></article>')
        elif last:
            q = "、".join(x["time"][-5:] for x in quiet)
            head = f"{r['time']} 本次無進出貨或特別事項" + (f"(自動 {q} 也無事)" if q else "")
            out.append(f'<article class="r quiet"><h2>{head}{span}</h2></article>')
            quiet = []
        else:
            quiet.append(r)
    if quiet:                              # 最後一次有事,之前的安靜自動巡場合成一條
        q = "、".join(x["time"][-5:] for x in quiet)
        out.insert(0, f'<article class="r quiet"><h2>{quiet[0]["time"][:5]} 自動巡場 {q} 無進出貨或特別事項</h2></article>')
    return "\n".join(reversed(out))       # 新的在上面


def main_start(money):
    c = cfg(money)
    os.chdir(HERE)
    try:                                   # 另一個 AI 巡場(桌面排程 / CLI 叫醒)正在跑 → 這次不做
        txt = open(c["lock"], encoding="utf-8").read()
        if "(自動)" not in txt and time.time() - os.path.getmtime(c["lock"]) < 30 * 60:
            print(f"另一個 AI 巡場進行中({txt.strip()},{time.strftime('%H:%M', time.localtime(os.path.getmtime(c['lock'])))} 開始)")
            print("MODE=BUSY")
            return
    except OSError:
        pass
    r = start(money)
    if r["mode"] == "BUSY":
        print(f"遊戲被「{r['who']}」占用超過 10 分鐘,這次不搶")
        print("MODE=BUSY")
        return
    if r["mode"] == "WAIT":                # 遊戲要更新才能進去:只有使用者能做,這裡沒事可做
        print(r["log"])
        print(unlock(c))
        print("MODE=WAIT")
        return
    if r["mode"] == "STOP":
        with open(c["hist"], "a", encoding="utf-8") as f:
            f.write(f"- {r['log']}\n")
        # 這行已經寫了;清掉上一次的 log,免得 --done 把舊的再寫一遍
        json.dump({"log": f"{time.strftime('%Y-%m-%d %H:%M')} STOP 後收尾"}, open(c["last"], "w", encoding="utf-8"),
                  ensure_ascii=False)
        print("MODE=STOP")
        return
    pend = load(c["pending"], [])
    if pend:
        print("自動巡場紀錄(上次 AI 巡場之後):")
        for p in pend:
            print("  " + p["log"])
    st = load(c["state"], {})
    import cv2, numpy as np
    img = cv2.imdecode(np.fromfile(os.path.join("captures", c["shot"]), np.uint8), cv2.IMREAD_COLOR)
    if img is not None:
        cv2.imencode(".png", cv2.resize(img[0:400, :], (450, 200), interpolation=cv2.INTER_AREA))[1].tofile(
            os.path.join("captures", c["top"]))
    json.dump({"log": r["log"]}, open(c["last"], "w", encoding="utf-8"), ensure_ascii=False)
    print(f"頂部截圖 captures\\{c['top']}(450x200,點數/任務標記;座標 ×2)")
    print(f"點數 {r.get('pt')}(腳本辨識)")
    print(f"報告頁 base_version={st.get('report_version')}(None → 先 get_artifact)")
    print("建議條目(新的在上,整段放在 <!--NEW--> 後" + (";把 {pt} 換成點數" if r.get("pt") is None else "") + "):")
    print(entries(pend + [r], r.get("pt") if r.get("pt") is not None else "{pt}"))
    try:                                   # CLI 叫醒的巡場寫不了報告頁,條目先存檔,這裡一起放
        wake = open(c["wake"], encoding="utf-8-sig").read().strip()
    except OSError:
        wake = ""
    if wake:
        print("(CLI 叫醒巡場的條目,接在上面那段後面一起放;舊的在下)")
        print("\n".join(reversed(wake.splitlines())))
    print("MODE=" + r["mode"])


def trim_log(path, keep):
    """自動巡場 log 只留最後 keep 則(一則從 "===== " 開頭那行起)。"""
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return
    runs = [x for x in re.split(r"(?m)^(?====== )", text) if x.startswith("===== ")]
    open(path, "w", encoding="utf-8").write("".join(runs[-keep:] if keep else []))


def note_run(money, mode, **kw):
    """每輪留一行(logs\\patrol_runs.jsonl):幾分鐘、結果、有沒有自己恢復。health.py 用它看有沒有少巡、跑太久。"""
    with open(os.path.join(HERE, "logs", "patrol_runs.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(t=time.strftime("%Y-%m-%d %H:%M", time.localtime(T0)), acc="money" if money else "blue",
                                min=round((time.time() - T0) / 60, 1), mode=mode, **kw), ensure_ascii=False) + "\n")


def book(c, r):
    """把一次巡場記進 pending(報告用)和歷史紀錄。"""
    pend = load(c["pending"], [])
    pend.append({k: r.get(k) for k in ("time", "shipped", "did", "need_ai", "log", "pt")})
    json.dump(pend[-24:], open(c["pending"], "w", encoding="utf-8"), ensure_ascii=False)
    with open(c["hist"], "a", encoding="utf-8") as f:
        f.write(f"- {r['log']}\n")


def heal(money, c, r):
    """叫醒 AI 之前先自己試(2026-12-28):12-25~12-28 叫醒 AI 12 次,11 次是視窗擋住畫面,AI 做的也只是關掉視窗、重跑一次。
    關得掉、回得到小屋 → 把那些原因從 r 拿掉,回傳 True;不是畫面問題或回不去 → False(照舊叫醒 AI)。"""
    need = r.get("need_ai") or []
    stuck = [x for x in need if re.search(HEAL_RE, x)]
    if not stuck:
        return False
    print("畫面卡住,先自己處理:" + " / ".join(stuck)[:200])
    import game_guard, soft_retry
    g = game_guard.ensure(money)           # 停在標題畫面、遊戲當掉 → 點回小屋
    for x in g["msgs"]:
        print("遊戲:" + x)
    code, o = run_py(c, ["routine.py", "--ensure-pen"], timeout=300)
    print(o.strip()[-300:])
    if g["fail"] or code != 0:
        print("自己處理不了 → 交給 AI")
        return False
    n = soft_retry.bump("screen")
    rest = [x for x in need if x not in stuck]
    if n >= HEAL_AI:
        rest.append(f"連續 {n} 輪畫面卡住(每次都自己恢復了,現在在小屋),請查原因:{stuck[0][:80]}(看 captures\\fail_*.png)")
    why = "、".join(x.split(" → ")[0] for x in stuck)[:80]
    r["log"] = r["log"].split(";需要AI:")[0] + f";畫面卡住,自己恢復({why})" + (";需要AI:" + " / ".join(rest) if rest else "")
    r.update(need_ai=rest, wake=bool(rest), healed=why)
    print("畫面已經回到小屋")
    return True


def main_auto(money):
    c = cfg(money)
    os.chdir(HERE)
    path = os.path.join(HERE, "logs", c["autolog"])
    trim_log(path, 4)                      # 加上這次 = 近 5 則
    sys.stdout = open(path, "a", encoding="utf-8", buffering=1)      # 逐行寫入:被強制結束(40 分鐘)時才查得到停在哪一步
    sys.stderr = sys.stdout
    print(f"===== {time.strftime('%Y-%m-%d %H:%M:%S')} 自動巡場")
    lock, text = os.path.join(HERE, c["lock"]), c["lock_text"] + "(自動)"
    who = gamelock.take(lock, text, wait=AUTO_WAIT)
    waited = round((time.time() - T0) / 60, 1)
    if who:
        print(f"lock 存在({who}),跳過")
        note_run(money, "SKIP", why=who)
        return
    if waited >= 0.5:
        print(f"等別的程式用完遊戲,等了 {waited} 分鐘")
    beat = gamelock.keep(lock, text)       # 跑超過 30 分鐘也不會被別支當成殘留檔
    mine_before = last_time(c["hist"])

    def once():
        try:
            return start(money, auto=True)
        except Exception as e:              # noqa: BLE001
            return dict(mode="STOP", time=time.strftime("%m/%d %H:%M"), shipped=[], fed=[],
                        need_ai=[f"hourly 自動模式例外:{e}"], log=f"{time.strftime('%Y-%m-%d %H:%M')} (自動)例外 {e}")

    r, healed = once(), None
    if r["mode"] == "STOP" or r.get("wake"):
        try:
            ok = heal(money, c, r)
        except Exception as e:              # noqa: BLE001
            ok = False
            print(f"自己恢復時出錯:{str(e)[:120]}")
        if ok:
            healed = r["healed"]
            if r["mode"] == "STOP" and not r["need_ai"] and time.time() - T0 < RERUN_MIN * 60:
                book(c, r)                  # 這輪沒做完 → 記下來,馬上重跑一次
                print("重跑一次")
                r = once()
            elif r["mode"] == "STOP" and not r["need_ai"]:
                r["mode"] = "QUICK"         # 時間不夠重跑,下一輪再做
    else:
        import soft_retry
        soft_retry.bump("screen", reset=True)
    book(c, r)
    beat.set()
    gamelock.drop(lock, text)
    note_run(money, r["mode"], need=len(r.get("need_ai") or []), **({"wait": waited} if waited >= 0.5 else {}), **({"healed": healed} if healed else {}),
             **{k: True for k in ("user", "slow") if r.get(k)})
    if r.get("rescan") and not r.get("wake"):       # 要叫醒 AI 時不搶畫面,下一輪再掃
        try:
            import codex_watch
            line = codex_watch.rescan(r["rescan"])
            if line:
                print(line)
                with open(c["hist"], "a", encoding="utf-8") as f:
                    f.write(f"- {time.strftime('%Y-%m-%d %H:%M')} (自動){line}\n")
        except Exception as e:              # noqa: BLE001
            print(f"重掃圖鑑失敗:{str(e)[:80]}")
    print(f"MODE={r['mode']}(自動,已收尾)")
    if r["mode"] == "STOP" or r.get("wake"):   # 真的需要 AI 才叫醒
        why = " / ".join(r.get("need_ai") or [])[:300]
        subprocess.run([PY, "wake_ai.py"] + (["money"] if money else []) + ["--why", why],
                       cwd=HERE, creationflags=NO_WINDOW)
        print("已呼叫 wake_ai.py:" + why)
    stalled = check_other(money, mine_before)
    if stalled:
        subprocess.run([PY, "wake_ai.py"] + ([] if money else ["money"]) + ["--why", stalled],
                       cwd=HERE, creationflags=NO_WINDOW)
        print("另一台停擺,已呼叫 wake_ai.py:" + stalled)


def done(money, pt, ver, logline):
    c = cfg(money)
    os.chdir(HERE)
    st = load(c["state"], {})
    if pt is None:
        pt = st.get("pt")                  # hourly.py 開頭已用點數辨識存好
    if pt is not None:
        st["pt"] = pt
    if ver:
        st["report_version"] = ver
        if os.path.exists(c["pending"]):
            os.remove(c["pending"])        # 自動巡場的紀錄已寫進報告
        if os.path.exists(c["wake"]):
            os.remove(c["wake"])           # CLI 叫醒巡場的條目也已寫進報告
    elif os.path.exists(c["wake"]) and os.path.exists(c["pending"]):
        os.remove(c["pending"])            # CLI 巡場的條目已經包含這些自動巡場,免得報告重複
    note = " ".join(logline.split()) if logline else ""
    logline = load(c["last"], {}).get("log") or time.strftime("%Y-%m-%d %H:%M") + " 巡場"
    if pt is not None and f"{pt}pt" not in logline:
        logline += f"。{pt}pt"
    st["last_log"] = logline
    dump_state(c["state"], st)
    if note and not re.match(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", note):
        note = f"{time.strftime('%Y-%m-%d %H:%M')} {note}"
    with open(c["hist"], "a", encoding="utf-8") as f:
        f.write(f"- {logline}\n" + (f"- {note}\n" if note else ""))
    print("完成:狀態已存、log 已加;" + unlock(c))
    # 2026-12-10:桌面排程改成每天一次整合日報(daily_report.py),不用改排程
    print("排程不用改(每天 1 次日報)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("who", nargs="?", default="blue")
    ap.add_argument("--done", action="store_true")
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--pt", type=int, help="可省略:預設用開頭點數辨識的值")
    ap.add_argument("--ver")
    ap.add_argument("--log")
    ap.add_argument("--unlock", action="store_true", help="STOP 後重跑前用:只刪自己的 lock")
    a = ap.parse_args()
    money = a.who.lower() == "money"
    if a.unlock:
        os.chdir(HERE)
        print(unlock(cfg(money)))
    elif a.done:
        done(money, a.pt, a.ver, a.log)
    elif a.auto:
        try:
            main_auto(money)
        finally:                           # 2026-12-16:把這次的 log 分段排版(排版失敗就保留原樣)
            try:
                import logfmt
                sys.stdout.flush()
                logfmt.tidy(os.path.join(HERE, "logs", cfg(money)["autolog"]), last_only=True)
            except Exception as e:         # noqa: BLE001
                print(f"log 排版失敗:{e}")
    else:
        main_start(money)

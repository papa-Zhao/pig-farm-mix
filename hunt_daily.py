r"""狩獵選項與限制(2026-12-16 起由 stock_plan.rank 跟 A/B/C 進貨一起排,見 stock_plan.py;下面 12/15 的「選哪一池」
已改成只列出能用的選項 options(),由機率決定;賺錢號只有週任務要狩獵的豬(mission_option)、和期間限定狩獵場開著的兩天(event_option)才狩獵)。
    python hunt_daily.py blue [free_pt]   # 只印能用的狩獵選項與機率(不碰遊戲)

2026-12-15 使用者:「目標全圖鑑,普通券每天不限次數,稀有券每天限 2 次」。
hourly.py 在 BLUE 進貨前呼叫 choose(acc, pen_n, cap, free_pt, done_this_run),每次巡場最多 PER_RUN 次:
  - 小屋有空位(遊戲在小屋滿時不讓狩獵)
  - 稀有券(SPECIAL):手上有券、今天自動用 < SPECIAL_DAILY、草原/山林稀有券池還有新圖鑑 → 用分數高的那個。
    沒券時每週最多用 pt 買 SPECIAL_WEEKLY_BUY 張(一張 10000pt;使用者 2026-12-25 同意,取代 12-15 的「不買」)。
  - 普通券(NORMAL):每天不限次數。草原/山林普通券池還有新圖鑑 → 用分數高的那個
    (分數 = 一張券照最好的做法平均抓到多少,見 hunt_plan.pools)。
    沒有 NORMAL 券時,自由點數(hourly 算的 pt − 挑食飼料 − reserve_pt)≥ NORMAL_PRICE 才跑,並讓 hunt_auto 用 pt 買 1 張。
次數記在 hunt_state_<帳號>.json 的 auto_runs(開跑就算;手動跑 hunt_auto 不算)。
"""
import json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
SPECIAL_DAILY = 2                 # 稀有券每天最多自動用幾次(使用者 2026-12-15)
EVENT_DAILY = 2                   # 活動券每天最多用幾張(2026-12-22 使用者要求用活動券;一張佔一格約 10~16 小時,不讓它擠掉收圖鑑)
EVENT_SAVE = 14                   # 期間限定狩獵場(一年一次、開兩天,抓得到去年全部的月限定豬)開始前幾天起,活動券先留著(2026-12-29)
EVENT_STOP = 2                    # 活動狩獵連續失敗幾次就停用(hunt_state event_fail,修好後改回 0)
LIMITED_RUN = 5                   # 期間限定狩獵場開著的兩天,一輪最多幾場(平常 PER_RUN)
LIMITED_STOP = 6                  # 期間限定的只開兩天 → 失敗第 1 次就叫醒 AI,每輪照樣再試,滿這麼多次才改用平常的活動狩獵(limited_fail)
LIMITED_EDGE = (1, 5)             # 分鐘:剛開的第 1 分鐘(時鐘可能差一點)、關掉前最後 5 分鐘(會打到一半關掉)不開新的一場
LIMITED_HOLD, LIMITED_FULL = 4, 28      # 兩天大約打得完 28 場;手上的券有這麼多 → 開場前 4 小時起空位先留著(模擬:多收約 1 種、多賺約 3000pt;券比較少的不用留)
PER_RUN = 3                       # 每次巡場最多狩獵幾次(每次約 3–6 分鐘,免得一次巡場拖太久)
NORMAL_PRICE = 500                # 普通券價格(guide;不夠才用 pt 買)
SPECIAL_PRICE = 10000             # 稀有券價格(2026-12-25 商店實看)
SPECIAL_WEEKLY_BUY = 7            # 每週(週一起算)最多用 pt 買幾張稀有券(使用者 2026-12-25 先同意 3、當晚改 7);要改先問使用者
SPECIAL_KEEP = 3000               # 買完稀有券至少還要剩這麼多自由點數(飼料、進貨、普通券)
MAX_MIN = 4                       # 狩獵本身的時間上限(分鐘)
FIELD, TICKET, BTN = "草原", "普通", "NORMAL"     # 週任務用的預設池(沒有新圖鑑時)


def load(name, default):
    try:
        return json.load(open(os.path.join(HERE, name), encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def save_json(path, obj):
    """先寫暫存檔再換上去(2026-12-28)。寫到一半當掉會剩半個檔 → 讀成空的 → 「每週最多買 7 張稀有券」會重新計算。"""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def backfill(acc="blue", rows=None):
    """2026-12-22:狩獵留下的豬要過一陣子才出現在記憶體 pig_data(hunt_auto 等 40 秒幾乎都讀不到,46 次只成功 1 次)
    → 事後補:hunt_state kept 裡 bType 空的,用 pig_data 的 arrival(UTC)換成本地時間,
    找 kept 時間前 5 分鐘~後 1 分鐘內最晚進貨的那頭 → 補 bType/name/no,並補寫 logs\\hunt_obs.jsonl。
    回傳補上的 [(kept time, no, 品種名)]。讀不到記憶體就回 []。"""
    import datetime as dt
    path = os.path.join(HERE, f"hunt_state_{acc}.json")
    st = load(f"hunt_state_{acc}.json", {})
    todo = [k for k in st.get("kept", []) if not k.get("bType")]
    if not todo:
        return []
    import mumu_pig_state as PS
    if rows is None:
        from mumu_poop import ensure_root, heap_regions
        p = ensure_root()
        rows = PS.rows(p, heap_regions(p))
    used = {k.get("no") for k in st.get("kept", []) if k.get("no")}
    pigs = []
    for r in rows.values():
        try:
            pigs.append((PS.local(r["arrival"]).replace(tzinfo=None), int(r["no"]), int(r["bType"])))
        except (TypeError, ValueError, KeyError):
            pass
    bd = PS.breeds()
    # 備援(2026-12-22 實測:狩獵豬在 pig_data 裡可能好幾小時都沒有,例如放牧中的 no245):
    # farm_state pigs 的 note「MM-DD HH:MM hourly.py 補記 ★R」= 狩獵後下一次巡場第一次看到 → 補記時間在 kept 後 75 分內、星數相同、編號最小的
    # (只有 BLUE 有這份名冊;賺錢號拿來比會補成 BLUE 的豬)
    fs = []
    for q in load("farm_state.json", {}).get("pigs", []) if acc == "blue" else []:
        m = re.match(r"(\d\d-\d\d \d\d:\d\d) hourly\.py 補記 ★(\d)", q.get("note") or "")
        if m and q.get("bType") and isinstance(q.get("no"), int):
            seen_t = dt.datetime.strptime(time.strftime("%Y-") + m.group(1), "%Y-%m-%d %H:%M")
            fs.append((seen_t, q["no"], int(q["bType"]), int(m.group(2)), q.get("name")))
    done = []
    for k in sorted(todo, key=lambda k: k["time"]):
        t = dt.datetime.strptime(k["time"], "%Y-%m-%d %H:%M")
        c = [x for x in pigs if t - dt.timedelta(minutes=5) <= x[0] <= t + dt.timedelta(minutes=1) and x[1] not in used]
        if c:
            arr, no, bt = max(c)
        else:
            c = sorted((x for x in fs if t < x[0] <= t + dt.timedelta(minutes=75) and x[1] not in used
                        and (k.get("rare") is None or x[3] == k["rare"])), key=lambda x: x[1])
            if not c:
                continue
            no, bt = c[0][1], c[0][2]
            k["source"] = "farm_state"
        b = bd.get(bt)
        k["no"], k["bType"], k["name"] = no, bt, (b["name"] if b else "?")
        used.add(no)
        done.append((k["time"], no, k["name"]))
        with open(os.path.join(HERE, "logs", "hunt_obs.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(time=k["time"], account=acc, field=k.get("field"), ticket=k.get("ticket"),
                                    color=k.get("color"), rare=k.get("rare"), bType=bt, name=k["name"], backfill=True),
                               ensure_ascii=False) + "\n")
    if done:
        save_json(path, st)
    return done


def mission_option(acc, free_pt, owned=()):
    """賺錢號平常不狩獵,只有週任務「從小豬狩獵中獲取 N 隻」還差的時候用(2026-12-29;什麼時候用看 weekly_goal.due),和期間限定狩獵場開著的兩天(event_option)。
    這裡只用普通券(沒券用 500pt 買),稀有券留給使用者;草原、山林挑比較可能抓到沒收集過的。買不起 → None。"""
    import hunt_plan
    n, buy = (load(f"hunt_state_{acc}.json", {}).get("tickets") or {}).get("NORMAL"), free_pt >= NORMAL_PRICE
    if n == 0 and not buy:
        return None
    p, plan = max(((hunt_plan.odds(x).typical()[2], x) for x in (hunt_plan.build(acc, f, "普通", owned) for f in ("草原", "山林"))), key=lambda x: x[0])
    return dict(kind="hunt", field=plan["field"], ticket="普通", btn="NORMAL", buy=buy, p=0, plan=plan, life=None,
                why=f"{plan['field']}普通券:週任務要狩獵的豬,一張券抓到新圖鑑 {p:.0%};NORMAL {n if n is not None else '?'} 張(沒券時用 pt 買)")


def runs_today(acc="blue"):
    """今天自動狩獵次數 {"n": 全部, "NORMAL": k, "SPECIAL": k}。"""
    r = load(f"hunt_state_{acc}.json", {}).get("auto_runs") or {}
    if r.get("date") != time.strftime("%Y-%m-%d"):
        return {"n": 0, "NORMAL": 0, "SPECIAL": 0, "EVENT": 0}
    return {"n": int(r.get("n", 0)), **{k: int(r.get(k, 0)) for k in ("NORMAL", "SPECIAL", "EVENT")}}


def week_now():
    """這一週的代號(ISO 週,週一 00:00 換週),例 2026-W52。"""
    import datetime as dt
    y, w, _ = dt.date.today().isocalendar()
    return f"{y}-W{w:02d}"


def special_bought(acc="blue"):
    """這週已經用 pt 買了幾張稀有券。"""
    r = load(f"hunt_state_{acc}.json", {}).get("special_buys") or {}
    return int(r.get("n", 0)) if r.get("week") == week_now() else 0


def special_can_buy(acc="blue", free_pt=None):
    """現在能不能買稀有券 → (能不能, 不能的原因)。"""
    n = special_bought(acc)
    if acc != "blue":
        return False, "只有 BLUE 會買"
    if n >= SPECIAL_WEEKLY_BUY:
        return False, f"這週已買 {n} 張"
    if (load(f"hunt_state_{acc}.json", {}).get("special_buys") or {}).get("fail") == time.strftime("%Y-%m-%d"):
        return False, "今天買過一次沒成功,明天再試"
    if free_pt is None or free_pt < SPECIAL_PRICE + SPECIAL_KEEP:
        return False, f"自由點數 {free_pt},要 {SPECIAL_PRICE + SPECIAL_KEEP} 才買"
    return True, ""


def note_special_buy(acc="blue", ok=None):
    """hunt_auto 按「購買」前呼叫(ok=None):這週次數先 +1,中途當掉也不會多買。
    按完沒看到「購買了」→ ok=False:今天不再試;次數不退(不確定有沒有扣點)。"""
    path = os.path.join(HERE, f"hunt_state_{acc}.json")
    st = load(f"hunt_state_{acc}.json", {})
    r = dict(st.get("special_buys") or {})
    if ok is None:
        r = dict(week=week_now(), n=special_bought(acc) + 1, at=time.strftime("%Y-%m-%d %H:%M"))
    elif ok is False:
        r["fail"] = time.strftime("%Y-%m-%d")
    st["special_buys"] = r
    save_json(path, st)


def event_option(acc="blue", done=(), owned=(), now=None):
    """活動狩獵:手上有 EVENT 券 → 狩獵選項;不能用 → None。活動圖鑑沒收過的先抓,其次賺點數;不算圖鑑登錄數。
    期間限定狩獵場(event_board.limited)開著的兩天,兩個帳號都不限張數,排在別的狩獵和進貨前面(使用者 2026-12-29:「兩個帳號都加入活動那幾天優先狩獵活動圖鑑」)。
    平常只有 BLUE 用:一天 EVENT_DAILY 張、一輪 1 張;期間限定的快開了 → 券留著。賺錢號的券平常留給使用者。"""
    import datetime as dt
    import event_board, event_pigs
    st, now, (late, early) = load(f"hunt_state_{acc}.json", {}), now or dt.datetime.now(), (dt.timedelta(minutes=m) for m in LIMITED_EDGE)
    n, lim = (st.get("tickets") or {}).get("EVENT"), event_board.limited(now)
    save = bool(lim) and lim[0] - dt.timedelta(days=EVENT_SAVE) <= now < lim[0] + late
    year = lim[2] if lim and lim[0] + late <= now < lim[1] - early and int(st.get("limited_fail", 0)) < LIMITED_STOP else None
    if not n or save or len(done) >= (LIMITED_RUN if year else PER_RUN):
        return None
    if not year and (acc != "blue" or "EVENT" in done or runs_today(acc)["EVENT"] >= EVENT_DAILY or int(st.get("event_fail", 0)) >= EVENT_STOP):
        return None
    plan = event_pigs.plan(acc, owned, year, now.date(), (lim[1] - now).total_seconds() / 3600 if year else None, n)
    new = sum(c["value"] == 2 for c in plan["candidates"])
    return dict(kind="hunt", field=plan["field"], ticket=plan["ticket"], btn=plan["ticket_btn"], buy=False, plan=plan, limited=lim if year else None,
                p=0, new=new, hunt_new=0, life=None,
                why=f"{plan['field']}(免費券,{f'只開到 {lim[1]:%m-%d %H:%M},不限張數' if year else f'每天最多 {EVENT_DAILY} 張'}):EVENT 券 {n} 張,"
                    f"活動豬沒收過的還有 {new}/{len(plan['candidates'])} 種(「新圖鑑」= 這些),先抓;都收過的才比淨利")


def limited_hold(acc, now=None):
    """期間限定狩獵場快開了、手上的活動券兩天打不完 → 空出來的欄位先不進貨,留給它。回傳開場時間;不用留 → None。"""
    import datetime as dt
    import event_board
    now = now or dt.datetime.now()
    n, lim = (load(f"hunt_state_{acc}.json", {}).get("tickets") or {}).get("EVENT") or 0, event_board.limited(now)
    return lim[0] if n >= LIMITED_FULL and lim and lim[0] - dt.timedelta(hours=LIMITED_HOLD) <= now < lim[0] + dt.timedelta(minutes=LIMITED_EDGE[0]) else None


def event_result(acc="blue", ok=True, limited=False):
    """記下活動狩獵成功/失敗;連續失敗 EVENT_STOP(期間限定 LIMITED_STOP)次後 event_option 不再給。回傳連續失敗次數。"""
    path = os.path.join(HERE, f"hunt_state_{acc}.json")
    st, k = load(f"hunt_state_{acc}.json", {}), "limited_fail" if limited else "event_fail"
    st[k] = 0 if ok else int(st.get(k, 0)) + 1
    save_json(path, st)
    return st[k]


def count_run(acc="blue", btn="NORMAL"):
    """hourly.py 開跑 hunt_auto 前呼叫:今天次數 +1(失敗也算)。"""
    path = os.path.join(HERE, f"hunt_state_{acc}.json")
    st = load(f"hunt_state_{acc}.json", {})
    r = runs_today(acc)
    r["n"] += 1
    r[btn] = r.get(btn, 0) + 1
    st["auto_runs"] = dict(date=time.strftime("%Y-%m-%d"), **r)
    save_json(path, st)


def uncount_run(acc="blue", btn="SPECIAL"):
    """2026-12-22:開跑後才發現沒有券(hunt_auto 代碼 4)→ 沒真的狩獵,把 count_run 加的那次退回。"""
    path = os.path.join(HERE, f"hunt_state_{acc}.json")
    st = load(f"hunt_state_{acc}.json", {})
    r = runs_today(acc)
    r["n"], r[btn] = max(0, r["n"] - 1), max(0, r.get(btn, 0) - 1)
    st["auto_runs"] = dict(date=time.strftime("%Y-%m-%d"), **r)
    save_json(path, st)


def owned_now():
    """小屋在養的品種(farm_state pigs 的 bType);hunt_auto 開跑時會再從記憶體讀一次。
    2026-12-22:pigs 裡大多是早就離開的豬(93 頭裡 86 頭),把牠們當在養 → 沒收集的品種被誤排除。
    只算 pen_nos(hourly 每輪記的「現在在小屋/放牧場的 no」)裡的;沒有 pen_nos 才照舊全算。"""
    st = load("farm_state.json", {})
    nos = st.get("pen_nos")
    return sorted({int(p["bType"]) for p in st.get("pigs", [])
                   if p.get("bType") and (nos is None or p.get("no") in nos)})


def kept_since(acc, t0, tries=4, wait=10):
    """2026-12-26:這一輪(t0 "YYYY-MM-DD HH:MM" 起)狩獵留下的豬的品種。剛留下時記憶體常常還沒有 → 補讀幾次。
    給 hourly 同一輪的下一次狩獵排序用:12-26 08:51 抓到紅豬後,第二場還以為要抓紅豬而選了草原。"""
    for i in range(tries):
        backfill(acc)
        ks = [k for k in load(f"hunt_state_{acc}.json", {}).get("kept", []) if k["time"] >= t0]
        if all(k.get("bType") for k in ks) or i == tries - 1:
            return {int(k["bType"]) for k in ks if k.get("bType")}
        time.sleep(wait)


def options(acc, free_pt=None, done=(), owned=None):
    """2026-12-16:能用的狩獵選項(給 stock_plan 跟 A/B/C 進貨一起排)。
    回傳 ([dict(kind="hunt", field, ticket, btn, buy, p, plan, why)], 不能狩獵的原因清單)。
    p = 一張券平均抓到多少(hunt_plan.pools 的 score)。"""
    if acc != "blue":
        return [], ["只有 BLUE 自動狩獵"]
    if len(done) >= PER_RUN:
        return [], [f"這次巡場已狩獵 {len(done)} 次"]
    import hunt_plan
    tickets = load(f"hunt_state_{acc}.json", {}).get("tickets") or {}
    ran = runs_today(acc)
    out, why = [], []
    plist = hunt_plan.pools(acc, owned_now() if owned is None else owned)
    hs = load(f"hunt_state_{acc}.json", {})              # 2026-12-25 彩色蘑菇;連續 2 次沒生效就停用
    picks = hunt_plan.mushroom_picks(plist, hs.get("items")) if hs.get("mushroom_fail", 0) < 2 else {}
    for p in plist:
        tag = f"{p['field']}{p['ticket']}券"
        if p["score"] <= 0:
            why.append(f"{tag}沒有新圖鑑")
            continue
        n = tickets.get(p["btn"])
        buy = False
        if p["btn"] == "SPECIAL":
            if ran["SPECIAL"] >= SPECIAL_DAILY:
                why.append(f"{tag}:稀有券今天已用 {ran['SPECIAL']} 次")
                continue
            if n == 0:
                buy, no = special_can_buy(acc, free_pt)
                if not buy:
                    why.append(f"{tag}:沒有 SPECIAL 券({no})")
                    continue
        else:
            buy = free_pt is not None and free_pt >= NORMAL_PRICE
            if n == 0 and not buy:
                why.append(f"{tag}:沒有 NORMAL 券,自由點數 {free_pt} 不夠買")
                continue
        mush = picks.get((p["field"], p["ticket"]))
        apple = hunt_plan.apple_pick(p["plan"], hs.get("items")) if not mush and hs.get("apple_fail", 0) < 2 else None
        if apple:
            p["plan"] = dict(p["plan"], sex=hunt_plan.APPLES[apple[0]])
            hunt_plan.rank(p["plan"])
        out.append(dict(kind="hunt", field=p["field"], ticket=p["ticket"], btn=p["btn"], buy=buy, p=apple[1] if apple else p["score"],
                        mushroom=mush, apple=apple and apple[0], uniq=p["p_uniq"], uniq_names=p["uniq_names"],
                        plan=p["plan"], new=p["new"], hunt_new=p["hunt_new"], life=p["life"],
                        why=f"{tag}:新圖鑑 {p['new']} 種(只能狩獵 {p['hunt_new']}、地區唯一 {len(p['uniq_names'])}),"
                            f"一張券抓到新圖鑑 {p['p_new']:.0%}、地區唯一 {p['p_uniq']:.0%},價值 {p['score']:.3f}"
                            f";{p['btn']} {n if n is not None else '?'} 張"
                            + (",沒券時用 pt 買" if buy and p["btn"] == "NORMAL" else
                               f",用 {SPECIAL_PRICE}pt 買 1 張(這週第 {special_bought(acc) + 1}/{SPECIAL_WEEKLY_BUY} 張)" if buy else "")
                            + (f";用{mush['color']}蘑菇瞄 {'、'.join(mush['names'])}({mush['plain']:.0%} → {mush['mush']:.0%})" if mush else "")
                            + (f";用{apple[0]}(只出{hunt_plan.APPLES[apple[0]]})價值 → {apple[1]:.3f}" if apple else "")))
    return out, why


if __name__ == "__main__":
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
    acc = sys.argv[1] if len(sys.argv) > 1 else "blue"
    free = int(sys.argv[2]) if len(sys.argv) > 2 else None
    st = load("farm_state.json", {})
    cap = int((st.get("equipment") or {}).get("小屋上限") or 0)
    print("今天", runs_today(acc), "| 小屋上限", cap)
    opts, why = options(acc, free)
    for o in opts:
        print(f"  {o['p']:.0%} {o['why']}")
    print("不能狩獵:", ";".join(why) or "無")
    print("(跟 A/B/C 進貨一起排:python stock_plan.py blue [自由點數])")

r"""集章活動(一年一次,三月初)指定的 9 種豬:名單從哪裡讀、還差哪幾種、每一種怎麼拿。
使用者 2027-01-01:「之後有活動時依照當期活動而修改策略，優先完成當期活動」。兩個帳號都一樣;出貨滿 50 頭的部分在 event_plan.py。

    python event_stamps.py                     印名單、兩個帳號還差哪幾種、去哪裡抓
    python event_stamps.py --set 1,3,4,5,16,26,37,46,900     人或 AI 看卡片上的 9 張圖填的(最近的那一場集章)
    python event_stamps.py money --read        從遊戲記憶體讀名單(hourly.py 在賺錢號那輪最後叫;只在 圖鑑、小屋 兩頁之間切,約 17 秒);加 --all 只印不存

名單:官方頁只寫「集章卡裡指定的豬」,沒寫是哪幾種;遊戲自己的活動表有,開始前一週就查得到。
  切回小屋約 0.8 秒時,遊戲會查一次那張表,內容在記憶體裡出現幾十毫秒 → 一邊切頁、一邊連續抓。2027-01-01 賺錢號實測 9 次:今年的名單都抓到,還沒開始的活動(表的最後一頁)抓到 6 次
  (BLUE 只抓得到舊的)→ 只在賺錢號讀,開始前 AHEAD 天起每輪試一次,抓到就不再試。
怎麼拿(--done、--off 同 event_plan.py):
  - 一般品種:小屋裡沒有 → 去最容易抓到的場地,用普通券只抓牠(一張約 14~36%)。為了頭數買的 C 級也會帶到。
  - 雜種豬 #1~#5(買不到、也抓不到):小屋裡同顏色的便宜小豬不餵 → 長成時吃的次數不夠,就變成那個顏色的雜種豬
    (反組譯 18.3 的 0x1120924:照小豬的圖 700/704/708/712/716 → #1~#5;0 次也算,不會死。12-23、12-29 漢堡豬沒餵對,兩次都變成雜種豬(米色))。
    小屋裡沒有那個顏色的 → 狩獵時一起抓(donors)。
  - 老豬 #900:old_pig.py 留一頭便宜的成豬 48 小時。
指定的豬一長成就出貨,不放廣場、不等湊滿 10 次(routine.py)。狀態檔 event_stamps.json。
"""
import datetime as dt, gzip, json, os, re, struct, sys, threading, time

import event_dates, event_plan
from event_dates import FMT

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "event_stamps.json")
TMP = "/dev/pigev"                # 模擬器裡的暫存資料夾(只有 read() 用)
MIX = {"肉色": 1, "灰色": 2, "米色": 3, "粉紅": 4, "白色": 5}      # 養失敗時小豬的顏色 → 雜種豬編號
OLD = 900
CHEAP = 2000                      # 基數這麼多以下的才拿來養成雜種豬(雜種豬基數 500)
SURE = 3                          # 還差這麼多次才算養成 → 就算搶到一兩次別人的飼料,還是會變雜種豬
MANY = 4                          # 沒有那麼穩的時候,同一種最多留幾頭不餵(C 級便宜豬多半只要吃 1 次,搶到一口就養成了)
HUNTS, PER_RUN = 40, 3            # 一場活動最多狩獵幾次(普通券,沒券 500pt 一張)、一輪最多幾次
MIN_P = .08                       # 一張券抓到的機會低於這個就不抓了(2023~2026 的名單最低 14%)
BAD = 2                           # 同一個場地出錯(進不去)幾次就換別的場地
AHEAD, TRIES = 6, 3               # 開始前幾天起讀名單、活動開始後又讀幾次還沒有就叫醒 AI 看卡片


def load():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(s):
    with open(STATE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(STATE + ".tmp", STATE)


def pigs():
    """pig_about.json → {pNo: 那一列}。"""
    d = json.load(open(os.path.join(HERE, "pig_about.json"), encoding="utf-8"))
    return {r[0]: dict(zip(d["cols"], r)) for r in d["pigs"]}


def name(n, about=None):
    return ((about or pigs()).get(n) or {}).get("name") or f"#{n}"


def names(e):
    """這場活動指定的豬名;還不知道 → []。"""
    about, nos = pigs(), (load().get("lists") or {}).get(event_plan.key(e)) or []
    return [name(n, about) for n in nos]


# ---------- 還差哪幾種 ----------
def now_on(acc, now=None):
    """現在要湊的那場集章 → (活動, 指定的 [pNo]);沒有、不用湊、不知道名單 → (None, [])。"""
    e = event_plan.current(acc, now)
    if not e or e["kind"] != "集章" or event_plan.load(acc).get("done") == event_plan.key(e):
        return None, []
    want = (load().get("lists") or {}).get(event_plan.key(e)) or []
    return (e, want) if want else (None, [])


def missing(acc, now=None):
    """報名之後還沒出貨過的指定豬 → [pNo]。"""
    e, want = now_on(acc, now)
    if not e:
        return []
    about, sold = pigs(), set(event_plan.ships(acc, event_plan.begin(acc, e)))
    return [n for n in want if name(n, about) not in sold]


def text(acc, now=None):
    """「指定 5/9 種,還差 古銅豬、雜種豬(灰色)」;不用湊 → ""。"""
    want, left = now_on(acc, now)[1], missing(acc, now)
    about = pigs() if left else {}
    return f"指定 {len(want) - len(left)}/{len(want)} 種" + (",還差 " + "、".join(name(n, about) for n in left) if left else "") if want else ""


# ---------- 雜種豬:哪幾頭不餵 ----------
def sources(acc, herd, want, now=None):
    """want 裡的雜種豬要由小屋的哪幾頭變 → {no: 變成的 pNo}。herd = routine.py 的豬。已經有那種雜種豬在養 → 不用。
    挑食的(別人的飼料牠不吃)、還差 SURE 次以上的最穩,一頭就好;不然留 MANY 頭,免得搶到別人的飼料就養成了。"""
    now, e = now or dt.datetime.now(), now_on(acc, now)[0]
    todo = [n for n in want if n in MIX.values() and all(q["bType"] != n for q in herd)]
    if not e or not todo:
        return {}
    cand, ok, out = {n: [] for n in todo}, donors(acc, todo, want), {}
    for q in herd:
        b = q["breed"]
        short, at = b["need"] - len(q.get("foods") or []), event_plan.eta(b["grown_eta"], now)
        if (n := ok.get(q["bType"])) and not q["shippable"] and not q.get("sick") and short > 0 and at <= e["end"] - dt.timedelta(hours=event_plan.LAST_H):
            cand[n].append((not (short >= SURE or "雜糧" not in b["likes"] and b["likes"] != ["不挑食"]), at, q["no"]))
    for n, c in cand.items():
        c.sort()
        out.update({no: n for _, _, no in c[:MANY if c and c[0][0] else 1]})
    return out


def donors(acc, todo, want):
    """哪些品種可以拿來養成 todo 裡的雜種豬 → {pNo: 變成的 pNo}:小豬同顏色、便宜、要吃至少一次、不用放牧、圖鑑收過(BLUE),自己也不是活動要的。"""
    import hunt_plan
    got = hunt_plan.collected(acc)[0] if acc == "blue" else None
    return {n: MIX[p["color"]] for n, p in pigs().items() if MIX.get(p["color"]) in todo and n not in want and n not in MIX.values() and n < 800
            and 0 < p["price"] <= CHEAP and p["eat_times"] and not p["isExer"] and (got is None or n in got)}


def coming(out):
    """巡場的現況文字 → 小屋裡已經在養的指定豬:{pNo}(品種本身,和「不餵→雜種豬(米色)」要變成的)。"""
    want = set(re.findall(r"^  no\d+ .*? 不餵→(\S+)", out, re.M))
    return {int(x) for x in re.findall(r"^  no\d+ \S+ .+?★\d p(\d+) ", out, re.M)} | {n for n, p in pigs().items() if p["name"] in want}


# ---------- 空位要抓什麼、買什麼 ----------
def reach(acc, have, now=None):
    """還差、小屋裡也還沒有的 → (活動, [pNo])。"""
    e = now_on(acc, now)[0]
    return e, [n for n in missing(acc, now) if n not in have] if e else []


def option(acc, free_pt, have=(), now=None):
    """還差的品種去狩獵場抓(只用普通券,沒券用 pt 買)→ hourly.run_hunt 要的 pick;沒有、來不及長大、次數用完、買不起 → None。"""
    import hunt_daily, hunt_plan, stock_plan
    now = now or dt.datetime.now()
    e, left = reach(acc, have, now)
    life = {n: p["lifespan"] for n, p in pigs().items()} if left else {}
    hours = (e["end"] - now).total_seconds() / 3600 - event_plan.LAST_H if e else 0
    want = [n for n in left + list(donors(acc, left, missing(acc, now)) if left else ()) if n not in MIX.values() and n != OLD and (life.get(n) or 12) * stock_plan.GROW <= hours]
    s = event_plan.book(acc, e) if want else {}
    used, bad = s.get("hunts", 0), s.get("bad") or {}
    n = (hunt_daily.load(f"hunt_state_{acc}.json", {}).get("tickets") or {}).get("NORMAL")
    if not want or used >= HUNTS or n == 0 and free_pt < hunt_daily.NORMAL_PRICE:
        return None
    plans = [hunt_plan.build(acc, f, "普通", have, want=want) for f in list(hunt_plan.FIELDS) + list(hunt_plan.GLOBAL) if bad.get(f, 0) < BAD]
    p, best = max(((hunt_plan.odds(x).typical()[2], x) for x in plans if any(c["value"] for c in x["candidates"])), key=lambda x: x[0], default=(0, None))
    if p < MIN_P:
        return None
    return dict(kind="hunt", field=best["field"], ticket="普通", btn="NORMAL", buy=free_pt >= hunt_daily.NORMAL_PRICE, p=0, plan=best, life=None, want=want,
                why=f"{best['field']}普通券:集章活動{text(acc, now)};一張券抓到 {p:.0%},第 {used + 1} 次;NORMAL {n if n is not None else '?'} 張(沒券時用 pt 買)")


def hunted(acc, o, now=None):
    """打完一場狩獵(o = option() 給的,hourly.run_hunt 填了 rc):完成 → 次數 +1;出錯 → 記那個場地一次。在 event_plan_<帳號>.json,換場自己歸零。"""
    e = now_on(acc, now)[0]
    if not e or o.get("rc") not in ("0", "2"):
        return
    s = event_plan.book(acc, e)
    if o["rc"] == "0":
        s["hunts"] = s.get("hunts", 0) + 1
    else:
        s["bad"] = dict(s.get("bad") or {}, **{o["field"]: (s.get("bad") or {}).get(o["field"], 0) + 1})
    event_plan.save(acc, s)


def buy(acc, have, free_pt, now=None):
    """頭數夠了,但還差 C 級買得到的品種、或還沒有小豬可以變雜種豬 → 空位繼續買 C 級:(等級, 最多幾頭, 一句說明);不用 → None。"""
    import hunt_plan, strategy
    now = now or dt.datetime.now()
    e, left = reach(acc, have, now)
    rates = hunt_plan.buy_rates()["C"]
    if not any(n in MIX.values() or rates.get(n, 0) >= .01 for n in left) or free_pt < strategy.GRADE_PRICE["C"]:
        return None
    ok = next(ok for _, g, ok in event_plan.grades((e["end"] - now).total_seconds() / 3600) if g == "C")
    return ("C", 99, f"活動優先(集章,{text(acc, now)})") if ok >= event_plan.WORTH else None


# ---------- 名單 ----------
def due(now=None):
    """要讀名單的那場集章(開始前 AHEAD 天起、還不知道名單);沒有 → None。"""
    now, lists = now or dt.datetime.now(), load().get("lists") or {}
    return next((e for e in event_dates.events() if e.get("kind") == "集章" and event_plan.key(e) not in lists
                 and e["start"] - dt.timedelta(days=AHEAD) <= now < e["end"]), None)


def put(key, pnos):
    s = load()
    s.setdefault("lists", {})[key] = pnos
    save(s)


def failed(e, now=None):
    """又一次沒讀到。活動開始後(卡片看得到)滿 TRIES 次 → 回傳一次要叫醒 AI 的話。"""
    if (now or dt.datetime.now()) < e["start"]:
        return None
    s, k = load(), event_plan.key(e)
    n = (s.get("tries") or {}).get(k, 0) + 1
    save(dict(s, tries={k: n}))
    return "集章活動指定的 9 種豬讀不到 → 照 rules_full.md「活動看板」第 5 條看卡片填" if n == TRIES else None


def leaves(d):
    """記憶體裡的資料庫葉頁(一頁 1024)→ 活動表的列 [[開始, 結束, 標題, 類型, 編號, 網址, 圖, 豬, 緞帶…]];不是活動表的頁跳過。"""
    def varint(b, i):
        v = 0
        for _ in range(9):
            c = b[i]
            i += 1
            v = v << 7 | c & 127
            if c < 128:
                break
        return v, i
    out = {}
    for m in re.finditer(rb"\x0d..\x00([\x01-\x20])(..)", d, re.S):
        pg, n = d[m.start():m.start() + 1024], m[1][0]
        if len(pg) < 1024:
            break
        cells = struct.unpack(f">{n}H", pg[8:8 + 2 * n])
        if min(cells) != struct.unpack(">H", m[2])[0]:
            continue
        for x in cells:
            try:
                _, j = varint(pg, x)
                rid, j = varint(pg, j)
                size, k = varint(pg, j)
                end, kinds, row = j + size, [], []
                while k < end:
                    t, k = varint(pg, k)
                    kinds.append(t)
                if kinds[1:3] != [51, 51]:                      # 第 2、3 欄 = 19 個字的日期
                    break
                for t in kinds:
                    w = (0, 1, 2, 3, 4, 6, 8, 8, 0, 0)[t] if t < 10 else (t - 12) // 2
                    row.append(pg[k:k + w].decode("utf-8") if t > 11 else None if t == 0 else t - 8 if t > 7 else int.from_bytes(pg[k:k + w], "big", signed=True))
                    k += w
                out[rid] = row[1:]
            except (IndexError, UnicodeDecodeError):
                break
    return list(out.values())


def cards(rows):
    """活動表的列 → {集章活動的開始時間(台灣): [指定的 pNo]}。表裡是 UTC,類型 6 = 集章。"""
    out = {}
    for r in rows:
        if len(r) > 7 and r[3] == 6 and re.fullmatch(r"\d+(-\d+){4,14}", str(r[7])):
            t = dt.datetime.strptime(r[0], "%Y-%m-%d %H:%M:%S") + dt.timedelta(hours=8)
            out[t.strftime(FMT)] = [int(x) for x in r[7].split("-")]
    return out


def read(sec=13, size=2048 << 10, jobs=4):
    """一邊切頁(圖鑑 ↔ 小屋)、一邊在模擬器裡連續抓資料庫那塊記憶體(每秒約 350 次),有活動表內容的才留 → 活動表的列。
    遊戲只讀;暫存在模擬器的 /dev/pigev(記憶體,約 20MB),用完刪掉。結束時在小屋。"""
    import clean as C, mumu_mem as M, mumu_poop
    M.FAST = True
    p = mumu_poop.ensure_root()
    regs, date = mumu_poop.heap_regions(p), rb"20[12]\d-[01]\d-[0-3]\d [0-2]\d:[0-5]\d:[0-5]\d"
    hit = [r for r, d in zip(regs, M.read_many(p, regs)) if b"CREATE TABLE event_list" in d or len(re.findall(date + date, d)) > 50]
    if not hit:
        raise RuntimeError("記憶體裡找不到活動表")
    s = min(a for a, _ in hit)
    size = min(size, max(b for _, b in hit) - s)
    grab = lambda j: M.sh(f"n=0; f={TMP}/{j}; while [ $SECONDS -lt {sec} -a $n -lt 40 ]; do "
                          f"dd if=/proc/{p}/mem of=$f.$n bs={size} iflag=skip_bytes,count_bytes skip={s} count={size} 2>/dev/null; "
                          f"if grep -qa pigeventcnt/ $f.$n; then n=$((n+1)); fi; done; rm -f $f.$n", timeout=sec + 20)
    M.sh(f"rm -rf {TMP}; mkdir {TMP}")
    try:
        ts, start = [threading.Thread(target=grab, args=(j,), daemon=True) for j in range(jobs)], time.time()
        for t in ts:
            t.start()
        while time.time() - start < sec - 2:
            for tab, stay in (("codex", .8), ("pen", 1.2)):
                C.tap(*C.TAB_XY[tab])
                time.sleep(stay)
        for t in ts:
            t.join()
        d = M.sh(f"cat {TMP}/* | gzip -1", binary=True)
    finally:
        M.sh(f"rm -rf {TMP}")
        C.TPL_TAB, C.TPL_NO, C.TPL_PANEL = (C.imread(os.path.join(C.TPL, f)) for f in ("tab_pen.png", "btn_no.png", "panel_time.png"))
        if C.goto_tab("pen") is None:
            print("需要AI:讀集章名單後回不到豬豬小屋")
    d = gzip.decompress(d) if d else b""
    return [r for i in range(0, len(d), size) for r in leaves(d[i:i + size])]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    now, about = dt.datetime.now(), pigs()
    show = lambda nos: "、".join(f"#{n}{name(n, about)}" for n in nos)
    if "--set" in sys.argv:
        nos = [int(x) for x in re.findall(r"\d+", sys.argv[sys.argv.index("--set") + 1])]
        e = next((e for e in event_dates.events() if e.get("kind") == "集章" and now < e["end"]), None)
        if not e or not nos or any(n not in about for n in nos):
            sys.exit("沒有還沒結束的集章活動" if not e else f"編號不對:{nos}")
        put(event_plan.key(e), nos)
        print(f"集章活動 {event_plan.key(e)} 指定:{show(nos)}")
        return 0
    if "--read" in sys.argv:
        if "money" in sys.argv:
            os.environ["MUMU_DEV"] = "127.0.0.1:16416"
        e = due(now)
        if not e and "--all" not in sys.argv:
            return 0
        try:
            got = cards(read())
        except Exception as x:                  # noqa: BLE001  下一輪再讀
            got = {}
            print(f"活動表沒讀到:{str(x)[:80]}")
        if "--all" in sys.argv:                 # 測試用:印出表裡每一場集章的名單,不存
            print("\n".join(f"{k} {show(v)}" for k, v in sorted(got.items())))
        elif nos := got.get(event_plan.key(e)):
            put(event_plan.key(e), nos)
            print(f"自動:集章活動({event_plan.key(e)[5:]} 開始)指定的 {len(nos)} 種:{show(nos)}")
        elif ask := failed(e, now):
            print("需要AI:" + ask)
        else:
            print("集章名單還沒讀到,下一輪再試")
        return 0
    for k, v in sorted((load().get("lists") or {}).items()):
        print(f"{k} {show(v)}")
    for acc, who in event_plan.NAME.items():
        o = option(acc, 10 ** 6, now=now)
        print(f"{who}:" + (text(acc, now) or "現在沒有要湊的集章活動") + (f"\n  {o['why']}" if o else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())

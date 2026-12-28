r"""讓公母自動配種,多生雜種豬(2026-12-22 使用者要求,取代當天早上做的公豬出租;只有 BLUE)。

為什麼:精英豬 #143、婚禮豬 #164 只能靠 雜種豬 × 雜種豬(各 20%,任何顏色都可以,使用者 12-22 確認),雜種公豬又租不到。
規則(youton-wiki、使用者):把公豬拖到母豬身上就配對;沒有配方的組合生雜種豬,顏色跟媽媽;同品種生同品種;
每頭只能配一次;配對 10 分鐘後公豬就沒事了,母豬從配對起 30 分 ×(星數+1) 生產(12-22 實測 ★1 = 60 分)。
時間到母豬頭上冒愛心,要點牠才會跳「小豬誕生」→ 選「等待進貨」(最多排 3 頭)→ 小屋有空位就自己進去;母豬回到下面。

誰會進廣場(routine.py 出貨前呼叫 want()):
    雜種豬 ♂ 最多 1 頭、♀ 最多 2 頭在等 → 互相配
    其他豬:♂、♀ 各最多 1 頭在等 → 配出雜種豬。能配出新圖鑑的 ♀ 不算在內,照舊留給使用者自己配
    放進去後廣場至少留 FREE 格(雜種豬、已有對象在等的 ♂ 可以多用一格)。兩種都收集到 → 自動停,全部照常出貨
hourly.py 每輪收尾(BLUE、有豬在等才跑)呼叫 `breed.py --in-lock`:
    公豬取消「接受外部租借」→ 有得配就配 → 配完的爸媽從廣場出貨 → 等 WAIT_H 小時沒對象、廣場快滿的一般豬也出貨
只動 breed_state.json 的 pigs。使用者放的、配不出新圖鑑的豬由 codex_breed.takeover 加進來(2026-12-27 使用者:不管我做什麼都要接著處理)。
記憶體(要在廣場分頁才有):place=2 在廣場、isRental=1 接受租借。畫面 x = 記憶體 x + 圖層位移。
配對中不會改 isPair(2026-12-22 21:50 實測還是 0),要看位置:兩頭會站到上面那一排(y 約 635),平常的豬 y 800 以上。
    python breed.py            # 印狀態(不碰遊戲)
    python breed.py --look     # 到廣場看一次,只印不動
    python breed.py off / on
"""
import datetime as dt
import json, os, struct, sys, time

import breed_routes as B

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "breed_state.json")
PAIR_SHOT = os.path.join(HERE, "captures", "breed_pair.png")      # 放開公豬後的畫面(「要讓這兩頭配種嗎?」)
DONE_SHOT = os.path.join(HERE, "captures", "breed_done.png")      # 按「好」之後的畫面
MATE_Y = 740                # sprite y 小於這個 = 在上面那一排配種中
RENT_SHOT = os.path.join(HERE, "captures", "breed_rent.png")      # 接受租借取消不掉時的畫面
LIST_LIT = 172              # 雄豬管理標題板的亮度:在最上層 207、被資料視窗蓋住 138
BORN_SHOT = os.path.join(HERE, "captures", "breed_born.png")      # 小豬誕生 / 等待進貨清單
ASK_YES = (629, 1147)       # 配種視窗的「好」(右上 X 在 808,369);2026-12-22 實測
GRABS = [(15, 20), (0, 30), (35, 25), (0, 55), (-20, 25)]         # 抓豬的位置,一次沒抓到就換下一個
GOALS = {143: "精英豬", 164: "婚禮豬", 142: "精英豬(養成社畜豬)", 165: "婚禮豬(養成新娘豬)", 163: "精英豬 ♀(配純種豬)"}      # 兩頭雜種互配求的
BASE = {142: 143, 165: 164, 163: 143}      # 社畜豬、新娘豬是精英豬、婚禮豬故意養失敗變的(grow_weight.FAIL_WANT),還要再生一頭;純種豬 = 精英 × 精英
SKIN = 44                   # 野家混合豬:肉色雜種豬 ♀ 借公的野豬 100%(codex_breed.direct);只剩牠時只要肉色媽媽生的雜種豬
PAIR_S = 110                # 秒:同一輪配對重試超過這麼久就留到下一輪
FREE = 2                    # 廣場至少留幾格給使用者配種
WAIT_H = 24                 # 一般豬最多等幾小時對象
MALE_MIN = 15               # 配對後幾分鐘公豬可以出貨(遊戲 10 分鐘)
BORN_WAIT = (317, 1053)     # 「小豬誕生」視窗的「等待進貨」(右邊是競拍,不按)
LIST_BTN, LIST_X = (170, 1375), (745, 367)      # 「等待進貨的小豬」按鈕、清單右上的 X
GONE_H = 3                  # 連續幾小時都看不到才當作離開
BUDGET = 300                # 秒:一輪收尾超過這麼久,剩下的配對 / 出貨留到下一輪(hourly.py 最多給 600 秒)
FAIL_AI = 3                 # 配對 / 從廣場出貨 連續失敗幾次才叫 AI
LOCK_TEXT = "自動配種"


def load():
    try:
        st = json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        st = {"mode": "off"}
    for k, v in (("pigs", []), ("pairs", 0), ("born", 0), ("fail", 0), ("done", []), ("log", [])):
        st.setdefault(k, v)
    return st


def save(st):
    st["log"], st["done"] = st["log"][-60:], st["done"][-60:]
    tmp = STATE + ".tmp"
    json.dump(st, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


def stamp(now=None):
    return (now or dt.datetime.now()).strftime("%Y-%m-%d %H:%M")


def minutes(since, now=None):
    return ((now or dt.datetime.now()) - dt.datetime.strptime(since, "%Y-%m-%d %H:%M")).total_seconds() / 60


def is_mix(b):
    return int(b) in B.ANY_MIX


def goal_text(got=None):
    """還沒收集的目標(2026-12-25:精英豬收集到之後,報告還一直寫「要配精英豬/婚禮豬」)。"""
    got = B.collected() if got is None else got
    # 社畜豬、新娘豬要等精英豬、婚禮豬本尊收集到才輪到
    return "/".join(n for g, n in GOALS.items() if g not in got and (g not in BASE or BASE[g] in got)) or "精英豬/婚禮豬"


def active(st=None, got=None):
    """還要不要自動配種:開著,而且要靠雜種豬才配得出來的(GOALS、野家混合豬)還沒都收集到。"""
    got = B.collected() if got is None else got
    return (st or load())["mode"] == "on" and bool(got) and any(g not in got for g in (*GOALS, SKIN))


def needed(b, sex, got=None):
    """這種豬對雜種豬計畫還有用嗎。只剩野家混合豬沒收集時,雜種豬不用再互配、媽媽只要肉色的(小豬顏色跟媽媽)。"""
    got = B.collected() if got is None else got
    return any(g not in got for g in GOALS) or not is_mix(b) and (sex == "♂" or skin(b))


_SKIN = set()


def skin(b):
    """肉色的品種嗎。"""
    if not _SKIN:
        d = json.load(open(os.path.join(HERE, "pig_about.json"), encoding="utf-8-sig"))
        _SKIN.update(r[d["cols"].index("pNo")] for r in d["pigs"] if r[d["cols"].index("color")] == "肉色")
    return int(b) in _SKIN


def outcome(a, b):
    """兩個品種配出來的 [pNo];空 = 沒有配方 → 雜種豬。"""
    r = [x[0] for x in B.recipes()[0] if (a in x[1] and b in x[2]) or (b in x[1] and a in x[2])]
    return r or ([a] if a == b else [])


def good(a, b):
    """這兩頭要不要配:雜種 × 雜種(精英豬/婚禮豬),或兩頭都不是雜種而且會生雜種豬。"""
    if is_mix(a) and is_mix(b):
        return True
    return not is_mix(a) and not is_mix(b) and not outcome(a, b)


def waiting(st, sex=None, mix=None):
    return [p for p in st["pigs"] if not p.get("paired") and not p.get("sell") and (sex is None or p["sex"] == sex)
            and (mix is None or is_mix(p["bType"]) == mix)]


def want(q, st=None, got=None):
    """這頭長成的豬要不要放進廣場自動配種 → 說明文字;不要 → None。活動豬、病豬、隱藏中間豬不能用。"""
    st = st or load()
    if not active(st, got) or q.get("sick") or (q.get("breed") or {}).get("event") or q.get("no") in st["done"]:
        return None
    b, sex = int(q.get("bType") or 0), q.get("sex")
    if sex not in ("♂", "♀") or not 1 <= b < 800 or not needed(b, sex, got):
        return None
    mix = is_mix(b)
    if len(waiting(st, sex, mix)) >= (2 if mix and sex == "♀" else 1):
        return None
    mates = waiting(st, "♀" if sex == "♂" else "♂", mix)
    if mates and not any(good(b, m["bType"]) for m in mates):
        return None                               # 等著的那頭跟牠配不出雜種 → 照常出貨
    if mix:
        return f"跟雜種豬配 {goal_text(got)}"
    return "跟 " + mates[0]["name"] + " 配雜種豬" if mates else "等對象配雜種豬"


def has_mate(q, st=None):
    """廣場已經有能跟這頭配的豬在等嗎。"""
    b, sex = int(q.get("bType") or 0), "♀" if q.get("sex") == "♂" else "♂"
    return any(good(b, m["bType"]) for m in waiting(st or load(), sex, is_mix(b)))


def room(RT, q):
    """廣場放進這頭之後還有沒有空格留給使用者。讀不到 → 不放(照常出貨)。
    雜種豬、已有對象在等的 ♂ 只留 FREE-1 格(2026-12-26 使用者同意:等著的 ♀ 佔掉最後名額,♂ 反而進不去被賣掉)。"""
    import plaza
    r = plaza.peek_count()
    return bool(RT.to_pen() and r and r[0] + 1 <= r[1] - (FREE - 1 if is_mix(q.get("bType") or 0) or q.get("sex") == "♂" and has_mate(q) else FREE))


def added(q):
    st = load()
    st["pigs"].append(dict(no=q["no"], name=q["breed"]["name"], bType=int(q["bType"]), sex=q["sex"],
                           rare=int(q["breed"].get("rare") or 0), since=stamp()))
    st["log"].append(f"{stamp()} 放進廣場 {q['breed']['name']} no{q['no']} {q['sex']}")
    save(st)


def birth_min(pig):
    """配對後幾分鐘生(含前面 10 分鐘;母豬用地板會更快)。讀不到星數 → 用最長的 ★5。"""
    return 30 * ((pig.get("rare") or 5) + 1)


def floor_on():
    """這個帳號的母豬用地板(生產時間減半,不含配對後 10 分鐘)還有效嗎。"""
    f = "money_state.json" if os.environ.get("MUMU_DEV") == "127.0.0.1:16416" else "farm_state.json"
    try:
        until = json.load(open(os.path.join(HERE, f), encoding="utf-8-sig"))["equipment"]["母豬用地板到期"]
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return until > stamp()


def early_min(pig):
    """配對後幾分鐘起可以去點母豬接生。有地板就提早試(對鋪之前就懷的有沒有效不一定,沒生出來不算失敗)。"""
    full = birth_min(pig)
    return 10 + (full - 10) / 2 if floor_on() else full


def used(row):
    """公豬配過了:配完 10 分鐘後 bleedno 變成 1(2026-12-22 22:21 實測;母豬待產中還是 0)。"""
    return row.get("bleedno") not in (None, "", "0")


def promised(b, sex):
    """這頭長成後會先拿去配新圖鑑(codex_breed.py),不會來配雜種豬:精英 ♂ 等精英 ♀、肉色雜種 ♀ 借野豬、有路線的 ♀。"""
    if is_mix(b):
        import codex_breed
        return bool(codex_breed.direct(b, sex))
    got = B.collected()
    return bool(B.male_pair(b, got, [])[0] if sex == "♂" else B.routes_for(b, got))


def pen_mate(pig, pen):
    """小屋裡長成後能跟 pig 配的豬,最快長成的一頭 → 說明;沒有 → None。pen = hourly.py 給的 [[no, 性別, 品種名, bType, 長成時間或「可出貨」]]。"""
    c = [q for q in pen if q[1] != pig["sex"] and 1 <= q[3] < 800 and good(pig["bType"], q[3]) and not promised(q[3], q[1])]
    if not c:
        return None
    q = min(c, key=lambda q: (q[4] != "可出貨", q[4]))
    return f"{q[2]} no{q[0]} {q[1]}({'已長成' if q[4] == '可出貨' else q[4] + ' 長成'})"


def wait_text(pig, pen=(), now=None, st=None):
    """在等什麼樣的豬、小屋裡最快的是哪頭、等到什麼時候(2026-12-24 使用者:報告只寫「等對象」看不出在等誰)。
    2026-12-25:廣場裡已經有對象、只是這輪沒配成 → 要寫清楚,不能寫成還在等。"""
    sex, mix = "♀" if pig["sex"] == "♂" else "♂", is_mix(pig["bType"])
    mate = next((p for p in waiting(st, sex) if good(pig["bType"], p["bType"])), None) if st else None
    if mate:
        return f"對象已經在廣場:{mate['name']} no{mate['no']} {sex},還沒配成,下次巡場再配" + (f"(目標 {goal_text()})" if mix else "")
    who = (f"等一頭雜種豬 {sex}(任何顏色),要配{goal_text()}" if mix
           else f"等一頭 {sex}(不是雜種豬、和牠沒有配方的品種),要配出雜種豬")
    m = pen_mate(pig, pen)
    who += f";小屋裡最快的是 {m}" if m else ";小屋裡目前沒有合適的" if pen else ""
    who += f";已等 {minutes(pig['since'], now) / 60:.1f} 小時"
    if not mix:
        end = dt.datetime.strptime(pig["since"], "%Y-%m-%d %H:%M") + dt.timedelta(hours=WAIT_H)
        who += f",等到 {end:%m-%d %H:%M} 還沒有就出貨"
    return who


def decide(pig, row, count, st, now=None, pen=()):
    """→ (動作, 原因)。動作:wait / ship / drop(不再管這頭)。pig 會被更新。"""
    if row is None or row.get("isAlive") not in ("1", None):
        pig.setdefault("missing", stamp(now))
        h = minutes(pig["missing"], now) / 60
        return ("drop", "已經不在廣場") if h >= GONE_H else ("wait", f"廣場讀不到牠(已 {h:.1f} 小時)")
    pig.pop("missing", None)
    if row.get("place") in ("0", "1"):
        return "drop", "使用者移回小屋了"
    if (row.get("isPair") == "1" or used(row)) and not pig.get("paired"):
        return "drop", "已經被配過了(使用者配的,或被別的玩家租走)"      # 之後由 codex_breed.spent 出貨
    if pig.get("paired"):
        m = minutes(pig["paired"], now)
        if pig["sex"] == "♂":
            return ("ship", "配完了") if m >= MALE_MIN else ("wait", f"配種中,約 {MALE_MIN - m:.0f} 分後可出貨")
        left = birth_min(pig) + 1 - m
        if left > 0 and not pig.get("born"):
            return "wait", f"懷孕中,約 {left:.0f} 分後生"
        if row.get("isPair") == "1":              # 還在上面那一排 = 小豬還沒接出來
            return "wait", "生了,等著把小豬接出來"
        return "ship", "生完了"
    if not active(st) or not pig.get("sell") and not needed(pig["bType"], pig["sex"]):
        return "ship", "雜種豬能配出的都收集到了(或已關閉),不用再配"
    if is_mix(pig["bType"]) and not pig.get("sell"):
        return "wait", wait_text(pig, pen, now, st)
    h = minutes(pig["since"], now) / 60
    if count and count[0] >= count[1]:
        return "ship", f"廣場滿了({count[0]}/{count[1]}),先讓出一格"
    if h >= WAIT_H:
        return "ship", f"等了 {WAIT_H} 小時沒有對象"
    if pig.get("sell"):                           # 活動豬、隱藏中間豬:腳本不會配,留一天給使用者
        return "wait", f"腳本不會配這種豬,放滿 {WAIT_H} 小時就出貨"
    return "wait", wait_text(pig, pen, now, st)


def next_pair(st, rows):
    """下一組要配的 (公, 母);雜種 × 雜種優先,等最久的優先。沒有 → None。"""
    def free(p):
        r = rows.get(p["no"])
        return r and r.get("place") == "2" and r.get("isPair") != "1" and not used(r) and r.get("isAlive") in ("1", None)
    c = [(m, f) for m in waiting(st, "♂") for f in waiting(st, "♀") if good(m["bType"], f["bType"]) and free(m) and free(f)]
    c.sort(key=lambda x: (not is_mix(x[0]["bType"]), x[0]["since"], x[1]["since"]))
    return c[0] if c else None


def report_lines():
    """日報用:目前自動配種的情況(一行)。"""
    st = load()
    if st["mode"] != "on" or not (st["pigs"] or st["pairs"]):
        return []
    preg = [p["name"] for p in st["pigs"] if p.get("paired") and p["sex"] == "♀"]
    wait = [f"{p['name']} {p['sex']}({wait_text(p, st=st)})" for p in waiting(st)]
    return [f"  自動配種:已配 {st['pairs']} 組、生了 {st['born']} 頭" + (f";懷孕中 {'、'.join(preg)}" if preg else "") + (f";{'、'.join(wait)}" if wait else "")]


# ---------- 以下會碰遊戲 ----------
def on_screen(C, img, name, box):
    import cv2
    x0, y0, x1, y1 = box
    return img is not None and cv2.minMaxLoc(cv2.matchTemplate(
        img[y0:y1, x0:x1], C.imread(os.path.join(C.TPL, name)), cv2.TM_CCOEFF_NORMED))[1] >= 0.85


def asking(C, img):
    """畫面上是不是「要讓這兩頭配種嗎?」視窗。"""
    return on_screen(C, img, "breed_ask.png", (230, 980, 670, 1100))


def born(C, img):
    """畫面上是不是「小豬誕生」視窗。"""
    return on_screen(C, img, "breed_born.png", (300, 340, 600, 490))


class Plaza:
    def __init__(self, RT):
        import mumu_pig_state as M
        from mumu_poop import ensure_root, heap_regions, read
        self.RT, self.C, self.M, self.read = RT, RT.C, M, read
        self.p = ensure_root()
        self.regs = heap_regions(self.p)

    def rows(self):
        import plaza
        gone = plaza.shipped()                    # 已出貨、記憶體還留著舊資料的不算(不然 sprites() 頭數對不上)
        return {k: r for k, r in self.M.rows(self.p, self.regs).items() if k not in gone}

    def count(self):
        """現在畫面(廣場分頁)的「N/M 頭」→ N;讀不到 → None。"""
        import plaza
        img = self.C.screen()
        if img is None or not self.C.tab_on(img, "plaza"):
            return None
        self.C.imwrite(plaza.COUNT_SHOT, img)
        r = plaza.count_in(plaza.COUNT_SHOT)
        return r[0] if r else None

    def sprites(self):
        """{no: sprite 位址}(tag 順序 = no 順序,同小屋)。"""
        here = {k: r for k, r in self.rows().items() if r.get("place") == "2"}
        sp = self.M.sprites(self.p, self.regs)
        pairs = self.M.link(sp, here)
        return {int(pairs[id(s)]["no"]): s["addr"] for s in sp if id(s) in pairs}

    def look(self):
        """rows() 加上位置判斷:在配種區(上面那一排)的 isPair 改成 1。要多掃一次記憶體,約 5 秒。"""
        rs = self.rows()
        for no, a in self.sprites().items():
            if no in rs and self.pos(a)[1] < MATE_Y:
                rs[no]["isPair"] = "1"
        return rs

    def pos(self, a):
        x, y = struct.unpack("<ff", self.read(self.p, a + 0x50, 8))
        return self.M.S * x + self.M.PEN_DX, 1600 - self.M.S * y + self.M.PEN_DY

    def shift(self, a):
        layer = struct.unpack("<Q", self.read(self.p, a + self.C.mumu_poop.PARENT_OFF, 8))[0] & self.C.mumu_poop._PTR
        return self.C.shift_now(self.p, layer)

    def touch(self, act, x, y):
        self.C.adb("shell", "input", "motionevent", act, str(int(x)), str(int(y)))

    def slide(self, x0, x1, y):
        """慢慢拖、停住再放開(不要有慣性)。"""
        self.touch("DOWN", x0, y)
        for i in range(1, 9):
            self.touch("MOVE", x0 + (x1 - x0) * i / 8, y)
            time.sleep(0.04)
        time.sleep(0.5)
        self.touch("UP", x1, y)
        time.sleep(1.2)

    def grab(self, a, tx, ty):
        """按住這頭往 (tx,ty) 動一點點,確定抓到的是牠(不是空地)→ 起點 (sx,sy);沒抓到會放開 → None。"""
        sh = self.shift(a)
        x, y = self.pos(a)
        self.tries = getattr(self, "tries", -1) + 1
        dx, dy = GRABS[self.tries % len(GRABS)]
        sx, sy = x + sh + dx, y + dy
        if not 25 <= sx <= 875:
            return None                           # 不在畫面裡:豬自己會走,下次再試
        self.touch("DOWN", sx, sy)
        time.sleep(0.3)
        x0, y0 = self.pos(a)
        for j in range(1, 7):
            self.touch("MOVE", sx + (tx - sx) * .03 * j, sy + (ty - sy) * .03 * j)
            time.sleep(0.12)
            if abs(self.shift(a) - sh) > 6:
                break                             # 畫面在捲 = 按到空地
            x, y = self.pos(a)
            if abs(x - x0) + abs(y - y0) >= 12:
                self.tries -= 1                   # 這個位置抓得到 → 下次還用它
                return sx, sy
        self.touch("UP", sx, sy)
        time.sleep(0.8)
        return None

    def take_born(self):
        """出貨拖曳點到快生的母豬會跳「小豬誕生」擋住畫面(2026-12-23 兩帳號各一次)→ 收進等待進貨。有處理 → True。"""
        C = self.C
        if not born(C, C.screen()):
            return False
        C.tap(*BORN_WAIT)                         # 右邊是競拍,不按
        time.sleep(2.5)
        C.tap(*LIST_X)                            # 選完會打開等待進貨清單 → 關掉
        time.sleep(1.5)
        print("出貨途中跳出「小豬誕生」,已收進等待進貨")
        return True

    def drag_truck(self, no):
        """把 no 拖上卡車 → 出貨鈕位置;沒成功 → None。"""
        a = self.sprites().get(no)
        if a is None:
            self.why = "廣場上找不到牠的圖(sprite)"
            return None
        for _ in range(5):                        # 豬在走動,常常第一下抓不到 → 同一輪多抓幾下
            x = self.pos(a)[0]                    # 公豬在左、母豬在右,不在畫面裡就先捲;最多 590,卡車才還在畫面裡
            self.view(a, min(590, 90 - x) if x < -360 else 830 - x if x > 380 else 450)
            tx, ty = min(870, 280 + self.shift(a)), 440                # 卡車在圖層 x = 280
            s = self.grab(a, tx, ty)
            if s:
                break
            time.sleep(1)
            self.take_born()                      # 沒抓到時放開 = 點一下,可能點開了小豬誕生
        else:
            self.why = f"抓不到牠(位置 {self.pos(a)[0]:.0f},{self.pos(a)[1]:.0f},畫面捲動 {self.shift(a):.0f})"
            return None
        for i in range(2, 11):
            self.touch("MOVE", s[0] + (tx - s[0]) * i / 10, s[1] + (ty - s[1]) * i / 10)
            time.sleep(0.08)
        time.sleep(0.3)
        self.touch("UP", tx, ty)
        time.sleep(2)
        btn = self.RT.ship_dialog(self.C.screen())
        if not btn:
            self.why = "拖到卡車後沒出現出貨視窗"
            self.take_born()
        return btn

    def ship_fail(self, pig, why):
        """廣場出貨失敗 → 印出卡在哪一步、存當下畫面(2026-12-23 使用者要求:失敗要查得到原因)。"""
        path = os.path.join("debug", "shipfail", f"{time.strftime('%m%d_%H%M%S')}_plaza_no{pig['no']}.png")
        img = self.C.screen()
        if img is not None:
            os.makedirs(os.path.join(HERE, "debug", "shipfail"), exist_ok=True)
            self.C.imwrite(os.path.join(HERE, path), img)
        print(f"廣場出貨失敗原因 no{pig['no']}:{why}(截圖 {path})")
        return None

    def truck_back(self, max_s=75):
        """出貨後卡車會開走一陣子,回來前拖上去沒反應 → 等到畫面上有卡車。"""
        import cv2
        C, t0 = self.C, time.time()
        while True:
            img = C.screen()
            if img is not None and cv2.minMaxLoc(cv2.matchTemplate(img[250:600], self.RT.TPL_TRUCK, cv2.TM_CCOEFF_NORMED))[1] >= 0.8:
                return True
            if time.time() - t0 > max_s:
                return False
            if img is not None and C.popup(img) is not None:
                C.dismiss(img)
            time.sleep(4)

    def ship(self, pig):
        """從廣場出貨。成功 → 收入(讀不到點數 → 0);失敗 → None。呼叫端要先在廣場分頁。"""
        RT, C = self.RT, self.C
        if not self.truck_back():
            return self.ship_fail(pig, "等 75 秒卡車還沒回來")
        import plaza
        self.take_born()
        pt0, n0 = RT.pt_now(), self.count()
        for _ in range(5):
            btn = self.drag_truck(pig["no"])
            if btn:
                break
            if C.goto_tab("plaza") is None:
                return self.ship_fail(pig, f"{self.why};之後切不回廣場分頁")
            time.sleep(4)
        else:
            return self.ship_fail(pig, f"試 5 次都沒成功,最後一次:{self.why}")
        for i, (xy, lo, hi) in enumerate(((btn, 7, 12), (RT.SHIP_CLOSE, 2, 5), (RT.SHIP_OK, 2, 4))):   # 同 routine.ship
            C.tap(*xy)
            RT.settle(lo, hi, f"plaza{i}")
        for _ in range(4):
            if C.goto_tab("plaza") is not None:
                r = self.rows().get(pig["no"])
                pt1 = RT.pt_now()
                sold = r is None or r.get("isAlive") not in ("1", None)
                if not sold and None not in (pt0, pt1, n0) and pt1 > pt0:
                    # 2026-12-24 no282:賣掉了(+350pt、廣場 2 → 1 頭),記憶體只剩舊資料 → 被當成失敗。改看畫面
                    n1 = self.count()
                    sold = n1 is not None and n1 < n0
                if sold:
                    plaza.save_shipped(pig["no"])
                    RT.note_codex_pending(pig["bType"])
                    return pt1 - pt0 if pt0 is not None and pt1 is not None and 0 < pt1 - pt0 <= 100000 else 0
            time.sleep(4)
        return self.ship_fail(pig, "按完出貨鈕,豬還在記憶體裡,廣場頭數或點數也沒變")

    def no_rent(self, no):
        """「雄豬管理」把這頭公豬的「接受外部租借」取消(不然可能先被別的玩家租走,租過就不能配)。
        2026-12-23:02:51 沒取消成(當時沒存截圖;多半是臨時跳出的通知吃掉第一下)→ 每一步先認出畫面才按,最多重來 3 次。
        2026-12-27:清單第一列是使用者「已經配種」的牛仔豬,點開的是沒有打勾格的資料視窗 → 關掉、試下一列(以前直接放棄,no326 卡 10 次)。"""
        C = self.C
        rent = lambda: (self.rows().get(no) or {}).get("isRental")
        ticked = lambda b: int(((b[:, :, 2] > 180) & (b[:, :, 1] < 90)).sum()) > 60
        box = lambda img: img[830:885, 225:280].astype(int)
        listed = lambda img: on_screen(C, img, "boar_list.png", (280, 310, 620, 430))
        opened = lambda img: on_screen(C, img, "boar_rent.png", (330, 790, 590, 920))
        front = lambda img: listed(img) and img[330:400, 100:300].mean() > LIST_LIT      # 清單在最上層(上面蓋著資料視窗時標題會變暗,listed 還是認得)
        for t in range(3):
            if rent() != "1":
                break
            if t:
                C.goto_tab("plaza")               # 順便關掉擋住的通知
            C.tap(730, 1375)
            time.sleep(1.6)
            for i in range(4):
                img, y = C.screen(), 660 + 141 * i
                if not front(img) or img[y + 40, 500, 0] > 120:      # 清單沒開 / 沒有這一列(有豬的列是金黃色)
                    break
                C.tap(450, y)
                time.sleep(1.6)
                img = C.screen()
                if not opened(img):
                    if not front(img):            # 已經配種的:點視窗外面關掉
                        C.tap(*C.TAB_XY["plaza"])
                        time.sleep(1.6)
                    continue
                tick = ticked(box(img))
                self.rent_ok(tick)
                if not tick:
                    continue
                if rent() != "1":
                    break
                time.sleep(2)                     # 記憶體可能慢一點才更新
                if rent() != "1":
                    break
                C.tap(450, y)                     # 按到別頭 → 改回來
                time.sleep(1.6)
                img = C.screen()
                if opened(img):
                    self.rent_ok(not ticked(box(img)))
            img = C.screen()
            if rent() == "1":
                C.imwrite(RENT_SHOT, img)
            for _ in range(3):                    # 上面還蓋著資料視窗時,第一下只關得掉那一層;清單沒關的話 goto_tab 看不出來
                if not listed(img):
                    break
                C.tap(745, 365)                   # 雄豬管理的 X
                time.sleep(1.2)
                img = C.screen()
            C.goto_tab("plaza")
        return rent() == "0"

    def rent_ok(self, toggle):
        """公豬資料視窗:要改就先按打勾格,再按 OK。"""
        if toggle:
            self.C.tap(252, 857)
            time.sleep(0.8)
        self.C.tap(450, 975)
        time.sleep(1.8)

    def view(self, a, want):
        """把畫面捲到圖層位移 = want(2026-12-22 實測範圍 225~675,平常 450;拖多少就捲多少)。"""
        d = max(225, min(675, want)) - self.shift(a)
        if abs(d) > 15:
            self.slide(450 - d / 2, 450 + d / 2, 560)

    def carry(self, a, goal, steps=12):
        """抓住 a,一步步拖到 goal()(每步重算,對方會走動)再放開。沒抓到 → False。"""
        for _ in range(3):
            s = self.grab(a, *goal())
            if s:
                break
            time.sleep(0.8)
        else:
            return False
        for i in range(2, steps + 1):
            tx, ty = goal()
            self.touch("MOVE", s[0] + (tx - s[0]) * i / steps, s[1] + (ty - s[1]) * i / steps)
            time.sleep(0.06)
        time.sleep(0.25)
        tx, ty = goal()
        self.touch("MOVE", tx, ty)
        self.touch("UP", tx, ty)
        return True

    def pair(self, m, f):
        """pair_once 沒配成 → 切到圖鑑再回來(豬會醒、站開)當場再試,最多 3 回。
        2026-12-25(使用者:避免沒配成):以前要等 45 分後的下次巡場;12-22~12-25 沒配成的 3 次,之後再試都成功。"""
        t0, whys = time.time(), []
        for i in range(3):
            self.why = ""
            r = self.pair_once(m, f)
            if r == "dialog":
                self.why = f"跳出沒看過的視窗(截圖 {self.keep_shot(m, f)})"
            if r != "retry":
                return r
            whys.append(self.why)
            print(f"配對第 {i + 1} 回沒成功:{self.why}")
            if i == 2 or time.time() - t0 > PAIR_S:
                break
            self.C.goto_tab("codex")
            if self.C.goto_tab("plaza") is None:
                whys.append("切不回廣場")
                break
            time.sleep(1.5)
        self.why = f"當場試了 {len(whys)} 回,最後:{whys[-1]}(截圖 {self.keep_shot(m, f)})"
        return "retry"

    def keep_shot(self, m, f):
        """沒配成的畫面另存一份帶時間的 → 路徑。PAIR_SHOT 下次配種就蓋掉:2026-12-28 00:45 沒看過的視窗因此查不到是什麼。"""
        path = os.path.join("debug", "pairfail", f"{time.strftime('%m%d_%H%M%S')}_no{m}_no{f}.png")
        img = self.C.screen()
        if img is not None:
            os.makedirs(os.path.join(HERE, "debug", "pairfail"), exist_ok=True)
            self.C.imwrite(os.path.join(HERE, path), img)
        return path

    def pair_once(self, m, f):
        """把公豬 m 拖到母豬 f 身上。→ "ok" / "retry"(這輪沒配成)/ "dialog"(跳出沒看過的視窗,已存 PAIR_SHOT)。
        公豬在柵欄左邊(圖層 x < 0)、母豬在右邊,常常離太遠沒辦法同時在畫面裡 → 先把公豬抱到柵欄旁邊。"""
        C = self.C
        no_grab = far = no_ask = 0                # 2026-12-25:沒配成要查得到卡在哪一步(self.why)
        for _ in range(7):
            sp = self.sprites()
            am, af = sp.get(m), sp.get(f)
            if am is None or af is None:
                self.why = f"廣場上找不到 no{m if am is None else f} 的圖(sprite)"
                return "retry"
            mx, fx = self.pos(am)[0], self.pos(af)[0]
            if fx - mx > 640:
                self.view(am, 110 - mx)
                self.carry(am, lambda: (min(860, -90 + self.shift(am)), 1000))
                time.sleep(1.2)
                mx, fx = self.pos(am)[0], self.pos(af)[0]
                if fx - mx > 740:                 # 2026-12-26 no316 × no305:母豬睡在最右邊不動,公豬貼著柵欄還是太遠 → 把母豬也抱過來
                    self.view(af, 800 - fx)
                    self.carry(af, lambda: (130 + self.shift(af), 1000))
                    time.sleep(1.2)
                    mx, fx = self.pos(am)[0], self.pos(af)[0]
                if fx - mx > 740:
                    far += 1
                    if far >= 3:                  # 別把時間用光,留給 pair() 切頁叫醒豬再試
                        break
                    continue
            self.view(am, 450 - (mx + fx) / 2)    # 兩頭置中
            if not self.carry(am, lambda: (self.pos(af)[0] + self.shift(am) + 15, self.pos(af)[1] + 20)):
                no_grab += 1
                time.sleep(1.5)
                continue
            time.sleep(2)
            img = C.screen()
            C.imwrite(PAIR_SHOT, img)
            if asking(C, img):
                C.tap(*ASK_YES)
                for _ in range(4):
                    time.sleep(2.5)
                    if min(self.pos(am)[1], self.pos(af)[1]) > 0 and max(self.pos(am)[1], self.pos(af)[1]) < MATE_Y:
                        C.imwrite(DONE_SHOT, C.screen())
                        return "ok"
                img = C.screen()
                C.imwrite(DONE_SHOT, img)
                return "dialog"                   # 按了「好」卻沒看到配對 → 看 DONE_SHOT
            if img[560:1400].mean() < 0.8 * getattr(self, "bright", 0):      # 背景變暗 = 有視窗
                return "dialog"
            no_ask += 1
            time.sleep(1.5)
        self.why = f"沒配成的原因:抓不到公豬 {no_grab} 次、離太遠抱不過來 {far} 次、放到母豬身上沒跳出視窗 {no_ask} 次"
        return "retry"


    def queue(self):
        """「等待進貨的小豬」排了幾頭;讀不到 → None。"""
        import plaza, re
        C = self.C
        C.tap(*LIST_BTN)
        time.sleep(1.8)
        C.imwrite(BORN_SHOT, C.screen())
        n = next((int(m.group(1)) for _, y, x in plaza.ocr_lines(BORN_SHOT) if 550 < y < 680 and (m := re.search(r"([0-3])/3", x))), None)
        C.tap(*LIST_X)
        time.sleep(1)
        return n

    def deliver(self, no):
        """點冒愛心的母豬,把小豬放進等待進貨。→ "ok" / "full"(已經排 3 頭,先不接)/ "retry"。"""
        C = self.C
        n = self.queue()
        if n is None or n >= 3:
            return "retry" if n is None else "full"
        for _ in range(3):
            a = self.sprites().get(no)
            if a is None:
                return "retry"
            self.view(a, 450 - self.pos(a)[0])
            C.tap(int(self.pos(a)[0] + self.shift(a)), int(self.pos(a)[1] + 30))
            time.sleep(2.2)
            img = C.screen()
            C.imwrite(BORN_SHOT, img)
            if born(C, img):
                C.tap(*BORN_WAIT)
                time.sleep(2.5)
                C.tap(*LIST_X)                    # 選完會打開等待進貨清單 → 關掉
                time.sleep(1.5)
                return "ok" if self.pos(a)[1] >= MATE_Y or not born(C, C.screen()) else "retry"
            C.goto_tab("plaza")                   # 還沒生:點到的是「生產還需時間」面板 → 關掉
        return "retry"


def seen(row):
    return "|".join(str((row or {}).get(k)) for k in ("place", "isPair", "bleedno", "isRental", "growthdate"))


def adopt(st, ps, rows):
    """「放進廣場後畫面不對」的豬(plaza_state 的 unsure):其實已在廣場 → 補登成巡場放的;還在小屋或已不在 → 不用再確認。會改 st、ps,回傳要印的行。
    2026-12-27:牛仔豬 no319 進了廣場卻記成失敗 → 被當成使用者放的,沒取消租借、沒配種、也不會賣。"""
    out = []
    for k, u in list(ps.get("unsure", {}).items()):
        no, r = int(k), rows.get(int(k))
        if r is not None and r.get("place") not in ("0", "1", "2"):
            continue
        ps["unsure"].pop(k)
        if r is None or r["place"] != "2" or r.get("isAlive") not in ("1", None):
            continue
        ps.get("fail", {}).pop(k, None)
        ps.setdefault("log", []).append(f"{u['at']} {u['name']}{'♂' if u['sex'] == '♂' else ''} no{no}")
        if u.get("auto") and no not in st["done"] and all(p["no"] != no for p in st["pigs"]):
            st["pigs"].append(dict(no=no, name=u["name"], bType=u["bType"], sex=u["sex"], rare=u["rare"], since=u["at"]))
        st["log"].append(f"{stamp()} 補登 {u['name']} no{no} {u['sex']}(上次放進廣場時畫面不對,其實有進去)")
        out.append(f"自動配種:{u['name']} no{no} {u['sex']} 上次其實有放進廣場,已補登")
    return out


def tend(RT, act=True, pen=()):
    """到廣場配種、把配完的出貨。回傳要印的行。"""
    import plaza
    C, st, out, t0 = RT.C, load(), [], dt.datetime.now()
    late = lambda: (dt.datetime.now() - t0).total_seconds() > BUDGET
    unsure = act and RT._jload(RT.PLAZA_STATE, {}).get("unsure")
    if not st["pigs"] and not unsure:
        return out
    if C.goto_tab("plaza") is None:
        return ["自動配種:切不到廣場,下次再看"]
    time.sleep(1)
    img = C.screen()
    C.imwrite(plaza.COUNT_SHOT, img)
    count = plaza.count_in(plaza.COUNT_SHOT)
    pz = Plaza(RT)
    pz.bright = float(img[560:1400].mean())
    rows = pz.look()
    if unsure:
        ps = RT._jload(RT.PLAZA_STATE, {})
        out += adopt(st, ps, rows)
        save(st)
        RT._save_plaza(ps)
    if act:
        for p in waiting(st, "♂"):
            if (rows.get(p["no"]) or {}).get("isRental") == "1":
                if pz.no_rent(p["no"]):
                    p.pop("rent_fail", None)
                    st["log"].append(f"{stamp()} {p['name']} no{p['no']} ♂ 已取消接受租借")
                    continue
                p["rent_fail"] = p.get("rent_fail", 0) + 1
                x = f"{p['name']} no{p['no']} ♂ 取消接受租借沒成功(第 {p['rent_fail']} 次)"
                out.append(f"自動配種:{x},下次再試")
                if p["rent_fail"] % FAIL_AI == 0:
                    out.append(f"需要AI:{x},看 {RENT_SHOT}(breed.py)")
        import pill
        medicine = lambda: out.extend(pill.medicate(RT, pz, st, rows, lambda p: pill.mix_gender(st, p, pen), late))
        medicine()                                # 2026-12-23:懷孕中的先餵生產藥,再接生
        for p in [p for p in st["pigs"] if p.get("paired") and p["sex"] == "♀" and minutes(p["paired"]) > early_min(p)
                  and (rows.get(p["no"]) or {}).get("isPair") == "1"]:
            r = pz.deliver(p["no"])
            tag = f"{p['name']} no{p['no']} ♀"
            if r == "ok":
                p["born"] = True
                st["born"] += 1
                rows[p["no"]]["isPair"] = "0"
                out.append(f"自動配種:{tag} 生了小豬,已排隊等進小屋")
                st["log"].append(f"{stamp()} {tag} 生了小豬")
            elif r == "full":
                out.append(f"自動配種:{tag} 生了,但等待進貨已排滿 3 頭,下次再接")
            elif minutes(p["paired"]) > birth_min(p):
                p["birth_fail"] = p.get("birth_fail", 0) + 1
                out.append(f"自動配種:{tag} 小豬還沒接出來(第 {p['birth_fail']} 次沒成功,下次再試)")
                if p["birth_fail"] % FAIL_AI == 0:
                    out.append(f"需要AI:{tag} 接小豬連續失敗 {p['birth_fail']} 次(看 {BORN_SHOT},breed.py)")
            save(st)
        for _ in range(2):                        # 一輪最多配兩組
            two = next_pair(st, rows) if active(st) and not late() else None
            if not two:
                break
            m, f = two
            tag = f"{m['name']} no{m['no']} ♂ × {f['name']} no{f['no']} ♀"
            r = pz.pair(m["no"], f["no"])
            if r != "ok":
                st["fail"] += 1
                how = pz.why if r == "dialog" else f"沒配成:{pz.why}"
                out.append(f"自動配種:{tag} {how}(第 {st['fail']} 次,下次再試)")
                st["log"].append(f"{stamp()} {tag} {how}")
                if st["fail"] % FAIL_AI == 0:
                    out.append(f"需要AI:自動配種連續失敗 {st['fail']} 次:{tag} {how}(breed.py)")
                C.goto_tab("plaza")
                break
            m["paired"] = f["paired"] = stamp()
            m["mate"], f["mate"] = f["no"], m["no"]
            st["fail"], st["pairs"] = 0, st["pairs"] + 1
            goal = f"可能是{goal_text()}(各 20%)" if is_mix(m["bType"]) else "會生雜種豬"
            out.append(f"自動配種:配對成功 {tag},{goal}")
            st["log"].append(f"{stamp()} 配對 {tag}")
            save(st)
            if C.goto_tab("plaza") is None:
                break
            rows = pz.look()
        medicine()
    for pig in list(st["pigs"]):
        row = rows.get(pig["no"])
        tag = f"{pig['name']} no{pig['no']} {pig['sex']}"
        if seen(row) != pig.get("seen"):          # 欄位一變就記下來(看生產後長怎樣)
            pig["seen"] = seen(row)
            st["log"].append(f"{stamp()} {tag} place|isPair|bleedno|isRental|growthdate = {pig['seen']}")
        do, why = decide(pig, row, count, st, pen=pen)
        if do == "ship" and act and pig["sex"] == "♀" and pig.get("paired") and not pig.get("born"):      # 2026-12-29:小豬在出貨途中、開小屋時就先收走了,以前沒記到
            pig["born"] = True
            st["born"] += 1
            out.append(f"自動配種:{tag} 生了小豬,已排隊等進小屋")
            st["log"].append(f"{stamp()} {tag} 生了小豬(別的步驟先收走的)")
        if do == "ship" and act and late():
            out.append(f"自動配種:{tag} {why},這輪時間不夠,下輪再出貨")
            continue
        if do == "ship" and act:
            got = pz.ship(pig)
            if got is None:
                pig["fail"] = pig.get("fail", 0) + 1
                out.append(f"自動配種:{tag} 要從廣場出貨但沒成功(第 {pig['fail']} 次,下次再試)")
                if pig["fail"] % FAIL_AI == 0:
                    out.append(f"需要AI:{tag} 從廣場出貨連續失敗 {pig['fail']} 次(breed.py)")
                C.goto_tab("plaza")
                continue
            count = (count[0] - 1, count[1]) if count else None
            out.append(f"廣場出貨 {pig['name']} no{pig['no']} ({pig['sex']})" + (f" +{got}pt" if got else ""))
        if do in ("ship", "drop") and act:
            st["pigs"].remove(pig)
            st["done"].append(pig["no"])
            st["log"].append(f"{stamp()} {'出貨' if do == 'ship' else '不管了'} {tag}:{why}")
            save(st)
        out.append(f"自動配種:{tag} {why}")
    if count:
        plaza.save_count(*count)
    if act:
        save(st)
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1:]
    st = load()
    if a and a[0] in ("on", "off"):
        st["mode"] = a[0]
        save(st)
    if not ({"--in-lock", "--look"} & set(a)):
        print(json.dumps(st, ensure_ascii=False, indent=1))
        return 0
    pen = next((json.loads(x[6:]) for x in a if x.startswith("--pen=")), [])      # 小屋現況(hourly.py 給)
    os.environ.pop("MUMU_DEV", None)              # 只有 BLUE
    sys.argv = sys.argv[:1]
    import routine as RT
    C = RT.C
    for k, f in (("TPL_TAB", "tab_pen.png"), ("TPL_NO", "btn_no.png"), ("TPL_PANEL", "panel_time.png")):
        setattr(C, k, C.imread(os.path.join(C.TPL, f)))
    RT.TPL_YES, RT.TPL_TRUCK = (C.imread(os.path.join(C.TPL, f)) for f in ("btn_yes.png", "truck.png"))
    mine = "--in-lock" not in a
    if mine:
        if os.path.exists(C.LOCK):
            print("遊戲使用中:", open(C.LOCK, encoding="utf-8").read())
            return 1
        open(C.LOCK, "w", encoding="utf-8").write(LOCK_TEXT)
    try:
        for x in tend(RT, act="--look" not in a, pen=pen):
            print(x)
        ok = RT.to_pen()
        if not ok:
            print("需要AI:看完廣場後回不到小屋(breed.py)")
        pt = RT.pt_now() if ok else None
        if pt is not None:
            print(f"點數 {pt}")
        return 0
    finally:
        if mine and os.path.exists(C.LOCK) and open(C.LOCK, encoding="utf-8").read() == LOCK_TEXT:
            os.remove(C.LOCK)


if __name__ == "__main__":
    sys.exit(main())

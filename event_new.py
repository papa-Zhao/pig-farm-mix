r"""新活動豬(攻略資料沒有的編號)從抓到到登上圖鑑網站的流程(2026-12-23 使用者要求)。

  1 routine.py 看到沒資料的編號 → learn() 從遊戲自己的資料表讀(pig_table.py,2026-12-29),讀到就存進 event_pigs_web.json,這一輪就照著養
    遊戲寫「養成方法不明」、或 1.5 小時還讀不到 → 需要AI「新活動豬 #N」→ wake_ai.py 叫醒 AI 上 pigfarmmix.net 查(每個編號每帳號叫一次)
  2 查到 → add 存進 event_pigs_web.json,下一輪巡場就照攻略餵/放牧;查不到 → 先用保守預設值養,日報每天再查
  3 長成出貨後 → 遊戲「豬豬圖鑑 → Event」才有這隻 → game 讀名字/星數/飼料/放牧/時數並裁圖 → page 產生圖鑑網站的修改內容

  python event_new.py                     列出待辦:EVENT_SITE(今天要上網查的)、EVENT_GAME_blue/money(要開遊戲圖鑑的)、EVENT_PAGE(要登上網站的)
  python event_new.py js                  印出要在攻略站 #/list 頁面執行的 JS(唯讀)
  python event_new.py add 檔案.json       JS 的結果存檔後匯入;沒有列在結果裡的編號 = 攻略站還沒收錄,記「今天查過」
  python event_new.py game [money] [編號=第幾格]   開遊戲的 Event 圖鑑(自己等巡場、建/刪 lock)
  python event_new.py set 編號 name=… rare=3 foods=雜糧,紅薯 graze=0 hours=10 color=米色   看截圖更正文字辨識的結果
  python event_new.py page                印 PAGE_EDITS(首頁 index.html)、V3_EDITS(v3.html)給 edit_version,PAGE_FILES 給 publish_files
                                          (PAGE_FILES 也列出所有「遊戲裁圖和網站上那張不同」的豬,不只新活動豬,2026-12-28)
  python event_new.py paged [編號 …]      網站都改好之後執行:本機 圖鑑網站\ 的兩頁同步改、記完成、記下傳了哪些圖
  python event_new.py sync 檔案 …         從網站抓下來的 index.html / v3.html 蓋掉本機的(改網站之前先做,以網站為準)
攻略站對程式直接讀取回 403,只能用瀏覽器開;不要改標頭硬抓。
"""
import atexit, difflib, hashlib, json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
SHIPPED = os.path.join(HERE, "event_shipped.json")      # 每帳號出貨過的活動豬 {"blue": [pNo], "money": [pNo]}
STATE = os.path.join(HERE, "event_new.json")
WEB = os.path.join(HERE, "event_pigs_web.json")
SITE_HTML = os.path.join(HERE, "圖鑑網站", "index.html")
SITE_V3 = os.path.join(HERE, "圖鑑網站", "v3.html")       # 首頁可以切過去的另一頁,豬的資料自己存一份(2026-12-28 起兩頁一起登)
IMG = os.path.join(HERE, "codex_img")                      # 從遊戲裡裁的豬圖
PICS = os.path.join(HERE, "site_pics.json")               # 網站上現在是哪一張 {編號: 雜湊};"sent" = 最近一次 page 列出、還沒確認傳好的
FOODS = {"1": "雜糧", "2": "素食MIX", "3": "紅薯", "4": "玉米", "5": "草本飼料", "6": "橡子", "7": "高級MIX", "8": "松露"}
CODE = {v: k for k, v in FOODS.items()}
COLORS = {"肉色": "肉色", "灰色": "灰色", "米色": "米色", "粉紅": "粉紅色", "粉紅色": "粉紅色", "白色": "白色", "野豬": "野色", "野色": "野色", "特別": "特別"}
YOUNG = {700: "肉色", 704: "灰色", 708: "米色", 712: "粉紅色", 716: "白色", 720: "野色"}     # 小豬貼圖每 4 號一色
PRICE_GUESS = {4: 4500, 5: 8000, 6: 10000}     # 遊戲不寫售價基數;同星數活動豬的常見值,只給狩獵算淨利用,不寫進網站
WHY = "新活動豬 #"
ASK_AFTER = 90 * 60        # 秒:遊戲自己的資料表試這麼久都讀不到,才叫 AI(巡場 48 分一輪,每輪試兩次)


def _load(path, default):
    try:
        return json.load(open(path, encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def _save(path, obj):
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def state():
    return _load(STATE, {})


def now():
    return time.strftime("%Y-%m-%d %H:%M")


# ---- 巡場 / 叫醒用 ----
def full(e):
    """養法查到了(攻略站,或遊戲自己的資料表)。"""
    return e.get("site") or e.get("table")


def guess(pno):
    """這種豬的養法還是猜的,值得從遊戲的資料表讀 → True。遊戲寫「養成方法不明」的再讀也沒用。"""
    import event_pigs
    if int(pno) <= 0 or not event_pigs.is_event(pno) or state().get(str(int(pno)), {}).get("hidden"):
        return False
    b = next((r for r in event_pigs.rows() if r["pNo"] == int(pno)), None)
    return b is None or b.get("source") == "game" or (b.get("source") == "table" and not b["color"])


def learn(nos, sec=15):
    """從遊戲自己的資料表讀這幾種豬的養法 → 存起來,回傳讀到的 [品種]。攻略站之後查到的會蓋過去。"""
    import pig_table
    got, st = pig_table.find(nos, sec), state()
    new = {n: pig_table.row(r) for n, r in got.items()}
    for n in new:
        st.setdefault(str(n), {"first": now()})["table" if new[n] else "hidden"] = now()
    if new:
        _save(STATE, st)
    good = [b for b in new.values() if b]
    if good:
        put_rows(good)
    return good


def seen(pno, acct, tex=None):
    """登記這個編號;該為牠叫 AI 了 → True:這個帳號還沒叫過(叫醒成功由 mark_asked 記,被冷卻擋掉的下一輪會再叫),
    而且遊戲自己的資料表沒寫明,或試了 ASK_AFTER 還讀不到。"""
    st = state()
    e = st.setdefault(str(int(pno)), {"first": now()})
    a = e.setdefault("acct", {}).setdefault(acct, {})
    if not e.get("color") and tex is not None:
        e["color"] = YOUNG.get(700 + (int(tex) - 700) // 4 * 4)
    _save(STATE, st)
    tried = time.time() - time.mktime(time.strptime(e["first"], "%Y-%m-%d %H:%M"))
    return not a.get("asked") and bool(e.get("hidden") or tried >= ASK_AFTER)


def mark_asked(why, acct):
    """wake_ai.py 真的把 AI 叫起來時呼叫。"""
    nos = re.findall(WHY + r"(\d+)", why or "")
    if nos:
        st = state()
        for n in nos:
            st.setdefault(n, {"first": now()}).setdefault("acct", {}).setdefault(acct, {})["asked"] = now()
        _save(STATE, st)
    return nos


def on_page(pno, path=SITE_HTML):
    t = open(path, encoding="utf-8").read()
    return f'"no":{int(pno)}}}' in t or f"[{int(pno)},'" in t          # 後者 = 隱藏中間豬 800~805(網頁程式自己加的)


def shipped(pno, acct):
    """圖鑑 1-6 卷以外的豬出貨了:記下來讓網站勾「已收集」;圖鑑網站還沒有這隻(不管攻略有沒有)→ 登記,由日報加上去。"""
    done = _load(SHIPPED, {})
    if int(pno) not in done.setdefault(acct, []):
        done[acct].append(int(pno))
        _save(SHIPPED, done)
    st, n = state(), str(int(pno))
    if n not in st and on_page(pno):
        return
    e = st.setdefault(n, {"first": now()})
    for r in web_rows():
        if r["pNo"] == int(pno) and r.get("source") in ("site", "table"):
            e.setdefault(r["source"], now())
    e.setdefault("acct", {}).setdefault(acct, {}).setdefault("shipped", now())
    _save(STATE, st)


def web_rows():
    """event_pigs.rows() 合併用:攻略站查到的、和遊戲圖鑑讀到的品種(欄位同 pig_about)。"""
    return _load(WEB, [])


# ---- 攻略站 ----
def known():
    import mumu_pig_state
    return mumu_pig_state.breeds()


def todo():
    st, today = state(), time.strftime("%Y-%m-%d")
    site = [int(n) for n, e in st.items() if not full(e) and e.get("checked") != today]
    game = {a: [int(n) for n, e in st.items() if not e.get("game") and e.get("acct", {}).get(a, {}).get("shipped")] for a in ("blue", "money")}
    game["money"] = [n for n in game["money"] if n not in game["blue"]]
    # 第一次登上網站要有遊戲圖鑑的圖;之後攻略站才收錄的,再補一次最少餵食次數、售價
    # 首頁登了、v3 還沒有的也算
    page = [int(n) for n, e in st.items() if e.get("game") and (not e.get("page") or (e["page"] == "game" and full(e))
                                                                or (os.path.exists(SITE_V3) and not on_page(n, SITE_V3)))]
    return site, game, page


def js():
    st = state()
    nos = sorted(int(n) for n, e in st.items() if not e.get("site"))
    top = max([n for n, b in known().items() if b.get("source") not in ("game", "table")] or [0])
    return ("(()=>{const t=document.querySelector('table'),L=t&&angular.element(t).scope().pigListOriginal;"
            "if(!L||L.length<600)return 'NOT_READY';"
            f"const w={json.dumps(nos)};"
            f"return JSON.stringify(L.filter(x=>w.includes(x.pNo)||x.pNo>{top}).map(x=>({{pNo:x.pNo,name:x.name,rare:x.rare,"
            "color:x.color_text,eatable:x.eatable.join(''),eat_times:x.eat_times,exact:x.eat_times_status===21,"
            "graze:x.isExer,eatable_time:x.eatable_time,lifespan:x.lifespan,price:x.price,place:x.arrival_place})))})()")


NAME_OK = re.compile(r"^[\w・··.、()()/ -]{1,24}$")


def convert(x):
    """攻略站一列 → pig_about 格式;欄位不合理就丟 ValueError(這些字會進公開網頁和餵食規則)。"""
    foods = "".join(dict.fromkeys(str(x["eatable"])))
    r = dict(pNo=int(x["pNo"]), name=str(x["name"]).strip(), rare=int(x["rare"]), eatable=foods, eat_times=int(x["eat_times"]),
             eat_max=int(x["eat_times"]) if x.get("exact") and int(x["eat_times"]) > 0 else None,
             eatable_time=float(x["eatable_time"] or 0) or 58 / 60, isExer=1 if x["graze"] else 0, lifespan=float(x["lifespan"]),
             no_young="", list="0 0 0", price=int(x["price"]), rank="", color=COLORS.get(x.get("color"), ""), special=0, event=True,
             foods_zh=[FOODS[c] for c in foods if c in FOODS], place=[int(p) for p in x.get("place") or []], source="site")
    if not (NAME_OK.match(r["name"]) and 0 < r["pNo"] < 100000 and 0 <= r["rare"] <= 6 and set(foods) <= set(FOODS)
            and 0 <= r["eat_times"] <= 30 and 0 < r["lifespan"] <= 100 and 0 <= r["price"] <= 50000):
        raise ValueError(f"欄位不合理:{x}")
    return r


def put_rows(new):
    rows = {r["pNo"]: r for r in web_rows()}
    rows.update({r["pNo"]: r for r in new})
    _save(WEB, [rows[k] for k in sorted(rows)])
    import event_pigs
    event_pigs._cache.pop("rows", None)             # 同一支程式接著就要用新的養法


def cmd_add(path):
    data = _load(path, None)
    if isinstance(data, str):                       # 瀏覽器工具會把結果再包一層字串
        data = json.loads(data)
    if not isinstance(data, list):
        print("檔案不是 JS 印出的清單(NOT_READY = 頁面還沒載完,等幾秒重跑),沒有匯入")
        return 1
    st, good = state(), []
    for x in data:
        try:
            good.append(convert(x))
        except (KeyError, TypeError, ValueError) as e:
            print(f"略過一筆:{e}")
    if good:
        put_rows(good)
    found = {r["pNo"] for r in good}
    for n, e in st.items():
        if int(n) in found:
            e["site"] = now()
        if not e.get("site"):
            e["checked"] = time.strftime("%Y-%m-%d")
    _save(STATE, st)
    print("攻略站有資料:" + ("、".join(f"#{r['pNo']}{r['name']}" for r in good) or "沒有新的"))
    print("還沒收錄(明天日報再查):" + ("、".join("#" + n for n, e in st.items() if not full(e)) or "無"))
    return 0


# ---- 遊戲的 Event 圖鑑 ----
EVENT_TAB = (775, 1350)


def cell_xy(k):
    return (285, 635)[k % 2], (480, 758, 1035)[k // 2]


def ocr(img, name):
    import clean as C
    path = os.path.join(HERE, "captures", name)
    C.imwrite(path, img)
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "ocr_boxes.ps1"),
                        "-img", path], capture_output=True, timeout=60)
    out = []
    for ln in r.stdout.decode("utf-8", "replace").splitlines():
        if m := re.match(r"(\d+),(\d+),\d+,\d+\t(.*)", ln):
            out.append((int(m[1]), int(m[2]), re.sub(r"\s+", "", m[3])))
    return out


def stars(img):
    """詳細視窗上方的星星:有色(紅/藍)的個數。"""
    import cv2
    import numpy as np
    z = img[378:430, 250:650].astype(int)
    b, r = z[:, :, 0], z[:, :, 2]
    blue, red = (b - r > 60), (r - b > 70) & (z[:, :, 1] < 160)
    n, _, stt, _ = cv2.connectedComponentsWithStats((blue | red).astype(np.uint8), connectivity=8)
    return sum(1 for i in range(1, n) if stt[i, 4] >= 300)


def parse_detail(img, lines):
    """詳細視窗 → {name, rare, foods, graze, hours};讀不出的是 None。"""
    pick = lambda x0, x1, y0, y1: "".join(t for x, y, t in sorted(lines) if x0 <= x < x1 and y0 <= y < y1)
    food, gz, hr = pick(225, 446, 895, 985), pick(557, 780, 895, 985), pick(225, 446, 1003, 1092)
    foods = [] if "不挑" in food else [f for f in CODE if f in food] or None
    m = re.search(r"([\d.]+)小", hr)
    return dict(name=pick(125, 775, 685, 740) or None, rare=stars(img) or None, foods=foods,
                graze=None if "放牧" not in gz else not re.search("不|免", gz), hours=float(m[1]) if m else None)


def detail_open(img):
    return img is not None and abs(img[1225, 450].astype(int) - (195, 255, 255)).max() < 25      # 視窗底色(淺黃)


def like(d, b):
    """這格是不是已知品種 b(名字辨識會錯字,所以連星數、時數一起比)。"""
    r = difflib.SequenceMatcher(None, d["name"] or "", b["name"]).ratio()
    return r >= 0.3 and d["rare"] == b["rare"] and d["hours"] == b["lifespan"]


def cmd_game(args):
    money = "money" in args
    acct = "money" if money else "blue"
    cells = {int(a.split("=")[0]): int(a.split("=")[1]) for a in args if re.fullmatch(r"\d+=\d+", a)}
    want = [n for n in todo()[1][acct] if not cells or n in cells]
    want += [n for n in cells if n not in want]
    if not want:
        print("沒有要讀的活動豬")
        return 0
    import daily_prep as DP
    os.environ["MUMU_DEV"] = "127.0.0.1:16416" if money else "127.0.0.1:16384"
    import clean as C
    import codex_sync as S
    lock = DP.ACC[acct]["lock"]
    for _ in range(60):
        info = DP.lock_info(lock)
        if not (info and "(自動)" in info[0]):
            break
        time.sleep(10)
    if DP.lock_info(lock):
        print(f"BUSY={acct}  lock 存在,這次不讀活動圖鑑,留給下次")
        return 1
    path = os.path.join(HERE, lock)
    open(path, "w", encoding="utf-8").write("AI巡場(活動圖鑑)")
    atexit.register(lambda: os.path.exists(path) and "活動圖鑑" in open(path, encoding="utf-8").read() and os.remove(path))
    C.subprocess.run([C.ADB, "connect", C.DEVICE], capture_output=True, timeout=20)
    C.TPL_TAB, C.TPL_NO, C.TPL_PANEL = (C.imread(os.path.join(C.TPL, f)) for f in ("tab_pen.png", "btn_no.png", "panel_time.png"))
    try:
        got = read_cells(C, S, want, cells)
    finally:
        if C.goto_tab("pen") is None:
            print("需要AI:讀完活動圖鑑回不到豬豬小屋(有視窗關不掉)")
    st = state()
    st_new = 0
    for n, (d, bgra) in got.items():
        out = os.path.join(HERE, "codex_img", f"{n}.png")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        S.cv2.imencode(".png", bgra)[1].tofile(out)
        e = st.setdefault(str(n), {"first": now()})
        e["game"] = d
        st_new += 1
        print(f"#{n} {d}  圖 codex_img\\{n}.png,詳細截圖 captures\\event_detail_{n}.png")
    _save(STATE, st)
    save_game_rows()
    for n in want:
        if n not in got:
            print(f"需要AI:#{n} 在 Event 圖鑑對不到是哪一格 → 看 captures\\event_cell_*.png,確定後 event_new.py game {'money ' if money else ''}{n}=第幾格")
    return 0 if st_new == len(want) else 1


def read_cells(C, S, want, cells):
    """從最後一格往前讀(圖鑑照進貨順序排,新的在最後)。回傳 {pNo: (詳細, 裁好的圖)}。"""
    if C.goto_tab("codex") is None:
        print("需要AI:圖鑑開不起來(有視窗關不掉)")
        return {}
    S.swipe(800, S.TAB_Y, 200, S.TAB_Y)
    S.tap(EVENT_TAB, 2)
    img = C.screen()
    m = next((re.search(r"(\d+)/(\d+)", t) for x, y, t in ocr(img, "event_page.png") if y > 1150 and re.search(r"\d+/\d+", t)), None)
    head = img[320, 450].astype(int)                               # Event 的紅色標題列(BGR),一般卷是米白
    if head[2] - head[0] < 60:
        print("需要AI:沒有切到 Event 圖鑑 → 看 captures\\event_page.png")
        return {}
    pages = int(m[2]) if m else 99
    if cells:                                                      # 手動指定格子:翻到那一格的頁(一次只能同一頁)
        pages = min(pages, (min(cells.values()) - 1) // 6 + 1)
    page = 1
    while page < pages and S.turn_page(C.screen, lambda: S.tap(S.NEXT_PAGE, 1.0)):
        page += 1
    if m and page < pages:
        print(f"需要AI:Event 圖鑑翻不到第 {pages} 頁")
        return {}
    db = known()
    names = {n: db[n] for n in want if n in db}
    others = [b for n, b in db.items() if b.get("event") and n not in want]
    img, out, free = C.screen(), {}, []
    filled = [k for k in range(6) if S.looks_collected(S.crop_slot(img, k + 1))]
    base = (page - 1) * 6
    for k in reversed(filled):                                    # 只看最後一頁:同一天最多抓 2 頭活動豬,日報每天都會讀
        S.tap(cell_xy(k), 1.8)
        d_img = C.screen()
        if not detail_open(d_img):
            print(f"第 {base + k + 1} 格點不開,略過")
            C.dismiss(d_img)
            continue
        d = parse_detail(d_img, ocr(d_img, f"event_cell_{base + k + 1}.png"))
        S.tap(S.CLOSE_X, 1.2)
        print(f"第 {base + k + 1} 格:{d}")
        hit = next((n for n, c in cells.items() if c == base + k + 1), None)
        if hit is None and not cells:
            hit = next((n for n, b in names.items() if n not in out and like(d, b)), None)
            if hit is None and not any(like(d, b) for b in others):
                free.append((k, d, d_img))
        if hit is not None:
            out[hit] = (k, d, d_img)
        if len(out) == len(want):
            break
    left = [n for n in want if n not in out and n not in names]
    if left and len(free) == len(left) and not cells:              # 沒名字可比的:照進貨順序對到剩下的新格子
        st = state()
        order = sorted(left, key=lambda n: st[str(n)]["first"])
        out.update(zip(order, reversed(free)))
    clean_img = C.screen()                                          # 點過之後 NEW 標籤不見了,這張才拿來裁圖
    res = {}
    for n, (k, d, d_img) in out.items():
        bgra = S.crop_slot(clean_img, k + 1)
        if S.covered(bgra) or not S.looks_collected(bgra) or not C.tab_on(clean_img, "codex"):
            print(f"需要AI:#{n} 的圖被別的畫面蓋住,沒存")
            continue
        C.imwrite(os.path.join(HERE, "captures", f"event_detail_{n}.png"), d_img)
        res[n] = (d, bgra)
    return res


def save_game_rows():
    """攻略站還沒收錄、但遊戲圖鑑讀到的 → 飼料/放牧/時數存起來,下次抓到同一種就不用猜(最少餵食次數遊戲不寫,仍用預設)。"""
    import event_pigs
    new = []
    for n, e in state().items():
        g = e.get("game")
        if not g or full(e) or None in (g.get("name"), g.get("rare"), g.get("foods"), g.get("graze"), g.get("hours")):
            continue
        new.append(dict(pNo=int(n), name=g["name"], rare=g["rare"], eatable="".join(CODE[f] for f in g["foods"]),
                        eat_times=event_pigs.UNKNOWN_MEALS, eat_max=None, eatable_time=58 / 60, isExer=int(g["graze"]), lifespan=g["hours"],
                        no_young="", list="0 0 0", price=PRICE_GUESS.get(g["rare"], 3500), rank="", color=e.get("color") or "", special=0, event=True,
                        foods_zh=g["foods"], place=[], source="game"))
    if new:
        put_rows(new)


def cmd_set(args):
    st, n = state(), args[0]
    g = st[n].setdefault("game", {})
    for a in args[1:]:
        k, v = a.split("=", 1)
        if k == "name" and not NAME_OK.match(v):
            sys.exit("名字有不該出現的符號")
        if k == "foods" and any(f not in CODE for f in v.split(",") if f and f != "不挑食"):
            sys.exit("飼料名稱不對,要用:" + "、".join(CODE))
        if k == "color":                            # 小豬顏色:肉色 灰色 米色 粉紅色 白色 野色 特別
            st[n]["color"] = COLORS[v]
            continue
        g[k] = ({"rare": int, "hours": float}.get(k, str)(v) if k in ("name", "rare", "hours")
                else [f for f in v.split(",") if f in CODE] if k == "foods" else v in ("1", "true", "要"))
    _save(STATE, st)
    save_game_rows()
    print(f"#{n} {g} {st[n].get('color')}")
    return 0


# ---- 圖鑑網站 ----
def entry(n, e):
    """網站清單的一筆 {"n":名,"s":星,"t":時數,"f":飼料,"g":放牧,"c":最少餵食,"w":取得,"col":顏色,"no":編號}。攻略站有的以攻略站為準。"""
    b = {r["pNo"]: r for r in web_rows()}.get(n) if full(e) else None
    g = e["game"]
    foods = b["foods_zh"] if b else g.get("foods")
    color = (b and b["color"]) or e.get("color")
    name = e.get("page_name") or (b["name"] if b else g.get("name"))      # 登上之後不改名(網站的「已收集」是用名字記的)
    d = {"n": name, "s": b["rare"] if b else g.get("rare"), "t": b["lifespan"] if b else g.get("hours"),
         "f": None if foods is None else "+".join(foods) or "不挑", "g": bool(b["isExer"]) if b else g.get("graze"),
         "c": b["eat_times"] if b else 0, "w": "" if b and b.get("place") else "活動狩獵",
         "col": {"特別": "其他"}.get(color, (color or "")[:1]) or None, "no": n}
    miss = [k for k, v in d.items() if v is None]
    if miss:
        raise ValueError(f"#{n} 缺 {miss},看 captures\\event_detail_{n}.png 用 event_new.py set 補")
    if not NAME_OK.match(d["n"]):
        raise ValueError(f"#{n} 名字怪怪的:{d['n']}")
    d["t"] = int(d["t"]) if float(d["t"]).is_integer() else d["t"]
    return d, b


ROW = r'\[%s,"[^"]*",\d+,\d+,\[[^\]]*\],\{[^}]*\},\[[^\]]*\]\]'      # v3 的 DATA 一列:[編號,"名稱",星數,活動?,[進貨 A,B,C],{地區:機率},[地區]]


def v3_edits(html, n, d, b):
    """v3 頁另外要改的兩處:來源清單 DATA(沒列在這裡就不會顯示)、有圖片的編號。"""
    place = [p for p in (b or {}).get("place") or [] if p == 2 or 3 <= p <= 16 or 81 <= p <= 99] or [99]      # 99 = 特別活動狩獵(哪個月不知道)
    row = json.dumps([n, d["n"], d["s"], 1, [0, 0, 0], {}, place], ensure_ascii=False, separators=(",", ":"))
    old = re.findall(ROW % n, html)
    last = re.findall("(" + ROW % r"\d+" + r")\];", html)
    if not old and len(last) != 1:
        raise ValueError("v3.html 的 DATA 找不到最後一列,插不進去")
    out = [(old[0], row)] if old else [(last[0] + "];", last[0] + "," + row + "];")]
    pics = re.search(r"const pictures=new Set\(\[([\d, ]+)\]\)", html)
    if not pics:
        raise ValueError("v3.html 找不到有圖片的編號清單")
    if n not in [int(x) for x in pics.group(1).split(",")]:
        out.append(("const pictures=new Set([", f"const pictures=new Set([{n}, "))
    return out


def edits_for(html, n, e):
    """[(old, new)];每個 old 在頁面裡剛好出現一次。首頁和 v3 都用這個;已經一樣的不列。"""
    d, b = entry(n, e)
    line = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    old = re.findall(r'\{"n":"[^"]+"[^{}]*?"no":%d\}' % n, html)
    out = []
    if old:
        out.append((old[0], line))
    else:                                          # 同顏色的最後一筆後面(清單照顏色排)
        same = re.findall(r'\{"n":"[^"]+"[^{}]*?"col":"%s","no":\d+\}' % d["col"], html)
        if not same:
            raise ValueError(f"網站清單找不到 {d['col']} 色的豬,插不進去")
        out.append((same[-1], same[-1] + "," + line))
    if b:
        if b["price"] and f'const PR={{"{n}":' not in html and not re.search(r'const PR=\{[^}]*"%d":' % n, html):
            out.append(("const PR={", f'const PR={{"{n}":{b["price"]},'))
        place = [p for p in b.get("place") or [] if 81 <= p <= 99]
        if place and "const ACQ={" in html and f'"{n}":{{"h":' not in html:
            out.append(("const ACQ={", f'const ACQ={{"{n}":' + json.dumps({"h": {str(p): 0 for p in place}}, separators=(",", ":")) + ","))
    if "const DATA=[[" in html:
        out += v3_edits(html, n, d, b)
    out = [(o, w) for o, w in out if o != w]
    for o, _ in out:
        if html.count(o) != 1:
            raise ValueError(f"#{n} 要改的地方在頁面裡不是剛好一處:{o[:60]}")
    return out


def apply(html, eds):
    for o, w in eds:
        html = html.replace(o, w)
    return html


def pages():
    return [p for p in (SITE_HTML, SITE_V3) if os.path.exists(p)]


# ---- 豬圖 ----
def _sig(n):
    with open(os.path.join(IMG, f"{n}.png"), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:16]


def crops():
    """有遊戲裁圖、也在網站清單上的編號。"""
    on = {int(x) for x in re.findall(r'"no":(\d+)\}', open(SITE_HTML, encoding="utf-8").read())}
    return sorted(on & {int(f[:-4]) for f in os.listdir(IMG) if re.fullmatch(r"\d+\.png", f)}) if os.path.isdir(IMG) else []


def pics_todo():
    """網站上還不是遊戲裁圖的編號。以前由日報 AI 看「網站是不是已經有圖」,參考站的舊圖也算有,
    2026-12-28 查到 13 張一直沒換(#30 瑪格麗特豬放的是三元豬)。改成比對檔案。"""
    have = _load(PICS, {})
    return [n for n in crops() if have.get(str(n)) != _sig(n)]


def pics_edits(html):
    """v3.html 另外寫死兩份名單:用幼豬圖代替的、有圖片的。有遊戲裁圖的豬都改用自己的圖。"""
    nos, out = crops(), []
    young = re.search(r"const piglets=\{([^}]*)\}", html)
    pics = re.search(r"const pictures=new Set\(\[([\d, ]+)\]\)", html)
    if not young or not pics:
        raise ValueError("v3.html 找不到 piglets / pictures 名單")
    keep = [x for x in young[1].split(",") if x and int(x.split(":")[0]) not in nos]
    if ",".join(keep) != young[1]:
        out.append((young[0], "const piglets={" + ",".join(keep) + "}"))
    listed = {int(x) for x in pics[1].split(",")}
    if add := [n for n in nos if n not in listed]:
        out.append(("const pictures=new Set([", "const pictures=new Set([" + "".join(f"{n}, " for n in add)))
    return out


def cmd_page():
    html, st, files, ok = {p: open(p, encoding="utf-8").read() for p in pages()}, state(), [], []
    eds = {p: [] for p in (SITE_HTML, SITE_V3)}
    for n in todo()[2]:
        if not st[str(n)].get("page") and not os.path.exists(os.path.join(IMG, f"{n}.png")):
            print(f"需要AI:#{n} 沒有豬圖,先不登 → python event_new.py game [money] {n}=第幾格 重裁")
            continue
        try:
            new = {p: edits_for(t, n, st[str(n)]) for p, t in html.items()}
        except ValueError as x:
            print(f"需要AI:{x}")
            continue
        for p, x in new.items():
            html[p] = apply(html[p], x)             # 兩隻都要插在同一處時,後一隻的 old 要看改過的內容
            eds[p] += x
        ok.append(n)
        if not st[str(n)].get("page"):
            files.append(n)
    files += [n for n in pics_todo() if n not in files]
    if SITE_V3 in html:
        eds[SITE_V3] += pics_edits(html[SITE_V3])
    _save(PICS, {**_load(PICS, {}), "sent": {str(n): _sig(n) for n in files}})
    files = [{"as": f"img/{n}.png", "path": os.path.join(IMG, f"{n}.png")} for n in files]
    print("PAGE_NOS=" + json.dumps(ok))
    for tag, p in (("PAGE_EDITS", SITE_HTML), ("V3_EDITS", SITE_V3)):
        print(f"{tag}=" + json.dumps([{"old_text": o, "new_text": w} for o, w in eds[p]], ensure_ascii=False))
    print("PAGE_FILES=" + json.dumps(files, ensure_ascii=False))
    return 0


def cmd_sync(files):
    """網站抓下來的頁面 → 本機。看起來不對的(不是這一頁、豬變少)不蓋。"""
    count = lambda t: len(re.findall(r'\{"n":"[^"]+"[^{}]*?"no":\d+\}', t))
    for f in files:
        t = open(f, encoding="utf-8", newline="").read()
        to = SITE_V3 if "const DATA=[[" in t else SITE_HTML
        have = open(to, encoding="utf-8", newline="").read() if os.path.exists(to) else ""
        if "const D={" not in t or not t.rstrip().endswith("</html>") or count(t) < count(have):
            print(f"需要AI:{f} 看起來不是完整的 {os.path.basename(to)}(豬 {count(t)} 隻,本機 {count(have)} 隻),沒有蓋過去")
            continue
        if t != have:
            with open(to, "w", encoding="utf-8", newline="") as o:
                o.write(t)
        print(f"{os.path.basename(to)}:{'本機已經和網站一樣' if t == have else '用網站的蓋過去'}({count(t)} 隻豬)")
    return 0


def cmd_paged(nos):
    st = state()
    for n in nos:
        e = st[n]
        new = {}
        for p in pages():
            html = open(p, encoding="utf-8", newline="").read()
            new[p] = apply(html, edits_for(html, int(n), e))
        for p, html in new.items():
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(html)
        e["page"] = "site" if full(e) else "game"
        e["page_name"] = entry(int(n), e)[0]["n"]
    _save(STATE, st)
    pics = _load(PICS, {})
    sent = pics.pop("sent", {})
    _save(PICS, {**pics, **sent})              # 只記 page 列出的那一版;之後才裁的下次再傳
    if os.path.exists(SITE_V3):
        html = open(SITE_V3, encoding="utf-8", newline="").read()
        with open(SITE_V3, "w", encoding="utf-8", newline="") as f:
            f.write(apply(html, pics_edits(html)))
    print("記完成:" + ("、".join(nos) or "沒有新豬") + f",圖 {len(sent)} 張(接著 codex_web_sync.py 會列出要打勾「已收集」的)")
    return 0


def collected(acct):
    """codex_web_sync 用:這個帳號出貨過、網站上已經有的活動豬 [(pNo, None)](名稱由編號對)。"""
    return [(n, None) for n in _load(SHIPPED, {}).get("blue" if acct == "ai" else "money", []) if on_page(n)]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1:]
    if not a:
        site, game, page = todo()
        print(f"EVENT_SITE={json.dumps(site)}" + ("  → 攻略站今天還沒查" if site else ""))
        print(f"EVENT_GAME_blue={json.dumps(game['blue'])}\nEVENT_GAME_money={json.dumps(game['money'])}\nEVENT_PAGE={json.dumps(page)}"
              f"\nEVENT_PICS={json.dumps(pics_todo())}")
        return 0
    if a[0] == "js":
        print(js())
        return 0
    return {"add": lambda: cmd_add(a[1]), "game": lambda: cmd_game(a[1:]), "set": lambda: cmd_set(a[1:]), "page": cmd_page, "sync": lambda: cmd_sync(a[1:]),
            "paged": lambda: cmd_paged(a[1:])}[a[0]]()


if __name__ == "__main__":
    sys.exit(main())

r"""新活動豬(攻略資料沒有的編號)從抓到到登上圖鑑網站的流程(2026-12-23 使用者要求;2026-12-29 簡化)。

  1 routine.py 看到沒資料的編號 → learn() 從遊戲自己的資料表讀(pig_table.py),讀到就存進 event_pigs_web.json,這一輪就照著養
    遊戲寫「養成方法不明」、或 1.5 小時還讀不到 → 需要AI「新活動豬 #N」→ wake_ai.py 叫醒 AI 上 pigfarmmix.net 查(每個編號每帳號叫一次)
  2 查到 → add 存進 event_pigs_web.json,下一輪巡場就照攻略餵/放牧;查不到 → 先用保守預設值養,日報每天再查
  3 出貨後 → 遊戲「豬豬圖鑑 → Event」才有這隻 → 日報的 daily_prep.py site:codex_medal.py 讀獎章時順便裁圖(keep),
    接著 page 把兩頁改好 → AI 看一張圖(SITE_CHECK)、照 SITE_PUBLISH 傳一次 → paged
    以前要另外開一次遊戲、分三次傳,而且網站本來就有的活動豬永遠不會換成遊戲裁圖(1186、1187、1193、1200、1208、1215、1216)。

  python event_new.py                     列出待辦(不開遊戲):EVENT_SITE(要上網查的)、還沒裁圖的、要登上網站的、要換的圖
  python event_new.py js                  印出要在攻略站 #/list 頁面執行的 JS(唯讀)
  python event_new.py add 檔案.json       JS 的結果存檔後匯入;沒有列在結果裡的編號 = 攻略站還沒收錄,記「今天查過」
  python event_new.py set 編號 name=… rare=3 foods=雜糧,紅薯 graze=0 hours=10 color=米色   看截圖更正文字辨識的結果
  python event_new.py page                兩頁改好放 captures\site\,印 SITE_CHECK(要傳的豬圖排成一張)、SITE_PUBLISH(publish_files 的參數,照抄)
                                          (也列出所有「遊戲裁圖和網站上那張不同」的豬,不只新活動豬,2026-12-28)
  python event_new.py paged 新版本        傳好之後執行:本機 圖鑑網站\ 換成剛傳的、記下版本和傳了哪些圖
  python event_new.py sync 檔案 檔案 版本  網站被改過(版本對不上)時:抓下來的 index.html、v3.html 蓋掉本機的(以網站為準),再跑一次 page
攻略站對程式直接讀取回 403,只能用瀏覽器開;不要改標頭硬抓。
"""
import datetime, difflib, hashlib, json, os, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
SHIPPED = os.path.join(HERE, "event_shipped.json")      # 每帳號出貨過的活動豬 {"blue": [pNo], "money": [pNo]}
STATE = os.path.join(HERE, "event_new.json")
WEB = os.path.join(HERE, "event_pigs_web.json")
SITE_HTML = os.path.join(HERE, "圖鑑網站", "index.html")
SITE_V3 = os.path.join(HERE, "圖鑑網站", "v3.html")       # 首頁可以切過去的另一頁,豬的資料自己存一份(2026-12-28 起兩頁一起登)
IMG = os.path.join(HERE, "codex_img")                      # 從遊戲裡裁的豬圖
PICS = os.path.join(HERE, "site_pics.json")               # 網站上現在是哪一張 {編號: 雜湊}、"version" = 本機兩頁是線上哪一版、"sent" = page 準備好、還沒確認傳好的
OUT = os.path.join(HERE, "captures", "site")               # 改好、還沒傳的頁面
SLUG, TITLE = "ebf843c5-09f0-499a-8375-ce538c500d49", "養豬場MIX 圖鑑-opus-5.5"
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
    """這種豬的養法還是猜的、或網站要用的欄位(more)還沒有,值得從遊戲的資料表讀 → True。遊戲寫「養成方法不明」的再讀也沒用。
    只有在小屋的豬讀得到(2026-12-29 實測:翻圖鑑不會把整列留在記憶體)。"""
    import event_pigs
    if int(pno) <= 0 or not event_pigs.is_event(pno) or state().get(str(int(pno)), {}).get("hidden"):
        return False
    b = next((r for r in event_pigs.rows() if r["pNo"] == int(pno)), None)
    return b is None or b.get("source") == "game" or (b.get("source") == "table" and not b.get("more"))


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


def on_page(pno, path=None):
    t = open(path or SITE_HTML, encoding="utf-8").read()
    return f'"no":{int(pno)}}}' in t or f"[{int(pno)},'" in t          # 後者 = 隱藏中間豬 800~805(網頁程式自己加的)


def shipped(pno, acct):
    """圖鑑 1-6 卷以外的豬出貨了 → 記下來:日報裁牠的圖、網站還沒有的加上去(不管攻略有沒有)、勾「已收集」。"""
    done = _load(SHIPPED, {})
    if int(pno) not in done.setdefault(acct, []):
        done[acct].append(int(pno))
        _save(SHIPPED, done)


def in_codex(acct):
    """這個帳號出貨過、遊戲 Event 圖鑑裡會有的豬,照出貨順序(800~805 是隱藏的中間豬,圖鑑沒有)。"""
    return [n for n in _load(SHIPPED, {}).get(acct, []) if not 800 <= n <= 805]


def missing(acct):
    """出貨過、還沒有遊戲裁圖的活動豬 → codex_medal.py 讀獎章時順便裁(keep)。"""
    return [n for n in in_codex(acct) if not os.path.exists(os.path.join(IMG, f"{n}.png"))]


def web_rows():
    """event_pigs.rows() 合併用:攻略站查到的、和遊戲圖鑑讀到的品種(欄位同 pig_about)。"""
    return _load(WEB, [])


# ---- 攻略站 ----
def known():
    import mumu_pig_state
    return mumu_pig_state.breeds()


def todo():
    """(今天要上攻略站查養法的, 要登上網站的)。網站的 = 出貨過、有裁圖,而且哪一頁還沒有牠,或是我們自己加的(資料之後可能變多)。"""
    st = state()
    days = lambda e: (datetime.date.today() - datetime.date.fromisoformat(e.get("checked") or "2026-01-01")).days
    site = [int(n) for n, e in st.items() if not full(e) and days(e) >= (7 if e.get("game") else 1)]      # 圖鑑畫面讀得到養法的,一週查一次就好
    done = sorted({n for v in _load(SHIPPED, {}).values() for n in v if os.path.exists(os.path.join(IMG, f"{n}.png"))})
    return site, [n for n in done if st.get(str(n), {}).get("page") or not all(on_page(n, p) for p in pages())]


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


def like(d, b):
    """這格是不是已知品種 b(名字辨識會錯字,所以連星數、時數一起比)。"""
    r = difflib.SequenceMatcher(None, d["name"] or "", b["name"]).ratio()
    return r >= 0.3 and d["rare"] == b["rare"] and d["hours"] == b["lifespan"]


def keep(n, d, bgra, img):
    """圖鑑的 Event 頁讀到的一隻:bgra = 裁好的圖,img = 詳細視窗截圖,d = 視窗上的字。圖壞了 → False。
    養法還沒查到(攻略站、遊戲資料表都沒有)的,用視窗上的字。"""
    import codex_sync as S
    import event_pigs
    if S.covered(bgra) or not S.looks_collected(bgra) or S.same_as_other(bgra, n) is not None:
        return False
    for path, x in ((os.path.join(IMG, f"{n}.png"), bgra), (os.path.join(HERE, "captures", f"event_detail_{n}.png"), img)):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        S.cv2.imencode(".png", x)[1].tofile(path)
    if not any(r["pNo"] == n and r.get("source") != "game" for r in event_pigs.rows()):
        st = state()
        st.setdefault(str(n), {"first": now()})["game"] = d
        _save(STATE, st)
        save_game_rows()
    return True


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
def pages():
    return [p for p in (SITE_HTML, SITE_V3) if os.path.exists(p)]


def table(html, name):
    """頁面裡 const <name>=<JSON> 那張表 → (內容, 開始, 結束);這一頁沒有 → None。"""
    m = re.search(rf"const {name}=", html)
    if not m:
        return None
    v, end = json.JSONDecoder().raw_decode(html, m.end())
    return v, m.end(), end


def change(html, name, fn):
    """用 fn 改頁面裡的一張表;這一頁沒有這張表、或改完沒變 → 原樣。"""
    got = table(html, name)
    if not got:
        return html
    v, a, b = got
    before = json.dumps(v)
    fn(v)
    return html if json.dumps(v) == before else html[:a] + json.dumps(v, ensure_ascii=False, separators=(",", ":")) + html[b:]


def entry(n, e, html=""):
    """(網站清單的一筆 {"n":名,"s":星,"t":時數,"f":飼料,"g":放牧,"c":最少餵食,"w":取得,"col":顏色,"no":編號}, 養法那一列)。
    攻略站、遊戲資料表有的以它為準;都沒有才用圖鑑視窗上的字。"""
    import event_pigs
    b = next((r for r in event_pigs.rows() if r["pNo"] == n and r.get("source") != "game"), None)
    g, old = e.get("game") or {}, table(html, "EVD")
    color = (b and b["color"]) or e.get("color")
    # 名字是網站「已收集」的鍵:登上之後不改名;網站本來就有的活動豬(EVD)用網站的寫法
    name = e.get("page_name") or (old and old[0].get(str(n), [None])[0]) or (b["name"] if b else g.get("name"))
    foods = b["foods_zh"] if b else g.get("foods")
    d = {"n": name, "s": b["rare"] if b else g.get("rare"), "t": b["lifespan"] if b else g.get("hours"),
         "f": None if foods is None else "+".join(foods) or "不挑", "g": bool(b["isExer"]) if b else g.get("graze"),
         "c": b["eat_times"] if b else 0, "w": "" if b and b.get("place") else "活動狩獵",
         "col": {"特別": "其他"}.get(color, (color or "")[:1]) or None, "no": n}
    if lost := [k for k, v in d.items() if v is None]:
        raise ValueError(f"#{n} 缺 {lost},看 captures\\event_detail_{n}.png 用 event_new.py set 補")
    if not NAME_OK.match(d["n"]):
        raise ValueError(f"#{n} 名字怪怪的:{d['n']}")
    d["t"] = int(d["t"]) if float(d["t"]).is_integer() else d["t"]
    return d, b


def put_pig(html, n, e):
    """一隻豬寫進頁面的每一張表(首頁和 v3 都用這個);我們自己加的更新成現在的資料,網站本來就有的那一列不動。"""
    d, b = entry(n, e, html)
    key, b = str(n), b or {}
    more, place = b.get("more") or {}, [p for p in b.get("place") or [] if 2 <= p <= 16 or 81 <= p <= 99]

    def pigs(v):
        at = [i for i, p in enumerate(v["p"]) if p["no"] == n]
        if at and e.get("page"):
            v["p"][at[0]] = d
        elif at:
            return
        else:                                      # 清單照顏色排 → 放在同顏色的最後面
            v["p"].insert(max((i for i, p in enumerate(v["p"]) if p["col"] == d["col"]), default=len(v["p"]) - 1) + 1, d)

    def rows(v):                                   # v3 的來源清單(沒列在這裡就不會顯示):[編號,名稱,星數,活動?,[進貨 A,B,C],{地區:機率},[地區]]
        at = [i for i, r in enumerate(v) if r[0] == n]
        row = [n, d["n"], d["s"], 1, [0, 0, 0], {}, place or [99]]      # 99 = 特別活動狩獵(哪個月不知道)
        if not at:
            v.append(row)
        elif e.get("page"):
            v[at[0]] = row

    def group(k):                                  # {分類: [編號, …]}
        return lambda v: k and all(n not in x for x in v.values()) and v.setdefault(k, []).append(n)
    html = change(change(html, "D", pigs), "DATA", rows)
    if b.get("price"):
        html = change(html, "PR", lambda v: v.update({key: b["price"]}))
    if hunt := [p for p in place if p >= 81]:
        html = change(html, "ACQ", lambda v: v.setdefault(key, {"h": {str(p): 0 for p in hunt}}))
    if more:                                       # 遊戲資料表才有的:餵食間距和獎章門檻、最低行情、到貨提示、登場年月
        html = change(html, "XT", lambda v: v.update({key: [more["gap"], *more["medal"]]}))
        html = change(html, "LOW", lambda v: more["low"] and v.update({key: more["low"]}))
        html = change(change(html, "TIP", group(more["hint"])), "DEB", group(more["since"]))
    return html


# ---- 豬圖 ----
def _sig(n):
    with open(os.path.join(IMG, f"{n}.png"), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:16]


def crops(html):
    """有遊戲裁圖、也在這一頁清單上的編號。"""
    on = {int(x) for x in re.findall(r'"no":(\d+)\}', html)}
    return sorted(on & {int(f[:-4]) for f in os.listdir(IMG) if re.fullmatch(r"\d+\.png", f)}) if os.path.isdir(IMG) else []


def pics_todo(html=None):
    """網站上還不是遊戲裁圖的編號。以前由日報 AI 看「網站是不是已經有圖」,參考站的舊圖也算有,
    2026-12-28 查到 13 張一直沒換(#30 瑪格麗特豬放的是三元豬)。改成比對檔案。"""
    have = _load(PICS, {})
    return [n for n in crops(html or open(SITE_HTML, encoding="utf-8").read()) if have.get(str(n)) != _sig(n)]


def put_pics(html):
    """v3.html 另外寫死兩份名單:用幼豬圖代替的、有圖片的。有遊戲裁圖的豬都改用自己的圖。"""
    nos = crops(html)
    young, pics = re.search(r"const piglets=\{([^}]*)\}", html), re.search(r"const pictures=new Set\((\[[\d, ]+\])\)", html)
    if not young or not pics:
        raise ValueError("v3.html 找不到 piglets / pictures 名單")
    keep = ",".join(x for x in young[1].split(",") if x and int(x.split(":")[0]) not in nos)
    listed = json.loads(pics[1])
    add = [n for n in nos if n not in listed]
    return html.replace(young[0], "const piglets={" + keep + "}").replace(pics[0], f"const pictures=new Set({json.dumps(add + listed)})")


def sheet(nos, path):
    """要傳的豬圖排成一張(一排 6 隻,下面寫編號)給 AI 看一次。"""
    import cv2
    import numpy as np
    out = np.full((230 * ((len(nos) + 5) // 6), 1200, 3), 235, np.uint8)
    for i, n in enumerate(nos):
        im = cv2.imdecode(np.fromfile(os.path.join(IMG, f"{n}.png"), np.uint8), cv2.IMREAD_UNCHANGED)
        k = min(180 / im.shape[1], 180 / im.shape[0], 1)
        im = cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        y, x, (h, w) = i // 6 * 230 + 5, i % 6 * 200 + 10, im.shape[:2]
        a = im[:, :, 3:] / 255 if im.shape[2] == 4 else 1
        out[y:y + h, x:x + w] = im[:, :, :3] * a + out[y:y + h, x:x + w] * (1 - a)
        cv2.putText(out, str(n), (x, y + 212), cv2.FONT_HERSHEY_SIMPLEX, .8, (0, 0, 0), 2)
    cv2.imencode(".png", out)[1].tofile(path)


def cmd_page():
    """兩頁改好放 OUT;印 SITE_CHECK(要看的圖)和 SITE_PUBLISH(publish_files 的參數,{} = 網站都是最新的)。"""
    old = {os.path.basename(p): open(p, encoding="utf-8", newline="").read() for p in pages()}
    html, st, new, look = dict(old), state(), {}, []
    site, page = todo()
    for n in page:
        e = st.get(str(n), {})
        try:
            got = {f: put_pig(t, n, e) for f, t in html.items()}
        except ValueError as x:
            print(f"需要AI:{x}")
            continue
        if got != html:
            (d, b), html = entry(n, e, html["index.html"]), got
            new[str(n)] = d["n"]
            look += [] if b else [f"captures\\event_detail_{n}.png(#{n} 的資料是從圖上辨識的,錯了用 event_new.py set 改:{json.dumps(d, ensure_ascii=False)})"]
    if "v3.html" in html:
        html["v3.html"] = put_pics(html["v3.html"])
    pics, have = pics_todo(html["index.html"]), _load(PICS, {})
    changed = [f for f in html if html[f] != old[f]]
    os.makedirs(OUT, exist_ok=True)
    for f in changed:
        with open(os.path.join(OUT, f), "w", encoding="utf-8", newline="") as o:
            o.write(html[f])
    have.pop("sent", None)
    _save(PICS, {**have, "sent": dict(pages=changed, pics={str(n): _sig(n) for n in pics}, new=new)} if changed or pics else have)
    if site:
        print(f"EVENT_SITE={json.dumps(site)}")
    names = {int(no): n for n, no in re.findall(r'\{"n":"([^"]+)"[^{}]*?"no":(\d+)\}', html["index.html"])}
    if pics:
        sheet(pics, os.path.join(OUT, "check.png"))
        print("SITE_CHECK=captures\\site\\check.png(" + "、".join(f"#{n} {names[n]}" for n in pics) + ")")
    for x in look:
        print("再看 " + x)
    swap = [n for n in pics if str(n) not in new]
    label = "、".join((["加 " + "、".join(new.values())] if new else []) + ([f"換 {len(swap)} 張圖"] if swap else [])) or "更新名單"
    files = [{"as": f, "path": os.path.join(OUT, f)} for f in changed] + [{"as": f"img/{n}.png", "path": os.path.join(IMG, f"{n}.png")} for n in pics]
    print("SITE_PUBLISH=" + json.dumps(dict(slug=SLUG, base_version=have.get("version", "不知道,先照 sync 做"), shared_live="public", artifact_title=TITLE,
                                            label=label[:60], files=files) if files else {}, ensure_ascii=False))
    return 0


def cmd_sync(args):
    """網站抓下來的頁面 → 本機。看起來不對的(不是這一頁、豬變少)不蓋;兩頁都對才記版本。"""
    count, good = lambda t: len(re.findall(r'\{"n":"[^"]+"[^{}]*?"no":\d+\}', t)), set()
    files = [a for a in args if os.path.isfile(a)]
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
        good.add(to)
        print(f"{os.path.basename(to)}:{'本機已經和網站一樣' if t == have else '用網站的蓋過去'}({count(t)} 隻豬)")
    version = [a for a in args if a not in files]
    if good >= {SITE_HTML, SITE_V3} and len(version) == 1:
        _save(PICS, {**_load(PICS, {}), "version": version[0]})
        print(f"記下版本 {version[0]} → 接著 python event_new.py page")
        return 0
    print("沒有記版本(要兩頁都對、最後寫線上的版本)")
    return 1


def cmd_paged(version):
    """傳好了:本機換成剛傳的那一版。"""
    have = _load(PICS, {})
    sent = have.pop("sent", None)
    if not sent:
        print("沒有等著確認的(先跑 page)")
        return 1
    for p in pages():
        if os.path.basename(p) in sent["pages"]:
            shutil.copyfile(os.path.join(OUT, os.path.basename(p)), p)
    st = state()
    for n, name in sent["new"].items():
        st.setdefault(n, {"first": now()}).update(page=now(), page_name=name)
    _save(STATE, st)
    _save(PICS, {**have, **sent["pics"], "version": version})     # 圖只記 page 列出的那一版;之後才裁的下次再傳
    print(f"記完成(版本 {version}):新豬 {'、'.join(sent['new'].values()) or '沒有'},圖 {len(sent['pics'])} 張")
    return 0


def collected(acct):
    """codex_web_sync 用:這個帳號出貨過、網站上已經有的活動豬 [(pNo, None)](名稱由編號對)。"""
    return [(n, None) for n in _load(SHIPPED, {}).get("blue" if acct == "ai" else "money", []) if on_page(n)]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1:]
    if not a:
        site, page = todo()
        html, st = [open(p, encoding="utf-8").read() for p in pages()], state()
        print(f"EVENT_SITE={json.dumps(site)}(要上攻略站查養法的)\n還沒裁圖:BLUE {missing('blue')}、賺錢號 {missing('money')}")
        print(f"要登上網站或補資料:{[n for n in page if any(put_pig(t, n, st.get(str(n), {})) != t for t in html)]}\n要換的圖:{pics_todo()}")
        return 0
    if a[0] == "js":
        print(js())
        return 0
    return {"add": lambda: cmd_add(a[1]), "set": lambda: cmd_set(a[1:]), "page": cmd_page, "sync": lambda: cmd_sync(a[1:]), "paged": lambda: cmd_paged(a[1])}[a[0]]()


if __name__ == "__main__":
    sys.exit(main())

"""從 MuMu 遊戲記憶體(唯讀)讀小屋裡每頭豬的狀態。
用法:
    python mumu_pig_state.py                 # 列出每頭豬:位置、圖檔、是否長成、將長成品種、最後進食
    python mumu_pig_state.py --json          # 同上,JSON 輸出
    python mumu_pig_state.py sat X Y [圖檔]  # 已點 (X,Y) 的豬、面板開著:量滿足度條,記到 logs\\satiety.csv
                                             # 圖檔預設 captures\\ai_shot.png(先 .\\ai_adb.ps1 shot)
    賺錢號:先設 $env:MUMU_DEV='127.0.0.1:16416';sat 預設用 captures\\money_shot.png、記到 logs\\satiety_money.csv

判斷(2026-12-09 實測):
- 豬 sprite 的貼圖 pigNNN_4.png:NNN 是 7xx = 還是小豬;其他數字 = 已長成,NNN 就是該品種的圖鑑編號 pNo。
- 遊戲 pig_data 表的資料列(記憶體裡是 std::string 陣列):bType = 這頭豬將長成(或已長成)的品種 pNo,
  小豬階段就已決定;nType = 目前貼圖編號;lastEat = 最後進食時間(UTC,這裡轉成本地時間)。
- 疫苗:pig_data 的 status = 1 是已打疫苗(面板右上劃掉的針筒),0 = 沒打。
- 病豬:貼圖 / nType 變成 901。
- 遊戲沒有存「滿足度」,是由 lastEat 等算出來的;sat 指令用來累積資料推公式。
"""
import csv, datetime as dt, json, os, re, struct, sys
import numpy as np
from mumu_mem import pid, maps, read, read_many, IS_BLUE   # 環境變數 MUMU_DEV=127.0.0.1:16416 → 賺錢號
from mumu_poop import census, heap_regions, ensure_root
from game_layout import A       # 物件的類別位址;遊戲更新後會變,由 game_layout.py 重新找

HERE = os.path.dirname(os.path.abspath(__file__))
TEX_OFF = 0x511               # 豬 sprite 物件(類別 A["pig"]):位置 +0x50,貼圖名 +0x511
TAG_OFF = 0x1a0               # cocos Node tag:100 + no 的排名(見 link())
S, PEN_DX, PEN_DY = 2.8125, -900, 8
COLS = ("no date arrival shipment lastEat bType nType age weight food isExer status price isAlive place placeIn "
        "sex pos_x pos_y isOffer bleedno isPair isRental rentaldate isHint drugNo growthdate oType isSleep sleepIn aType").split()
DATE_RE = re.compile(rb"&(20\d\d-\d\d-\d\d \d\d:\d\d:\d\d)\x00")
FOOD = {"1": "雜糧", "2": "素食MIX", "3": "紅薯", "4": "玉米", "5": "草本飼料", "6": "橡子", "7": "高級MIX", "8": "松露"}
# 地板倍率:成豬時間 ×0.8(實際 ×0.81,見 GROW_FACTOR)、餵食間距 ×0.75
WOOD_GROW, WOOD_EAT = 0.8, 0.75
# 多久才會餓(2026-12-29 從遊戲程式 libcocos2dcpp.so 讀出:飽足度 < 0.7 才吃;實際進食時間也量到 47 分 2 秒):
#   資料寫 n 小時的豬:n 小時 ×(2 − 地板倍率),木屑的倍率 1.25 → ×0.75
#   資料寫 0 的豬(最多,約一半品種):經過的整數分鐘 × 1.25 取整 ≥ 58 → 47 分,不是攻略站寫的 58 × 0.75 = 43.5 分
#   幾種活動豬遊戲程式另外寫死(SHORT,分鐘;攻略站寫「餵食間距變短」)
WOOD_EAT_58 = 47
SHORT = {632: 30, 660: 30, 661: 30, 662: 30, 1008: 30, 1009: 30, 1010: 30, 1025: 6}
GROW_FACTOR = 1.013      # 2026-12-21 實測 14 頭(木屑地板)翻轉時間:網站的 1.01 仍早約 0.3%;普通地板未驗證
FLOOR_DAYS = 7
SICK = 901                     # 病豬的 pNo / 貼圖編號


FLOOR_BUY_RE = re.compile(r"木屑地板 (20\d\d-\d\d-\d\d \d\d:\d\d)")     # equipment「其他」的購買紀錄(不含「母豬用地板」)


def hunger_min(base, wood=True):
    """基本餵食間距 base(分)的豬,在木屑 / 普通地板上吃完幾分鐘才會再餓。"""
    return base if not wood else WOOD_EAT_58 if base == 58 else round(base * WOOD_EAT, 1)


def floor_windows():
    """木屑地板所有有效期間 [(開始, 到期), ...],本地時間、由舊到新、重疊的合併;沒買或讀不到 → []。
    來源:farm_state.json / money_state.json 的 equipment「木屑地板到期」和「其他」裡每次購買的時間。
    2026-12-23:以前只看「到期」,重買後前一週的地板就被忘掉,已經在養的豬預計時間變太晚(埃及豬 16:27 算成 20:57)。"""
    f = os.path.join(HERE, "farm_state.json" if IS_BLUE else "money_state.json")
    try:
        eq = json.load(open(f, encoding="utf-8-sig"))["equipment"]
        v, log = eq.get("木屑地板到期"), eq.get("其他")
    except (OSError, ValueError, KeyError, AttributeError):
        return []
    week = dt.timedelta(days=FLOOR_DAYS)
    wins = []
    for x in log if isinstance(log, list) else []:
        m = FLOOR_BUY_RE.match(str(x))
        try:
            if m:
                t = dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M").astimezone()
                wins.append((t, t + week))
        except ValueError:
            continue
    v = str(v or "").strip().replace("/", "-").replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            end = dt.datetime.strptime(v[:len(dt.datetime.now().strftime(fmt))], fmt).astimezone()
            wins.append((end - week, end))
            break
        except ValueError:
            continue
    out = []
    for a, b in sorted(wins):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(b, out[-1][1]))
        else:
            out.append((a, b))
    return out


def grow_eta(arr, hours, wins):
    """依地板期間(floor_windows())分段算預計長成時間(木屑期間長得比較快)。"""
    if not hours or hours <= 0:      # 病豬/老豬(900/901)沒有成豬時間
        return arr
    hours = hours * GROW_FACTOR      # 2026-12-19 pigfarmmix.net 公式:普通 = lifespan×3600×1.01 秒、木屑再 ÷1.25(pig_about 的 lifespan 是取整的)
    t, prog = arr, 0.0
    marks = sorted(b for w in wins for b in w if b > arr)
    while True:
        wood = any(a <= t < b for a, b in wins)
        rate = 1 / (hours * (WOOD_GROW if wood else 1))       # 每小時完成的比例
        nxt = next((b for b in marks if b > t), None)
        done = t + dt.timedelta(hours=(1 - prog) / rate)
        if nxt is None or done <= nxt:
            return done
        prog += (nxt - t).total_seconds() / 3600 * rate
        t = nxt


def breeds():
    """本地品種資料 pig_about.json(pigfarmmix.net 圖鑑 1-6 卷,欄位同遊戲 pig_about/list_map 表)→ {pNo: dict}"""
    try:
        d = json.load(open(os.path.join(HERE, "pig_about.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for r in d["pigs"]:
        b = dict(zip(d["cols"], r))
        b["foods"] = [FOOD[c] for c in b["eatable"]] or ["不挑食"]
        b["interval_min"] = 58 if b["eatable_time"] == 0 else int(b["eatable_time"] * 60)
        vol, page, slot = b["list"].split()
        b["codex"] = f"第{vol}卷 第{page}頁 第{slot}格"
        out[b["pNo"]] = b
    try:                                    # 2026-12-22:活動狩獵的豬(圖鑑 1-6 卷以外),資料在 event_pigs.py
        import event_pigs
        for r in event_pigs.rows():
            if r["pNo"] not in out:
                out[r["pNo"]] = dict(r, foods=[FOOD[c] for c in r["eatable"]] or ["不挑食"],
                                     interval_min=int(r["eatable_time"] * 60), codex="活動圖鑑")
    except Exception as e:                  # noqa: BLE001  活動豬資料壞了不能影響平常的豬
        print(f"活動豬資料讀不到:{e}")
    for no, m in SHORT.items():
        if no in out:
            out[no]["interval_min"] = m
    return out


def fed_ok(b, eaten):
    """吃過的裡面算數的次數(eaten = 飼料代號)。要吃兩種以上的豬,還有一種沒吃到就不會到「夠了」:
    2026-12-29 以前只數次數,搶吃別頭的雜糧也算 → 最少 2 次的豬吃了兩次雜糧就停,第二種一直沒餵,長成雜種豬。"""
    liked = set(b["eatable"])
    n, left = sum(1 for f in eaten if not liked or f in liked), len(liked - set(eaten))
    return min(n, b["eat_times"] - left) if left else n


KIDS_OFF = 0x178              # cocos Node children 向量(begin, end, cap)


def asleep(p, addr):
    """2026-12-15 實測(BLUE 4 頭、賺錢號 2 頭對截圖):睡覺的豬頭上 Zzz 泡泡是豬 sprite 的子節點,
    醒著的豬沒有任何子節點。pig_data 的 isSleep 欄是空的,不能用。"""
    try:
        beg, end = (v & 0x00FFFFFFFFFFFFFF for v in struct.unpack("<QQ", read(p, addr + KIDS_OFF, 16)))
        if not beg or end <= beg or end - beg > 8 * 16:
            return False
        for i in range((end - beg) // 8):
            c = struct.unpack("<Q", read(p, beg + 8 * i, 8))[0] & 0x00FFFFFFFFFFFFFF
            if struct.unpack("<Q", read(p, c, 8))[0] & 0x00FFFFFFFFFFFFFF == A["node"]:
                return True
    except (OSError, struct.error):
        pass
    return False


def sprites(p, regs):
    out = []
    for a, x, y in census(p, regs, area=(-5000, 5000, -5000, 5000)).get(A["pig"], []):
        tex = read(p, a + TEX_OFF, 16).split(b"\0")[0].decode(errors="ignore")
        m = re.fullmatch(r"pig(\d+)_\d+\.png", tex)
        if not m:
            continue
        n = int(m.group(1))
        tag = struct.unpack("<i", read(p, a + TAG_OFF, 4))[0]
        out.append({"tex": n, "grown": not 700 <= n < 800, "x": round(S * x + PEN_DX), "y": round(1600 - S * y + PEN_DY),
                    "addr": a, "tag": tag, "asleep": asleep(p, a)})
    return out


# 隱藏中間豬長成後畫面是普通豬的貼圖,資料列 nType 仍是 800~805。
# 實際看過:802→1(12-19 no190)、803→1(12-17 no149)、804→3(12-24 no235);800、801、805 照同色/同名推的,還沒遇過。
HIDDEN_TEX = {800: 12, 801: 2, 802: 1, 803: 1, 804: 3, 805: 2}


def same_tex(ntype, tex):
    """資料列的 nType 和畫面貼圖是不是同一種豬。"""
    return int(ntype) == tex or HIDDEN_TEX.get(int(ntype)) == tex


def link(sp, rs):
    """sprite ↔ pig_data 列。sprite +0x1a0 的 tag = 100 + 這頭 no 的排名(2026-12-09 兩帳號 8 頭吻合,
    同圖 no25♂/no26♀ 開面板驗證)。所有豬照 tag 排、資料照 no 排,一對一配;每一對的貼圖都要等於資料的 nType
    才採用,否則回傳 {}(呼叫端退回舊的「同圖分不出」處理)。回傳 {id(sprite): row}。"""
    alive = sorted((r for r in rs.values() if r.get("isAlive") in ("1", None)), key=lambda r: int(r["no"]))
    tags = [s["tag"] for s in sp]
    if len(alive) != len(sp) or len(set(tags)) != len(tags):
        return {}
    pairs = list(zip(sorted(sp, key=lambda s: s["tag"]), alive))
    # 2026-12-16:小豬畫面貼圖可能比資料表的 nType 新(no126 畫面 701、資料 700),一頭對不上就整批作廢
    # → 漏列那頭、別頭重複。兩邊都是小豬(7xx)就算吻合;長成的豬仍要完全一致。
    piglet = lambda n: 700 <= n < 800
    if any(not same_tex(r["nType"], s["tex"]) and s["tex"] != SICK
           and not (piglet(s["tex"]) and piglet(int(r["nType"]))) for s, r in pairs):
        return {}
    return {id(s): r for s, r in pairs}


def _sstr(p, b, o):
    if o < 0 or o + 24 > len(b):
        return None
    h = b[o]
    if h & 1 == 0:
        n = h >> 1
        if n > 22 or (n < 23 and b[o + 1 + n] != 0):   # SSO:字串後是 \0(尾端其餘可能是殘值)
            return None
        try:
            return b[o + 1:o + 1 + n].decode()
        except UnicodeDecodeError:
            return None
    cap, size, ptr = struct.unpack_from("<QQQ", b, o)
    if 22 < size < 400 and size < cap and 0x7000000000 < ptr < 0x800000000000:
        try:
            return read(p, ptr, size).decode()
        except UnicodeDecodeError:
            return None
    return None


FOOD_RE = re.compile(r"(\d+( \d+)*)?")    # 進食紀錄:空字串或 "1 1 4";其他 = 讀到已回收記憶體的殘值
_seen = {}                                # no → (新舊鍵, lastEat, food):這個行程看過最新的進食紀錄


def _age(r):
    return (r["lastEat"] or "", len((r["food"] or "").split()), r.get("placeIn") or "", r.get("isExer") == "1")


def _newer(a, b):
    """同一頭的兩份副本,a 比 b 新?進食紀錄一樣時,已長成(nType == bType)的比較新,長成後不會變回小豬。
    2026-12-23 05:40 賺錢號 no215:剛長成,小豬(710)和長成(55)兩份並存,讀到舊的就對不上畫面、整頭從清單消失。"""
    grown = lambda r: r["nType"] == r["bType"]
    return (_age(a), grown(a)) > (_age(b), grown(b))


def rows(p, regs):
    """pig_data 列(只取本帳號:no < 1000000)。同一頭有多份副本時取 lastEat 最新、紀錄最長的。
    2026-12-11:記憶體裡留有舊副本,掃描時遊戲剛好改寫資料就可能只掃到舊的(拉丁豬餵 12 次讀成 1 次),
    所以同一個行程裡進食紀錄不准倒退。"""
    best = {}
    for d in read_many(p, regs):
        for m in DATE_RE.finditer(d):
            o = m.start() - 24          # 這格是 date → 前一格是 no
            vals = [_sstr(p, d, o + 24 * k) for k in range(len(COLS))]
            if any(v is None for v in vals[:11]):
                continue
            r = dict(zip(COLS, vals))
            if not (r["no"].isdigit() and int(r["no"]) < 1000000 and r["bType"].isdigit() and r["nType"].isdigit()):
                continue
            if not re.fullmatch(r"20\d\d-.*", r["arrival"] or ""):
                continue
            if not FOOD_RE.fullmatch(r["food"] or ""):
                continue
            k = int(r["no"])
            if k not in best or _newer(r, best[k]):
                best[k] = r
    for k, r in best.items():
        if k in _seen and _age(r) < _seen[k][0]:
            r["lastEat"], r["food"] = _seen[k][1:3]
        else:
            _seen[k] = (_age(r), r["lastEat"], r["food"])
    return best


def local(t):
    if not t:
        return None
    return dt.datetime.strptime(t, "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc).astimezone()


def state():
    p = ensure_root()
    regs = heap_regions(p)
    sp = sprites(p, regs)
    rs = rows(p, regs)
    now = dt.datetime.now().astimezone()
    bd = breeds()
    wins = floor_windows()
    win = next((w for w in wins if w[0] <= now < w[1]), None)      # 現在有效的那一段
    wood_now = win is not None
    out = []
    used = set()
    # 放牧場(2026-12-11):畫面只有小屋或放牧場其中一邊的豬,記憶體可能還留著另一邊的資料列
    if len(rs) > len(sp):
        for place in ("0", "1"):
            side = {k: r for k, r in rs.items() if r.get("place") == place}
            if link(sp, side):
                rs = side
                break
    linked = link(sp, rs)
    for s in sp:
        cand = [r for r in rs.values() if same_tex(r["nType"], s["tex"])
                and r.get("isAlive") in ("1", None)]
        # 長成的豬:nType == bType == 貼圖;小豬:nType == 貼圖(7xx)
        # 先用 tag 一對一配(link);配不起來才退回舊法:同貼圖每頭配一筆還沒用過的資料
        # (哪頭對哪筆分不出來 → ambiguous;routine.py 只在整組不挑食時自動餵)
        r = linked.get(id(s))
        if r is None:
            free = [r for r in cand if r["no"] not in used] or cand
            r = max(free, key=lambda r: r["lastEat"] or "") if free else None
        if r:
            used.add(r["no"])
        item = dict(s)
        item["pNo"] = s["tex"] if s["grown"] else None
        # 病豬 = 貼圖/目前品種變成 pNo901(圖鑑 6-1-6「病豬」)
        item["sick"] = s["tex"] == SICK or (r is not None and r["nType"] == str(SICK))
        item["linked"] = id(s) in linked
        item["ambiguous"] = len(cand) > 1 and not item["linked"]
        # 同貼圖的豬疫苗狀態不同 → 分不出這個位置是打過的還是沒打的
        item["vac_uncertain"] = item["ambiguous"] and len({c.get("status") for c in cand}) > 1
        if r:
            le = local(r["lastEat"])
            item.update({
                "no": int(r["no"]), "bType": int(r["bType"]), "nType": int(r["nType"]),
                # 可出貨 = 目前貼圖品種 nType 已等於將長成品種 bType(使用者 2026-12-09)
                "shippable": int(r["nType"]) == int(r["bType"]),
                "arrival": local(r["arrival"]).strftime("%m-%d %H:%M"),
                "lastEat": le.strftime("%m-%d %H:%M:%S") if le else None,
                "minSinceEat": round((now - le).total_seconds() / 60, 1) if le else None,
                "sex": {"0": "♂", "1": "♀"}.get(r.get("sex"), "?"),
                # status:1 = 已打疫苗(2026-12-09 兩個帳號 9 頭對照巡場紀錄全對);0/1 以外的值還沒見過 → status_odd
                "vaccinated": r.get("status") == "1",
                "status_odd": r.get("status") not in ("0", "1"),
                "status": r.get("status"),
                "exer_done": r.get("isExer") == "1", "exer_raw": r.get("isExer"),
                "place": r.get("place"), "placeIn": r.get("placeIn"), "weight": r.get("weight"),
                "foods": [FOOD.get(f, f) for f in (r["food"] or "").split()],
            })
            b = bd.get(item["bType"])
            if not b:
                import event_pigs
                if bd and item["bType"] > 0 and event_pigs.is_event(item["bType"]):   # bd 空的 = 品種表讀不到,不能亂猜
                    b = event_pigs.unknown(item["bType"])
            if b:
                arr = local(r["arrival"])
                ok_eats = fed_ok(b, (r["food"] or "").split())
                iv = hunger_min(b["interval_min"], wood_now)          # 目前地板下的餵食間距
                item["breed"] = {
                    "name": b["name"], "rare": b["rare"], "likes": b["foods"], "need": b["eat_times"],
                    "fed_ok": ok_eats, "interval_min": iv, "lifespan_h": b["lifespan"],
                    "grown_eta": grow_eta(arr, b["lifespan"], wins).strftime("%m-%d %H:%M"),
                    "exer": bool(b["isExer"]), "codex": b["codex"], "price": b["price"],
                    "eat_max": b.get("eat_max"), "event": bool(b.get("event")),
                    "unknown": bool(b.get("unknown")),
                }
                # 可餵 = 從沒吃過,或離最後進食已滿餵食間距(使用者 2026-12-09:以此取代看滿足度條)
                m = item["minSinceEat"]
                item["can_eat"] = m is None or m >= iv
                item["eat_in_min"] = 0 if item["can_eat"] else round(iv - m)
            else:
                item["breed"] = None
        out.append(item)
    return out, now, win


def measure_bar(path):
    """面板上的滿足度條 → (百分比, 顏色)。條的 y 會隨面板位置變,自動找。"""
    import cv2
    L, R = 336, 677
    im = cv2.imdecode(np.fromfile(path, np.uint8), 1)
    if im is None:
        raise RuntimeError(f"讀不到圖 {path}")
    im = im[:, :, ::-1].astype(int)
    cand = []
    for y in range(400, 1300):
        row = im[y, L + 4:R - 6]
        brown = np.abs(row - [107, 79, 51]).sum(1) < 20
        empty = np.abs(row - 245).sum(1) < 15
        yellow = (row[:, 0] > 220) & (row[:, 1] > 140) & (row[:, 1] < 215) & (row[:, 2] < 60)
        if (~(brown | empty | yellow)).sum() <= 3 and (brown[:3].all() or yellow[:3].all() or empty[:3].all()):
            cand.append((y, brown[:3].all() or yellow[:3].all(), empty.any()))
    filled = [y for y, f, _ in cand if f]
    if not cand:
        return None, "找不到條"
    ys = filled or [y for y, _, _ in cand]
    y = ys[len(ys) // 2]
    row = im[y, L:R]
    empty = np.nonzero(np.abs(row - 245).sum(1) < 15)[0]
    x1 = L + (empty.min() - 1 if len(empty) else R - L - 1)
    pct = 0.0 if not filled else float(round((x1 - L + 1) / (R - L) * 100, 1))
    r, g, b = im[y, L + 6]
    color = "深棕" if pct and g < 110 else ("黃" if pct and b < 80 else "空")
    return pct, color


def sat(x, y, shot):
    pct, color = measure_bar(shot)
    pigs, now, _ = state()
    pg = min(pigs, key=lambda q: (q["x"] - x) ** 2 + (q["y"] - y) ** 2) if pigs else None
    row = {
        "time": now.strftime("%Y-%m-%d %H:%M:%S"), "no": pg and pg.get("no"), "tex": pg and pg["tex"],
        "bType": pg and pg.get("bType"), "lastEat": pg and pg.get("lastEat"),
        "minSinceEat": pg and pg.get("minSinceEat"), "bar_pct": pct, "color": color,
        "dist": pg and round(((pg["x"] - x) ** 2 + (pg["y"] - y) ** 2) ** 0.5),
    }
    f = os.path.join(HERE, "logs", "satiety.csv" if IS_BLUE else "satiety_money.csv")
    new = not os.path.exists(f)
    with open(f, "a", newline="", encoding="utf-8-sig" if new else "utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)
    print(json.dumps(row, ensure_ascii=False))


def main():
    a = sys.argv[1:]
    if a and a[0] == "sat":
        shot = a[3] if len(a) > 3 else os.path.join(HERE, "captures", "ai_shot_full.png" if IS_BLUE else "money_shot_full.png")
        sat(int(a[1]), int(a[2]), shot)
        return
    pigs, now, wood = state()
    if "--json" in a:
        print(json.dumps(pigs, ensure_ascii=False, indent=1))
        return
    fl = f"木屑地板(到 {wood[1]:%m-%d %H:%M},間距 58 分的豬 47 分餓、其他×0.75,成豬×0.81)" if wood else "普通地板"
    print(f"{now:%H:%M:%S}  {len(pigs)} 頭  {fl}")
    for q in sorted(pigs, key=lambda q: q.get("no", 0)):
        st = "【病豬】" if q["sick"] else (f"已長成 pNo{q['pNo']}" if q["grown"] else f"小豬(圖{q['tex']})")
        extra = ""
        if "no" in q:
            vac = "疫苗?(同圖的豬有打有沒打,分不出這頭)" if q["vac_uncertain"] else ("疫苗✓" if q["vaccinated"] else "疫苗✗")
            if q["status_odd"]:
                vac += f"(status={q['status']} 沒見過)"
            extra = (f" no{q['no']} {q['sex']} {vac} 進貨{q['arrival']} nType{q['nType']} bType{q['bType']}"
                     f"{'【可出貨】' if q['shippable'] else '【未長成】'}"
                     f" 最後進食{q['lastEat']}({q['minSinceEat']}分前) 吃過{len(q['foods'])}次")
        print(f"  ({q['x']},{q['y']}) {st}{extra}{' ⚠多筆對應' if q['ambiguous'] else ''}")
        b = q.get("breed")
        if b:
            eat = "【可餵】" if q["can_eat"] else f"【還不能餵,再{q['eat_in_min']}分】"
            print(f"      → {b['name']} ★{b['rare']} 喜歡:{'/'.join(b['likes'])} 最少餵{b['need']}次(已餵合格{b['fed_ok']}次)"
                  f" 間距{b['interval_min']}分{eat} 成豬{b['lifespan_h']}h 預計{b['grown_eta']}"
                  f"{' 要放牧' if b['exer'] else ''} 圖鑑{b['codex']}")
        elif "bType" in q:
            print(f"      → pNo{q['bType']} 不在 pig_about.json(圖鑑 1-6 卷以外?到 pigfarmmix.net 查)")


if __name__ == "__main__":
    main()

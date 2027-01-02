r"""狩獵計畫:依「該帳號圖鑑還沒收集的品種」決定 先瞄哪個顏色、抓到後留不留。

用法:
    python hunt_plan.py blue 草原 普通          # 印出計畫(JSON 存到 hunt_plan_blue.json)
    python hunt_plan.py money 山林 稀有 --print # 只印不存
資料來源(只讀):
    docs\pig-farm-mix-hunting-list.md  只讀「{場地}{券別}券」那一段(候選豬:編號/顏色/星數)
    pig_about.json                     候選豬的 挑食(eatable)/放牧(isExer)/星數/售價(= pig-list 同欄位)
    docs\pig-farm-mix-pig-list.md      pig_about 沒有的編號才去這裡找那一列
    codex_blue.json / codex_money.json 已收錄品種(collected[].pNo)
規則(遊戲機制:同一張券、同一顏色裡每個品種機率相同 → 候選清單的「Artifact 機率」= 1/該色品種數):
    value  2 = 圖鑑沒有、小屋也沒有(新圖鑑)   1 = 圖鑑沒有但小屋已有一頭在養   0 = 已收錄
    worth  抓到牠值多少 = 新圖鑑的權重(地區唯一 ×1.5),能配出新圖鑑的親代另外加(2026-12-29)
    2026-12-29 起瞄哪個顏色、抓到的留不留,都看「剩下的繩子平均還能抓到多少」(Odds):
      瞄準:場上每個顏色「瞄牠、之後照最好的做法」的期望價值,高的先。
      留不留:畫面看得到 星數 / 挑食 / 放牧 / 公母 → 符合的品種平均值多少;比放生、用剩下的繩子繼續抓的期望值高就留。最後一繩抓到的一律留(last_keep)。
狩獵腳本(hunt_auto.py)讀這份計畫執行;它也會把當下小屋裡的 bType 傳進 build(owned=…)。
"""
import argparse, itertools, json, math, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
HLIST = os.path.join(HERE, "docs", "pig-farm-mix-hunting-list.md")
PLIST = os.path.join(HERE, "docs", "pig-farm-mix-pig-list.md")
FIELDS = ("草原", "山林")                       # 全球狩獵(日本/亞洲/歐洲/美洲和西印度群島/大洋洲)要場主 4 級
GLOBAL = ("日本", "亞洲", "歐洲", "美洲和西印度群島", "大洋洲")
TICKETS = {"普通": "NORMAL", "稀有": "SPECIAL"}
# 狩獵場上小豬貼圖 pigNNN → 顏色(pig_about.json no_young 範圍;2026-12-15 整理)
SPRITE_COLOR = {700: "肉色", 724: "肉色", 704: "灰色", 761: "灰色", 708: "米色", 712: "粉紅色", 716: "白色", 720: "野色"}
COLOR_NORM = {"粉紅": "粉紅色", "野豬": "野色"}
FOOD = {"1": "雜糧", "2": "素食MIX", "3": "紅薯", "4": "玉米", "5": "草本飼料", "6": "橡子", "7": "高級MIX", "8": "松露"}


def color_of_sprite(n):
    """貼圖編號(700~723…)→ 顏色;每色 4 張(成長階段),取區間開頭。"""
    for base, c in SPRITE_COLOR.items():
        if base <= n < base + 4:
            return c
    return None


def section(field, ticket):
    """狩獵清單中「### {場地}{券別}券」那一段的表格列 → [{pNo,name,color,rare,unlock}]。"""
    head = f"### {field}{ticket}券"
    rows, on = [], False
    for line in open(HLIST, encoding="utf-8"):
        if line.startswith("### "):
            if on:
                break
            on = line.startswith(head)
            continue
        if on:
            m = re.match(r"\|\s*#(\d+)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*(\d)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|", line)
            if m:
                rows.append(dict(pNo=int(m.group(1)), name=m.group(2), color=COLOR_NORM.get(m.group(3), m.group(3)),
                                 rare=int(m.group(4)), prob=m.group(5), unlock=m.group(6) if m.group(6) not in ("—", "-") else ""))
    if not rows:
        raise SystemExit(f"狩獵清單找不到「{head}」")
    return rows


def pig_list_row(pno):
    """pig_about.json 沒有的編號 → 從 pig-list 找那一列(只讀這一列):飼料、放牧、售價。"""
    pat = re.compile(rf"^\|\s*#{pno}\s*\|")
    for line in open(PLIST, encoding="utf-8"):
        if pat.match(line):
            c = [x.strip() for x in line.strip().strip("|").split("|")]
            # 編號 豬名 顏色 星數 飼料 餵食次數 放牧 基礎時數 成豬 售價 取得 間隔
            foods = [] if c[4] == "不挑食" else c[4].split("＋")
            return dict(foods=foods, exer=c[6] == "必須放牧", price=int(re.sub(r"\D", "", c[9]) or 0),
                        life=float(c[7]) if re.fullmatch(r"[\d.]+", c[7]) else None)
    return dict(foods=None, exer=None, price=0, life=None)


_BUY = None


def buy_rates():
    """2026-12-22:進貨實際機率 {等級: {pNo: 機率}},來源 pig-list 取得方式欄的「進貨 A 1.15%」(網站資料)。
    三級各自加總 = 100%;對照 BLUE+賺錢號實際進貨:C ★1/2/3 = 77/17/7%(實際 27 頭 74/19/7%)、
    A ★3/4/5 = 67/30/3%(實際 94 頭 59/39/2%)。以前假設池內每種一樣,C 級低估一半、A 級高估一倍。"""
    global _BUY
    if _BUY is None:
        out = {}
        for line in open(PLIST, encoding="utf-8"):
            m = re.match(r"\|\s*#(\d+)\s*\|", line)
            if m:
                for g, v in re.findall(r"進貨 ([ABC]) ([\d.]+)%", line):
                    out.setdefault(g, {})[int(m.group(1))] = float(v) / 100
        _BUY = out
    return _BUY


def about():
    d = json.load(open(os.path.join(HERE, "pig_about.json"), encoding="utf-8"))
    out = {}
    for r in d["pigs"]:
        b = dict(zip(d["cols"], r))
        out[b["pNo"]] = dict(foods=[FOOD[c] for c in b["eatable"]], exer=bool(b["isExer"]), price=b["price"],
                             buy=bool(b.get("rank")),      # rank 空 = 不能用 C/B/A 進貨(只能狩獵/配種)
                             life=b.get("lifespan"))       # 基礎成豬時數(普通地板)
    return out


def collected(account):
    """已收錄 pNo。codex_<帳號>.json 是每天 codex_scan 的結果,之後新收的不在裡面 →
    BLUE 另外併入 farm_state codex_img(已上傳)與 codex_pending.json(codex_sync 記下、還沒上傳)(2026-12-15)。"""
    d = json.load(open(os.path.join(HERE, f"codex_{account}.json"), encoding="utf-8"))
    have = {int(x["pNo"]) for x in d.get("collected", [])}
    if account == "blue":
        for name, get in (("farm_state.json", lambda j: j.get("codex_img", [])), ("codex_pending.json", lambda j: j)):
            try:
                have |= {int(x) for x in get(json.load(open(os.path.join(HERE, name), encoding="utf-8-sig")))}
            except (OSError, ValueError, TypeError, AttributeError):
                pass
    return have, d.get("read_at")


def plaza_owned(account):
    """2026-12-25:在廣場裡的豬也算「在養」,不再重複抓(codex_watch.py)。出錯 → 照舊只看小屋。"""
    try:
        import codex_watch
        return codex_watch.plaza_species(account)
    except Exception:                       # noqa: BLE001
        return set()


def parents(account, have):
    """已收集、但養大配種還能配出新圖鑑的品種 → {pNo: (♀ 值多少, ♂ 值多少)}(breed_routes.parent_worth)。只有 BLUE、借公豬自動配種開著才算。
    2026-12-25 使用者同意補黑豬(找巴克夏豬 ♀)→ 2026-12-29 別的配種目標也照價值算進來,不再把巴克夏豬當成一整種新圖鑑。"""
    if account != "blue":
        return {}
    try:
        import breed_routes as B, codex_watch as W
        st = json.load(open(os.path.join(HERE, "codex_breed_state.json"), encoding="utf-8-sig"))
        return B.parent_worth(have, W.herd(), W.sows(), weight) if st.get("mode", "on") == "on" else {}
    except (OSError, ValueError, ImportError, KeyError, IndexError, TypeError):
        return {}


# 2026-12-15 使用者:目標全圖鑑 → 自動挑「還有新圖鑑」的場地+券別。
# 2026-12-21 使用者:加入全球狩獵(BLUE 已 4 級;hunt_auto 用 OCR 找地區)→ 14 個池子都在這裡。
POOLS = [(f, t) for f in FIELDS + GLOBAL for t in TICKETS]
# 2026-12-16 使用者:圖鑑權重依取得管道 → 權重 = 1 / 管道數(管道越多越好拿、權重越低)。
# 管道 = 進貨 C/B/A(pig_about rank)+ 狩獵清單全部 14 個 場地×券別(含全球,雖然要 4 級)。配種不算(資料沒有)。
# 「池子未收集越少機率越低」不另外加權:分數本來就是 Σ未收集的權重 / 池子種數,抽越多自然越低。
_CHANNELS = None


def channels():
    """pNo → 取得管道集合(快取)。"""
    global _CHANNELS
    if _CHANNELS is None:
        src = {}
        d = json.load(open(os.path.join(HERE, "pig_about.json"), encoding="utf-8"))
        for r in d["pigs"]:
            b = dict(zip(d["cols"], r))
            for g in (b.get("rank") or ""):
                src.setdefault(b["pNo"], set()).add(f"進貨{g}")
        for f in FIELDS + GLOBAL:
            for t in TICKETS:
                try:
                    for x in section(f, t):
                        src.setdefault(x["pNo"], set()).add(f"{f}{t}")
                except SystemExit:
                    pass
        _CHANNELS = src
    return _CHANNELS


# 2026-12-16 使用者選 F(比較 7 種算法後,要「平均一點」):權重 = 1/√(目前可用的管道數)。
# 只算現在能用的管道。2026-12-21 起全球狩獵也能用 → 進貨 C/B/A + 14 個場地×券別 共 17 個。
AVAILABLE = {"進貨C", "進貨B", "進貨A"} | {f"{f}{t}" for f, t in POOLS}


def weight(pno):
    k = len(channels().get(pno, set()) & AVAILABLE)
    return 1 / max(1, k) ** 0.5


def unique_field(pno):
    """2026-12-25 使用者:「地區唯一圖鑑為優先狩獵目標」。同一場地的普通券和稀有券算不同區域,
    所以 = 只在一個「場地×券別」抓得到、而且 C/B/A 進貨買不到 → 回傳那個場地券別(如「草原普通」);其他 → None。配種不算管道(同 channels)。"""
    ch = channels().get(pno, set())
    only = next(iter(ch)) if len(ch) == 1 else ""
    return only if only and not only.startswith("進貨") else None


# ---------- 一張券還能值多少(2026-12-29)----------
AIM = 0.95                    # 一繩套到想瞄的那頭的機率(12-15~12-29 統計 235 繩:落空 3、套到旁邊的 4)
UNIQ = 1.5                    # 地區唯一圖鑑再乘幾倍(使用者:地區唯一優先)。模擬:×1.5 多抓到地區唯一、新圖鑑只少 1%;再高就明顯少抓新圖鑑
PIGS, ROPES = 5, 3            # 一局場上幾隻、幾繩


EVENT_NEW = 100               # 沒收過的活動豬當成多值這麼多千 pt(淨利最多 5.3)→ 剩下的都是沒收過的時候才挑淨利高的;月限定的過了就抓不到,再加倍


def worth(c, sex=None, uniq=UNIQ):
    """抓到候選 c 值多少。sex 不知道 → 公母平均;活動豬 = 淨利(千 pt),沒收過的先(2026-12-29)。"""
    if "net" in c:
        return max(0, c["net"]) / 1000 + EVENT_NEW * (c["value"] == 2) * (1 + bool(c.get("monthly"))) + c.get("slot", 0)      # slot:期間限定狩獵場佔欄位的代價(event_pigs.plan)
    f, m = c.get("parent") or (0, 0)
    new = weight(c["pNo"]) * (uniq if c["uniq"] else 1) if c["value"] == 2 else 0
    return new + (f if sex == "♀" else m if sex == "♂" else (f + m) / 2)


class Odds:
    """剩下的繩子平均還能抓到多少(動態規劃)。抓到的不管留不留都會離開場地;每隻是候選裡任一種的機率一樣(對照 86 局場上的顏色,吻合)。
    每個值是一串:(價值, 沒乘地區唯一倍數的價值, 新圖鑑機率, 地區唯一機率, 留下那頭的成豬時數, 有留下豬的機率)。
    取代固定的「機率 ≥ 30% 就留」:12-29 02:21 還有 2 繩就留了 33% 的灰豬,當時放生再抓的期望值更高。
    plan["sex"] = 用了蘋果、場上只有這個性別(APPLES)。"""
    ZERO = (0.0,) * 6

    def __init__(self, plan):
        self.memo, self.levels, self.share, cands = {}, {}, {}, plan["candidates"]
        for color in {c["color"] for c in cands}:
            cs, by, lv = [c for c in cands if c["color"] == color], {}, {}
            self.share[color] = len(cs) / len(cands)
            for c, sex in itertools.product(cs, plan.get("sex") or "♀♂"):
                by.setdefault((c["rare"], c["picky"], c["exer"], sex), []).append((c.get("prob") or 1, c))
            total = sum(p for g in by.values() for p, _ in g)
            for (*_, sex), g in by.items():             # 畫面上分不出來的是同一組 → 價值取平均
                p = sum(q for q, _ in g)
                w = round(sum(q * worth(c, sex) for q, c in g) / p, 9)
                x = [sum(q * f(c) for q, c in g) / total for f in (lambda c: worth(c, sex, 1), lambda c: c["value"] == 2,
                                                                 lambda c: bool(c.get("uniq")), lambda c: c.get("life") or 12)]
                lv[w] = [a + b for a, b in zip(lv.get(w, [0] * 5), [*x, p / total])]
            self.levels[color] = [(w, *x) for w, x in lv.items()]

    def throw(self, color, field, k):
        """還有 k 繩、場上是 field(排好的顏色)時瞄 color。"""
        rest = list(field)
        rest.remove(color)
        again, miss = self.best(tuple(rest), k - 1), self.best(field, k - 1)
        out = [0.0] * 6
        for w, *x in self.levels[color]:
            p = x[-1]
            out = [a + b for a, b in zip(out, (w * p, *x) if k == 1 or w >= again[0] else (p * y for y in again))]
        return tuple(AIM * a + (1 - AIM) * b for a, b in zip(out, miss))

    def best(self, field, k):
        if k <= 0 or not field:
            return self.ZERO
        if (field, k) not in self.memo:
            self.memo[field, k] = max((self.throw(c, field, k) for c in sorted(set(field))), key=lambda v: v[0])
        return self.memo[field, k]

    def known(self, colors):
        return tuple(sorted(c for c in colors if c in self.levels))

    def order(self, colors, k):
        """場上的顏色由高到低 [(顏色, 瞄牠的期望價值)]。"""
        f = self.known(colors)
        return sorted(((c, self.throw(c, f, k)[0]) for c in set(f)), key=lambda x: (-x[1], x[0]))

    def good(self, color):
        """這個顏色有沒有想要的豬。"""
        return any(w > 0 for w, *_ in self.levels.get(color, []))

    def typical(self, k=ROPES, n=PIGS):
        """不知道場上有什麼時的平均(所有可能的 n 隻組合)。"""
        if (n, k) not in self.memo:
            out = [0.0] * 6
            for f in itertools.combinations_with_replacement(sorted(self.share), n):
                p = math.factorial(n) * math.prod(self.share[c] ** f.count(c) / math.factorial(f.count(c)) for c in set(f))
                out = [a + p * b for a, b in zip(out, self.best(f, k))]
            self.memo[n, k] = tuple(out)
        return self.memo[n, k]


_ODDS = {}


def odds(plan):
    """同樣的候選只算一次(一輪巡場會排好幾次)。"""
    key = repr([plan.get("sex")] + [(c["pNo"], c["color"], c["value"], c.get("uniq"), c.get("parent"), c.get("net"), c.get("slot")) for c in plan["candidates"]])
    if key not in _ODDS:
        _ODDS[key] = Odds(plan)
    return _ODDS[key]


def pools(account, owned=()):
    """各場地+券別:new = 候選中的新圖鑑種數;p_new / p_uniq = 一張券抓到新圖鑑 / 地區唯一圖鑑的機率;
    score = 一張券的期望價值(圖鑑權重 + 親代,跟 stock_plan 的進貨機率同一個單位);life = 留下那頭的平均成豬時數(算佔欄位多久)。"""
    out = []
    for field, ticket in POOLS:
        p = build(account, field, ticket, owned)
        _, score, p_new, p_uniq, life, kept = odds(p).typical()
        out.append(dict(field=field, ticket=ticket, btn=TICKETS[ticket], new=sum(o["new"] for o in p["colors"]),
                        hunt_new=sum(o["hunt_new"] for o in p["colors"]), p_new=round(p_new, 3), p_uniq=round(p_uniq, 3),
                        uniq_names=[n for o in p["colors"] for n in o["uniq_names"]],
                        score=round(score, 3), plan=p, life=life / kept if kept else None,
                        names=[n for o in p["colors"] for n in o["new_names"]]))
    return out


# 2026-12-25 使用者:彩色蘑菇(場上只出現該顏色的小豬)不能買 → 只用在「難抓到的場地」的地區唯一圖鑑。
MUSHROOM_HARD = 0.2           # 不用蘑菇時,場上 5 隻裡有目標的機率低於這個才算難
MUSHROOM_SAVE = 0.8           # 用了要讓這張券多值 80% 以上(2026-12-29:場地還有好幾種想要的時候,只看一種顏色反而虧 → 留到剩一兩種時)
MUSHROOM_COLORS = ("肉色", "灰色", "米色", "粉紅色", "白色")
TICKET_PT = {"NORMAL": 500, "SPECIAL": 10000}


def mushroom_uses(pool_list):
    """每個 場地×券別×顏色 用蘑菇的好處(pool_list = pools() 的結果),好處大的先。
    不用 = 平常的 5 隻、用 = 5 隻都是該色,都照最好的做法丟(Odds)。saved = 多出來的等於幾張券;排序 = saved × 券價。"""
    out = []
    for p in pool_list:
        o, total = odds(p["plan"]), len(p["plan"]["candidates"])
        plain = o.typical()
        for c in p["plan"]["colors"]:
            if not c["uniq"] or c["color"] not in MUSHROOM_COLORS or 1 - (1 - c["uniq"] / total) ** PIGS >= MUSHROOM_HARD:
                continue
            mush = o.best((c["color"],) * PIGS, ROPES)
            saved = mush[0] / plain[0] - 1
            if saved >= MUSHROOM_SAVE:
                out.append(dict(field=p["field"], ticket=p["ticket"], btn=p["btn"], color=c["color"], names=c["uniq_names"],
                                plain=round(plain[3], 3), mush=round(mush[3], 3), saved=round(saved, 1), gain=saved * TICKET_PT[p["btn"]]))
    return sorted(out, key=lambda u: -u["gain"])


def mushroom_picks(pool_list, items):
    """手上的蘑菇 {顏色: 個數} 各該用在哪:每色只留給好處最大的那一處 → {(場地, 券別): use}。"""
    out, seen = {}, set()
    for u in mushroom_uses(pool_list):
        if (items or {}).get(u["color"], 0) > 0 and u["color"] not in seen:
            seen.add(u["color"])
            out.setdefault((u["field"], u["ticket"]), u)
    return out


APPLES = {"紅蘋果": "♀", "青蘋果": "♂"}    # 用了這一場只出現母豬 / 公豬
APPLE_GAIN = 0.04             # 一張券要多值這麼多才用(週任務送的,不買)


def apple_pick(plan, items):
    """這一場用手上的哪個蘋果最好 → (名稱, 用了的期望價值);不值得 → None。2026-12-29:能配出新圖鑑的多半要 ♀,只出母豬時多一倍。
    抓到新圖鑑、地區唯一的機率不能因此變低(使用者:地區唯一優先;日本普通券只出 ♀ 時親代變多,唯一會從 24% 掉到 21%)。"""
    _, w0, new, uniq, *_ = odds(plan).typical()
    got = [(odds(dict(plan, sex=s)).typical(), a) for a, s in APPLES.items() if (items or {}).get(a, 0) > 0]
    ok = [(t[1], a) for t, a in got if t[1] >= w0 + APPLE_GAIN and t[2] >= new - .005 and t[3] >= uniq - .005]
    return max(ok)[::-1] if ok else None


def keep_table(plan):
    """抓到後看得到的組別(星數/挑食/放牧;公母價值不同才分開)各從第幾繩起就留:1 = 第一繩就留、2 = 第二繩起、3 = 最後一繩才留。
    場上剩哪些豬每次不同,這裡用平均的場地算;狩獵中照真正剩下的顏色判斷(judge)。→ [{color, 1: [條件字], 2: […], 3: […]}]"""
    o, out = odds(plan), []
    bar = {1: o.typical(ROPES - 1, PIGS - 1)[0], 2: o.typical(ROPES - 2, PIGS - 2)[0]}
    for col in plan["color_order"]:
        groups, row = {}, {"color": col, 1: [], 2: [], 3: [], 4: []}
        for c in plan["candidates"]:
            if c["color"] == col:
                groups.setdefault((c["rare"], c["picky"], c["exer"]), []).append(c)
        for (rare, picky, exer), cs in sorted(groups.items(), key=lambda kv: (kv[0][0], str(kv[0][1]), kv[0][2])):
            p = sum(c["value"] == 2 for c in cs) / len(cs)
            mean = {s: sum(worth(c, s) for c in cs) / len(cs) for s in "♀♂"}
            stage = {s: 4 if plan.get("reroll") and not p or not plan["last_keep"] and w <= 0 else next((i for i in (1, 2) if w > 0 and w >= bar[i]), 3) for s, w in mean.items()}
            for s in (["♀♂"] if stage["♀"] == stage["♂"] else "♀♂"):
                w = mean[s[0]]
                note = (f"{p:.0%} 沒收過" if p else f"{sum(max(0, c['net']) for c in cs) / len(cs):.0f}pt") if plan.get("event") else "配種用" if w and not p else f"{p:.0%}"
                row[stage[s[0]]].append(f"★{rare}{picky or ''}{'要放牧' if exer else ''}{'' if len(s) > 1 else s}({note})")
        out.append(row)
    return out


STAGES = {1: "第一繩就留", 2: "第二繩起留", 3: "最後一繩才留", 4: "不留"}


def keep_lines(plan):
    """留的規則,一個顏色一行(狩獵 log、巡場 log 共用)。"""
    return [f"{t['color']}:" + ";".join(f"{STAGES[i]} " + "、".join(t[i]) for i in STAGES if t[i]) for t in keep_table(plan)]


def keep_rule(plan):
    return ("留的條件:這一組平均的價值 ≥ 放生、用剩下的繩子繼續抓的期望值(括號 = " + ("沒收過的機率,都收過的寫平均淨利;樣子對不上的新豬一定留" if plan.get("event") else "活動要的機率" if plan.get("want") else "新圖鑑機率") + ");"
            + ("券夠,確定收過的都放生、再打一場" if plan.get("reroll") else "最後一繩抓到的一律留" if plan["last_keep"] else "最後一繩沒價值也放生"))


AIM_RULE = "每繩有 3 個時機:前兩個只等價值最高的顏色,最後一個才照順序放寬"


def describe(plan):
    """給人看的狩獵規則:地點、券別、瞄準顏色順序、留/不留條件。"""
    return [f"地點:{plan['field']};券:{plan['ticket']}券({plan['ticket_btn']})",
            "瞄準顏色順序:" + " > ".join(f"{o['color']}(新 {o['new']}/{o['n']}" + (f",地區唯一 {o['uniq']}" if o.get("uniq") else "") + ")"
                                        for o in plan["colors"]) + ";" + AIM_RULE, *keep_lines(plan),
            keep_rule(plan)]


def picky_label(foods):
    """挑食分級(使用者 2026-12-15):不挑食 = 所有飼料含雜糧都吃(食物欄空)、有點挑食 = 只吃兩種、挑食 = 只吃一種。
    pig_about.json eatable 字串長度 0/1/2 = 不挑食/挑食/有點挑食(190 種:131/40/19);pig-list 飼料欄用「＋」分隔。"""
    if foods is None:
        return None
    return {0: "不挑食", 1: "挑食", 2: "有點挑食"}.get(len(foods), "有點挑食")


def build(account, field, ticket, owned=(), last_keep=True, want=None):
    """want = 只要這幾種(集章活動的指定豬,event_stamps.py):其他的都不值錢,最後一繩抓到別的也放生;圖鑑收過沒有、廣場裡有沒有都不管。"""
    if field not in FIELDS + GLOBAL or ticket not in TICKETS:
        raise SystemExit(f"場地要 {FIELDS + GLOBAL} 之一,券別要 普通/稀有")
    rows = section(field, ticket)
    have, read_at = collected(account)
    owned = set(owned) | (set() if want else plaza_owned(account))
    ab, par = about(), {} if want else parents(account, have)
    cands = []
    for r in rows:
        if r["unlock"]:                         # 全圖鑑後才出現(皇后豬/國王豬)→ 現在不會出現
            continue
        info = ab.get(r["pNo"]) or pig_list_row(r["pNo"])
        value = (2 if r["pNo"] in want and r["pNo"] not in owned else 0) if want else 0 if r["pNo"] in have else (1 if r["pNo"] in owned else 2)
        cands.append(dict(pNo=r["pNo"], name=r["name"], color=r["color"], rare=r["rare"],
                          picky=picky_label(info["foods"]), foods=info["foods"], exer=info["exer"],
                          price=info["price"], value=value, uniq=value == 2 and not want and unique_field(r["pNo"]) is not None, buy=info.get("buy", True),
                          life=info.get("life"), parent=par.get(r["pNo"])))
    colors = {}
    for c in cands:
        colors.setdefault(c["color"], []).append(c)
    order = []
    for col, cs in colors.items():
        n = len(cs)
        new = [c for c in cs if c["value"] == 2]
        uniq = [c for c in new if c["uniq"]]   # 地區唯一的新圖鑑
        hunt = [c for c in new if not c["buy"]]           # 新圖鑑而且進貨買不到(只列出來看)
        order.append(dict(color=col, n=n, new=len(new), uniq=len(uniq), uniq_names=[f"#{c['pNo']}{c['name']}" for c in uniq], hunt_new=len(hunt),
                          avg_price=round(sum(c["price"] for c in cs) / n),
                          new_names=[f"#{c['pNo']}{c['name']}" + ("*" if not c["buy"] else "") for c in new]))
    plan = dict(account=account, field=field, ticket=ticket, ticket_btn=TICKETS[ticket],
                codex_read_at=read_at, owned_now=sorted(owned), last_keep=last_keep and not want, want=sorted(want or ()), colors=order, candidates=cands)
    rank(plan)
    return plan


def rank(plan):
    """顏色照「場上每色各一隻、還有 3 繩時瞄牠的期望價值」排(真的狩獵時照場上實際的顏色再算一次)。"""
    v = dict(odds(plan).order([o["color"] for o in plan["colors"]], ROPES))
    plan["colors"] = sorted(plan["colors"], key=lambda o: (not odds(plan).good(o["color"]), -v[o["color"]], -o["avg_price"]))
    plan["color_order"] = [o["color"] for o in plan["colors"]]


def judge(plan, color, rare, picky, exer, sex=None, rest=(), left=0, monthly=None):
    """抓到後:畫面讀到的 星數/挑食字樣/放牧/公母 → (要不要留, 新圖鑑機率, 符合的候選, 平均值多少, 放生再抓的期望值)。
    讀不到的欄位(None)不拿來篩。rest = 場上剩下的顏色(都讀不到 → 用平均的場地)、left = 還有幾繩。
    monthly = 活動狩獵的成功畫面有沒有「當月限定」標章(None = 不看)。"""
    cs = [c for c in plan["candidates"] if (color is None or c["color"] == color) and (monthly is None or bool(c.get("monthly")) == monthly)]
    def ok(c, rare=rare):
        if rare is not None and c["rare"] != rare:
            return False
        if picky is not None and c["picky"] is not None and picky != c["picky"]:
            return False
        if exer is not None and c["exer"] is not None and bool(exer) != bool(c["exer"]):
            return False
        return True
    m = [c for c in cs if ok(c)]
    if not m and None in (picky, exer):         # 有一格被動畫蓋住:星星可能也少數了,不看星數再對一次
        m = [c for c in cs if ok(c, None)]
    elif not m and plan.get("event"):           # 活動豬:樣子對不上任何一種 = 還沒有資料的新豬(12-22~12-29 放生了 4 頭這種的)
        import event_pigs
        m = [dict(event_pigs.UNKNOWN, slot=event_pigs.LIMITED_BASE)]
    m = m or cs                                 # 全部篩掉 = 讀錯或資料有缺 → 退回整個顏色
    p = sum(c.get("prob") or 1 for c in m)
    p_new = sum((c.get("prob") or 1) * (c["value"] == 2) for c in m) / p if m else 0.0
    w = sum((c.get("prob") or 1) * worth(c, sex) for c in m) / p if m else 0.0
    again_hunt = plan.get("reroll") and not p_new        # 期間限定狩獵場、券夠:確定收過的放生再打一場(event_pigs.spare)
    if left <= 0:
        return not again_hunt and (plan["last_keep"] or w > 0), round(p_new, 3), m, w, 0.0
    o = odds(plan)
    f = o.known(rest)
    again = (o.best(f, left) if f else o.typical(left, max(1, PIGS - ROPES + left)))[0]
    return not again_hunt and (w > 0 and w >= again or not again and plan["last_keep"]), round(p_new, 3), m, w, again


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("account", choices=("blue", "money"))
    ap.add_argument("field", help="場地;寫 pools 只印四個場地+券別還有幾種新圖鑑")
    ap.add_argument("ticket", nargs="?", default="普通")
    ap.add_argument("--no-last-keep", action="store_true", help="最後一次抓到不合條件也放生(預設留)")
    ap.add_argument("--owned", default="", help="小屋現有品種 pNo,逗號分隔(hunt_auto.py 會自己從記憶體讀)")
    ap.add_argument("--print", action="store_true", help="只印不存")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    owned = [int(x) for x in a.owned.split(",") if x.strip()]
    if a.field == "pools":
        for p in pools(a.account, owned):
            print(f"{p['field']}{p['ticket']}券:新圖鑑 {p['new']} 種(只能狩獵 {p['hunt_new']}),一張券抓到新圖鑑 {p['p_new']:.0%}、"
                  f"地區唯一 {p['p_uniq']:.0%},價值 {p['score']:.3f}  {'、'.join(p['names'])}")
        return
    plan = build(a.account, a.field, a.ticket, owned, not a.no_last_keep)
    print(f"{a.account} {a.field}{a.ticket}券 顏色優先序:" + " > ".join(
        f"{o['color']}(新 {o['new']}/{o['n']})" for o in plan["colors"]))
    for o in plan["colors"]:
        print(f"  {o['color']}: " + ("、".join(o["new_names"]) or "(沒有新圖鑑)"))
    print("\n".join(describe(plan)))
    if not a.print:
        path = os.path.join(HERE, f"hunt_plan_{a.account}.json")
        json.dump(plan, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("已存", path)


if __name__ == "__main__":
    main()

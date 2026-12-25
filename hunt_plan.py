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
    價值  2 = 圖鑑沒有、小屋也沒有(新圖鑑)   1 = 圖鑑沒有但小屋已有一頭在養   0 = 已收錄
    顏色優先序 = 該色候選裡「地區唯一」新圖鑑比例高的先(2026-12-25),其次看新圖鑑加權分數、比例、平均售價
    抓到後:畫面只看得到 星數 / 挑食 / 放牧 → 該色候選中符合這三項的品種,算「是新圖鑑」的機率 p_new;
            p_new ≥ keep_min、或符合的候選裡有地區唯一新圖鑑(2026-12-25)就留(進貨),否則放生重抓;最後一次機會(或最後一條繩)抓到的一律留(last_keep)。
狩獵腳本(hunt_auto.py)讀這份計畫執行;它也會把當下小屋裡的 bType 傳進 build(owned=…)。
"""
import argparse, json, os, re, sys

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


def parents_wanted(account, have):
    """2026-12-25(使用者同意補黑豬):已收集、但還要拿來配種的親代 → 進貨和狩獵照樣找。
    目前只有 巴克夏豬 #12(♀ 借公的配出 #800,兩頭 #800 配出黑豬 #13);黑豬收集到、或 #800 公母湊齊(codex_breed twins_ok)就停。"""
    if account != "blue":
        return set()
    try:
        import breed_routes as B
        st = json.load(open(os.path.join(HERE, "codex_breed_state.json"), encoding="utf-8-sig"))
        if st.get("mode", "on") != "on":
            return set()
        return {B.twin_parent(t) for t in B.twins(have) if t not in st.get("twins_ok", [])} - {None}
    except (OSError, ValueError, ImportError, KeyError, IndexError):
        return set()


# 2026-12-15 使用者:目標全圖鑑 → 自動挑「還有新圖鑑」的場地+券別。
# 2026-12-21 使用者:加入全球狩獵(BLUE 已 4 級;hunt_auto 用 OCR 找地區)→ 14 個池子都在這裡。
POOLS = [(f, t) for f in FIELDS + GLOBAL for t in TICKETS]
# 一張券(3 繩)最後有抓到並留下的機率(估計):草原 2026-12-15 BLUE 2/2 次有留;山林樹多,賺錢號實測命中低。
# 全球:2026-12-21~22 五區實測 14 繩全中、9 張券都有留下豬 → 使用者同意改 0.9(同草原;樣本小,先不到 1.0)。
# 山林:0.5 是 12-15 剛開發時測的(還讀不到顏色);修好後 12-19 BLUE 6 場都有抓到豬、13 繩中 11 → 2026-12-25 使用者:跟其他場地一樣 0.9。
HIT = {"草原": 0.9, "山林": 0.9, **{g: 0.9 for g in GLOBAL}}
FIELD_WEIGHT = HIT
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


def pools(account, owned=()):
    """各場地+券別:new = 候選中的新圖鑑種數、best = 最好顏色的加權分數(Σ 新圖鑑的 1/√可用管道數 ÷ 該色種數)、
    「最好顏色」= 瞄準順序第一個(2026-12-25 起先看地區唯一圖鑑比例);uniq_score = 該色地區唯一圖鑑比例 × HIT。
    p_raw = 最好顏色的實際新圖鑑比例;score = best × HIT[場地](stock_plan 再 ÷ 佔欄位時間和花費,跟 A/B/C 進貨比)。"""
    out = []
    for field, ticket in POOLS:
        p = build(account, field, ticket, owned)
        top = p["colors"][0]
        best = top["score"]
        life = [c["life"] for c in p["candidates"] if c["color"] == p["color_order"][0] and c["life"]]
        out.append(dict(field=field, ticket=ticket, btn=TICKETS[ticket], new=sum(o["new"] for o in p["colors"]),
                        hunt_new=sum(o["hunt_new"] for o in p["colors"]),
                        best=best, p_raw=top["p_new"],
                        p_uniq=top["p_uniq"], uniq_score=round(top["p_uniq"] * HIT[field], 3),
                        uniq_names=[n for o in p["colors"] for n in o["uniq_names"]],
                        score=round(best * HIT[field], 3), plan=p,
                        life=sum(life) / len(life) if life else None,     # 最好顏色的平均成豬時數(算佔欄位多久)
                        names=[n for o in p["colors"] for n in o["new_names"]]))
    return out


# 2026-12-25 使用者:彩色蘑菇(場上只出現該顏色的小豬)不能買 → 只用在「難抓到的場地」的地區唯一圖鑑。
MUSHROOM_HARD = 0.2           # 不用蘑菇時一張券抓到目標的機率低於這個才算難
MUSHROOM_COLORS = ("肉色", "灰色", "米色", "粉紅色", "白色")
TICKET_PT = {"NORMAL": 500, "SPECIAL": 10000}


def mushroom_uses(pool_list):
    """每個 場地×券別×顏色 用蘑菇的好處(pool_list = pools() 的結果),好處大的先。
    一局場上 5 隻、3 繩:不用 = 5 隻裡有目標的機率;用 = 3 繩抓該色、抓到目標的機率(模擬對照誤差 1~2%)。
    saved = 平均少用幾張券;排序 = saved × 券價 → 稀有券的難場地先用。"""
    out = []
    for p in pool_list:
        total = len(p["plan"]["candidates"])
        for o in p["plan"]["colors"]:
            if not o["uniq"] or o["color"] not in MUSHROOM_COLORS:
                continue
            plain = 1 - (1 - o["uniq"] / total) ** 5
            mush = 1 - (1 - o["uniq"] / o["n"]) ** 3
            if plain >= MUSHROOM_HARD or mush <= plain:
                continue
            saved = 1 / plain - 1 / mush
            out.append(dict(field=p["field"], ticket=p["ticket"], btn=p["btn"], color=o["color"], names=o["uniq_names"],
                            plain=round(plain, 3), mush=round(mush, 3), saved=round(saved, 1), gain=saved * TICKET_PT[p["btn"]]))
    return sorted(out, key=lambda u: -u["gain"])


def mushroom_picks(pool_list, items):
    """手上的蘑菇 {顏色: 個數} 各該用在哪:每色只留給好處最大的那一處 → {(場地, 券別): use}。"""
    out, seen = {}, set()
    for u in mushroom_uses(pool_list):
        if (items or {}).get(u["color"], 0) > 0 and u["color"] not in seen:
            seen.add(u["color"])
            out.setdefault((u["field"], u["ticket"]), u)
    return out


def keep_table(plan):
    """「哪些條件留、哪些不留」:每個顏色依畫面看得到的 星數/挑食/放牧 分組,算該組的新圖鑑機率(= judge 的判斷)。
    回傳 [{color, keep:[(條件字, p, 名單)], drop:[…]}],依 color_order。"""
    out = []
    for col in plan["color_order"]:
        groups = {}
        for c in plan["candidates"]:
            if c["color"] == col:
                groups.setdefault((c["rare"], c["picky"], c["exer"]), []).append(c)
        keep, drop = [], []
        for (rare, picky, exer), cs in sorted(groups.items(), key=lambda kv: (kv[0][0], str(kv[0][1]), kv[0][2])):
            p = sum(c["value"] == 2 for c in cs) / len(cs)
            label = f"★{rare}{picky or ''}{'要放牧' if exer else ''}"
            names = [f"#{c['pNo']}{c['name']}" + ("(新)" if c["value"] == 2 else "") for c in cs]
            (keep if p >= plan["keep_min"] or any(c.get("uniq") for c in cs) else drop).append((label, round(p, 2), names))
        out.append(dict(color=col, keep=keep, drop=drop))
    return out


def describe(plan):
    """給人看的狩獵規則:地點、券別、瞄準顏色順序、留/不留條件。"""
    lines = [f"地點:{plan['field']};券:{plan['ticket']}券({plan['ticket_btn']})",
             "瞄準顏色順序:" + " > ".join(f"{o['color']}(新 {o['new']}/{o['n']}"
                                         + (f",地區唯一 {o['uniq']}" if o.get("uniq") else "") + ")" for o in plan["colors"])
             + ";每繩剩 >2.3 秒只瞄第一順位、>1.3 秒放寬到有新圖鑑的顏色、最後任何顏色"]
    for t in keep_table(plan):
        if not t["keep"] and not t["drop"]:
            continue
        k = "、".join(f"{l}({p:.0%})" for l, p, _ in t["keep"]) or "無"
        d = "、".join(f"{l}({p:.0%})" for l, p, _ in t["drop"]) or "無"
        lines.append(f"{t['color']}:留 {k};放生 {d}")
    lines.append(f"留的條件:抓到後該組新圖鑑機率 ≥ {plan['keep_min']:.0%},或該組可能是地區唯一圖鑑;"
                 + ("最後一次(還有 0 次)抓到的一律留" if plan["last_keep"] else "最後一次不合也放生"))
    return lines


def picky_label(foods):
    """挑食分級(使用者 2026-12-15):不挑食 = 所有飼料含雜糧都吃(食物欄空)、有點挑食 = 只吃兩種、挑食 = 只吃一種。
    pig_about.json eatable 字串長度 0/1/2 = 不挑食/挑食/有點挑食(190 種:131/40/19);pig-list 飼料欄用「＋」分隔。"""
    if foods is None:
        return None
    return {0: "不挑食", 1: "挑食", 2: "有點挑食"}.get(len(foods), "有點挑食")

def build(account, field, ticket, owned=(), keep_min=0.3, last_keep=True):
    if field not in FIELDS + GLOBAL or ticket not in TICKETS:
        raise SystemExit(f"場地要 {FIELDS + GLOBAL} 之一,券別要 普通/稀有")
    rows = section(field, ticket)
    have, read_at = collected(account)
    have = have - parents_wanted(account, have)
    owned = set(owned) | plaza_owned(account)
    ab = about()
    cands = []
    for r in rows:
        if r["unlock"]:                         # 全圖鑑後才出現(皇后豬/國王豬)→ 現在不會出現
            continue
        info = ab.get(r["pNo"]) or pig_list_row(r["pNo"])
        value = 0 if r["pNo"] in have else (1 if r["pNo"] in owned else 2)
        cands.append(dict(pNo=r["pNo"], name=r["name"], color=r["color"], rare=r["rare"],
                          picky=picky_label(info["foods"]), foods=info["foods"], exer=info["exer"],
                          price=info["price"], value=value, uniq=value == 2 and unique_field(r["pNo"]) is not None, buy=info.get("buy", True), life=info.get("life")))
    colors = {}
    for c in cands:
        colors.setdefault(c["color"], []).append(c)
    order = []
    for col, cs in colors.items():
        n = len(cs)
        new = [c for c in cs if c["value"] == 2]
        uniq = [c for c in new if c["uniq"]]   # 地區唯一的新圖鑑
        hunt = [c for c in new if not c["buy"]]           # 新圖鑑而且進貨買不到(只列出來看)
        order.append(dict(color=col, n=n, new=len(new), p_new=round(len(new) / n, 3),
                          uniq=len(uniq), p_uniq=round(len(uniq) / n, 3),
                          uniq_names=[f"#{c['pNo']}{c['name']}" for c in uniq],
                          hunt_new=len(hunt), p_hunt=round(len(hunt) / n, 3),
                          score=round(sum(weight(c["pNo"]) for c in new) / n, 3),     # 2026-12-16:權重 1/√可用管道數
                          p_any=round(sum(c["value"] >= 1 for c in cs) / n, 3),
                          avg_price=round(sum(c["price"] for c in cs) / n),
                          new_names=[f"#{c['pNo']}{c['name']}" + ("*" if not c["buy"] else "") for c in new]))
    # 2026-12-16 使用者:顏色順序 = 加權分數(新圖鑑的 1/√可用管道數 加總 ÷ 該色種數),同分看 p_new、p_any、售價
    # 2026-12-25 使用者:地區唯一圖鑑比例最優先,其次才是上面的順序
    order.sort(key=lambda o: (-o["p_uniq"], -o["score"], -o["p_new"], -o["p_any"], -o["avg_price"]))
    return dict(account=account, field=field, ticket=ticket, ticket_btn=TICKETS[ticket],
                codex_read_at=read_at, owned_now=sorted(owned), keep_min=keep_min, last_keep=last_keep,
                color_order=[o["color"] for o in order], colors=order, candidates=cands)


def judge(plan, color, rare, picky, exer):
    """抓到後:畫面讀到的 星數/挑食字樣/放牧 → (要不要留, p_new, 符合的候選名單)。
    讀不到的欄位(None)不拿來篩。picky 為畫面字樣(不挑食/有點挑食/挑食)。"""
    cs = [c for c in plan["candidates"] if color is None or c["color"] == color]
    def ok(c):
        if rare is not None and c["rare"] != rare:
            return False
        if picky is not None and c["picky"] is not None and picky != c["picky"]:
            return False
        if exer is not None and c["exer"] is not None and bool(exer) != bool(c["exer"]):
            return False
        return True
    m = [c for c in cs if ok(c)]
    if not m and plan.get("others"):            # 2026-12-22 活動狩獵:當月限定跟攻略站列的不一樣 → 查全部活動豬
        m = [c for c in plan["others"] if (color is None or c["color"] == color) and ok(c)]
    # 2026-12-25:可能是地區唯一圖鑑也留(同組已收集的多,機率常不到 keep_min → 以前瞄到了又放生);讀錯退回整色時不算
    uniq = any(c.get("uniq") for c in m)
    m = m or cs                                 # 全部篩掉 = 讀錯或資料有缺 → 退回整個顏色
    p_new = sum(c["value"] == 2 for c in m) / len(m) if m else 0.0
    return p_new >= plan["keep_min"] or uniq, round(p_new, 3), m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("account", choices=("blue", "money"))
    ap.add_argument("field", help="場地;寫 pools 只印四個場地+券別還有幾種新圖鑑")
    ap.add_argument("ticket", nargs="?", default="普通")
    ap.add_argument("--keep-min", type=float, default=0.3)
    ap.add_argument("--no-last-keep", action="store_true", help="最後一次抓到不合條件也放生(預設留)")
    ap.add_argument("--owned", default="", help="小屋現有品種 pNo,逗號分隔(hunt_auto.py 會自己從記憶體讀)")
    ap.add_argument("--print", action="store_true", help="只印不存")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    owned = [int(x) for x in a.owned.split(",") if x.strip()]
    if a.field == "pools":
        for p in pools(a.account, owned):
            print(f"{p['field']}{p['ticket']}券:新圖鑑 {p['new']} 種(只能狩獵 {p['hunt_new']}),"
                  f"最好顏色 新圖鑑 {p['p_raw']:.0%}、加權 {p['best']:.2f},× 命中 {HIT[p['field']]} = {p['score']:.2f}"
                  f"  {'、'.join(p['names'])}")
        return
    plan = build(a.account, a.field, a.ticket, owned, a.keep_min, not a.no_last_keep)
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

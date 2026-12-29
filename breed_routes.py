"""留種判斷用的配種路線(2026-12-14,使用者指定:docs\\pig-farm-mix-pig-list.md「配種配方」表裡的全部配方都算)。

routes_for(pNo, got) → 這隻豬當親代、最後能配出【還沒收集】的豬的所有路線(最多 MAX_DEPTH 步),短的在前。
  - 一步就配出未收集的 → 直接算。
  - 配出的是隱藏中間豬(#800–#805)或已收集的 → 再往下找一步,直到配出未收集的(或超過 MAX_DEPTH)。
  - 「任一雜種豬」= #1–#5 任一色。
測試:python breed_routes.py 17   (印出撲滿的路線)
"""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DOC = os.path.join(HERE, "docs", "pig-farm-mix-pig-list.md")
MAX_DEPTH = 3
HIDDEN = range(800, 806)                 # 圖鑑外的配種中間豬,不算「收集」目標
ANY_MIX = [1, 2, 3, 4, 5]
LEGACY = {403, 405, 407, 411, 412, 417}  # 傳承級:父母都要自己養,也不算在 186 種裡(pig-list「傳承級配種」)
NO_BORROW = {13, 44, 141} | LEGACY       # 結果是這些的配方不能借公豬,公豬要自己留(pig-list 文件註記;13 黑豬 = 圖鑑外的 #800 互配,租不到;
                                         # 44 野家混合豬 = 野豬 × 雜種豬(肉色):2026-12-29 BLUE 打開出租清單沒有野豬。清單只列遊戲配種表裡 isview = 1 的組合,這組不在表裡)
_cache = {}


def _pig(cell, names):
    cell = cell.strip()
    if cell == "任一雜種豬":
        return ANY_MIX
    m = re.match(r"#(\d+)\s*(.*)", cell)
    if not m:
        return []
    n = int(m.group(1))
    names.setdefault(n, m.group(2).strip())
    return [n]


def recipes():
    """[(result, parents1, parents2, prob)], names{pNo: 名字};文件改了會自動重讀。"""
    mt = os.path.getmtime(DOC)
    if _cache.get("mt") == mt:
        return _cache["rec"], _cache["names"]
    names, rec, on = {}, [], False
    for line in open(DOC, encoding="utf-8-sig"):
        if line.startswith("## "):
            on = line.strip() == "## 配種配方"
            continue
        if not on or not line.startswith("| #"):
            continue
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        res, p1, p2 = _pig(c[0], names), _pig(c[1], names), _pig(c[2], names)
        if res and p1 and p2:
            rec.append((res[0], p1, p2, c[3]))
    names.update({n: f"雜種豬#{n}" for n in ANY_MIX if n not in names})
    _cache.update(mt=mt, rec=rec, names=names)
    return rec, names


def _side(p, names):
    return "任一雜種豬" if p == ANY_MIX else names.get(p[0], f"#{p[0]}")


def step_text(r, names):
    res, p1, p2, prob = r
    return f"{_side(p1, names)} + {_side(p2, names)} → {names.get(res, '#%d' % res)}" + ("" if prob == "100%" else f" {prob}")\
        + ("(不能借公豬,公豬要自己留)" if res in NO_BORROW else "")


def routes_for(pno, got, max_depth=MAX_DEPTH):
    """回傳 [{"goal": 名字, "steps": [文字…]}],短的在前;空 = 沒有能配出未收集豬的路線。"""
    rec, names = recipes()
    out = []

    def walk(pig, path, seen):
        for r in rec:
            if pig not in r[1] and pig not in r[2]:
                continue
            res = r[0]
            if res in seen:
                continue
            p = path + [r]
            if res not in got and res not in HIDDEN:
                out.append(p)
            elif len(p) < max_depth:
                walk(res, p, seen | {res})

    walk(pno, [], {pno})
    out.sort(key=len)
    seen, res = set(), []
    for p in out:
        key = tuple(x[:1] + (tuple(x[1]), tuple(x[2])) for x in p)
        if key not in seen:
            seen.add(key)
            res.append({"goal": names.get(p[-1][0], f"#{p[-1][0]}"), "steps": [step_text(x, names) for x in p]})
    return res


def pairs_for(pno, got):
    """一步就能配出未收集豬的組合(日報用):[{"goal","prob","partner","ok"}],租得到公豬的在前。
    ok=False:另一半是雜種(租公豬租不到雜種)或結果不能借公豬 → 要先自己留公豬。"""
    rec, names = recipes()
    out = []
    for res, p1, p2, prob in rec:
        if res in got or res in HIDDEN or (pno not in p1 and pno not in p2):
            continue
        other = p2 if pno in p1 else p1
        partner = _side(other, names)
        out.append(dict(goal=names.get(res, f"#{res}") + ("(傳承級,不算 186 種)" if res in LEGACY else ""), prob=prob, partner=partner,
                        ok=res not in NO_BORROW and "雜種" not in partner))
    out.sort(key=lambda x: (not x["ok"], -float(re.sub(r"[^\d.]", "", x["prob"]) or 0)))
    return out


# 2026-12-22:公豬要自己留的配方:雜種(租不到雜種公豬)和精英+精英。{親代類: 能配出的}
def own_recipes(got):
    """兩頭都要自己養(不能借公豬)、又還沒收集的配方 [(結果, a, b)]。目前是中國雜種豬 #141、野家混合豬 #44;傳承級不算 186 種,不做。"""
    return [(r[0], r[1][0], r[2][0]) for r in recipes()[0]
            if r[0] in NO_BORROW - LEGACY and r[0] not in got and len(r[1]) == len(r[2]) == 1]


def own_goal(a, b, got):
    """自己養的 a、b 兩頭可以配出哪種(公豬借不到的)未收集的豬 → pNo;配不出 → None。"""
    return next((r for r, x, y in own_recipes(got) if {int(a), int(b)} == {x, y}), None)


def mix_mate(pno, got):
    """要跟自己養的雜種豬配才有新圖鑑的品種(野豬)→ (目標 pNo, 哪一種雜種豬);不是 → None。
    雜種豬常常有,難的是這一頭 → 公母都先放廣場等,雜種豬長成再過來配(codex_breed.direct)。"""
    if pno in ANY_MIX:
        return None
    return next(((r, b if a == pno else a) for r, a, b in own_recipes(got) if pno in (a, b) and {a, b} & set(ANY_MIX)), None)


def twins(got):
    """同一種圖鑑外中間豬公母互配才有的目標 {中間豬: 目標}。2026-12-25:目前就是 {800 特別的伯克夏豬: 13 黑豬}。"""
    return {a: r for r, a, b in own_recipes(got) if a == b and a in HIDDEN}


def twin_parent(t):
    """要配出中間豬 t,廣場的 ♀ 該是哪一種(同品種互配,公的可以借)→ pNo;沒有 → None。"""
    return next((r[1][0] for r in recipes()[0] if r[0] == t and r[1] == r[2] and len(r[1]) == 1), None)


def borrow(b):
    """♀ b 的配方裡,另一半是借得到的公豬:[(結果, 公豬 pNo, 機率 0~1)]。雜種豬、圖鑑外中間豬、NO_BORROW 的借不到。"""
    out = []
    for res, p1, p2, prob in recipes()[0]:
        for me, other in ((p1, p2), (p2, p1)):
            if me != [b] or len(other) != 1 or res in NO_BORROW or other[0] in ANY_MIX or other[0] in HIDDEN:
                continue
            x = (res, other[0], float(re.sub(r"[^\d.]", "", prob) or 0) / 100)
            if x not in out:
                out.append(x)
    return out


def plan(b, got, pending=(), depth=MAX_DEPTH):
    """♀ b 要借哪種公豬 → dict(mate 公豬, res 這一胎要的, p 這一胎的機率 %, steps 總共配幾次, q 一路成功的機率 0~1, goal 最後的目標);沒有 → None。
    次數少的優先,再比機率;同一種公豬能配出好幾種 → 機率加起來。中間生出來的餵母藥生 ♀,養大再借下一頭。
    pending = 已經懷著、正在養的,不用再配。
    2026-12-29:以前看路線文字有沒有「雜種」兩字判斷借不借得到,自己生的「特別的雜種豬」也被擋掉 → #6 蘭德萊斯、#15 大約克夏的 ♀ 都沒拿去配坎伯蘭豬。"""
    best = {}
    for res, mate, p in borrow(b):
        if res == b or res in pending:
            continue
        if res not in got and res not in HIDDEN:
            n, q, goal = 1, p, [res]
        elif res in twins(got):                  # 公母各一頭互配才有目標 → 這一胎只算一半;之後兩頭都是自己的,不用借
            if twins(got)[res] in pending:
                continue
            n, q, goal = 2, p / 2, [twins(got)[res]]
        else:
            sub = plan(res, got, pending, depth - 1) if depth > 1 else None
            if not sub:
                continue
            n, q, goal = 1 + sub["steps"], p * sub["q"], sub["goal"]
        k = best.setdefault((n, mate), dict(mate=mate, res=[], p=0, steps=n, q=0, goal=[]))
        k["res"].append(res)
        k["p"] += p * 100
        k["q"] += q
        k["goal"] += [g for g in goal if g not in k["goal"]]
    return min(best.values(), key=lambda x: (x["steps"], -x["q"]), default=None)


def covered(herd, sows, got):
    """不用再找親代的目標:正在養的、手上的 ♀ 等著要配的、已經懷著的。
    herd = 自己養著、還能配的豬 [(pNo, "♀" / "♂" / None)];sows = 懷孕中的 [[目標 pNo…]]。"""
    out = {b for b, _ in herd if b not in got and b not in HIDDEN} | {g for s in sows for g in s}
    out |= {b for b, sex in herd if sex == "♀" and b in HIDDEN and b not in twins(got)}
    for b, sex in herd:
        p = plan(b, got) if sex == "♀" else None
        if p:
            out |= set(p["res"]) - set(twins(got)) | set(p["goal"])
    for g, a, b in own_recipes(got):
        if (a, "♀") in herd and (b, "♂") in herd or (b, "♀") in herd and (a, "♂") in herd:
            out |= {g} | {a} & set(twins(got))         # 中間豬(#800)公母都有了 → 也不用再生
    return out


STEP = 0.6                               # 每多配一次價值打 6 折:多佔一格養小豬、付租金,還可能借不到或養失敗


def parent_worth(got, herd=(), sows=(), weight=lambda n: 1.0):
    """2026-12-29:已經收集、養大後還能配出新圖鑑的品種 → {pNo: (♀ 的價值, ♂ 的價值)},新圖鑑本身 = weight(1/√管道數)。
    ♀ 借公豬就能配(plan);兩頭都要自己養的(中國雜種豬)先找 ♀,手上有 ♀ 了才找另一種的 ♂(反過來也行);野家混合豬先找野豬。
    只有黑豬是 2026-12-25 使用者同意補的 → 這裡把別的配種目標也照同樣想法算進來。"""
    done, out = covered(herd, sows, got), {}
    for b in {x[0] for r in recipes()[0] for x in r[1:3] if len(x) == 1 and 1 <= x[0] < 800}:
        p = plan(b, got, done)
        if p and not (b in ANY_MIX and p["steps"] > 1):      # 雜種豬要配兩次以上的不走(codex_breed.plan)
            out[b] = (max(weight(g) for g in p["goal"]) * p["q"] * STEP ** p["steps"], 0.0)
    pairs = [(g, a, b) for g, a, b in own_recipes(got) if a != b and g not in done]
    has = {sex: {b for b, s in herd if s == sex} for sex in "♀♂"}
    for g, a, b in pairs:
        for me, other in ((a, b), (b, a)):
            ready = {s: any(g2 == g and x in has[s] for g2, *ab in pairs for x in ab) for s in "♀♂"}
            f = STEP if other in has["♂"] else 0.0 if ready["♀"] else STEP ** 2
            m = STEP if other in has["♀"] else 0.0
            if me in ANY_MIX:                    # 雜種豬:手上有野豬了才找,而且要另一個性別的
                f = STEP if other in has["♂"] else 0.0
            elif other in ANY_MIX:               # 野豬:公母都行(雜種豬常常有);已經有一頭就不用
                f = m = 0.0 if me in has["♀"] | has["♂"] else STEP ** 2
            old = out.get(me, (0.0, 0.0))
            out[me] = (max(old[0], f * weight(g)), max(old[1], m * weight(g)))
    return {b: v for b, v in out.items() if max(v) > 0}


def male_goals(pno, got):
    """這頭公豬留下來能配出哪些未收集的豬 [pNo]。只看「另一半自己養、公豬租不到」的配方。"""
    if pno is None:
        return []
    pno = int(pno)
    if pno in ANY_MIX:
        return [r[0] for r in recipes()[0] if (r[1] == ANY_MIX or r[2] == ANY_MIX) and r[0] not in got]
    if pno == 143 and 143 in got:            # 第一頭精英豬先出貨登錄圖鑑,之後才留
        return [r[0] for r in recipes()[0] if r[1] == [143] and r[2] == [143] and r[0] not in got]
    return sorted({r for r, a, b in own_recipes(got) if pno in (a, b)})      # 2026-12-23:中國品種 → 中國雜種豬


def male_pair(pno, got, plaza):
    """plaza = plaza.pigs_in()。要留 → (說明, 路線);不留 → (None, [])。"""
    goals = male_goals(pno, got)
    if not goals:
        return None, []
    rec, names = recipes()
    if pno in twins(got):                    # 2026-12-25:中間豬很難拿到,不等 ♀ 先來就留;已經有一頭 ♂ 就不用
        if any(p["bType"] == pno and p["sex"] == "♂" and not p["paired"] and not p.get("used") for p in plaza):
            return None, []
        g = twins(got)[pno]
        step = f"{names.get(pno)}♂ + {names.get(pno)}♀ → {names.get(g)}"
        return f"等另一頭 {names.get(pno)} ♀ 自動配:{names.get(g)}", [dict(goal=names.get(g), steps=[step])]
    if m := mix_mate(pno, got):              # 2026-12-29:野豬不等雜種豬先來就留;已經有一頭野豬在等就不用
        if any(p["bType"] == pno and not p["paired"] and not p.get("used") for p in plaza):
            return None, []
        g, o = (names.get(x, f"#{x}") for x in m)
        return f"等自己養的{o} ♀ 自動配:{g}", [dict(goal=g, steps=[f"{names.get(pno)}♂ + {o}♀ → {g}"])]
    if pno not in ANY_MIX and pno != 143:
        # 2026-12-23:中國品種的 ♂,廣場有另一種中國品種的 ♀ 在等才留(codex_breed.py 同一輪就會配);已經有一頭 ♂ 在等就不留
        idle = [p for p in plaza if not p["paired"] and not p["rented"] and not p.get("used")]
        f = next((p for p in idle if p["sex"] == "♀" and own_goal(pno, p["bType"], got)), None)
        if not f or any(p["sex"] == "♂" and own_goal(p["bType"], f["bType"], got) for p in idle):
            return None, []
        g = own_goal(pno, f["bType"], got)
        step = f"{names.get(pno, '#%d' % pno)} + {names.get(f['bType'], '#%d' % f['bType'])} → {names.get(g, '#%d' % g)}"
        return f"和廣場的 {names.get(f['bType'], '#%d' % f['bType'])} no{f['no']} ♀ 自動配:{names.get(g, '#%d' % g)}", [dict(goal=names.get(g, f"#{g}"), steps=[step])]
    kind = ANY_MIX if pno in ANY_MIX else [143]
    here = [p for p in plaza if p["bType"] in kind and not p["paired"] and not p["rented"]]
    females = [p for p in here if p["sex"] == "♀"]
    if len(females) < len(here):
        return None, []                       # 已經有一頭公的在等
    goal = "、".join(f"{names.get(g, '#%d' % g)}" for g in goals)
    if females:
        f = females[0]                        # 2026-12-22 使用者確認:雜種互配不用一定要肉色
        why = f"可和廣場的 {names.get(f['bType'], '#%d' % f['bType'])} no{f['no']} ♀ 配:{goal}"
    else:
        why = f"等一頭{'雜種' if kind == ANY_MIX else '精英'}母豬來配:{goal}"
    routes = [dict(goal=names.get(r[0], f"#{r[0]}"), steps=[step_text(r, names)])
              for r in rec if r[0] in goals and (pno in r[1] or pno in r[2])]
    return why, routes


def collected():
    try:
        d = json.load(open(os.path.join(HERE, "codex_blue.json"), encoding="utf-8-sig"))
        got = {c.get("pNo") for c in d.get("collected", [])}
    except (OSError, ValueError):
        return set()
    try:                                     # 2026-12-25:掃描一天一次 → 加上掃描後巡場出貨的,免得當天還把已收集的當目標
        got |= {int(x) for x in json.load(open(os.path.join(HERE, "codex_pending.json"), encoding="utf-8-sig"))}
    except (OSError, ValueError, TypeError):
        pass
    return got


if __name__ == "__main__":
    got = collected()
    for a in sys.argv[1:]:
        rs = routes_for(int(a), got)
        print(f"#{a}:{len(rs)} 條")
        for r in rs:
            print("  ", r["goal"], "|", " ⇒ ".join(r["steps"]))

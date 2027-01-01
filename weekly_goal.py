r"""每週任務能自動解的都解(2026-12-29 使用者:「兩條都加, 之後每周任務能解的都要解」;BLUE、賺錢號都一樣)。
weekly_missions.py(每週一 08:00、每天 21:00、日報開始時)把任務頁讀進 weekly_blue.json / weekly_money.json;
這裡把每個任務換成「還差幾頭」,巡場的程式來問現在該做什麼。這支不碰遊戲。

  出貨 N 隻 160kg 以上    routine.py:挑最省就養得到的豬,先餵免費雜糧,長成了不夠重就留著繼續餵;截止前 2 天還不夠才用玉米;夠重了從小屋直接出貨
  配種出 N 隻             還差幾頭就再配幾次:賺錢號(平常配滿 breed_until 次就停)、BLUE(平常只配新圖鑑和雜種豬)都借最便宜的公豬
  從養殖中心進貨 N 隻      BLUE 平常空位都拿去狩獵 → 照剩下的天數,每天先用幾格進貨;賺錢號平常就會滿
  從小豬狩獵中獲取 N 隻    賺錢號平常不狩獵 → 照天數每天幾次,只用普通券(沒券用 500pt 買;稀有券留給使用者,活動券只在期間限定狩獵場用);BLUE 平常就會滿
  出貨 N 隻 / 母豬 / 公豬、累積出貨點數   平常的出貨兩三天就會滿,不用另外做
  在拍賣中成功競拍 N 隻    要跟別的玩家出價,程式不會做 → 日報寫還差幾隻
  名稱對不到上面的         日報列出來(遊戲現在只有這 9 種,見 docs/weekly-missions.md;改版加了新的才會遇到)
任務頁讀過之後又做到的(出了一頭 160kg、生了一頭…)自己從紀錄加上去;任務過期、做完了 → 什麼都不做。
    python weekly_goal.py    印兩個帳號每個任務還差多少、誰在做
"""
import datetime as dt, json, math, os, re, sys

import feed10, grow_weight

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = {"blue": "BLUE", "money": "賺錢號"}
T = "%Y-%m-%d %H:%M"
KINDS = (("kg", r"^出貨\d+.?(\d{2,3})(?:kg|公斤)以上"), ("sow", r"^出貨\d+.?母豬?$"), ("boar", r"^出貨\d+.?公豬?$"),
         ("pt", r"^累積出貨點數"), ("ship", r"^出貨\d+.?豬?$"), ("hunt", r"^從小豬狩獵中獲取\d+.?小?豬?$"),
         ("buy", r"^從養殖中心進貨\d+.?小?豬?$"), ("breed", r"^配種出\d+.?小?豬?$"), ("bid", r"^在拍賣中成功競拍\d+.?小?豬?$"))
HOW = {"kg": "巡場挑豬留久一點吃雜糧,夠重才出貨(截止前 2 天還不夠才餵玉米)", "breed": "巡場放母豬進廣場、借公豬配", "bid": "要跟別的玩家出價,程式不會做 → 使用者競拍",
       "buy": "巡場進貨", "hunt": "巡場狩獵(賺錢號只用普通券)", "ship": "平常的出貨就會滿", "sow": "平常的出貨就會滿",
       "boar": "平常的出貨就會滿", "pt": "平常的出貨就會滿"}
# ---- 養到 160kg ----
SAFE = 0.1                  # 多養一點點,免得四捨五入後差一點沒算到
SLOT_PT = 176               # 長成後多佔小屋一小時少賺多少(賺錢號 12-22~28 平均一天賺 29,550pt ÷ 7 格 ÷ 24;BLUE 差不多)。要超過 250 玉米才比雜糧划算
STAY_H = 36                 # 長成後最多留幾小時(48 小時會變老豬)
LAST_H = 1.0                # 截止前幾小時就要出貨
GOOD_H = 48                 # 截止前幾小時起才用要花錢的飼料;之前只餵牠能吃的最便宜的(2026-12-29 使用者:「改成先餵雜糧」)
WAIT_DAYS, WAIT_PT, MAX_PT = 3, 2000, 9000      # 一頭最多花多少(飼料 + 多佔小屋):還有 3 天以上時 2000(模擬最省),之後放寬到 9000
# ---- 配種 ----
BIRTH_H = 4                 # 截止前幾小時起不再為任務配新的(★5 要 3 小時,加上巡場間隔)


def jl(name, default):
    try:
        return json.load(open(os.path.join(HERE, name), encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def parse(task):
    """任務名稱 → (種類, 公斤);不認得 → (None, None)。"""
    for kind, pat in KINDS:
        if m := re.search(pat, task or "", re.I):
            return kind, int(m.group(1)) if kind == "kg" else None
    return None, None


def events(acc, kind, t0):
    """events.jsonl 裡 t0(YYYY-MM-DD HH:MM)之後的進貨 / 出貨筆數。"""
    n = 0
    try:
        for line in open(os.path.join(HERE, "events.jsonl"), encoding="utf-8"):
            if t0[:10] <= line[7:17]:                       # {"t": "2026-12-29T…:先看日期,不用整行解析
                e = json.loads(line)
                n += e.get("account") == acc and e.get("kind") == kind and e["t"][:16].replace("T", " ") > t0
    except (OSError, ValueError, KeyError):
        pass
    return n


def since(acc, kind, kg, t0):
    """任務頁在 t0 讀過之後,紀錄裡又做到幾頭。"""
    if kind == "kg":
        return sum(x["kg"] >= kg and x["at"] > t0 for x in jl(f"weekly_goal_{acc}.json", {}).get("heavy", []))
    if kind == "breed":
        logs = jl("codex_breed_state_money.json" if acc == "money" else "codex_breed_state.json", {}).get("log", [])
        logs = logs + (jl("breed_state.json", {}).get("log", []) if acc == "blue" else [])
        return sum("生了小豬" in x and x[:16] > t0 for x in logs)
    if kind == "hunt":
        return sum(x.get("time", "") > t0 for x in jl(f"hunt_state_{acc}.json", {}).get("kept", []))
    return events(acc, kind, t0) if kind in ("buy", "ship") else 0


def rows(acc, now=None):
    """這週每個任務 → [{task, kind, kg, target, left, reward, deadline, status}];過期 / 讀不到 → []。"""
    now, d = now or dt.datetime.now(), jl(f"weekly_{acc}.json", {})
    try:
        end = dt.datetime.strptime(d["deadline"], T)
    except (KeyError, TypeError, ValueError):
        return []
    out = {}
    for m in d.get("missions", []) if end > now else []:
        kind, kg = parse(m.get("task"))
        target = m.get("target") or 0
        left = 0 if m.get("status") in ("已領", "可領", "完成待確認") else max(0, target - (m.get("progress") or 0))
        if left:
            left = max(0, left - since(acc, kind, kg, d.get("updated") or ""))
        key = (kind or m.get("task"), kg, target)
        if key in out:                                      # 名稱換行被 OCR 拆成兩列的同一個任務
            out[key]["left"] = min(out[key]["left"], left)
        else:
            out[key] = dict(task=m.get("task"), kind=kind, kg=kg, target=target, left=left, deadline=end,
                            reward=f"{m.get('reward')}×{m.get('qty')}", status=m.get("status"))
    return list(out.values())


def goal(acc, kind, now=None):
    """這種任務裡還差最多的那個;沒有 / 做完了 → None。"""
    return max((r for r in rows(acc, now) if r["kind"] == kind and r["left"] > 0), key=lambda r: r["left"], default=None)


def due(acc, kind, now=None):
    """進貨 / 狩獵任務:現在這一格要不要先做一次。照剩下的天數平均分,提早一天做完。"""
    now, r = now or dt.datetime.now(), goal(acc, kind, now)
    if not r:
        return False
    days = max(1, math.ceil((r["deadline"] - now).total_seconds() / 86400) - 1)
    today = since(acc, kind, None, now.strftime("%Y-%m-%d 00:00"))
    return today < math.ceil((r["left"] + today) / days)


def pregnant(acc):
    """腳本配的、還沒生的 ♀ 幾頭。已經不在廣場的(使用者自己接了小豬)不算。"""
    pigs = jl("codex_breed_state_money.json" if acc == "money" else "codex_breed_state.json", {}).get("pigs", [])
    pigs = pigs + (jl("breed_state.json", {}).get("pigs", []) if acc == "blue" else [])
    return sum(p.get("sex") == "♀" and bool(p.get("paired")) and not p.get("born") and not p.get("missing") for p in pigs)


def sows(acc, now=None):
    """「配種出 N 隻」還要再配幾次 = 還差的 − 已經懷著的;快截止了、生不出來 → 0。"""
    now, r = now or dt.datetime.now(), goal(acc, "breed", now)
    if not r or r["deadline"] - now < dt.timedelta(hours=BIRTH_H):
        return 0
    return max(0, r["left"] - pregnant(acc))


# ---------- 養到指定公斤 ----------
def kg_plan(q, lim, foods, price, end, now=None):
    """把這頭養到 lim 公斤的計畫 → {kg, need, food, pt, stay, cost, end};來不及 → None。
    food = 這一餐餵什麼(每一餐都重算;截止前 GOOD_H 小時起才會選要花錢的,剩下的靠便宜飼料就夠了自動換回來)、pt = 還要花的飼料錢、
    stay = 長成後大約還要留幾小時、cost = 飼料錢 + 多佔小屋的時間(挑豬用)。"""
    now, b, w = now or dt.datetime.now(), q["breed"], grow_weight.kg(q)
    if w is None or not foods:
        return None
    grown, cad, hit = feed10.eta(b, now), feed10.cadence(b), grow_weight.HIT
    if not q["shippable"] and grown > end:
        return None
    base = min(foods, key=lambda f: (price[f], -grow_weight.GAIN[f]))
    if end - now > dt.timedelta(hours=GOOD_H):
        foods = [base]                                                      # 還早 → 只餵便宜的
    way = lambda food, pt, stay=0.0: dict(kg=w, need=lim, food=food, pt=round(pt), stay=round(stay, 1), cost=round(pt + stay * SLOT_PT), end=end)
    if w >= lim:
        return way(base, 0)
    mins = lambda t: max(0.0, (t - now).total_seconds() / 60)
    meals = lambda m: (int(m // cad) + 1) * hit if m > 0 else 0
    gap, g0 = lim - w, grow_weight.GAIN[base]
    n0 = meals(0 if q["shippable"] else mins(grown))                        # 長成前吃得到幾餐
    stay_h = 0 if feed10.rush(b, now) else STAY_H                           # 期間限定狩獵場開著 → 長成就出貨,不留
    n1 = meals(min(mins(end), mins(grown + dt.timedelta(hours=stay_h))))    # 連長成後留著的
    slack = max(0.0, grow_weight.SD * math.sqrt(n0) - (n1 - n0) * g0)      # 運氣不好少長的;長成後還能多留幾餐就不用先多餵
    if g0 * n0 - slack >= gap:
        return way(base, n0 * price[base])
    best = None
    for f in foods:
        g = grow_weight.GAIN[f]
        x = (gap + slack - g0 * n0) / (g - g0) if g > g0 else math.inf      # 長成前要有幾餐吃好的
        if x <= n0:
            c = way(f, x * price[f] + (n0 - x) * price[base])
        else:
            n = gap / g
            if n + grow_weight.SD * math.sqrt(n) / g > n1:
                continue
            c = way(f, n * price[f], max(0.0, n - n0) / hit * cad / 60)
        if best is None or c["cost"] < best["cost"]:
            best = c
    return best


def kg_picks(acc, pigs, foods, price, usable=lambda q: True, now=None):
    """「出貨 N 隻 160kg 以上」:小屋裡挑還要花最少的幾頭 → {no: kg_plan 的結果}。每一輪重挑:已經餵過的還差得少,自然會繼續是牠。
    pigs = routine 的豬、foods(豬) = 牠能吃的飼料、usable(豬) = 可以拿來做這個(不是要配種的、沒有體重上限…)。"""
    now, out = now or dt.datetime.now(), {}
    for r in sorted((r for r in rows(acc, now) if r["kind"] == "kg" and r["left"] > 0), key=lambda r: -r["kg"]):
        end = r["deadline"] - dt.timedelta(hours=LAST_H)
        cap = WAIT_PT if r["deadline"] - now > dt.timedelta(days=WAIT_DAYS) else MAX_PT
        plans = [(p["cost"], q["no"], p) for q in pigs if q["no"] not in out and usable(q)
                 and (p := kg_plan(q, r["kg"] + SAFE, foods(q), price, end, now)) and p["cost"] <= cap]
        out.update({no: p for _, no, p in sorted(plans, key=lambda x: x[:2])[:r["left"]]})
    return out


def shipped(acc, q, now=None):
    """出貨成功後記下夠重的豬(任務頁一天只讀兩次,中間靠這個數)。"""
    w = grow_weight.kg(q)
    if w is None or w < 150:
        return
    path = os.path.join(HERE, f"weekly_goal_{acc}.json")
    st = jl(f"weekly_goal_{acc}.json", {})
    st["heavy"] = (st.get("heavy", []) + [dict(no=q.get("no"), name=(q.get("breed") or {}).get("name"), kg=w,
                                               at=(now or dt.datetime.now()).strftime(T))])[-30:]
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


# ---------- 給日報 ----------
def for_user(now=None):
    """程式做不到、要使用者自己做的任務 → 日報「今天要你做的」。"""
    return [f"{name}:週任務要在拍賣標到小豬,還差 {r['left']} 隻({r['deadline']:%m/%d} 截止,獎勵 {r['reward']})"
            for acc, name in NAME.items() for r in rows(acc, now) if r["kind"] == "bid" and r["left"]]


def how(task):
    """這個任務誰在做(一句話)。"""
    return HOW.get(parse(task)[0], "程式不認得這種任務 → AI 今天看能不能解,能就加進 weekly_goal.py 的 KINDS")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    for acc, name in NAME.items():
        rs = rows(acc)
        print(f"{name}:" + ("" if rs else "這週的任務還沒讀到(weekly_missions.py)"))
        for r in rs:
            print(f"  {r['task']}:" + (f"還差 {r['left']}({how(r['task'])})" if r["left"] else "完成") + f",獎勵 {r['reward']}")
        if n := sows(acc):
            print(f"  → 還要再配 {n} 次(懷孕中 {pregnant(acc)} 頭)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

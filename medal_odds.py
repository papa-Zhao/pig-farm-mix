r"""小章機率(2026-12-29):拍賣場看到的小豬,只餵最低次數,長成後剛好拿得到「重量小章」的機率。只算數字,不碰遊戲。

    python medal_odds.py 23.4 71 36        # 這個公斤數的 #71、#36 各有多少機會
    python medal_odds.py                   # 每種豬:小章上限、最少要餵什麼、幾公斤以下的小豬有 98% 以上機會

怎麼算(都是從遊戲程式讀出來的,見記憶 codex-medals、mumu-feed-weight-odds):
  長成後公斤 = 小豬畫面上的公斤 + 98 + 每次餵食增加的;≤ 小章上限就有(剛好等於也算,比到 0.1kg)。
  最少要餵:總次數夠,而且喜歡的飼料每一種都吃過(挑食的豬不吃別的)→ 其餘次數用增重最少的那種。
  雜種豬和野豬(SAME)沒餵也會長成自己(次數不夠時,遊戲就是變成同色的雜種豬 / 野豬)→ 0 次。
  有體重條件的豬(grow_weight.LIMIT)還要達到條件,不然會變成別的品種。
資料:圖鑑網站\index.html 的 D / EVD(飼料、次數)、XT(小章上限)、COND(要按順序餵的)。沒有上限資料的豬 → None。
"""
import json, os, re, sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(HERE, "圖鑑網站", "index.html")
FOODS = ("雜糧", "素食MIX", "紅薯", "玉米", "草本飼料", "橡子", "高級MIX", "松露")
BASE = dict(zip(FOODS, (1, 1, 1, 4, 4, 4, 5, 6)))       # 增重的骰子:基數 + 0~9
GROW_KG = 98                                            # 小豬畫面 = 原始 + 22,長成 = 原始 + 120
BONUS = {50: 180, 508: 180, 528: 200}                   # 達到體重條件後,遊戲再加的公斤
FAKE = range(800, 806)                                  # 特別的雜種豬:遊戲表裡是 999 / 1,等於沒有標準
SAME = (1, 2, 3, 4, 5, 29)
_cache = {}


def site():
    """{編號: {name, color, star, graze, foods, need, order, small}},資料全部來自圖鑑網站首頁。"""
    if "site" in _cache:
        return _cache["site"]
    t = open(SITE, encoding="utf-8").read()

    def const(name):
        return json.JSONDecoder().raw_decode(t, re.search(rf"const {name}=", t).end())[0]
    out = {}
    for p in const("D")["p"]:
        foods = [f for f in re.split(r"\s*[+、]\s*", p["f"]) if f in BASE]
        out[p["no"]] = dict(name=p["n"], color=p["col"], star=p["s"], graze=p["g"], foods=foods, need=p["c"])
    for k, (name, star, color, _, foods, graze, need, _) in const("EVD").items():
        out.setdefault(int(k), dict(name=name, color=color, star=star, graze=bool(graze), foods=[FOODS[int(c) - 1] for c in foods], need=need))
    cond, xt = const("COND"), const("XT")
    for no, p in out.items():
        c, x = cond.get(str(no)) or [[], 0], xt.get(str(no), [])
        p["order"] = [FOODS[i - 1] for i in c[0]] if c[1] else []
        p["small"] = x[1] if len(x) > 1 and x[1] and no not in FAKE else None
        p["big"] = x[2] if len(x) > 2 and x[2] and no not in FAKE else None
    _cache["site"] = out
    return out


def meals(no):
    """最少要餵的飼料 [飼料, …],增重最少的搭配。"""
    p = site()[no]
    if no in SAME:
        return []
    if p["order"]:
        return p["order"]
    foods = p["foods"] or ["雜糧"]
    light = min(foods, key=BASE.get)
    return foods + [light] * (max(1, p["need"]) - len(foods))


def meals_text(no):
    """「餵雜糧 1 次」「餵素食MIX 2 次+紅薯 1 次」「不用餵」。"""
    return "餵" + "+".join(f"{f} {n} 次" for f, n in Counter(meals(no)).items()) if meals(no) else "不用餵"


def one(food):
    """吃一次增加多少:{0.1kg 的倍數: 100 種結果裡占幾種}。"""
    out = Counter()
    for dice in range(10):
        n = BASE[food] + dice
        low = 0 if n <= 5 else 5 if n <= 8 else 15 if n <= 10 else 25 if n <= 13 else 35
        for extra in range(10):
            out[low + (extra if low else 0)] += 1
    return out


def gains(foods):
    """照這些飼料各吃一次,總共增加多少:{0.1kg 的倍數: 占幾種},全部加起來 = 100 的次數次方(用整數算,不會有小數誤差)。"""
    key = tuple(sorted(foods))
    if key not in _cache:
        total = Counter({0: 1})
        for f in key:
            new, step = Counter(), one(f)
            for a, x in total.items():
                for b, y in step.items():
                    new[a + b] += x * y
            total = new
        _cache[key] = total
    return _cache[key]


def chance(no, kg):
    """(幾 %, 小章上限)。kg = 小豬畫面上的公斤數。沒有小章標準的品種 → (None, None)。"""
    import grow_weight
    p = site().get(no)
    if not p or not p["small"]:
        return None, None
    lo, hi, _ = grow_weight.LIMIT.get(no, (None, None, None))
    tenth = lambda x: round(x * 10)
    start, top = tenth(kg + GROW_KG), tenth(p["small"] - BONUS.get(no, 0))
    if hi is not None:
        top = min(top, tenth(hi))
    bottom = tenth(lo) if lo is not None else 0
    foods = meals(no)
    good = sum(n for g, n in gains(foods).items() if bottom <= start + g <= top)
    return 100 * good / 100 ** len(foods), p["small"]


def big_meals(no, more):
    """要增重 more 公斤大約餵哪些飼料 [飼料, …](照平均增重算)。
    使用者 2027-01-01 要求:不挑食的用松露,挑食 / 有點挑食的用牠吃的裡面價位高的;喜歡的每一種至少一次、總次數也要夠。"""
    import grow_weight
    p = site()[no]
    best = max(p["foods"], key=FOODS.index) if p["foods"] else "松露"      # FOODS 由便宜排到貴
    out = list(p["order"] or p["foods"])
    while len(out) < p["need"] or sum(grow_weight.GAIN[f] for f in out) < more:
        out.append(best)
    return out


def big_text(no, kg):
    """大章要養到幾公斤(出貨體重),以及這隻小豬從長成(不算吃的)起還要增重多少。kg = 小豬畫面上的公斤數。"""
    big = site().get(no, {}).get("big")
    if not big:
        return "沒有大章標準"
    more = (round(big * 10) - round((kg + GROW_KG + BONUS.get(no, 0)) * 10)) / 10
    feed = "、".join(f"{f} {n} 次" for f, n in Counter(big_meals(no, more)).items())
    return f"大章要養到 {big:g}kg 以上" + (f"(還要增重 {more:g}kg)" if more > 0 else "(長成就夠)") + (f",大約餵{feed}" if feed else "")


def lightest(no, need=98):
    """機率至少 need% 的最重小豬(公斤);10~60kg 都不行 → None。"""
    return next((k / 10 for k in range(600, 99, -1) if chance(no, k / 10)[0] >= need), None)


def main():
    a = sys.argv[1:]
    if a:
        for no in map(int, a[1:]):
            pct, top = chance(no, float(a[0]))
            print(f"#{no} {site()[no]['name']} {a[0]}kg:" + ("沒有小章標準" if pct is None else f"小章 ≤{top:g}kg,{meals_text(no)},{pct:.1f}%"))
        return
    for no, p in sorted(site().items()):
        if p["small"]:
            print(f"#{no}\t{p['name']}\t小章 ≤{p['small']:g}\t{meals_text(no)}\t小豬 ≤{lightest(no)}kg")


if __name__ == "__main__":
    main()

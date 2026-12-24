r"""長成那一刻的體重條件(2026-12-23,反組譯遊戲程式 0x110f8a4 起讀到):不符合就變成別的品種。

遊戲比的是「長成後的公斤數」= 記憶體 pig_data 的 weight + 120(四捨五入到 0.1)。
攻略站的「成豬前體重」是長大前畫面上的數字,比這裡少 32(128 → 160、138 → 170、148 → 180、98~100 → 130~132、108 → 140)。
2026-12-22 的舊版直接拿 128 跟 +120 的公斤數比,少算 32kg,等於沒作用。
"""
import math, os

KG_BASE = 120                 # 同 feed10.KG_BASE
# {pNo: (下限, 上限, 沒達標變成的 pNo)};單位 = 長成後公斤數
LIMIT = {
    7: (160, None, 8), 50: (160, None, 2), 143: (160, None, 142), 904: (160, None, 905), 920: (170, None, 921),
    508: (160, None, 29), 528: (180, None, 5), 535: (130, 132, 4), 609: (None, 140, 1),
    # 這兩種不在反組譯的那一段,由攻略站數字 +32 換算;#1008 還要看上一頭出貨豬的體重,沒有自動化
    632: (160, None, None), 1008: (None, 139.9, None),
}
# 平均每次增重(memory mumu-feed-weight-odds,寫死在遊戲程式裡)
# 2026-12-25(使用者:沒考慮到社畜豬):只能靠「故意養失敗」拿到的圖鑑。{親: 失敗變成的}
#   精英豬 → 社畜豬:反組譯確認,只看體重不到 160kg。次數照樣餵滿(免費雜糧 10 次只長約 7kg),免得變成雜種豬。
#   婚禮豬 → 新娘豬:攻略只寫會變,條件推測是「沒放牧」(兩頭只差要不要放牧),還沒實機確認。
FAIL_WANT = {143: 142, 164: 165}
FAIL_KG = 157                 # 精英豬已經重到這裡 → 很可能會達標,照一般方式養
_fail = {}
GAIN = {"雜糧": 0.68, "素食MIX": 0.68, "紅薯": 0.68, "玉米": 1.56, "草本飼料": 1.56, "橡子": 1.56, "高級MIX": 1.96, "松露": 2.35}
SD = 1.2                      # 單次增重的標準差(各飼料約 0.8~1.3)
HIT = 0.85                    # 能餵的次數裡實際吃到的比例(睡覺、被搶、巡場晚到)


def kg(q):
    """長成後的公斤數;讀不到 → None。"""
    try:
        return round(float(q.get("weight")) + KG_BASE, 1)
    except (TypeError, ValueError):
        return None


def fail_for(pno):
    """這種豬要不要故意養失敗 → 要拿的 pNo;不要 → None。只有 BLUE;本尊已收集、失敗版還沒收集時才做。"""
    pno = int(pno or 0)
    if pno not in FAIL_WANT or os.environ.get("MUMU_DEV") == "127.0.0.1:16416":
        return None
    if pno not in _fail:
        import breed_routes
        got = breed_routes.collected()
        _fail[pno] = FAIL_WANT[pno] if pno in got and FAIL_WANT[pno] not in got else None
    return _fail[pno]


def failing(q):
    """這一頭現在是不是照「故意養失敗」在養 → 要拿的 pNo;不是 → None。"""
    t = fail_for(q.get("bType"))
    return None if t and q.get("bType") == 143 and (kg(q) is None or kg(q) >= FAIL_KG) else t


def full(q):
    """有上限的豬:最少次數吃滿、體重也到下限了 → 不能再餵(再重會養成失敗)。"""
    lo, hi, _ = LIMIT.get(q.get("bType"), (None, None, None))
    w = kg(q)
    if hi is None or w is None or q["shippable"]:
        return False
    return q["breed"]["fed_ok"] >= q["breed"]["need"] and (lo is None or w >= lo)


def plan(q, foods, price, times, cap=None):
    """體重還沒到下限 → {"food", "cost", "kg", "need"};不需要、來不及、不划算 → food 是 None。
    沒有下限或已達標 → None。foods = 牠能吃的;times = 長成前還能餵幾次;cap = 最多花多少 pt(None = 不限)。
    挑「夠用的最便宜飼料」,每次餵都重算,所以前面長得快,後面會自動換回便宜的。"""
    lo = LIMIT.get(q.get("bType"), (None,))[0]
    w = kg(q)
    if lo is None or w is None or q["shippable"] or w >= lo:
        return None
    gap, n = lo - w, max(1.0, times * HIT)
    out = dict(food=None, cost=0, kg=w, need=lo, why="")
    best = max(foods, key=lambda f: (GAIN[f], -price[f]))
    if n * GAIN[best] + 2 * SD * math.sqrt(n) < gap:
        return dict(out, why="剩下的時間來不及")
    ok = [f for f in foods if n * GAIN[f] - SD * math.sqrt(n) >= gap]
    food = min(ok, key=lambda f: (price[f], -GAIN[f])) if ok else best
    cost = math.ceil(gap / GAIN[food]) * price[food]
    if cap is not None and cost > cap:
        return dict(out, why=f"飼料約 {cost}pt,多賣不到這麼多")
    return dict(out, food=food, cost=cost)

r"""餵滿 10 次出貨多 1000pt(出貨公式反組譯得出,見 ship_price.py):決定要不要多餵(2026-12-22)。

兩種情況:
1. extra():挑食豬達到最少次數後本來就不餵了 → 剩下幾次的飼料錢划算、長成前也餵得完,就繼續餵到 10 次。
2. hold():長成時已經餵了 7~9 次 → 先不出貨,再餵 1~3 次湊滿 10 次才出貨。
   「長成的豬還能不能餵」遊戲裡沒試過 → 第一次先只留 1 頭試;有吃 → 記 grown_eats=true,之後照常用;
   連續 2 次沒吃 → 記 false,這個功能自動停用,照舊一長成就出貨。
   保險:長成超過 HOLD_MAX_MIN 分鐘就一定出貨(老豬要 48 小時後才會變,離很遠)。
期間限定狩獵場開著時長成的 → 不留,直接出貨,空位給活動豬(rush(),使用者 2027-01-01);這種豬也不為了湊 10 次多買長成前餵不完的飼料。
要報名的活動快結束了、或照現在的速度做不完 → 也一樣(event_plan.hurry,2027-01-01)。
狀態檔 feed10_state.json(兩帳號共用試驗結果)。
"""
import datetime as dt, json, math, os

from patrol_times import ROUND          # 巡場間隔(分)

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "feed10_state.json")
GOAL, BONUS = 10, 1000
KG_BASE = 120                 # 記憶體 pig_data 的 weight + 120 = 成豬畫面上的公斤數(小豬畫面是 +22)
MAX_COST = 600                # 多餵的飼料錢上限(賺 1000,至少淨賺 400)
HOLD_FEEDS = 3                # 長成後最多再等幾次餵食
HOLD_WAIT = 150               # 預計要再等超過這麼多分鐘就不等(一個欄位一小時約值 200pt)
HOLD_MAX_MIN = 200            # 長成後最久留多久(分),超過就出貨


def load():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        return {"grown_eats": None, "strikes": 0, "log": []}


def save(st):
    st["log"] = st.get("log", [])[-40:]
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def cadence(b):
    """實際幾分鐘能餵一次:餵食間距無條件進位到巡場間隔(47、45 → 48;90 → 96;差 3 分鐘內的巡場會等)。"""
    return max(1, math.ceil((b["interval_min"] - 3) / ROUND)) * ROUND


def eta(b, now):
    """長成時間(現況的「MM-DD HH:MM」沒有年份)。"""
    t = dt.datetime.strptime(f"{now.year}-{b['grown_eta']}", "%Y-%m-%d %H:%M")
    if (t - now).days > 180:
        t = t.replace(year=t.year - 1)
    elif (now - t).days > 180:
        t = t.replace(year=t.year + 1)
    return t


def rush(b, now):
    """長成時(已經長成的 → 現在)期間限定狩獵場開著、或留著會害當期活動做不完 → True:長成就出貨,不留著再餵。"""
    import event_board, event_plan
    at = max(eta(b, now), now)
    return event_board.running(at) is not None or event_plan.hurry("money" if os.environ.get("MUMU_DEV") == "127.0.0.1:16416" else "blue", at, now)


def extra(q, foods, price, now=None, st=None):
    """挑食豬達標後要不要繼續餵。foods = 牠吃的飼料。回傳飼料名或 None。"""
    b, n = q["breed"], len(q.get("foods") or [])
    k = GOAL - n
    if k <= 0 or b.get("eat_max") or not foods:
        return None
    food = min(foods, key=lambda f: price[f])
    if k * price[food] > MAX_COST:
        return None
    if q["shippable"]:                       # 已長成:由 hold() 決定要不要留,留了才會走到這裡
        return food
    now = now or dt.datetime.now()
    left = (eta(b, now) - now).total_seconds() / 60
    fits = max(0, int(left // cadence(b))) + (1 if q.get("can_eat") else 0)
    st = st or load()
    after = HOLD_FEEDS if st.get("grown_eats") and not rush(b, now) else 0
    return food if fits + after >= k else None


def hold(q, foods, price, holding=0, now=None, st=None):
    """長成的豬要不要先留下來餵到 10 次。holding = 這輪已經留了幾頭。回傳要印的說明,None = 照常出貨。"""
    b, n = q["breed"], len(q.get("foods") or [])
    k = GOAL - n
    st = st or load()
    if q.get("sick") or b.get("eat_max") or not 1 <= k <= HOLD_FEEDS or st.get("grown_eats") is False:
        return None
    if st.get("grown_eats") is None and holding >= 1:
        return None                          # 還沒確認長成的豬能不能餵 → 一次只試一頭
    cost = k * min((price[f] for f in foods), default=0)
    if cost > MAX_COST:
        return None
    now = now or dt.datetime.now()
    if rush(b, now):
        return None
    grown = (now - eta(b, now)).total_seconds() / 60
    first = 0 if q.get("can_eat") else q.get("eat_in_min") or 0
    wait = first + (k - 1) * cadence(b)
    if wait > HOLD_WAIT or max(0, grown) + wait > HOLD_MAX_MIN:
        return None
    return f"已餵 {n} 次,再餵 {k} 次多賣 {BONUS}pt" + ("" if st.get("grown_eats") else "(第一次試長成的豬能不能餵)")


def sold(no, name, base, weight, gain, when):
    """餵滿 10 次的豬賣掉後對帳:實拿比較接近「有 +1000」還是「沒有」。有長成後才吃的那幾次又沒拿到 → 長成後餵沒用,停用。"""
    from ship_price import ship_price
    try:
        w = float(weight) + KG_BASE
    except (TypeError, ValueError):
        return
    yes, no_ = (min(abs(gain - ship_price(base, w, rec, f)) for rec in (False, True)) for f in (10, 0))
    if min(yes, no_) > 300:
        return                               # 兩邊都對不上(體重沒讀準等)→ 不下結論
    st = load()
    late = any(f" no{no} 有吃" in x for x in st.get("log", []))
    st.setdefault("log", []).append(f"{when} {name} no{no} 賣 {gain}pt:{'有' if yes < no_ else '沒有'} +1000"
                                    + ("(含長成後餵的)" if late else ""))
    if late and no_ < yes:
        st["grown_eats"] = False
    save(st)


def result(no, name, r, when):
    """留下來的豬餵完後回報結果(r = routine.feed 的回傳)。"""
    if r not in ("ok", "none"):
        return
    st = load()
    st.setdefault("log", []).append(f"{when} {name} no{no} {'有吃' if r == 'ok' else '沒吃'}")
    if r == "ok":
        st["grown_eats"], st["strikes"] = True, 0
    else:
        st["strikes"] = st.get("strikes", 0) + 1
        if st["strikes"] >= 2 and not st.get("grown_eats"):
            st["grown_eats"] = False
    save(st)

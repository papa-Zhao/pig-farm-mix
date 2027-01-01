r"""養一頭老豬(圖鑑 #900,算在 186 種裡)(2026-12-23)。平常只有 BLUE、收集過就不養;集章活動指定老豬時(event_stamps.py),兩個帳號都再養一頭。

遊戲規則(libcocos2dcpp.so 的 pigGetOld 反組譯):現在時間 − 進貨時間 > 成長時數 + 48 小時 → 品種直接變成 900。
跟餵食、體重都無關;木屑地板不會讓這 48 小時變快。程式平常一長成就出貨,所以永遠拿不到。
做法:一頭便宜(≤ MAX_PRICE)、不挑食、已收集過、本來就要出貨的成豬先不賣,照常餵雜糧(0pt;餵滿 10 次出貨 +1000,也比較不會搶別頭的飼料),
      變成 900 之後 routine.py 當一般可出貨的豬出掉 → 圖鑑登錄,功能自己結束。一次只留一頭。
劃算嗎:佔一格約 48 小時換 1 種新圖鑑 = 每格每天 0.5 種;12-23 的進貨排序最好的是 0.41 種。
保險:超過預計時間 GIVE_UP_H 小時還沒變 → 叫 AI、關掉、那頭照常出貨。
    python old_pig.py            印狀態(不碰遊戲)
    python old_pig.py on / off
狀態檔 old_pig_state.json(賺錢號 old_pig_state_money.json,routine.py 換 STATE)
"""
import datetime as dt
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "old_pig_state.json")
PNO = 900
MAX_PRICE = 1000            # 只拿基數這麼多以下的豬來養(少賣的錢)
STAY_H = 48
GIVE_UP_H = 6
GONE_H = 3                  # 連續幾小時在小屋讀不到牠 → 當作離開了,換一頭
FMT = "%Y-%m-%d %H:%M"


def load():
    try:
        st = json.load(open(STATE, encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    for k, v in (("mode", "on"), ("pig", None), ("done", None), ("log", [])):
        st.setdefault(k, v)
    return st


def save(st):
    st["log"] = st["log"][-40:]
    json.dump(st, open(STATE + ".tmp", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(STATE + ".tmp", STATE)


def note(st, x, now=None):
    st["log"].append(f"{(now or dt.datetime.now()).strftime(FMT)} {x}")


def collected():
    import breed_routes as B
    return B.collected()


def needed(st, got, end=None, usual=True):
    """還要不要養:開著、沒出過老豬、圖鑑沒有。圖鑑讀不到(空的)→ 不養。end = 集章活動要老豬,到這時候為止(收集過、出過都再養一頭)。"""
    return bool(end and got) or usual and st["mode"] == "on" and not st["done"] and bool(got) and PNO not in got


def due(q, now):
    """這頭什麼時候變老豬。q["arrival"] 是「MM-DD HH:MM」,沒有年份。"""
    t = dt.datetime.strptime(f"{now.year}-{q['arrival']}", FMT)
    if t > now + dt.timedelta(days=1):              # 1 月看到 12 月進貨的
        t = t.replace(year=t.year - 1)
    return t + dt.timedelta(hours=float(q["breed"]["lifespan_h"]) + STAY_H)


def keeping(q, st=None):
    """q 是正在養的那頭(還沒變老)→ 預計變老的時間 datetime;不是 → None。"""
    p = (st or load())["pig"]
    if not p or p["no"] != q.get("no") or q.get("bType") == PNO or q.get("sick"):
        return None
    return dt.datetime.strptime(p["due"], FMT)


def overdue(q, now=None, st=None):
    """超過時間還沒變老 → 關掉功能,回傳要告訴 AI 的話;沒事 → None。"""
    st, now = st or load(), now or dt.datetime.now()
    t = keeping(q, st)
    if t is None or now < t + dt.timedelta(hours=GIVE_UP_H):
        return None
    x = f"養老豬 {st['pig']['name']} no{q['no']}:預計 {t:%m-%d %H:%M} 變老豬,過了 {GIVE_UP_H} 小時還沒變 → 已關掉 old_pig.py,這頭照常出貨"
    note(st, x, now)
    st.update(mode="off", pig=None)
    save(st)
    return x


def take(q, now=None, st=None, got=None, end=None, usual=True):
    """這頭正要出貨,要不要留下來養成老豬 → 說明文字(已記進狀態檔);不要 → None。end、usual 同 needed。"""
    st, now = st or load(), now or dt.datetime.now()
    got = collected() if got is None else got
    b = q.get("breed") or {}
    if st["pig"] or not needed(st, got, end, usual) or q.get("sick") or not q.get("shippable") or q.get("place") not in ("0", None):
        return None
    n = int(q.get("bType") or 0)
    import breed_routes as B
    if n in B.ANY_MIX:                              # 雜種豬留給自動配種用
        return None
    if not 1 <= n < 800 or n not in got or b.get("event") or b.get("eat_max") or b.get("likes") != ["不挑食"]:
        return None
    if not 0 < (b.get("price") or 0) <= MAX_PRICE or not b.get("lifespan_h") or not q.get("arrival"):
        return None
    t = due(q, now)
    if end and t > end - dt.timedelta(hours=1):     # 活動結束前變不了
        return None
    st["pig"] = dict(no=q["no"], name=b["name"], bType=n, since=now.strftime(FMT), due=t.strftime(FMT))
    note(st, f"留下 {b['name']} no{q['no']},預計 {t:%m-%d %H:%M} 變老豬", now)
    save(st)
    return f"預計 {t:%m-%d %H:%M} 變老豬({'集章活動要的' if end else '圖鑑 #900'}),到時再出貨"


def sync(nos, now=None):
    """nos = 小屋和放牧場現在讀得到的 no。養的那頭連續 GONE_H 小時讀不到(被賣掉等)→ 清掉,下次換一頭。"""
    st, now = load(), now or dt.datetime.now()
    p = st["pig"]
    if not p or not nos:
        return
    if p["no"] in nos:
        if p.pop("missing", None):
            save(st)
        return
    if "missing" not in p:
        p["missing"] = now.strftime(FMT)
    elif now - dt.datetime.strptime(p["missing"], FMT) >= dt.timedelta(hours=GONE_H):
        note(st, f"{p['name']} no{p['no']} 不在小屋了,換一頭", now)
        st["pig"] = None
    save(st)


def shipped(q):
    """老豬出貨成功 → 功能結束。"""
    st = load()
    st["done"], st["pig"] = dt.datetime.now().strftime(FMT), None
    note(st, f"老豬 no{q.get('no')} 出貨")
    save(st)


def report_line():
    """日報用;沒在養 → None。"""
    p = load()["pig"]
    return f"老豬(養 {p['name']} no{p['no']} 中)" if p else None


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    s = load()
    if sys.argv[1:2] in (["on"], ["off"]):
        s["mode"] = sys.argv[1]
        save(s)
    print(json.dumps(s, ensure_ascii=False, indent=1))

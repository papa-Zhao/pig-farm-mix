r"""活動狩獵豬的品種資料(2026-12-22)。pig_about.json 只有圖鑑 1-6 卷;活動豬的資料在
docs\pig-farm-mix-pig-list.md「## 活動狩獵(69 筆)」,這裡轉成跟 pig_about 一樣的欄位給
mumu_pig_state.breeds()(餵食、放牧、長成時間)和 hunt_plan(活動狩獵選顏色)用。

    python event_pigs.py         # 列出這個月自動狩獵會遇到的豬和估計淨利(不碰遊戲)

編號 = 遊戲的 bType(圖鑑網站和遊戲同一套編號,例如 901 病豬、801~805 隱藏雜種)。
eat_max:「= N」的豬剛好要餵 N 次,多餵會養成失敗 → routine.pick_food 餵到 N 次就停。
餵食間隔:GAP_H 沒列的都是 58 分(2026-12-29 照攻略站資料;以前猜 ★5 以上 = 2 小時,24 種最貴的豬會只餵到一半的次數)。
"""
import json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
DOC = os.path.join(HERE, "docs", "pig-farm-mix-pig-list.md")
HUNT = os.path.join(HERE, "docs", "pig-farm-mix-hunting-list.md")
CODE = {"雜糧": "1", "素食MIX": "2", "紅薯": "3", "玉米": "4", "草本飼料": "5", "橡子": "6", "高級MIX": "7", "松露": "8"}
PRICE = {"雜糧": 0, "素食MIX": 100, "紅薯": 100, "玉米": 300, "草本飼料": 400, "橡子": 400, "高級MIX": 800, "松露": 1000}
FIELD, TICKET, BTN = "活動狩獵", "一般", "EVENT"
SLOT_PT = 200              # 一個欄位一小時大約值多少 pt(同 stock_plan.PT_PER_HOUR)
KEEP_NET = 2500            # 淨利(售價 − 佔欄位 − 飼料)達這個數就留,不然放生重抓(最後一次一律留)
GAP_H = {508: 2, 1003: 1, 1124: 1, 1204: 1}      # 幾小時餵一次;632、1008、1025 這類更短的在 mumu_pig_state.SHORT
_cache = {}


def rows():
    """[{pNo,name,rare,eatable,eat_times,eat_max,eatable_time,isExer,lifespan,price,color,…}],欄位同 pig_about.json。"""
    if "rows" in _cache:
        return _cache["rows"]
    out, on = [], False
    for line in open(DOC, encoding="utf-8-sig"):
        if line.startswith("## "):
            on = line.startswith("## 活動狩獵")
            continue
        c = [x.strip() for x in line.strip().strip("|").split("|")] if on and line.startswith("| #") else []
        if len(c) < 11:
            continue
        foods = [] if c[4] == "不挑食" else c[4].split("＋")
        n = int(re.search(r"\d+", c[5]).group())
        rare = int(c[3])
        out.append(dict(pNo=int(c[0].lstrip("#")), name=c[1], rare=rare, eatable="".join(CODE[f] for f in foods),
                        eat_times=n, eat_max=n if c[5].startswith("=") else None,
                        eatable_time=GAP_H.get(int(c[0].lstrip("#")), 58 / 60),
                        isExer=0 if c[6] in ("免放牧", "禁止放牧") else 1,      # #1016 寫「成豬時須在放牧場」
                        lifespan=float(c[7]), no_young="", list="0 0 0", price=int(c[9]), rank="", color=c[2],
                        special=0, event=True, foods_zh=foods))
    try:                                    # 2026-12-23:攻略站後來查到的、遊戲圖鑑讀到的新活動豬(event_new.py)
        import event_new
        have = {r["pNo"] for r in out}
        out += [r for r in event_new.web_rows() if r["pNo"] not in have]
    except Exception as e:                  # noqa: BLE001  新豬資料壞了不能影響原本的表
        print(f"新活動豬資料讀不到:{e}")
    _cache["rows"] = out
    return out


UNKNOWN_MEALS = 4         # 沒資料的活動豬最多餵幾次(只餵免費雜糧;活動豬表裡 ★3 最多要 4 次)


def is_event(pno):
    """不在 pig_about.json(圖鑑 1-6 卷)的都當活動豬:2026-12-23 起不分編號大小(舊活動豬有 3 位數的)。"""
    if "about" not in _cache:
        d = json.load(open(os.path.join(HERE, "pig_about.json"), encoding="utf-8-sig"))
        _cache["about"] = {int(r[d["cols"].index("pNo")]) for r in d["pigs"]}
    return int(pno) not in _cache["about"]


def unknown(pno):
    """攻略資料還沒收的新活動豬(2026-12-23 #1222):品種長大前遊戲也不顯示,先用保守預設值照顧,
    同時叫醒 AI 上攻略站查(event_new.py),查到存檔後下一輪就照攻略。
    飼料、放牧、長成時數都是猜的;長成(nType == bType)照記憶體判斷,出貨不受影響。"""
    return dict(pNo=int(pno), name=f"活動豬(沒資料 #{pno})", rare=3, eatable="", eat_times=UNKNOWN_MEALS, eat_max=None,
                eatable_time=58 / 60, isExer=0, lifespan=10.0, price=0, color="", special=0, event=True, unknown=True,
                foods=["不挑食"], interval_min=58, codex="活動圖鑑")


def net(r):
    """養一頭大約淨賺多少 pt:售價基數 − 佔欄位 − 最便宜的飼料(挑食的要餵到最少次數)。"""
    hours = r["lifespan"] * 0.8 * 1.013 + 0.4
    feed = min((PRICE[f] for f in r["foods_zh"]), default=0) * r["eat_times"]
    return round(r["price"] - hours * SLOT_PT - feed)


def pool(month=None):
    """特別活動狩獵(一般級)+ 當月限定的候選:[(豬資料, 同顏色裡的機率)];機率 <1% 的(6 種)不算。"""
    month = month or time.localtime().tm_mon
    by = {r["pNo"]: r for r in rows()}
    heads = ("### 特別活動狩獵一般級", f"### 特別活動狩獵 {month} 月")
    out, on = [], False
    for line in open(HUNT, encoding="utf-8-sig"):
        if line.startswith("### "):
            on = line.startswith(heads)
            continue
        m = re.match(r"\|\s*#(\d+)\s*\|", line) if on else None
        if m and int(m.group(1)) in by:
            v = re.search(r"([\d.]+)%", line)
            p = float(v.group(1)) if v else 15.0         # 當月限定有時沒列機率 → 給中間值
            if p >= 1:
                out.append((by[int(m.group(1))], p))
    return out


def plan(account, month=None, keep_min=0.5):
    """跟 hunt_plan.build 同格式的計畫(hunt_auto 直接用)。value 2 = 值得留、0 = 放生重抓。"""
    picky = {0: "不挑食", 1: "挑食"}
    cand = lambda r, p: dict(
        pNo=r["pNo"], name=r["name"], color=r["color"], rare=r["rare"], picky=picky.get(len(r["foods_zh"]), "有點挑食"),
        foods=r["foods_zh"], exer=bool(r["isExer"]), price=r["price"], life=r["lifespan"], buy=False,
        net=net(r), prob=p, value=2 if net(r) >= KEEP_NET else 0)
    cands = [cand(r, p) for r, p in pool(month)]
    names = {c["pNo"] for c in cands}
    others = [cand(r, 0) for r in rows() if r["pNo"] not in names]      # 當月限定常和攻略站不同(12-22 抓到翠鳥豬)→ judge 對不上時查這裡
    if not cands:
        raise SystemExit("活動狩獵候選讀不到")
    colors = {}
    for c in cands:
        colors.setdefault(c["color"], []).append(c)
    order = []
    for col, cs in colors.items():
        w = sum(c["prob"] for c in cs)
        good = [c for c in cs if c["value"] == 2]
        avg = sum(c["net"] * c["prob"] for c in cs) / w
        order.append(dict(color=col, n=len(cs), new=len(good), p_new=round(sum(c["prob"] for c in good) / w, 3), hunt_new=0,
                          p_hunt=0, score=round(avg / 1000, 3), p_any=1.0, avg_price=round(avg),
                          new_names=[f"#{c['pNo']}{c['name']}" for c in good]))
    order.sort(key=lambda o: -o["score"])
    return dict(account=account, field=FIELD, ticket=TICKET, ticket_btn=BTN, event=True, codex_read_at=None, owned_now=[],
                keep_min=keep_min, last_keep=True, color_order=[o["color"] for o in order], colors=order, candidates=cands, others=others)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    p = plan("blue")
    for o in p["colors"]:
        print(f"{o['color']} 平均淨利 {o['avg_price']}pt")
        for c in p["candidates"]:
            if c["color"] == o["color"]:
                print(f"   #{c['pNo']} {c['name']}★{c['rare']} {c['picky']} 放牧{c['exer']} {c['price']}pt {c['life']:g}h 淨 {c['net']} {'留' if c['value'] else '放生'}")

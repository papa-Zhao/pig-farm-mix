r"""活動狩獵豬的品種資料和狩獵計畫(2026-12-22)。pig_about.json 只有圖鑑 1-6 卷;活動豬的資料在
docs\pig-farm-mix-pig-list.md「## 活動狩獵(69 筆)」,這裡轉成跟 pig_about 一樣的欄位給
mumu_pig_state.breeds()(餵食、放牧、長成時間)和 hunt_plan(活動狩獵選顏色)用。

    python event_pigs.py [年份]    # 列出現在會遇到的豬、收過沒、估計淨利(不碰遊戲);年份 = 期間限定狩獵場,那一年全部的月限定豬

留哪一頭(2026-12-29 改):沒收過的(沒出貨過、小屋也沒有)先,都收過才比淨利。以前只比淨利,一直抓紅茶豬;
12 月的月限定豬因為長得像 7 月的翠鳥豬,放生了 3 次。樣子對不上任何一種 = 還沒有資料的新豬,一定留。

編號 = 遊戲的 bType(圖鑑網站和遊戲同一套編號,例如 901 病豬、801~805 隱藏雜種)。
eat_max:「= N」的豬剛好要餵 N 次,多餵會養成失敗 → routine.pick_food 餵到 N 次就停。
餵食間隔:GAP_H 沒列的都是 58 分(2026-12-29 照攻略站資料;以前猜 ★5 以上 = 2 小時,24 種最貴的豬會只餵到一半的次數)。
"""
import datetime as dt, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DOC = os.path.join(HERE, "docs", "pig-farm-mix-pig-list.md")
HUNT = os.path.join(HERE, "docs", "pig-farm-mix-hunting-list.md")
CODE = {"雜糧": "1", "素食MIX": "2", "紅薯": "3", "玉米": "4", "草本飼料": "5", "橡子": "6", "高級MIX": "7", "松露": "8"}
PRICE = {"雜糧": 0, "素食MIX": 100, "紅薯": 100, "玉米": 300, "草本飼料": 400, "橡子": 400, "高級MIX": 800, "松露": 1000}
FIELD, LIMITED, TICKET, BTN = "活動狩獵", "期間限定狩獵", "一般", "EVENT"      # LIMITED = 一年一次、只開兩天的場地(event_board.limited)
SLOT_PT = 200              # 一個欄位一小時大約值多少 pt(同 stock_plan.PT_PER_HOUR)
# 只在狩獵畫面看過、還不知道編號的月限定豬。同一個樣子的新豬有了資料(編號 1220 以後)就不再用這裡的
SEEN = [dict(pNo=0, name="白貓頭鷹豬", month=(2026, 12), rare=3, color="白色", foods_zh=[], eat_times=1, isExer=1, lifespan=12.0, price=3500)]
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


def lists():
    """狩獵清單 → {"一般": [(編號, 機率)], (年, 月): [...]}。清單還沒有的新豬照遊戲資料表的出沒代碼補:98 = 一般級、81~92 = 1~12 月。
    年份 = 第一次看到的那年;出沒的月份比第一次看到的月份晚 → 是前一年的(1 月的期間限定狩獵場才抓到 12 月的白貓頭鷹豬)。"""
    import event_new
    out, key = {}, None
    for line in open(HUNT, encoding="utf-8-sig"):
        if line.startswith("### "):
            m = re.match(r"### 特別活動狩獵(一般級| (\d+) 年 (\d+) 月)", line)
            key = None if not m else "一般" if not m[2] else (int(m[2]), int(m[3]))
        elif key and (m := re.match(r"\|\s*#(\d+)\s*\|", line)):
            v = re.search(r"([\d.]+)%", line)
            out.setdefault(key, []).append((int(m[1]), float(v[1]) if v else 15.0))      # 沒列機率 → 給中間值
    known, st = {n for v in out.values() for n, _ in v}, event_new.state()
    for r in event_new.web_rows():
        for p in r.get("place") or []:
            if r["pNo"] not in known and r["color"] and (p == 98 or 81 <= p <= 92):
                year, mon = map(int, st.get(str(r["pNo"]), {}).get("first", "0-12")[:7].split("-"))
                year -= p - 80 > mon and p != 98
                out.setdefault("一般" if p == 98 else (year, p - 80), []).append((r["pNo"], 15.0))
    return out


def look(r):
    return r["color"], r["rare"], len(r["foods_zh"]), bool(r["isExer"])


def pool(now=None, year=None):
    """候選 [(豬資料, 同顏色裡的機率, 月限定?)]。平常 = 一般級 + 當月限定;year = 期間限定狩獵場,那一年全部的月限定豬。機率 <1% 的(6 種)不算。"""
    now, by, ls = now or dt.date.today(), {r["pNo"]: r for r in rows()}, lists()
    months = [k for k in ls if k != "一般" and (k[0] == year if year else k == (now.year, now.month))]
    out = [(by[n], p, k != "一般") for k in ([] if year else ["一般"]) + months for n, p in ls.get(k, []) if n in by and p >= 1]
    new = {look(r) for n, r in by.items() if n >= 1220}
    return out + [(r, 15.0, True) for r in SEEN if look(r) not in new and (r["month"][0] == year if year else r["month"] == (now.year, now.month))]


def got(account):
    """這個帳號出貨過(活動圖鑑收錄了)的活動豬。"""
    import event_new
    return set(event_new._load(event_new.SHIPPED, {}).get(account, []))


UNKNOWN = dict(pNo=0, name="還沒有資料的新活動豬", value=2, net=0, prob=1, monthly=True)      # 不管是不是月限定都先留


# 期間限定狩獵場只開兩天,能打幾場看小屋空得多快 → 一樣沒收過的,先抓長得快的(6 小時 ~ 24 小時差很多);快關了,剩下的時間都一樣長就不分。
# 佔一小時 = 少收 0.03 種(2027-01-01 模擬 0 ~ 0.1,0.03 收最多:賺錢號多 0.2 種、BLUE 差不多)。沒收過的月限定 = 200(hunt_plan.EVENT_NEW 加倍)。
LIMITED_HOUR, LIMITED_BASE = 6, 200       # BASE:大家都加一樣多,價值才不會變負的(收過的也比空手好)
GROW = 0.81                # 木屑地板上長成時數的倍率


def slot_cost(life, left):
    """hunt_plan.worth 多加的那一項:養 life 小時的豬,場地還開 left 小時。"""
    return round(LIMITED_BASE - LIMITED_HOUR * min(life * GROW + 0.4, max(0, left)), 2)


# 券比打得完的還多 → 確定收過的一律放生、再打一場,不讓牠佔一格(使用者 2027-01-01 同意,兩帳號)。模擬:賺錢號 22.2 → 23.1 種、多用約 5 張券;BLUE 20.9 → 21.0。
# 還有可能沒收過的(長得一樣的幾種)照樣留:只有 1/3 機會的也放生,反而少收 0.3 種。
PENS, TURN_H = 7, 11       # 小屋幾格、一格大約幾小時輪到一場


def spare(tickets, left):
    """打完這一場,剩下的券還是比場地關掉前打得完的多 → True。"""
    return (tickets or 0) - 1 > PENS * max(0, left) / TURN_H


def plan(account, owned=(), year=None, now=None, left=None, tickets=None):
    """跟 hunt_plan.build 同格式的計畫(hunt_auto 直接用)。value 2 = 沒收過(沒出貨過、小屋也沒有)→ 先抓;都收過才比淨利(hunt_plan.worth)。
    left = 期間限定狩獵場還開幾小時(None = 不算佔欄位的時間);tickets = 手上幾張活動券(決定 reroll:確定收過的要不要放生再打一場)。"""
    picky, have = {0: "不挑食", 1: "挑食"}, got(account) | set(owned)
    cands = [dict(pNo=r["pNo"], name=r["name"], color=r["color"], rare=r["rare"], picky=picky.get(len(r["foods_zh"]), "有點挑食"),
                  foods=r["foods_zh"], exer=bool(r["isExer"]), price=r["price"], life=r["lifespan"], buy=False,
                  net=net(r), prob=p, value=0 if r["pNo"] in have else 2, monthly=m) for r, p, m in pool(now, year)]
    if not cands:
        raise SystemExit("活動狩獵候選讀不到")
    for c in cands if year and left is not None else []:
        c["slot"] = slot_cost(c["life"], left)
    colors = {}
    for c in cands:
        colors.setdefault(c["color"], []).append(c)
    order = []
    for col, cs in colors.items():
        new = [c for c in cs if c["value"] == 2]
        order.append(dict(color=col, n=len(cs), new=len(new), hunt_new=0, new_names=[f"#{c['pNo']}{c['name']}" for c in new],
                          avg_price=round(sum(c["net"] * c["prob"] for c in cs) / sum(c["prob"] for c in cs))))
    p = dict(account=account, field=LIMITED if year else FIELD, ticket=TICKET, ticket_btn=BTN, event=True, year=year, codex_read_at=None,
             owned_now=sorted(owned), have=sorted(have), last_keep=True, colors=order, candidates=cands)
    p["reroll"] = bool(year and left is not None and spare(tickets, left) and any(c["value"] == 2 for c in cands))       # 全收齊了就不用再放生
    import hunt_plan
    hunt_plan.rank(p)
    return p


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    p = plan("blue", year=int(sys.argv[1]) if len(sys.argv) > 1 else None)
    for o in p["colors"]:
        print(f"{o['color']}:沒收過 {o['new']}/{o['n']} 種,平均淨利 {o['avg_price']}pt")
        for c in p["candidates"]:
            if c["color"] == o["color"]:
                print(f"   #{c['pNo']} {c['name']}★{c['rare']} {c['picky']} {'要' if c['exer'] else '不用'}放牧 {c['price']}pt {c['life']:g}h 淨 {c['net']}"
                      f"{' 月限定' if c['monthly'] else ''}{'' if c['value'] else ' (收過)'}")

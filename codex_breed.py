r"""廣場母豬自動配種:借公豬 → 接生 → 母豬出貨(2026-12-22 使用者要求;兩帳號)。
使用者:「配出新圖鑑的母豬也幫我做腳本」「租金沒有上限, 賺錢號也幫我自動化」。
  BLUE  :廣場的 ♀ 能配出沒收集的豬(一步優先,或配出中間豬再往下)→ 借配方指定的公豬。
  賺錢號:配種滿 breed_keep.json money.breed_until 次以前,任何 ♀ 都配;先用廣場裡自己的公豬,沒有才借最便宜的。
  2026-12-29(使用者:每週任務能解的都要解):週任務「配種出 N 隻」還差幾頭,兩帳號就多配幾次(weekly_goal.sows),借最便宜的公豬。
雜種豬計畫的豬(breed_state.json)不碰;借不到公豬的配方(breed_routes.NO_BORROW、雜種)不能借,母豬留著。
  2026-12-23:中國雜種豬(兩頭都要自己養)→ 廣場有中國品種 ♀ 在等時,routine.py 會留另一種中國 ♂,這裡直接拿來配,不花租金。
畫面(2026-12-22 23:55 BLUE 實測):點母豬 → 公豬租借(450,948) →「雄豬出租」清單只列配得出東西的品種,沒收集過的寫 ????
  → 點一列 → 星數、租借金 → 租借(450,1118) → 扣點、「來玩過啦!」OK → 自動配對,不用拖。
    python codex_breed.py [money]              印狀態(不碰遊戲)
    python codex_breed.py [money] --in-lock    巡場收尾用(hourly.py 呼叫)
    python codex_breed.py [money] on / off
"""
import datetime, difflib, json, os, re, sys, time

MONEY = "money" in sys.argv[1:] or os.environ.get("MUMU_DEV") == "127.0.0.1:16416"
if MONEY:
    os.environ["MUMU_DEV"] = "127.0.0.1:16416"
else:
    os.environ.pop("MUMU_DEV", None)
import breed, pill, weekly_goal, breed_routes as B

HERE = os.path.dirname(os.path.abspath(__file__))
SFX = "_money" if MONEY else ""
STATE = os.path.join(HERE, f"codex_breed_state{SFX}.json")
SHOT = os.path.join(HERE, "captures", f"codex_breed{SFX}.png")
RESERVE = 2000              # 借完至少留這些買飼料
BUDGET = 240                # 秒:超過就不再開始新的配對 / 出貨
FAIL_AI = 3
RENT_WAIT_H = 48            # 能配新圖鑑的 ♀ 在廣場等公豬最多幾小時(2026-12-29;以前沒有上限,借不到會一直佔一格)
RENT_BTN, RENT_OK, DETAIL_X, LIST_X = (450, 948), (450, 1118), (808, 369), (745, 367)
ROW0, ROW_H = 660, 141      # 清單第一列中心 y、列距


def jl(f, d):
    try:
        return json.load(open(os.path.join(HERE, f), encoding="utf-8-sig"))
    except (OSError, ValueError):
        return d


def load():
    st = jl(STATE, {})
    for k, v in (("mode", "on"), ("pigs", []), ("pairs", 0), ("born", 0), ("spent", 0), ("fail", {}), ("log", [])):
        st.setdefault(k, v)
    return st


def save(st):
    st["log"] = st["log"][-80:]
    json.dump(st, open(STATE + ".tmp", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(STATE + ".tmp", STATE)


def about():
    d = jl("pig_about.json", {})
    cols = d.get("cols", [])
    rows = next((v for k, v in d.items() if isinstance(v, list) and v and isinstance(v[0], list)), [])
    return {int(r[cols.index("pNo")]): dict(zip(cols, r)) for r in rows}


borrow = B.borrow


def twin_sexes(t, pigs, rows):
    """中間豬 t 已經有哪些性別:活著的(小屋、廣場)+ 懷著的。懷著還沒餵藥的記成 "?"。"""
    out = [{"0": "m", "1": "f"}.get(r.get("sex"), "?") for r in rows.values()
           if str(r.get("bType")) == str(t) and r.get("isAlive") in ("1", None) and r.get("isPair") != "1" and not breed.used(r)]
    return out + [(p.get("pill") if p.get("pill_for") == p.get("paired") else None) or "?" for p in pigs
                  if p["sex"] == "♀" and t in p.get("res", []) and not p.get("born")]


def pill_sex(p, pigs, rows, got):
    """生產藥:平常生母的;懷的是要公母各一頭的中間豬(#800)→ 補還缺的那一邊(2026-12-25)。"""
    for t in B.twins(got):
        if t in p.get("res", []):
            have = twin_sexes(t, [x for x in pigs if x is not p], rows)
            return "m" if "f" in have and "m" not in have else "f"
    return "f"


def carrying(pigs, rows, got):
    """已經懷著的、正在養的(2026-12-29 加)→ 不用再配的目標。中間豬要公母各一頭,湊齊(或正懷著缺的那頭)才算。"""
    out = {g for p in pigs for g in p.get("res", []) if p.get("p", 0) >= 100}
    out |= {int(r["bType"]) for r in rows.values() if r.get("bType") and r.get("isAlive") in ("1", None) and int(r["bType"]) not in got
            and not r.get("rentaldate")}          # 借來的公豬不算
    for t in B.twins(got):
        have = twin_sexes(t, pigs, rows)
        goal = B.twins(got)[t]
        out.discard(t)
        if (len({"m", "f"} & set(have)) + have.count("?") >= 2 or goal in out       # 湊齊了 / 已經互配 / 目標正在養
                or any(str(r.get("bType")) == str(goal) and r.get("isAlive") in ("1", None) for r in rows.values())):
            out.add(t)
    return out


def plan(b, got, pending=()):
    """BLUE:這頭 ♀ 要借哪種公豬(breed_routes.plan);沒有 → None。pending = 已經懷著、正在養的目標。
    雜種豬 ♀ 只有配一次就有新圖鑑的才借,其他的留給 breed.py 兩頭雜種互配。"""
    p = B.plan(b, got, pending)
    return None if p and b in B.ANY_MIX and p["steps"] > 1 else p


def direct(b, sex):
    """長成的雜種豬能直接配出新圖鑑 → 進廣場的說明;不是 → None(交給 breed.py)。routine.py 出貨前問。
      ① 廣場裡有自己的豬在等牠:野豬 × 雜種豬(肉色)→ 野家混合豬(公母都行;這組借不到公豬,見 breed_routes.NO_BORROW)
      ② ♀ 借一次公豬就有新圖鑑"""
    b, got, st = int(b or 0), B.collected(), load()
    if b not in B.ANY_MIX or sex not in ("♀", "♂") or st["mode"] != "on" or not got:
        return None
    import codex_watch
    others, sows, names = codex_watch.herd(), codex_watch.sows(), B.recipes()[1]
    if (b, sex) in others:
        others.remove((b, sex))                   # 牠自己不算
    busy = {g for s in sows for g in s} | {o for o, _ in others}
    for o, s in codex_watch.plaza_herd():
        g = B.own_goal(b, o, got) if s and s != sex else None
        if g and g not in busy:
            return f"跟廣場裡自己的{names.get(o, f'#{o}')} {s} 配:{names.get(g, f'#{g}')}"
    p = plan(b, got, B.covered(others, sows, got)) if sex == "♀" else None
    return f"借公的{names.get(p['mate'])}配:{'、'.join(names.get(x, f'#{x}') for x in p['res'])}" if p else None


def auto_ok(b, sex="♀"):
    """routine.py 用:這頭會由腳本配(借公豬,或跟自己養的配)→ 不用通知使用者配。"""
    b, got = int(b or 0), B.collected()
    own = b not in B.ANY_MIX and bool(B.male_goals(b, got))
    return load()["mode"] == "on" and (own or sex == "♀" and plan(b, got) is not None)


PURE, PURE_P = 163, 30      # 精英豬 × 精英豬 → 純種豬 30%


def own_boar(b, free, got, pending=()):
    """廣場裡有沒有自己養的公豬,能跟 b 這頭 ♀ 配出未收集的豬 → ((no, 資料列), 目標 pNo);沒有 → (None, None)。
    借不到公豬的配方,和留著等精英 ♀ 的精英 ♂(2026-12-29;不用花約 4000pt 借)。"""
    for n, x in sorted(free.items()):
        if x.get("sex") == "0" and not x.get("rentaldate"):
            g = PURE if b == int(x["bType"]) == 143 and PURE not in got else B.own_goal(b, int(x["bType"]), got)
            if g and g not in pending:
                return (n, x), g
    return None, None


def quota():
    """賺錢號離平常要配的次數(breed_keep.json money.breed_until)還差幾次。"""
    until = int((jl("breed_keep.json", {}).get("money") or {}).get("breed_until", 0))
    done = (jl("account_snapshot.json", {}).get("賺錢號") or {}).get("breed")
    return 0 if done is None else until - done


def money_left():
    """賺錢號現在還要再配幾次:平常的次數、週任務還差的,多的那個。"""
    return max(quota(), weekly_goal.sows("money"))


def pick_row(rows, mate, got, names, b):
    """rows = 清單每列的名字(None = ????)→ 可能是 mate 的列號。"""
    if mate in got:
        s = [(difflib.SequenceMatcher(None, r or "", names.get(mate, "")).ratio(), i) for i, r in enumerate(rows)]
        return [i for v, i in sorted(s, reverse=True)[:1] if v >= 0.6]
    return [i for i, r in enumerate(rows) if r is None]


def report_lines():
    st = load()
    if st["mode"] != "on":
        return ["  借公豬自動配種:關閉"]
    preg = [f"{p['name']}(目標 {p['goal']})" for p in st["pigs"] if p["sex"] == "♀"]
    return [f"  借公豬自動配種:已配 {st['pairs']} 組、生了 {st['born']} 頭、租金共 {st['spent']:,} pt" + (f";懷孕中 {'、'.join(preg)}" if preg else "")]


def blue_pigs():
    """breed.py 在管的豬。只有 BLUE 有;賺錢號不能算進來(兩台的 no 各編各的,會撞號)。"""
    return [] if MONEY else breed.load()["pigs"]


def own_nos_now():
    import codex_watch
    return codex_watch.own_pigs_money() if MONEY else codex_watch.own_pigs()


def idle_money(rows, mine, own, left):
    """賺錢號:自己的豬放在廣場滿 24 小時還沒配 → 要出貨的 no(2026-12-27 使用者同意)。還要配種次數時,♀ 留著給腳本配。"""
    return [n for n, r in sorted(rows.items()) if n not in mine and n in own and r.get("place") == "2" and r.get("isAlive") in ("1", None)
            and r.get("sex") in ("0", "1") and r.get("isPair") != "1" and not breed.used(r)
            and not (r["sex"] == "1" and left > 0) and in_plaza_h(r) >= breed.WAIT_H]


def spent(rows, mine, own):
    """廣場裡自己的豬(own),♂ 配過了、♀ 生完了,腳本又沒在管 → 要出貨的 no。
    2026-12-27 使用者要求:不管誰放的、誰配的都賣。借來的公豬不在 own 裡,不能賣(會自己離開)。
    ♀ 生完 bleedno 也會變 1(no298 實測);懷孕中、小豬還沒接走時站在上面配種區,look() 會給 isPair=1 → 不賣。"""
    return [n for n, r in sorted(rows.items()) if n not in mine and r.get("place") == "2" and r.get("isAlive") in ("1", None)
            and breed.used(r) and r.get("isPair") != "1" and n in own]


def takeover(rows, cst, bst, own, got, names, ab, idle_too=True, pending=()):
    """廣場裡自己的豬、沒有腳本在管的 → 接手(2026-12-27 使用者:不管我做什麼事情都要接著處理,不要一直卡在那邊)。
    在配種區(使用者配的)→ 記進 cst(本檔):公豬配完出貨;母豬每輪去接小豬,接完出貨。
    還沒配、也配不出新圖鑑的 → 記進 bst(breed.py):配雜種豬,等 24 小時沒對象就出貨。
    ♀ 有路線但借不到公豬(要使用者自己配)→ 進廣場滿 24 小時才接手;腳本會借、但一直沒有公豬 → 滿 RENT_WAIT_H 小時。
    pending = 已經懷著、正在養的目標(只剩這些 → 不用等,馬上接手)。會改 cst、bst,回傳要印的行。"""
    out, mine = [], {p["no"] for p in cst["pigs"] + bst["pigs"]}
    for n, r in sorted(rows.items()):
        if n in mine or n not in own or r.get("place") != "2" or r.get("isAlive") not in ("1", None) or r.get("sex") not in ("0", "1"):
            continue
        b, sex = int(r["bType"]), "♂" if r["sex"] == "0" else "♀"
        pig = dict(no=n, name=names.get(b, f"#{b}"), bType=b, sex=sex, rare=int(ab.get(b, {}).get("rare") or 5))
        if r.get("isPair") == "1":                # pill_for:使用者配的不餵生產藥(不花點數)
            now = breed.stamp()
            cst["pigs"].append(dict(pig, paired=now, pill_for=now, user=True, goal="使用者配的", res=[], p=0))
            out.append(f"接手 {pig['name']} no{n} {sex}(使用者配的)," + ("生了就接小豬、出貨" if sex == "♀" else "配完就出貨"))
            continue
        if not idle_too or not got or bst["mode"] != "on" or breed.used(r):      # 配過的由 spent() 出貨
            continue
        mate = any(m in own and x.get("place") == "2" and x.get("sex") != r["sex"] and x.get("isPair") != "1" and not breed.used(x)
                   and B.own_goal(b, int(x["bType"]), got) for m, x in rows.items())      # 雜種豬:自己的野豬在等牠,這輪沒配成下輪再配
        if mate or b not in B.ANY_MIX and B.male_goals(b, got) or sex == "♀" and plan(b, got, pending) and in_plaza_h(r) < RENT_WAIT_H:
            continue                              # 腳本會拿牠配新圖鑑
        mine_only = sex == "♀" and not plan(b, got) and B.routes_for(b, got)
        if b not in B.ANY_MIX and mine_only and in_plaza_h(r) < breed.WAIT_H:
            continue                              # 只有使用者自己能配的路線:先留一天
        sell = not 1 <= b < 800
        bst["pigs"].append(dict(pig, since=breed.stamp(), user=True, **({"sell": True} if sell else {})))
        bst["log"].append(f"{breed.stamp()} 接手 {pig['name']} no{n} {sex}(沒人配)")
        out.append(f"接手 {pig['name']} no{n} {sex}(在廣場沒人配)," + ("腳本不會配" if sell else "幫牠配雜種豬") + f",{breed.WAIT_H} 小時內沒配成就出貨")
    return out


def in_plaza_h(r):
    """進廣場幾小時了(placeIn 是 UTC);讀不到 → 0。"""
    try:
        t = datetime.datetime.strptime(r["placeIn"], "%Y-%m-%d %H:%M:%S") + datetime.timedelta(hours=8)
        return (datetime.datetime.now() - t).total_seconds() / 3600
    except (KeyError, TypeError, ValueError):
        return 0


def others(rows, mine, got, names):
    """廣場裡腳本沒在管的豬,每頭一行:誰放的、為什麼還在(2026-12-24 使用者:北鼻豬留在廣場,報告沒寫原因)。"""
    log, out = jl("plaza_state_money.json" if MONEY else "plaza_state.json", {}).get("log", []), []
    own = own_nos_now()
    for n, r in sorted(rows.items()):
        if n in mine or r.get("place") != "2" or r.get("isAlive") not in ("1", None):
            continue
        b, sex = int(r["bType"]), {"0": "♂", "1": "♀"}.get(r.get("sex"), "?")
        t = ""
        try:                                      # 遊戲存的是 UTC
            t = f"({datetime.datetime.strptime(r['placeIn'], '%Y-%m-%d %H:%M:%S') + datetime.timedelta(hours=8):%m-%d %H:%M} 進廣場)"
        except (KeyError, TypeError, ValueError):
            pass
        why = ["巡場放的" if any(re.search(rf" no{n}$", x) for x in log) else "不是巡場放的(紀錄裡沒有)" + ((",生完後會自動出貨" if sex == "♀" else ",配過後會自動出貨") + (",24 小時沒配也出貨" if MONEY else "") if n in own else ",應該是借來的公豬,會自己離開" if sex == "♂" else ",認不出是誰的,腳本不動牠")]
        if r.get("isPair") == "1":
            why.append("配種中")
        elif breed.used(r):
            why.append("已經配過,不能再配")
        elif not MONEY:
            goals = list(dict.fromkeys(x["goal"] for x in B.routes_for(b, got)))
            why.append(f"留著可以配:{'、'.join(goals)}" if goals else "留著配不出新圖鑑")
        if not MONEY and got and 1 <= b < 800 and b not in got:
            why.append("牠自己圖鑑還沒收集,出貨才會登錄")
        out.append(f"廣場其他豬:{names.get(b, f'#{b}')} no{n} {sex}{t}:{';'.join(why)}")
    return out


# ---------- 以下會碰遊戲 ----------
class Rent:
    def __init__(self, RT, pz):
        import plaza
        self.RT, self.C, self.pz, self.ocr = RT, RT.C, pz, plaza.ocr_lines

    def shot(self):
        img = self.C.screen()
        self.C.imwrite(SHOT, img)
        return img

    def open(self, no):
        """點母豬 → 公豬租借 → 清單每列名字;打不開 → None。"""
        C, pz = self.C, self.pz
        for _ in range(3):
            a = pz.sprites().get(no)
            if a is None:
                return None
            pz.view(a, 450 - pz.pos(a)[0])
            C.tap(int(pz.pos(a)[0] + pz.shift(a)), int(pz.pos(a)[1] + 30))
            time.sleep(2)
            self.shot()
            if any("公豬租借" in t or "豬租" in t for _, y, t in self.ocr(SHOT) if 880 < y < 1010):
                C.tap(*RENT_BTN)
                time.sleep(3.5)
                img = self.shot()
                t = self.ocr(SHOT)
                if any("出租" in x for _, y, x in t if 330 < y < 410):
                    rows = []
                    for i in range(5):
                        y = ROW0 + ROW_H * i
                        gold = img[y + 40, 780]                  # 列右下角是金黃色(BGR),沒有列是淡黃
                        if not (gold[0] < 120 and gold[2] > 200):
                            break
                        nm = [x for x0, yy, x in t if x0 > 280 and y + 5 < yy < y + 55 and re.search(r"[\u4e00-\u9fff]", x)]
                        rows.append(nm[0] if nm else None)
                    return rows
            C.goto_tab("plaza")
            time.sleep(1.5)
        return None

    def detail(self, i):
        """點第 i 列 → (星數, 租金);讀不到租金 → None。"""
        self.C.tap(450, ROW0 + ROW_H * i)
        time.sleep(3)
        img = self.shot()
        stars = 0
        for k in range(5):
            b, g, r = (int(v) for v in img[405, 333 + round(60.7 * k)])
            stars += r > 200 and g < 160
        t = self.ocr(SHOT)
        if not any("租借" in x for _, y, x in t if 1070 < y < 1170):
            return None
        p = next((int(m.group(1).replace(",", "")) for x, y, s in t if x < 450 and 950 < y < 1020 and (m := re.search(r"([\d,]+)p", s))), None)
        return None if p is None else (stars, p)

    def back(self):
        self.C.tap(*DETAIL_X)
        time.sleep(1.2)


def rent_for(RT, pz, pig, want, got, names, ab):
    """借公豬。want = plan()(BLUE)或 None(賺錢號:最便宜的)。→ (結果, 說明, 租金, 公豬名)。結果:ok / poor / skip / retry / ai。"""
    C, R = RT.C, Rent(RT, pz)
    pt = RT.pt_now()
    rows = R.open(pig["no"])
    if rows is None:
        return "retry", "租借清單打不開", 0, ""
    cand = pick_row(rows, want["mate"], got, names, pig["bType"]) if want else list(range(len(rows)))
    hit = []
    for i in cand:
        d = R.detail(i)
        if d is None:
            return "retry", "讀不到租金", 0, ""
        if want and d[0] != int(ab[want["mate"]]["rare"]):
            R.back()
            continue
        hit.append((d[1], i, d[0]))
        R.back()
    if want and want["mate"] not in got:          # ???? 分不出是哪一種 → 不亂借
        star = int(ab[want["mate"]]["rare"])
        same = {m for _, m, _ in borrow(pig["bType"]) if m not in got and int(ab.get(m, {}).get("rare") or 0) == star}
        if len(hit) > 1 or len(same) > 1:
            return "skip", f"清單有好幾頭 ????,分不出哪頭是{names[want['mate']]}", 0, ""
    if not hit:
        return "skip", f"清單沒有{names[want['mate']] if want else '公豬'}", 0, ""
    price, i, _ = min(hit)
    who = names[want["mate"]] if want else rows[i] or "沒收集過的公豬"
    if pt is None or pt - price < RESERVE:
        return "poor", f"租金 {price} pt,點數 {pt} 不夠(要留 {RESERVE})", 0, who
    if (R.detail(i) or (0, 0))[1] != price:
        return "retry", "租金前後讀到不同", 0, who
    C.tap(*RENT_OK)
    time.sleep(4)
    R.shot()
    C.goto_tab("plaza")                           # 會先關掉「來玩過啦」的 OK
    time.sleep(1.5)
    row, now = pz.look().get(pig["no"]) or {}, RT.pt_now()
    if row.get("isPair") == "1":
        return "ok", "", price, who
    if now is not None and now < pt:
        return "ai", f"扣了 {pt - now} pt 但沒看到配對(看 {SHOT})", pt - now, who
    return "retry", "按了租借但沒成功", 0, who


def tend(RT):
    """接小豬、出貨、配新的。回傳要印的行。期間限定狩獵場開著時(hold)不配新的、小豬先不接,不然小豬會佔掉小屋的空位。"""
    import event_board, plaza
    breed.PAIR_SHOT, breed.DONE_SHOT, breed.BORN_SHOT = (os.path.join(HERE, "captures", f"codex_{k}{SFX}.png") for k in ("pair", "done", "born"))
    C, st, out, t0, hold = RT.C, load(), [], time.time(), event_board.running()
    if st["mode"] != "on":
        return out
    if C.goto_tab("plaza") is None:
        return ["自動配種:切不到廣場,下次再看"]
    time.sleep(1)
    pz = breed.Plaza(RT)
    img = C.screen()
    pz.bright = float(img[560:1400].mean())
    rows, names, ab, got = pz.look(), B.recipes()[1], about(), B.collected()
    names = {**{n: a["name"] for n, a in ab.items()}, **names}
    say = lambda x: (out.append("自動配種:" + x), st["log"].append(f"{breed.stamp()} {x}"))

    def failed(key, x):
        n = st["fail"][key] = st["fail"].get(key, 0) + 1
        out.append(f"自動配種:{x}(第 {n} 次沒成功,下次再試)")
        if n % FAIL_AI == 0:
            out.append(f"需要AI:{x},連續 {n} 次(codex_breed.py)")
        save(st)

    def medicine():                  # 2026-12-23:生產藥,一律生母的(之後還能借公豬繼續配)
        for x in pill.medicate(RT, pz, st, rows, lambda p: pill_sex(p, st["pigs"], rows, got), lambda: time.time() - t0 > BUDGET):
            out.append(x)
            st["log"].append(f"{breed.stamp()} {x}")
        save(st)

    medicine()

    # 0 使用者配的、放了沒配的 → 接手
    own_nos = own_nos_now()
    adopt = lambda idle, busy=(): takeover(rows, st, bst, own_nos, got, names, ab, idle, busy)
    bst = dict(pigs=[], log=[], mode="off") if MONEY else breed.load()
    for x in adopt(False):
        say(x)
    save(st)

    # 1 接生、出貨(自己配的 + 接手的)
    for p in list(st["pigs"]):
        row, tag = rows.get(p["no"]), f"{p['name']} no{p['no']} {p['sex']}"
        if hold and p["sex"] == "♀" and row and row.get("isPair") == "1":
            out.append(f"自動配種:{tag} 的小豬等 {hold:%m-%d %H:%M} 後再接{breed.HOLD_WHY}")
        elif p["sex"] == "♀" and row and row.get("isPair") == "1" and (p.get("user") or breed.minutes(p["paired"]) > breed.early_min(p)):      # 使用者幾點配的不知道 → 每輪都去看
            r = pz.deliver(p["no"])
            if r == "ok":
                p["born"] = True
                st["born"] += 1
                row["isPair"] = "0"
                st["fail"].pop(f"born{p['no']}", None)
                say(f"{tag} 生了小豬,已排隊等進小屋(目標 {p['goal']})")
                save(st)
            elif r == "full":
                out.append(f"自動配種:{tag} 生了,但等待進貨已滿 3 頭,下次再接")
            elif breed.minutes(p["paired"]) > breed.birth_min(p):
                failed(f"born{p['no']}", f"{tag} 小豬還沒接出來")
        do, why = decide(p, row)
        if do == "ship" and time.time() - t0 > BUDGET:
            continue
        if do == "ship":
            if p["sex"] == "♀" and not p.get("born") and not p.get("user"):       # 2026-12-29:出貨途中或開小屋時跳出來先收走的,以前沒記到
                p["born"] = True
                st["born"] += 1
                say(f"{tag} 生了小豬,已排隊等進小屋(目標 {p['goal']})")
            v = pz.ship(p)
            if v is None:
                failed(f"ship{p['no']}", f"{tag} 要從廣場出貨")
                C.goto_tab("plaza")
                continue
            out.append(f"廣場出貨 {p['name']} no{p['no']} ({p['sex']})" + (f" +{v}pt" if v else ""))
        if do in ("ship", "drop"):
            st["pigs"].remove(p)
            rows.pop(p["no"], None)            # 已經不在了,下面配新的時不要再算牠
            for k in ("born", "ship", "pair"):
                st["fail"].pop(f"{k}{p['no']}", None)
            st["log"].append(f"{breed.stamp()} {do} {tag}:{why}")
            save(st)

    # 1.5 廣場裡自己的豬:♂ 已經配過(別的玩家租走、使用者拿去配)、♀ 生完了 → 出貨
    mine = {p["no"] for p in blue_pigs() + st["pigs"]}
    idle = idle_money(rows, mine, own_nos, money_left()) if MONEY else []
    for no in spent(rows, mine, own_nos) + idle:
        if time.time() - t0 > BUDGET:
            break
        b = int(rows[no]["bType"])
        sex, why = ("♀", "已經生完") if rows[no].get("sex") == "1" else ("♂", "已經配過")
        if no in idle:
            why = f"在廣場滿 {breed.WAIT_H} 小時沒配"
        p = dict(no=no, name=names.get(b, f"#{b}"), bType=b, sex=sex)
        v = pz.ship(p)
        if v is None:
            failed(f"ship{no}", f"{p['name']} no{no} {sex} {why},要從廣場出貨")
            C.goto_tab("plaza")
            continue
        rows.pop(no)
        st["fail"].pop(f"ship{no}", None)
        out.append(f"廣場出貨 {p['name']} no{no} ({sex})" + (f" +{v}pt" if v else ""))
        say(f"{p['name']} no{no} {sex} {why} → 出貨")
        save(st)

    # 2 配新的
    skip = {p["no"] for p in blue_pigs() + st["pigs"]}
    free = {n: r for n, r in rows.items() if n not in skip and r.get("place") == "2" and r.get("isPair") != "1"
            and not breed.used(r) and r.get("isAlive") in ("1", None)}
    for n, r in [] if MONEY else sorted(free.items()):      # 留著等 ♀ 的公豬(精英豬、#800)別先被別的玩家租走;租過就不能配了
        if r.get("sex") == "0" and r.get("isRental") == "1" and int(r["bType"]) not in B.ANY_MIX and B.male_goals(r["bType"], got) and n in own_nos:
            done = pz.no_rent(n)
            say(f"{names.get(int(r['bType']), '公豬')} no{n} ♂ {'已取消接受租借' if done else '取消接受租借沒成功,下次再試'}")
    left = money_left() if MONEY else 99
    extra = 0 if MONEY else weekly_goal.sows("blue")       # 週任務還要多配幾次:配不出新圖鑑的一般 ♀ 也配(排在後面)
    pending = carrying(st["pigs"], rows, got)
    if hold:
        out.append(f"自動配種:配種停到 {hold:%m-%d %H:%M}{breed.HOLD_WHY}")
    for no, r in [] if hold else sorted(free.items(), key=lambda x: (not MONEY and x[1].get("sex") == "1" and not plan(int(x[1]["bType"]), got, pending), x[0])):
        if r.get("sex") != "1" or left <= 0 or time.time() - t0 > BUDGET:
            continue
        b = int(r["bType"])
        own, g = (None, None) if MONEY else own_boar(b, free, got, pending)
        want = None if MONEY else dict(mate=int(own[1]["bType"]), res=[g], p=PURE_P if g == PURE else 100, steps=1) if own else plan(b, got, pending)
        if not MONEY and not want and (extra <= 0 or not 1 <= b < 800 or b in B.ANY_MIX):
            continue
        mission = not want and (not MONEY or quota() <= 0)
        a = ab.get(b, {})
        pig = dict(no=no, name=a.get("name", f"#{b}"), bType=b, sex="♀", rare=int(a.get("rare") or 5))
        tag, price = f"{pig['name']} no{no} ♀", 0
        boar = own or next(((n, x) for n, x in free.items() if MONEY and x.get("sex") == "0" and not x.get("rentaldate")), None)
        if boar:
            if own and boar[1].get("isRental") == "1":
                pz.no_rent(boar[0])                # 這輪沒配成的話,別先被別的玩家租走
            res = pz.pair(boar[0], no)
            res, why, who = ("ok" if res == "ok" else "retry"), f"跟自己的公豬配({res}{':' + pz.why if res != 'ok' else ''})", ab.get(int(boar[1]["bType"]), {}).get("name", "公豬")
        else:
            res, why, price, who = rent_for(RT, pz, pig, want, got, names, ab)
        C.goto_tab("plaza")
        if res in ("poor", "skip"):
            out.append(f"自動配種:{tag} 先不配,{why}")
            continue
        if res == "ai":
            st["spent"] += price
            say(f"{tag} {why}(-{price}pt)")
            out.append(f"需要AI:{tag} {why}(codex_breed.py)")
            save(st)
            break
        if res != "ok":
            failed(f"pair{no}", f"{tag} {why}")
            continue
        goal = "、".join(names.get(x, f"#{x}") for x in want["res"]) + f" {min(100, want['p']):.0f}%" if want else "週任務" if mission else "配種次數"
        pig.update(paired=breed.stamp(), goal=goal, res=want["res"] if want else [], p=want["p"] if want else 0)
        if mission:                                # 只為週任務配的:公母沒差,不花 500pt 餵生產藥,也不為牠買母豬用地板
            pig.update(mission=True, pill_for=pig["paired"])
            extra -= 1
        st["pigs"].append(pig)
        if boar:
            free.pop(boar[0])
            x = ab.get(int(boar[1]["bType"]), {})
            st["pigs"].append(dict(no=boar[0], name=who, bType=int(boar[1]["bType"]), sex="♂", rare=int(x.get("rare") or 5), paired=breed.stamp(), goal=""))
        st["pairs"], st["spent"], left = st["pairs"] + 1, st["spent"] + price, left - 1
        st["fail"].pop(f"pair{no}", None)
        say(f"配對成功 {who}♂ × {tag},目標 {goal}" + (f",借公豬(-{price}pt)" if price else ""))
        save(st)
        rows = pz.look()
        pending = carrying(st["pigs"], rows, got)
    medicine()
    if not MONEY and not hold:                     # 配完新圖鑑才看剩下誰沒人配;下一輪 breed.py 開始幫牠配(停配時等公豬的時間不算)
        bst = breed.load()
        new = adopt(True, pending)
        for x in new:
            say(x)
        if new:
            breed.save(bst)
    save(st)
    if not MONEY:
        import codex_watch
        codex_watch.save_plaza(rows)               # 2026-12-25:排序要知道廣場裡有哪些豬(不重複抓)
    out += others(rows, {p["no"] for p in blue_pigs() + st["pigs"]}, got, names)
    return out


def decide(p, row):
    """自己配的豬現在要:wait / ship / drop。"""
    if row is None or row.get("isAlive") not in ("1", None):
        p.setdefault("missing", breed.stamp())
        return ("drop", "已經不在廣場") if breed.minutes(p["missing"]) > 180 else ("wait", "讀不到")
    p.pop("missing", None)
    if row.get("place") != "2":
        return "drop", "使用者移走了"
    m = breed.minutes(p["paired"])
    if p["sex"] == "♂":
        return ("ship", "配完了") if m >= breed.MALE_MIN and row.get("isPair") != "1" else ("wait", "配種中")
    if (m <= breed.birth_min(p) and not p.get("born") and not (p.get("user") and breed.used(row))) or row.get("isPair") == "1":
        return "wait", "懷孕中或小豬還沒接"
    return "ship", "生完了"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    a = sys.argv[1:]
    st = load()
    for m in ("on", "off"):
        if m in a:
            st["mode"] = m
            save(st)
    if "--in-lock" not in a:
        print(json.dumps(st, ensure_ascii=False, indent=1))
        return 0
    sys.argv = sys.argv[:1]
    import routine as RT
    C = RT.C
    if C.DEVICE != ("127.0.0.1:16416" if MONEY else "127.0.0.1:16384"):
        print("需要AI:codex_breed.py 連到別台模擬器", C.DEVICE)
        return 1
    for k, f in (("TPL_TAB", "tab_pen.png"), ("TPL_NO", "btn_no.png"), ("TPL_PANEL", "panel_time.png")):
        setattr(C, k, C.imread(os.path.join(C.TPL, f)))
    RT.TPL_YES, RT.TPL_TRUCK = (C.imread(os.path.join(C.TPL, f)) for f in ("btn_yes.png", "truck.png"))
    try:
        for x in tend(RT):
            print(x)
    finally:
        ok = RT.to_pen()
        if not ok:
            print("需要AI:配種後回不到小屋(codex_breed.py)")
    pt = RT.pt_now() if ok else None
    if pt is not None:
        print(f"點數 {pt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
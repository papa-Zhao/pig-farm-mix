"""每日整合報告:把「上次日報到現在」兩個帳號的紀錄彙整成一則(2026-12-22 改版,以前是一天一則、只到昨晚)。

用法:  python daily_report.py                上次日報之後到現在 → 草稿 <article> + 給 AI 判斷的資料
       python daily_report.py --force        距離上次日報不到 6 小時也照印
       python daily_report.py YYYY-MM-DD     只看那一天的進出貨和產出(不影響發布紀錄)
       python daily_report.py --posted       報告貼上去之後執行,記下報到幾點
       python daily_report.py --plan         只印「給 AI 判斷的資料」裡的升級、配種、新豬、週任務
  要在 weekly_missions.py / rank_info.py / account_state.py set 之後跑,數字才會是同一個時間的。
  CLI 叫醒巡場的條目(wake_report_*.html)會先搬到 logs\\wake_archive_*.html,之後照時間取用,不會遺失。

名詞:
  產出     = 餘額變化 + 沒紀錄的減少(使用者轉出)。已扣進貨、飼料、設備、狩獵券;使用者手動出貨或轉入的也算在內。
             轉出金額只拿來計算,不寫進日報(使用者 2026-12-15:pt 減少不查不提)。
  可轉出   = 現有 − 保留點數 − 36 小時內到期的木屑地板 − 平均一天的進貨和飼料;
             BLUE 另外不超過「到升 5 級那天還湊得到小屋擴建⑤」的每天額度。
"""
import collections, datetime, json, os, re, sys

import event_board
import weekly_goal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.stdout.reconfigure(encoding="utf-8")
ACCOUNTS = [dict(name="BLUE", key="blue", wake="ai", hist="farm_history.md", state="farm_state.json",
                 log="hourly_auto.log", weekly="weekly_blue.json", plaza="plaza_state.json"),
            dict(name="賺錢號", key="money", wake="money", hist="money_history.md", state="money_state.json",
                 log="hourly_auto_money.log", weekly="weekly_money.json", plaza="plaza_state_money.json")]
POSTED = "daily_last.json"      # {"posted": 日期, "until": 報到幾點, "draft_until": 最近一次草稿到幾點}
MAX_DAYS = 7
MIN_HOURS = 6                   # 距離上次日報不到這麼久 → 不用再貼
T = "%Y-%m-%d %H:%M"
WOOD_PT, WOOD_HOURS = 5000, 36
LEVEL_OF = {100: 4, 500: 5}     # 升級條件的出貨頭數 → 要升到幾級
SAVE_FOR = {"blue": (100000, "小屋擴建⑤", 8)}      # (價格, 名稱, 買了之後的小屋上限);要場主 5 級
UP_KEYS = [("ship_heads", "出貨", "頭"), ("codex", "圖鑑", "種"), ("breed", "配種", "次")]


def read(path):
    try:
        return open(os.path.join(HERE, path), encoding="utf-8-sig", errors="replace").read()
    except OSError:
        return ""


def jl(path):
    try:
        return json.loads(read(path))
    except ValueError:
        return {}


def dt(s):
    return datetime.datetime.strptime(s, T)


# ---------- 巡場紀錄 ----------
def hist_rows(hist):
    """[(時間字串, 內容)],照檔案順序(= 時間順序)。"""
    out = []
    for line in read(hist).splitlines():
        m = re.match(r"- (\d{4}-\d{2}-\d{2} \d{2}:\d{2}):? ?(.*)$", line)
        if m:
            out.append(m.groups())
    return out


def balance(rows, before):
    """before 之前最後一次讀到的點數;沒有 → None。"""
    pt = None
    for t, body in rows:
        if t >= before:
            break
        if not body.startswith(("(週任務)", "(狩獵)")) and (m := re.search(r"小屋 \d+;(\d+)pt", body)):
            pt = int(m.group(1))
    return pt


def production(rows, a, b):
    """a ≤ t < b 的產出(見檔頭);缺點數 → None。"""
    p0, p1 = balance(rows, a), balance(rows, b)
    if p0 is None or p1 is None:
        return None
    return p1 - p0 + sum(int(x) for t, body in rows if a <= t < b for x in re.findall(r"點數少了 (\d+)", body))


def spending(rows, a, b):
    """進貨 + 飼料 + 狩獵券(紀錄裡寫成「(-Npt)」的);設備不算。"""
    return sum(int(x) for t, body in rows if a <= t < b and not body.startswith(("(週任務)", "(狩獵)"))
               for x in re.findall(r"\(-(\d+)pt\)", body.partition("需要AI:")[0]))


def summarize(rows, a, b):
    s = dict(runs=0, ships=collections.Counter(), income=0, income_n=0, buys=collections.Counter(), bought=[],
             reward=0, need=collections.Counter(), other=[], hunts=[], failed=0, healed=0)
    for t, body in rows:
        if not a <= t < b or body.startswith("(週任務)"):
            continue
        if body.startswith("(狩獵)"):
            s["hunts"].append(f"{t[5:]} {body[4:]}")
            continue
        s["runs"] += 1
        main, _, warn = body.partition("需要AI:")
        if "自己恢復" in main:
            s["healed"] += 1                # 視窗擋住畫面,關掉後那輪有重跑(hourly.heal)
        elif "routine 失敗" in main:
            s["failed"] += 1
        elif "小屋 " not in main:
            s["other"].append(f"{t[5:]} {body[:200]}")
        for seg in main.replace("(自動)", "").split(";"):
            seg = seg.strip()
            if seg.startswith("出貨 "):
                s["ships"].update(x for x in seg[3:].split("、") if x)
            elif m := re.match(r"進貨 ([ABC])級 ×(\d+)\(-(\d+)pt\)", seg):
                s["buys"][m.group(1)] += int(m.group(2))
            elif seg.startswith("買 "):
                s["bought"].append(re.sub(r"\(原本的壞了\)", "", seg[2:]))
            elif m := re.match(r"領任務獎勵 ×(\d+)", seg):
                s["reward"] += int(m.group(1))
            elif m := re.match(r"出貨收入 \+(\d+)", seg):
                s["income"] += int(m.group(1))
                s["income_n"] += 1
        for w in warn.split(" / "):
            w = w.split(";清便便")[0].split("。")[0].strip()
            if w:
                s["need"][w[:80]] += 1
    return s


def ship_buy_lines(s):
    out, ships = [], collections.Counter(s["ships"])
    sick = ships.pop("病豬", 0)
    mul = lambda n, k: n + (f"×{k}" if k > 1 else "")
    seg = []
    if ships:
        seg.append(f"出貨 {sum(ships.values())} 頭" + (f"(+{s['income']:,})" if s["income"] else "")
                   + ":" + "、".join(mul(n, k) for n, k in ships.items()))
    if s["buys"]:
        seg.append("進貨 " + "、".join(f"{g}級 ×{s['buys'][g]}" for g in "ABC" if s["buys"][g]))
    kept = [h for h in s["hunts"] if re.search(r"[::;]留 ", h)]
    tried = [h for h in s["hunts"] if "沒狩獵" not in h and "狩獵失敗" not in h]
    if tried:
        seg.append(f"狩獵 {len(tried)} 次留 {len(kept)} 頭")
    gear = collections.Counter(re.sub(r"\(-?\d+pt\)", "", x).strip() for x in s["bought"])
    if gear:
        seg.append("買 " + "、".join(mul(n, k) for n, k in gear.items()))
    if s["reward"]:
        seg.append(f"領任務獎勵 ×{s['reward']}")
    out.append(f"<li>{';'.join(seg) or '沒有進出貨'}</li>")
    if sick:
        out.append(f'<li class="warn">生病 {sick} 頭(已出貨)</li>')
    return out


def wake_entries(key, a, b):
    src = f"wake_report_{key}.html"
    arc = os.path.join("logs", f"wake_archive_{key}.html")
    new = [x for x in read(src).splitlines() if x.strip()]
    have = [x for x in read(arc).splitlines() if x.strip()]
    if new:
        os.makedirs(os.path.join(HERE, "logs"), exist_ok=True)
        have += [x for x in new if x not in have]
        open(os.path.join(HERE, arc), "w", encoding="utf-8").write("\n".join(have) + "\n")
        os.remove(os.path.join(HERE, src))
    out = []
    for x in have:
        m = re.search(r"<h2>(\d\d)/(\d\d) (\d\d:\d\d)", x)
        if m:                                   # 標題沒有年份:用期間結尾的年份,跨年的往前一年
            t = f"{b[:4]}-{m.group(1)}-{m.group(2)} {m.group(3)}"
            if t > b:
                t = f"{int(b[:4]) - 1}{t[4:]}"
            if a <= t < b:
                out.append(x)
    return out


def first_ships(a, b):
    """這段期間 BLUE 第一次出貨的品種(events.jsonl)。"""
    names = []
    for line in read("events.jsonl").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if (e.get("account") == "blue" and e.get("kind") == "ship" and e.get("new")
                and a <= e.get("t", "")[:16].replace("T", " ") < b and e["name"] not in names):
            names.append(e["name"])
    return names


def new_events(a, b, key):
    """這段期間第一次出貨的活動豬(兩個帳號都收活動圖鑑;出貨紀錄裡活動豬沒有定價,當時還沒資料的寫成「…#編號)」)。"""
    import event_pigs
    seen, out = set(), []
    for line in read("events.jsonl").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("account") == key and e.get("kind") == "ship" and e.get("name") and e.get("list_price") is None:
            no = re.search(r"#(\d+)", e["name"])
            name = next((r["name"] for r in event_pigs.rows() if no and r["pNo"] == int(no.group(1))), e["name"])
            if name not in seen and a <= e.get("t", "")[:16].replace("T", " ") < b:
                out.append(name)
            seen.add(name)
    return out


# ---------- 小屋現況 / 配種 ----------
def pen_now(log):
    """最近一次自動巡場的現況 → (時間, [豬]);豬 = no, sex, name, rare, pNo, eta(datetime 或 None), ready。"""
    for b in reversed([x for x in re.split(r"(?m)^(?====== )", read(os.path.join("logs", log))) if "現況:" in x]):
        t, pigs = b[6:22], []
        for ln in b.split("現況:", 1)[1].splitlines()[1:]:
            m = re.match(r"\s+no(\d+) ([♀♂]) (.+?)★(\d)\s.*?\bp(\d+) \(", ln)
            if not m:
                break
            e, eta = re.search(r"預計(\d\d)-(\d\d) (\d\d:\d\d)", ln), None
            if e:
                eta = dt(f"{t[:4]}-{e.group(1)}-{e.group(2)} {e.group(3)}")
                if eta < dt(t) - datetime.timedelta(days=180):          # 12 月底看到 1 月的預計時間
                    eta = eta.replace(year=eta.year + 1)
            pigs.append(dict(no=int(m.group(1)), sex=m.group(2), name=m.group(3), rare=int(m.group(4)),
                             pNo=int(m.group(5)), eta=eta, ready="【可出貨】" in ln))
        if pigs:
            return t, pigs
    return None, []


def when(eta, now):
    if eta is None:
        return "已長成"
    return f"{eta:%H:%M}" if eta.date() == now.date() else f"{eta:%m/%d %H:%M}"


def new_pigs(now):
    """BLUE 小屋裡還沒收集的豬:(未來 24 小時內長成的, 更晚的),各是文字清單。"""
    import breed_routes as B
    got = B.collected()
    soon, later = [], []
    for p in sorted(pen_now("hourly_auto.log")[1], key=lambda p: p["eta"] or now):
        if p["pNo"] in got or p["pNo"] in B.HIDDEN:
            continue
        txt = f"{p['name']}{p['sex']}★{p['rare']} {when(p['eta'], now)}"
        (soon if p["eta"] is None or p["eta"] <= now + datetime.timedelta(hours=24) else later).append(txt)
    old = jl("old_pig_state.json").get("pig")          # 2026-12-23:正在養的老豬(old_pig.py)
    if old:
        t = dt(old["due"])
        (soon if t <= now + datetime.timedelta(hours=24) else later).append(f"老豬 {when(t, now)}(拿 {old['name']} 養的)")
    return soon, later


def pair_lines(now):
    """BLUE:24 小時內長成的 ♀ 和近 2 天放進廣場的 ♀ 可以配什麼(只列配得出未收集的)。"""
    import breed, breed_routes as B, codex_breed as K
    got, out, cand = B.collected(), breed.report_lines() + K.report_lines(), []
    auto_on = K.load()["mode"] == "on"
    mine = {str(p["no"]) for p in breed.load()["pigs"] + K.load()["pigs"]} | {str(n) for n in breed.load()["done"]}      # 巡場自動配的不用列
    for p in pen_now("hourly_auto.log")[1]:
        if p["sex"] == "♀" and (p["eta"] is None or p["eta"] <= now + datetime.timedelta(hours=24)):
            cand.append((f"小屋 {p['name']}♀ no{p['no']}({when(p['eta'], now)} 長成)", [p["pNo"]]))
    about = jl("pig_about.json")
    by_name = collections.defaultdict(list)
    for r in about.get("pigs", []):
        by_name[r[about["cols"].index("name")]].append(int(r[0]))
    since = (now - datetime.timedelta(days=2)).strftime(T)
    snap = jl("account_snapshot.json")
    if ((snap.get("BLUE") or {}).get("plaza") or {}).get("count") == 0:       # 讀到廣場是空的 → 那之前放的都不在了
        since = max(since, snap.get("read_at") or since)
    for x in jl("plaza_state.json").get("log", []):
        m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d) (.+) no(\d+)$", x)
        if m and m.group(3) in mine:
            continue
        if m and m.group(2).endswith("♂"):          # 2026-12-22:留給使用者配的公雜種豬 / 公精英豬
            kind = next(iter(by_name.get(m.group(2)[:-1], [])), None)
            goals = B.male_goals(kind, got) if kind in B.ANY_MIX or kind == 143 and not auto_on else []       # 中國品種、精英豬的 ♂ 巡場自己會配,不用列
            if goals and m.group(1) >= (now - datetime.timedelta(days=7)).strftime(T):
                nm = B.recipes()[1]
                out.append(f"  廣場 {m.group(2)} no{m.group(3)}({m.group(1)[5:]} 放入):配廣場裡的{'雜種' if '雜種' in m.group(2) else '同品種'}♀ → "
                           + "、".join(f"{nm.get(g, g)}" for g in goals))
        elif m and m.group(1) >= since:
            cand.append((f"廣場 {m.group(2)}♀ no{m.group(3)}({m.group(1)[5:]} 放入,可能已配過)", by_name.get(m.group(2), [])))
    for label, nos in cand:
        pl = [K.plan(n, got) for n in nos] if auto_on else []
        pl = [x for x in pl if x]
        if pl:                                  # 2026-12-23:codex_breed.py 會自己借公豬配,使用者不用動
            nm = B.recipes()[1]
            out.append(f"  {label}:巡場會自動配,借公的{nm.get(pl[0]['mate'])} → " + "、".join(nm.get(x, f"#{x}") for x in pl[0]["res"]) + f" {min(100, pl[0]['p']):.0f}%")
            continue
        pairs = [x for n in nos for x in B.pairs_for(n, got)]
        if pairs:
            can = [x for x in pairs if x["ok"]]
            seg = [f"配公的{x['partner']} → {x['goal']}{'' if x['prob'] == '100%' else ' ' + x['prob']}" for x in can[:4]]
            for goal in dict.fromkeys(x["goal"] for x in pairs if not x["ok"]):       # 公豬借不到的合併成一句
                mates = [x["partner"] for x in pairs if not x["ok"] and x["goal"] == goal]
                seg.append(f"{goal}:公豬借不到,要自己先留一頭公的{'/'.join(mates)}"
                           + ("(巡場會自動配)" if goal.startswith(("精英豬", "婚禮豬")) else "(巡場長成這種公豬就會留下來自動配)" if goal.startswith(("中國雜種豬", "黑豬")) else "(巡場長成公的雜種豬會自動留一頭)" if any("雜種" in x for x in mates) else "(巡場會把這種公豬出貨)"))
            out.append(f"  {label}:{'、'.join(seg)}")
        else:
            rs = [r for n in nos for r in B.routes_for(n, got)]
            if rs:
                out.append(f"  {label}:要 {len(rs[0]['steps'])} 步 → {rs[0]['goal']}({' ⇒ '.join(rs[0]['steps'])})")
    return out


# ---------- 升級 / 點數 ----------
def snapshots(name):
    out = []
    for x in read("account_snapshot_hist.jsonl").splitlines():
        try:
            r = json.loads(x)
        except ValueError:
            continue
        if r.get("acct") == name:
            out.append(r)
    return out


def upgrade_info(name, now):
    """升級條件的進度。速度 = 近 7 天(跨度 ≥2 天才用),不夠 → 整個遊戲平均。"""
    s, h = jl("account_snapshot.json").get(name) or {}, snapshots(name)
    up = s.get("upgrade") or {}
    today = now.strftime("%Y-%m-%d")
    info = dict(snap=s, up=up, level=LEVEL_OF.get(up.get("ship_heads")), rows=[], slow=None,
                read_at=h[-1]["t"] if h else None, fresh=bool(h) and h[-1]["date"] == today)
    prev = next((r for r in reversed(h) if r["date"] < today), None) if info["fresh"] else None
    info["delta"] = {k: s.get(k, 0) - prev.get(k, 0) for k, _, _ in UP_KEYS} if prev else {}
    recent = [r for r in h if now - dt(r["t"]) < datetime.timedelta(days=7)]
    span = (dt(recent[-1]["t"]) - dt(recent[0]["t"])).total_seconds() / 86400 if len(recent) >= 2 else 0
    for k, label, unit in UP_KEYS:
        cur, goal = s.get(k), up.get(k)
        if cur is None or not goal:
            continue
        rate = ((recent[-1].get(k, cur) - recent[0].get(k, cur)) / span if span >= 2 else cur / max(1, s.get("days") or 1))
        left = max(0, goal - cur)
        info["rows"].append(dict(key=k, label=label, unit=unit, cur=cur, goal=goal, left=left, rate=rate,
                                 eta=0 if not left else (left / rate if rate > 0 else None)))
    todo = [r for r in info["rows"] if r["left"]]
    if todo:
        info["slow"] = max(todo, key=lambda r: 9999 if r["eta"] is None else r["eta"])
    info["todo"] = todo
    return info


def transferable(acc, rows, info, now):
    """今天可以轉出多少 pt → (金額, 說明)。金額 None = 讀不到點數。"""
    end = (now + datetime.timedelta(minutes=1)).strftime(T)
    pt = balance(rows, end)
    if pt is None:
        return None, "讀不到點數"
    st = jl(acc["state"])
    eq = st.get("equipment") or {}
    reserve = int((jl("strategy.json").get(acc["key"]) or {}).get("reserve_pt") or 0)
    week = (now - datetime.timedelta(days=7)).strftime(T)
    daily = spending(rows, week, end) // 7
    wood = eq.get("木屑地板到期") or ""
    wood_pt = WOOD_PT if wood < (now + datetime.timedelta(hours=WOOD_HOURS)).strftime(T) else 0
    cash = pt - reserve - wood_pt - daily
    why = f"現有 {pt:,} − 保留 {reserve:,}" + (f" − 木屑地板 {wood_pt:,}({wood[5:] or '沒有'} 到期)" if wood_pt else "") + f" − 一天進貨飼料 {daily:,}"
    tail = ""
    goal = SAVE_FOR.get(acc["key"])
    if goal and int(eq.get("小屋上限") or 0) < goal[2]:
        price, what, _ = goal
        made = production(rows, week, end)
        eta = info["slow"]["eta"] if info["slow"] else 0
        if made is None or eta is None:
            tail = f"(升 5 級的時間估不出來,要自己留 {price:,} 買{what})"
        else:
            left, per = pt - reserve - price, made / 7
            pace = left if eta < 1 else per + left / eta
            why += f";存 {what}:每天產出 {per:,.0f}、約 {eta:.0f} 天後要有 {price:,} → 每天最多 {max(0, pace):,.0f}"
            cash = min(cash, pace)
            tail = f"(照這樣,約 {eta:.0f} 天後升 5 級時仍買得起{what} {price:,})" if eta >= 1 else f"(已留 {price:,} 買{what})"
    return max(0, int(cash // 100 * 100)), tail + "|" + why


# ---------- 週任務 ----------
# 每種任務誰在做:weekly_goal.how(2026-12-29 起能解的都由巡場自動解)
SHORT = [("母豬", "出貨母豬"), ("狩獵", "狩獵"), ("進貨", "進貨"), ("配種", "配種"), ("拍賣", "拍賣"), ("競拍", "拍賣"),
         ("累積出貨點數", "出貨點數"), ("出貨", "出貨")]


def weekly(acc, now):
    """(資料 或 None, 問題文字)。過期 / 不是今天讀的都會寫在問題文字裡。"""
    d = jl(acc["weekly"])
    if not d:
        return None, "沒有週任務資料"
    try:
        dl = dt(d.get("deadline") or "")
    except ValueError:
        dl = None
    if dl is None or dl < now:
        return None, f"週任務資料過期(更新 {d.get('updated')},截止 {d.get('deadline')})"
    d["_left"] = max(1, -(-int((dl - now).total_seconds()) // 86400))
    d["_dl"] = dl
    old = now - dt(d["updated"]) > datetime.timedelta(hours=3) if d.get("updated") else True
    return d, f"週任務是 {d.get('updated')} 的舊資料,之後的進度沒算進去" if old else ""


def weekly_short(acc, now):
    d, bad = weekly(acc, now)
    if not d:
        return bad
    left = []
    for m in d.get("missions", []):
        if m["status"] == "已領":
            continue
        kg = weekly_goal.parse(m["task"])[1]
        name = f"{kg}kg 以上的豬" if kg else next((s for k, s in SHORT if k in m["task"]), m["task"])
        p, t = m.get("progress"), m.get("target")
        left.append(f"{name}讀不出" if p is None or not t else f"{name}可領獎" if p >= t else f"{name}差 {t - p}")
    return (f"週任務(至 {d['_dl']:%m/%d}){'、'.join(left)}" if left else "週任務全部完成") + (f"[{d['updated'][5:]} 的資料]" if bad else "")


def weekly_lines(now):
    out = ["--- 週任務(weekly_*.json,日報開始時重讀過)"]
    for acc in ACCOUNTS:
        d, bad = weekly(acc, now)
        if not d:
            out.append(f"{acc['name']}:{bad} → 查 logs\\weekly_*.log")
            continue
        out.append(f"{acc['name']}(更新 {d.get('updated')},截止 {d['_dl']:%m/%d %H:%M},剩 {d['_left']} 天)" + (f" ⚠ {bad}" if bad else ""))
        for m in d.get("missions", []):
            p, t = m.get("progress"), m.get("target")
            who = weekly_goal.how(m["task"])
            need = f",還差 {t - p},每天需 {(t - p) / d['_left']:.1f}" if p is not None and t and p < t and m["status"] == "進行中" else ""
            out.append(f"  {m['task']} {p}/{t} → {m.get('reward')}×{m.get('qty')} [{m['status']}]{need}({who})")
            if u := re.search(r"unknown_\w+\.png", str(m.get("reward"))):
                out.append(f"    獎勵圖還沒命名:用 Read 看 templates\\mission_reward\\{u.group(0)},認得就自己改檔名(道具名.png),不要叫使用者改")
        ev = [f"{m['task']} {m['progress']}/{m['target']}[{m['status']}]" for m in d.get("others", [])]
        if ev:
            out.append("  活動任務:" + "、".join(ev) + f";截止 {d.get('other_deadline') or '沒讀到(不要拿週任務的截止日來寫)'}")
        if d.get("claimed_log"):
            c = d["claimed_log"][-1]
            out.append(f"  最近領獎:{c['time']} ×{c['n']} {c.get('text', '')}")
    return out


# ---------- 草稿 ----------
def status_line(acc, info, a, b, now):
    s, seg = info["snap"], []
    if not info["fresh"]:
        seg.append(f"今天沒讀到場主資訊(以下是 {(info['read_at'] or '?')[5:]} 的)")
    d = info["delta"].get("codex")
    new, ev = first_ships(a, b) if acc["key"] == "blue" else [], new_events(a, b, acc["key"])
    seg.append(f"圖鑑 {s.get('codex')}/{s.get('codex_total', 186)}" + (f"(+{d})" if d else "")
               + (f",第一次出貨:{'、'.join(new)}" if new else "")
               + (f",活動圖鑑新收 {len(ev)} 種:{'、'.join(ev[:8])}{'…' if len(ev) > 8 else ''}" if ev else ""))
    r, lv = info["slow"], info["level"] or "下一"
    if r:
        eta = "目前沒進度" if r["eta"] is None else f"約 {max(1, round(r['eta']))} 天"
        only = "只差" if len(info["todo"]) == 1 else "最慢是"
        seg.append(f"升 {lv} 級{only}{r['label']},還差 {r['left']} {r['unit']},{eta}")
    elif info["rows"]:
        seg.append(f"升 {lv} 級條件都達成了")
    seg.append(weekly_short(acc, now))
    try:
        seg += [x for x in [event_board.short(acc["key"], now)] if x]        # 活動報名了沒、獎勵領了沒、下一場哪天
    except Exception as e:                  # noqa: BLE001  不影響日報
        print(f"活動狀態讀取失敗:{type(e).__name__} {str(e)[:60]}")
    return f"<li>{';'.join(seg)}</li>"


def money_line(acc, rows, info, a, b, now, live):
    """產出 + 可轉出。"""
    made = production(rows, a, b)
    days = max(1 / 24, (dt(b) - dt(a)).total_seconds() / 86400)
    week = production(rows, (dt(b) - datetime.timedelta(days=7)).strftime(T), b)
    txt = "產出讀不到(缺點數紀錄)"
    if made is not None:
        txt = f"產出 {made:+,} pt"
        cap = int((jl(acc["state"]).get("equipment") or {}).get("小屋上限") or 0)
        more = ([f"{days * 24:.0f} 小時,一天約 {made / days:+,.0f}"] if abs(days - 1) > 0.1 else []) \
            + ([f"每欄每天約 {made / days / cap:,.0f}"] if acc["key"] == "money" and cap else []) \
            + ([f"近 7 天平均一天 {week / 7:+,.0f}"] if week is not None else [])
        txt += f"({';'.join(more)})" if more else ""
    extra = []
    if live:
        n, why = transferable(acc, rows, info, now)
        tail, _, calc = why.partition("|")
        if n is not None:
            txt += f";今天可轉出約 {n:,} pt{tail}"
            extra.append(f"可轉出算法:{calc}")
    return f"<li>{txt}</li>", extra


def plan_lines(now):
    out = ["--- 升級進度(account_snapshot,場主資訊實讀)"]
    for acc in ACCOUNTS:
        info = upgrade_info(acc["name"], now)
        out.append(f"{acc['name']}(實讀 {info['read_at']}{'' if info['fresh'] else ',不是今天的'}),升 {info['level'] or '?'} 級:")
        for r in info["rows"]:
            eta = "已達成" if not r["left"] else ("目前沒有進度" if r["eta"] is None else f"差 {r['left']},每天 {r['rate']:.1f},約 {r['eta']:.0f} 天")
            out.append(f"  {r['label']} {r['cur']}/{r['goal']}:{eta}")
    out.append("--- 配種(巡場自動配;只有寫「公豬借不到」的要使用者決定)")
    blue = (jl("account_snapshot.json").get("BLUE") or {}).get("plaza") or {}
    out.append(f"BLUE 廣場 {blue.get('count', '?')}/{blue.get('cap', '?')} 頭;能配出沒收集的豬:")
    out += pair_lines(now) or ["  (小屋和廣場目前都沒有)"]
    out.append("  沒收集的親代配完要提醒使用者出貨(推測要出貨才會登錄圖鑑:12-22 金撲滿長成離開小屋後,圖鑑仍沒有牠)")
    m = jl("account_snapshot.json").get("賺錢號") or {}
    k = jl("breed_keep.json").get("money") or {}
    done, until = m.get("breed") or 0, int(k.get("breed_until") or 0)
    if done < until:
        fem = [f"{p['name']} {when(p['eta'], now)}" for p in pen_now("hourly_auto_money.log")[1]
               if p["sex"] == "♀" and (p["eta"] is None or p["eta"] <= now + datetime.timedelta(hours=24))]
        since = (now - datetime.timedelta(days=1)).strftime(T)
        put = [x[17:] for x in jl("plaza_state_money.json").get("log", []) if x[:16] >= since]
        out.append(f"賺錢號 配種 {done}/{until};廣場 {(m.get('plaza') or {}).get('count', '?')} 頭(巡場會自動放母豬、借公豬配,最多 {k.get('max_plaza')} 頭);"
                   f"24 小時內放進去的:{'、'.join(put) or '無'};24 小時內長成的母豬:{'、'.join(fem) or '無'}")
    else:
        n = weekly_goal.goal("money", "breed", now)
        out.append(f"賺錢號 配種 {done}/{until} 已滿," + (f"現在只為週任務配(還差 {n['left']} 頭,懷孕中 {weekly_goal.pregnant('money')} 頭;巡場自動配)" if n else "不再留母豬,也不用催配種"))
    return out


def report(a, b, now, live=True, must=()):
    """(草稿 article, [給 AI 的資料])。live=False:只看某一天,不放現在的狀態。must:一定要使用者做的事(health.py)。"""
    parts, extra = [], []
    for acc in ACCOUNTS:
        rows = hist_rows(acc["hist"])
        s, info = summarize(rows, a, b), upgrade_info(acc["name"], now)
        lis = [status_line(acc, info, a, b, now)] if live else []
        li, ex = money_line(acc, rows, info, a, b, now, live)
        lis.append(li)
        if live and acc["key"] == "blue":
            soon, later = new_pigs(now)
            if soon or later:
                lis.append("<li>還沒收集的豬:" + (f"今天長成 {'、'.join(soon)}" if soon else "今天沒有")
                           + (f";之後 {'、'.join(later)}" if later else "") + "</li>")
        lis += ship_buy_lines(s)
        if not s["runs"]:
            lis.append('<li class="warn">這段期間沒有任何巡場紀錄</li>')
        pt = balance(rows, b)
        parts.append(f"<h3>{acc['name']}" + (f"<span>{pt:,} pt</span>" if pt is not None else "") + f"</h3><ul>{''.join(lis)}</ul>")
        extra.append(f"--- {acc['name']}:{s['runs']} 筆巡場紀錄" + (f",其中 routine 失敗 {s['failed']} 次" if s["failed"] else "")
                     + (f",畫面卡住自己恢復 {s['healed']} 次(不用寫)" if s["healed"] else ""))
        extra += ex
        extra += [f"需要AI ×{n}:{w}" for w, n in s["need"].most_common()]
        extra += [f"手寫紀錄:{x}" for x in s["other"]]
        extra += [f"狩獵:{x[:140]}" for x in s["hunts"] if "失敗" in x]
        extra += [f"CLI 條目:{x}" for x in wake_entries(acc["wake"], a, b)]
    head = f"<h2>{dt(b):%m/%d} 日報<span>{dt(a):%m/%d %H:%M}～{dt(b):%m/%d %H:%M}</span></h2>" if live else f"<h2>{dt(a):%m/%d} 整天</h2>"
    ask = "(AI 再填 0–2 條;沒有就刪掉這一條)" if must else "(AI 填 1–3 條;沒有就寫「今天沒有要你操作的事」)"
    todo = f"<h3>今天要你做的</h3><ul>{''.join(f'<li>{x}</li>' for x in must)}<li>{ask}</li></ul>" if live else ""
    return f'<article class="r">{head}{todo}{"".join(parts)}</article>', extra


# ---------- 發布紀錄 ----------
def save_posted(d):
    with open(os.path.join(HERE, POSTED), "w", encoding="utf-8") as f:
        json.dump(d, f)


def period_start(state, now):
    """(起點, 有沒有超過 MAX_DAYS)。舊格式只有 posted(報到那天 23:59)→ 隔天 00:00;都沒有 → 24 小時前。"""
    if state.get("until"):
        a = dt(state["until"])
    elif state.get("posted"):
        a = dt(state["posted"] + " 00:00") + datetime.timedelta(days=1)
    else:
        a = now - datetime.timedelta(days=1)
    oldest = now - datetime.timedelta(days=MAX_DAYS)
    return max(a, oldest), a < oldest


def main():
    now = datetime.datetime.now().replace(second=0, microsecond=0)
    state, args = jl(POSTED), sys.argv[1:]
    if "--plan" in args:
        print("\n".join(plan_lines(now) + weekly_lines(now)))
        return
    if "--posted" in args:
        if not state.get("draft_until"):
            print("沒有待發布的草稿")
            return
        save_posted({"posted": state["draft_until"][:10], "until": state["draft_until"]})
        print(f"已記錄:日報發布到 {state['draft_until']}")
        # 2026-12-14:自動巡場的 pending_*.json(給 hourly 單條條目用,已包含在日報裡)在這裡清
        for f in ("pending_ai.json", "pending_money.json"):
            p = os.path.join(HERE, f)
            if os.path.exists(p):
                os.remove(p)
                print(f"已清除 {f}")
        return
    day = next((x for x in args if re.fullmatch(r"\d{4}-\d\d-\d\d", x)), None)
    if day:
        a = dt(day + " 00:00")
        art, extra = report(a.strftime(T), min(now, a + datetime.timedelta(days=1)).strftime(T), now, live=False)
        print(art + "\n" + "\n".join(extra))
        return
    a, cut = period_start(state, now)
    if now - a < datetime.timedelta(hours=MIN_HOURS) and "--force" not in args:
        print(f"上次日報已經報到 {a:{T}},還不到 {MIN_HOURS} 小時,不用再貼。(一定要貼就加 --force)")
        return
    try:
        import health
        sick = health.check(now)
    except Exception as e:                  # noqa: BLE001
        sick = ([], [f"health.py 出錯:{type(e).__name__} {str(e)[:100]}"], [])
    art, extra = report(a.strftime(T), now.strftime(T), now, must=sick[0] + weekly_goal.for_user(now))
    print(art)
    save_posted(dict(state, draft_until=now.strftime(T)))       # 先記,下面的參考資料出錯也不影響 --posted
    if cut:
        print(f"超過 {MAX_DAYS} 天沒發布,更早的沒有列出")
    print("\n".join(extra))
    print("\n".join(health.lines(sick)))
    for title, f in (("升級進度/配種", plan_lines), ("週任務", weekly_lines)):
        try:
            print("\n".join(f(now)))
        except Exception as e:              # noqa: BLE001  一段壞了不要連累另一段
            print(f"--- {title} 讀取失敗({type(e).__name__}: {e}) → 這部分不寫進日報,不要用猜的")


if __name__ == "__main__":
    main()
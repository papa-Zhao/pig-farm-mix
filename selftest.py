r"""不碰遊戲的自我檢查(約 20 秒):改完程式先跑,deploy.py go 也會跑。全部通過 → 回傳 0。

  python selftest.py          全部
  python selftest.py 名稱 …   只跑某幾項(compile adb json pages lock hourly notify guard hunt auction feed user buy pics breed …)
連不到模擬器的假位址 + 暫存資料夾,所以在正式資料夾跑也不會動到紀錄和 lock。
"""
import contextlib, io, json, os, re, sys, tempfile, threading, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ["MUMU_DEV"] = "127.0.0.1:1"
sys.dont_write_bytecode = True


def quiet(f, *a, **k):
    with contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO(), encoding="utf-8")):      # 有些模組載入時會呼叫 stdout.reconfigure
        return f(*a, **k)


def t_compile():
    n = 0
    for f in sorted(os.listdir(HERE)):
        if f.endswith(".py"):
            compile(open(os.path.join(HERE, f), "rb").read(), f, "exec")
            n += 1
    return f"{n} 支"


def t_names():
    """別支程式的名字(模組.名字)都還在。12-28 刪了 auction_weight.to_patrol,auction_mine.py 一用就壞,只看語法查不出來。"""
    import ast
    fn = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
    trees = {f[:-3]: ast.parse(open(os.path.join(HERE, f), encoding="utf-8-sig").read()) for f in os.listdir(HERE) if f.endswith(".py")}
    has, bad, n = {}, [], 0
    for m, t in trees.items():
        s = has[m] = {"__file__", "__name__", "__doc__"}
        for x in ast.walk(t):
            if isinstance(x, (ast.FunctionDef, ast.ClassDef)):
                s.add(x.name)
            elif isinstance(x, (ast.Import, ast.ImportFrom)):
                s |= {(a.asname or a.name).split(".")[0] for a in x.names}
            elif isinstance(x, (ast.Name, ast.Attribute)) and isinstance(x.ctx, ast.Store):
                s.add(x.id if isinstance(x, ast.Name) else x.attr)

    def visit(m, node, al):
        """al = 這裡看得到的模組縮寫;同一個縮寫在別的函式可能是別的模組,所以一層一層看。"""
        nonlocal n
        here, todo = [], list(ast.iter_child_nodes(node))
        while todo:
            here.append(todo.pop())
            if not isinstance(here[-1], fn):
                todo += ast.iter_child_nodes(here[-1])
        hide = {x.id for x in here if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store)} | {x.arg for x in here if isinstance(x, ast.arg)}
        al = {k: v for k, v in al.items() if k not in hide}
        for x in here:
            if isinstance(x, ast.Import):
                al.update({a.asname or a.name: a.name for a in x.names})
            elif isinstance(x, ast.ImportFrom) and x.module in has:
                bad.extend(f"{m}.py:{x.lineno} {x.module}.{a.name}" for a in x.names if a.name not in has[x.module])
        for x in here:
            if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) and al.get(x.value.id) in has:
                n += 1
                if x.attr not in has[al[x.value.id]]:
                    bad.append(f"{m}.py:{x.lineno} {al[x.value.id]}.{x.attr}")
            elif isinstance(x, fn):
                visit(m, x, al)
    for m, t in trees.items():
        visit(m, t, {})
    assert not bad, "沒有這個名字:" + "、".join(bad)
    return f"{n} 處都對得上"


def t_adb():
    """adb 的位置只能寫在 adb_path.py(BlueStacks 移除時才換得過去)。"""
    import adb_path
    bad = [f for f in os.listdir(HERE) if f.endswith(".py") and f not in ("adb_path.py", "selftest.py")
           and "BlueStacks_polar" in open(os.path.join(HERE, f), encoding="utf-8").read()]
    assert not bad, f"這些檔自己寫了 adb 的位置:{bad}"
    assert os.path.exists(adb_path.ADB), "找不到 adb"
    return os.path.basename(adb_path.ADB)


def t_json():
    names = re.findall(r"(?m)^!/(\S+\.json)\s*$", open(os.path.join(HERE, ".gitignore"), encoding="utf-8").read())
    for f in names:
        json.load(open(os.path.join(HERE, f), encoding="utf-8-sig"))
    return f"{len(names)} 個設定檔"


def t_pages():
    """圖鑑網站兩頁的豬清單一樣;新活動豬插得進去、插兩次不會重複。"""
    import event_new as E
    text = {p: open(p, encoding="utf-8").read() for p in E.pages()}
    pigs = {p: {x["no"]: x for x in json.loads(re.search(r"^const D=(\{.*\});$", t, re.M).group(1))["p"]} for p, t in text.items()}
    a = next(iter(pigs.values()))
    for p, x in pigs.items():
        diff = [n for n in a.keys() | x.keys() if a.get(n) != x.get(n)]
        assert not diff, f"{os.path.basename(p)} 和首頁不一樣的編號:{diff}"
    e = {"game": {"name": "測試豬", "rare": 5, "foods": ["雜糧", "玉米"], "graze": True, "hours": 12.5}, "color": "米色"}
    for t in text.values():
        t2 = E.apply(t, E.edits_for(t, 1999, e))
        assert t2.count('"no":1999}') == 1 and E.edits_for(t2, 1999, e) == []
    return f"{len(text)} 頁、{len(a)} 隻"


def t_lock():
    import gamelock as G
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x.lock")
        assert G.take(p, "甲(自動)") is None and G.owner(p) == "甲(自動)" and G.take(p, "乙(自動)") == "甲(自動)"
        assert not G.drop(p, "乙(自動)") and G.drop(p, "甲(自動)") and G.owner(p) is None
        open(p, "w", encoding="utf-8").write("AI巡場")
        t = time.time()
        assert G.take(p, "乙(自動)", wait=30, step=1) == "AI巡場" and time.time() - t < 1       # AI 在用:不等
        os.utime(p, (time.time() - G.STALE - 5,) * 2)                                            # 殘留檔:可以蓋
        got = []
        ts = [threading.Thread(target=lambda i=i: got.append(i) if G.take(p, f"{i}(自動)") is None else None) for i in range(20)]
        [x.start() for x in ts], [x.join() for x in ts]
        assert len(got) == 1, f"{len(got)} 個同時拿到"
        me = f"{got[0]}(自動)"
        threading.Timer(1.0, G.drop, (p, me)).start()
        assert G.take(p, "丙(自動)", wait=10, step=0.2) is None                                    # 別的自動程式用完就換我
    return "互斥、等待、殘留檔、只刪自己的"


def t_hourly():
    """自動巡場的收尾:平常、別支在用、畫面卡住自己恢復、恢復不了才叫 AI。"""
    import game_guard, gamelock as G, hourly as H, soft_retry
    woke, cases = [], 0
    keep = (H.HERE, H.subprocess, H.check_other, H.start, H.run_py, game_guard.ensure, soft_retry.PATH, os.getcwd())
    with tempfile.TemporaryDirectory() as d:
        try:
            os.makedirs(os.path.join(d, "logs"))
            H.HERE, soft_retry.PATH = d, os.path.join(d, "soft.json")
            H.subprocess = types.SimpleNamespace(run=lambda a, **k: woke.append(a[a.index("--why") + 1]), CREATE_NO_WINDOW=0)
            H.check_other = lambda m, b: None
            game_guard.ensure = lambda m: dict(msgs=[], done=None, fail=None)
            lock, hist = os.path.join(d, "busy.lock"), os.path.join(d, "farm_history.md")
            open(hist, "w", encoding="utf-8").write("- 2026-12-28 20:00 (自動)小屋 7;1pt\n")

            def res(mode, *need):
                body = "routine 失敗(代碼 2)" if mode == "STOP" else "小屋 7;100pt"
                return dict(mode=mode, time="x", shipped=[], fed=[], need_ai=list(need), wake=mode != "STOP" and bool(need),
                            log=time.strftime("%Y-%m-%d %H:%M ") + "(自動)" + body + (";需要AI:" + " / ".join(need) if need else ""))

            def case(name, runs, wakes=0, lines=1, mode=None, ensure=0, before=None, after=None):
                nonlocal cases
                q, out = list(runs), (sys.stdout, sys.stderr)
                woke.clear()
                if before:
                    before()
                H.T0, H.start, H.run_py = time.time(), (lambda m, auto=False: q.pop(0)), (lambda c, a, timeout=900: (ensure, ""))
                n = len(open(hist, encoding="utf-8").readlines())
                if after:
                    after()
                try:
                    H.main_auto(False)
                finally:
                    if sys.stdout is not out[0]:
                        sys.stdout.close()
                    sys.stdout, sys.stderr = out
                added = open(hist, encoding="utf-8").read().splitlines()[n:]
                note = json.loads(open(os.path.join(d, "logs", "patrol_runs.jsonl"), encoding="utf-8").read().splitlines()[-1])
                assert len(woke) == wakes and len(added) == lines and not q and (mode is None or note["mode"] == mode), (name, woke, added, note)
                cases += 1

            stop, left = "routine 失敗(代碼 2)", "看完廣場後回不到小屋(breed.py)"
            ai = lambda: open(lock, "w", encoding="utf-8").write("AI巡場")
            case("平常", [res("QUICK")])
            assert G.owner(lock) is None
            case("AI 巡場中 → 跳過,不動它的 lock", [], lines=0, mode="SKIP", before=ai)
            assert G.owner(lock) == "AI巡場"
            os.remove(lock)
            case("沒做完 → 恢復 → 重跑", [res("STOP", stop), res("QUICK")], lines=2, mode="QUICK")
            case("恢復不了 → 叫 AI", [res("STOP", stop)], wakes=1, ensure=2)
            case("沒事一輪,連續次數歸零", [res("QUICK")])

            def long_ago():
                H.T0 = time.time() - 26 * 60
            case("小屋那一步太久被中斷 → 不叫 AI、不重跑,下一輪再做", [res("STOP", "routine 失敗(代碼 逾時)")], mode="QUICK", after=long_ago)
            case("沒事一輪,連續次數歸零", [res("QUICK")])
            case("收尾時卡住 → 恢復,不叫 AI", [res("FULL", left)])
            case("還有別的原因 → 只報那個", [res("FULL", left, "新活動豬 #1")], wakes=1)
            assert woke == ["新活動豬 #1"]
            case("連續第 3 輪 → 叫 AI 查", [res("FULL", left)], wakes=1)
            case("不是畫面問題 → 照舊叫 AI", [res("FULL", "routine 失敗(代碼 1)")], wakes=1)
        finally:
            H.HERE, H.subprocess, H.check_other, H.start, H.run_py, game_guard.ensure, soft_retry.PATH = keep[:-1]
            os.chdir(keep[-1])
    return f"{cases} 種情況"


def t_notify():
    import ctypes, notify as N
    keep = (N.attempt, N.LOG, N.PEND, ctypes.windll)
    with tempfile.TemporaryDirectory() as d:
        try:
            N.LOG, N.PEND = os.path.join(d, "n.log"), os.path.join(d, "p.json")
            tries, box = [], []
            N.attempt = lambda t, h: (tries.append(1), (False, "測試"))[1]
            ctypes.windll = types.SimpleNamespace(user32=types.SimpleNamespace(MessageBoxTimeoutW=lambda *a: box.append(a[-1])))
            assert N.run("一般", "x") == 1 and len(tries) == N.TRIES and len(box) == 1 and len(json.load(open(N.PEND, encoding="utf-8"))) == 1
            os.remove(N.PEND)
            N.run("拍賣", "x", time.time() + 100)
            assert box[-1] <= 100000 and not os.path.exists(N.PEND)              # 有期限的:視窗到時間自己關,不補發
            tries.clear(), box.clear()
            N.run("過期", "x", time.time() - 1)
            assert len(tries) == 1 and not box
        finally:
            N.attempt, N.LOG, N.PEND, ctypes.windll = keep
    assert list(N.args_for("t", "h"))[-1] == "description"

    def stream(inp, back, err=False):
        return "\n".join(json.dumps(x) for x in (
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "1", "name": "mcp__x__create_event", "input": inp}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "1", "content": back, "is_error": err}]}},
            {"type": "result", "result": "好了"}))
    good = dict(startTime="t", overrideReminders=[1])
    assert N.made(stream(good, '{"status":"confirmed"}'))[0]
    assert not N.made(stream(dict(startTime="t"), '{"status":"confirmed"}'))[0]          # 提醒設定被吃掉
    assert not N.made(stream(good, "start_time must be", True))[0] and not N.made('{"type":"result","result":"NOTIFY=OK"}')[0]
    return "重試、過期、看真正的結果"


def t_guard():
    """模擬器沒開才開;開著、查不到就不動;開不起來要說。"""
    import game_guard as G
    keep = (G.vm, G.time, G.recent, G.note, G.root, G.conf, G._c)
    clock, sent, noted, rooted = [0.0], [], [], []
    try:
        G.time = types.SimpleNamespace(time=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))
        G.recent, G.note, G.root = (lambda w: 0), noted.append, rooted.append

        def fake(infos):
            it = iter(infos)
            last = [None]

            def vm(who, *cmd):
                if cmd[0] == "info":
                    last[0] = next(it, last[0])
                    return last[0]
                sent.append(cmd)
                return {}
            return vm
        on, off = {"is_process_started": True, "is_android_started": True}, {"is_process_started": False, "is_android_started": False}
        G.vm = fake([on])
        assert G.boot("blue") is None and not sent
        G.vm = fake([{}])
        assert G.boot("blue") is None and not sent
        G.vm = fake([off, off, {"is_process_started": True, "is_android_started": False}, on])
        assert G.boot("money")[0] is True and sent == [("control", "launch")] and not noted and rooted == [G.DEVICES["money"]]
        G.vm = fake([off])
        assert G.boot("money")[0] is False and noted == ["money"]
        G.recent = lambda w: G.MAX_PER_DAY
        n = len(sent)
        assert G.boot("blue")[0] is False and len(sent) == n
        G.recent = lambda w: 0                    # 使用者關掉自動重開(--off)→ 模擬器沒開也不動它
        G._c = lambda: types.SimpleNamespace(DEVICE=G.DEVICES["blue"], adb=lambda *a: types.SimpleNamespace(stdout=b""), screen=lambda: None)
        for auto, more in ((False, 0), (True, 1)):
            G.conf = lambda: {**G.DEFAULT, "auto": auto}
            G.ensure(False)
            assert len(sent) == n + more, (auto, sent)
    finally:
        G.vm, G.time, G.recent, G.note, G.root, G.conf, G._c = keep
    return "模擬器沒開才開"


def t_hunt():
    """狩獵:瞄哪個顏色、留不留(剩下的繩子平均還能抓到多少)、整場流程(假的畫面,跑真正的 hunt_auto.hunt)。"""
    import numpy as np
    import clean as C
    import hunt_daily as HD
    import hunt_plan as P
    import mumu_hunt as MH
    argv, sys.argv = sys.argv, ["hunt_auto.py", "blue", "日本", "普通", "--buy-normal"]      # 它開頭會讀參數
    try:
        import hunt_auto as H
    finally:
        sys.argv = argv
        os.environ["MUMU_DEV"] = "127.0.0.1:1"
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.json")
        HD.save_json(p, {"豬": 1})
        assert json.load(open(p, encoding="utf-8")) == {"豬": 1} and os.listdir(d) == ["a.json"]

    pig = lambda n, color, rare, value=0, **k: dict(pNo=n, name=f"豬{n}", color=color, rare=rare, picky="不挑食", exer=False, value=value, uniq=False, parent=None, life=10, **k)
    plan = lambda *c, **k: dict(candidates=list(c), last_keep=True, ticket_btn="NORMAL", colors=[], **k)
    near = lambda a, b: abs(a - b) < 1e-6
    keep, P.weight = P.weight, lambda n: 1.0
    try:
        # 肉色一半是新的(★2),白色都沒用
        a = plan(pig(1, "肉色", 2, 2), pig(2, "肉色", 3), pig(3, "白色", 1), pig(4, "白色", 1))
        o = P.Odds(a)
        assert near(o.best(("肉色",) * 5, 3)[2], 1 - (1 - .95 / 2) ** 3) and o.best(("白色",) * 5, 3)[0] == 0
        assert near(o.best(("白色", "肉色"), 1)[2], .95 / 2) and [c for c, _ in o.order(["白色", "肉色", "白色"], 2)] == ["肉色", "白色"]
        says = lambda pl, rare, rest, left, sex="♀", color="肉色": P.judge(pl, color, rare, "不挑食", False, sex, rest, left)[0]
        assert says(a, 2, ["肉色"], 2) and not says(a, 3, ["肉色"], 1) and says(a, 3, ["肉色"], 0)
        assert says(a, 3, ["白色"], 2)                                            # 場上剩的都沒用 → 不用再丟
        b = plan(*[pig(n, "肉色", 2, 2 * (n == 1)) for n in range(1, 6)], *[pig(n, "米色", 3, 2 * (n < 8)) for n in range(6, 9)])
        assert not says(b, 2, ["米色"] * 2, 2) and says(b, 2, ["肉色"], 1)          # 20% 的那組:還有 67% 的米色就放生,只剩肉色就留
        mom = plan(pig(1, "肉色", 2) | dict(parent=(.6, 0.)), pig(2, "肉色", 3))
        mom["color_order"] = ["肉色"]
        assert P.keep_lines(mom) == ["肉色:第一繩就留 ★2不挑食♀(配種用);最後一繩才留 ★2不挑食♂(0%)、★3不挑食(0%)"], P.keep_lines(mom)
        ev = dict(plan(*[pig(n, "白色", 3) | dict(net=1500 * n, prob=1) for n in (1, 2)]), event=True, color_order=["白色"])
        assert P.keep_lines(ev)[0].endswith("★3不挑食(2250pt)") and "平均淨利" in P.keep_rule(ev), P.keep_lines(ev)
        assert says(mom, 2, ["肉色"], 1, "♀") and not says(mom, 2, ["肉色"], 1, "♂")   # 能配出新圖鑑的只要 ♀
        assert P.apple_pick(mom, {"紅蘋果": 1, "青蘋果": 1})[0] == "紅蘋果" and P.apple_pick(mom, {"青蘋果": 1}) is None is P.apple_pick(a, {"紅蘋果": 9})
        both = plan(*[pig(n, "肉色", 2) | dict(parent=(.6, 0.)) for n in range(1, 5)], *[pig(n, "白色", 2, 2 * (n == 5)) for n in range(5, 9)])
        full = P.odds(both).typical(), P.odds(dict(both, sex="♀")).typical()
        assert full[1][1] > full[0][1] + .1 and full[1][2] < full[0][2] - .01 and P.apple_pick(both, {"紅蘋果": 9}) is None      # 價值高很多,但新圖鑑變少 → 不用

        # 瞄準:想要的顏色現在丟不到 → 等下一個時機;沒有下一個時機才丟第二順位
        A, t = H.ColorAim.__new__(H.ColorAim), 100.0
        A.MH, A.orig, A.colors, A.gain, tree = MH, (MH.choose, MH.LEVELS), ["肉色", "白色"], {"肉色": 1.0, "白色": .2}, types.SimpleNamespace(mask=None)
        st = lambda x, v=20.0: dict(b=t - .3, src="own", v=np.array([v, 0.]), cx=np.array([v, x - v * t]), cy=np.array([0., 250.]), resid=.1)
        try:
            who = lambda rem, *s: (lambda r: r and r[0])(A.choose(list(s), t, tree, rem))
            assert who(4.8, st(150), st(200)) == 0 and who(4.8, st(5), st(200)) is None and who(2.0, st(5), st(200)) == 1
            assert who(4.8, st(150, 160.), st(200)) == 0 and who(4.8, st(150, 200.), st(200)) is None and who(2.0, st(100, 200.), st(200)) == 0   # 走太快的最後才丟
            tree.mask = np.zeros((750, 900), bool)
            tree.mask[300:420, 380:500] = True                                     # 想要的在樹旁邊:有別種可丟就丟別種,差很多才硬丟
            A.gain["白色"] = .5
            assert who(2.0, st(150), st(250)) == 1
            A.gain["白色"] = .1
            assert who(2.0, st(150), st(250)) == 0
        finally:
            MH.LEVELS = A.orig[1]

        # 整場:pens 小屋 → 選券 → 道具 → 場地 → 成功畫面
        def game(pl, catches, tickets=1, known=1, apple="", field=("肉色",) * 5):
            """catches = 每一繩抓到的 (顏色, 星, 性別);None = 沒套到。→ (代碼, 紀錄那行, 做了哪些事, 存了什麼)"""
            g, did, saved, clk = dict(page="pen", rope=0, n=tickets), [], {}, [1e6]

            class Aim:
                vis, stream, colors, gain = types.SimpleNamespace(in_game=lambda i: i == "field"), True, list(field), {}
                refresh = close = __init__ = lambda self, *a: None

                def throw(self, img, t_img, ropes):
                    assert ropes == 3 - g["rope"], (ropes, g)
                    c = catches[g["rope"]]
                    g["rope"] += 1
                    g["page"] = "won" if c else "field" if g["rope"] < 3 else "map"
                    return dict(pig=0, color=c[0] if c else "肉色")

            def tap(x, y):
                did.append((g["page"], x))
                if g["page"] == "dialog":
                    g["page"] = "items"
                elif g["page"] == "items" and x == 1:
                    g["page"] = "field"
                elif g["page"] == "won":
                    g["page"] = "pen" if x == 2 or g["rope"] == 3 else "field"

            def dialog(b):
                did.append("選券")
                g["page"] = "dialog"
                return dict(NORMAL=g["n"]), "dialog"
            text = dict(pen="飼養頭數 6/7 放牧場", items="使用道具", won="狩獵成功 體重 筆記", map="小豬狩獵 NORMAL SPECIAL", dialog="一次會消費", field="")
            got = lambda: catches[g["rope"] - 1]
            fake = dict(screen=lambda: g["page"], ocr=lambda i, *a: text[i], text_of=lambda t: t, find_text=lambda *a: None, touch_lock=lambda: None, shot=lambda *a: "圖",
                        btn=lambda i, *n, **k: (1, 1) if i == "items" and "btn_start" in n else (2, 2) if i == "won" and "btn_yes" in n else (3, 3) if i == "won" and "btn_no" in n else None,
                        pen_count=lambda i: (6, 7), log=lambda x: None, pig_nos=lambda: {1}, newest_pig=lambda b: (did.append("讀品種:" + g["page"]), (9, 1, "豬1"))[1],
                        open_ticket_dialog=dialog, back_pen=lambda: g.update(page="pen"), buy_ticket=lambda k: (did.append("買券"), g.update(n=g["n"] + 1))[0] is None,
                        hunt_state=lambda: dict(tickets=dict(NORMAL=known), items={}), save_state=lambda **k: saved.update(k), ColorAim=Aim,
                        chances_left=lambda i: 3 - g["rope"], pig_color=lambda i: got()[0], read_items=lambda i: {"紅蘋果": 2},
                        use_item=lambda i, n: (did.append("用" + n), True)[1],
                        read_result=lambda i, b: dict(rare=got()[1], picky="不挑食", exer=False, sex=got()[2], chances_left=3 - g["rope"]),
                        time=types.SimpleNamespace(time=lambda: clk.__setitem__(0, clk[0] + .1) or clk[0], sleep=lambda s: None, strftime=time.strftime))
            real = {k: getattr(H, k) for k in fake} | dict(tap=C.tap, obs=H.OBS, collected=P.collected)
            try:
                for k, v in fake.items():
                    setattr(H, k, v)
                C.tap, H.OBS, P.collected, H.A.apple = tap, os.devnull, lambda a: (set(), ""), apple
                code, line, _ = H.hunt(pl)
            finally:
                C.tap, H.OBS, P.collected = (real.pop(k) for k in ("tap", "obs", "collected"))
                for k, v in real.items():
                    setattr(H, k, v)
            return code, line, did, saved
        code, line, did, saved = game(a, [("肉色", 3, "♂"), ("肉色", 2, "♀")])
        assert code == 0 and line == "日本普通券:留 #1 豬1★2(新圖鑑);放生 肉色★3不挑食;丟 2 繩;剩 NORMAL 0 張" and "讀品種:pen" in did, (line, did)
        assert saved["tickets"] == {"NORMAL": 0} and saved["kept"]["bType"] == 1
        _, line, did, _ = game(a, [None, ("肉色", 3, "♂"), ("肉色", 3, "♂")])
        assert "放生 肉色★3不挑食;丟 3 繩" in line and "留 #1" in line, line                      # 最後一繩一律留
        c = plan(*[pig(n, "肉色", 2, 2 * (n == 1)) for n in range(1, 4)], pig(4, "肉色", 4, 2), pig(6, "白色", 1))
        assert "放生" not in game(c, [("肉色", 2, "♀")], field=["肉色"] + ["白色"] * 4)[1]               # 肉色只有這一頭,放生就沒有了
        assert "放生" in game(c, [("肉色", 2, "♀")] * 3)[1]
        _, line, did, _ = game(a, [None, None, None], tickets=0, known=0)
        assert did[:2] == ["買券", "選券"] and did.count("選券") == 1 and "買 NORMAL 券 ×1(-500pt);沒抓到" in line, (did, line)
        _, line, did, _ = game(a, [None, None, None], tickets=0, known=1)
        assert did[:3] == ["選券", "買券", "選券"], did                                     # 記錄說有、其實沒有
        _, line, did, saved = game(mom, [("肉色", 2, "♀")], apple="紅蘋果")
        assert "用紅蘋果;留" in line and saved["items"]["紅蘋果"] == 1 and mom.pop("sex") == "♀", (line, saved)
        _, line, did, saved = game(mom, [("肉色", 2, "♂"), ("肉色", 2, "♀")], apple="紅蘋果")
        assert saved["apple_fail"] == 1 and mom["sex"] is None and "放生 肉色★2不挑食" in line, (line, saved)
    finally:
        P.weight = keep
        P._ODDS.clear()
    img = np.zeros((1600, 900, 3), np.uint8)
    img[460:520, 150:230] = (180, 100, 0)
    assert H.pig_sex(img) == "♂"
    img[460:520, 150:230] = (60, 40, 230)
    assert H.pig_sex(img) == "♀" and H.pig_sex(img * 0) is None
    return "瞄準、留不留、整場流程 8 種"


def t_auction():
    """拍賣提醒:使用者得標後,按掉結果視窗會跳到豬豬廣場,要自己走回拍賣頁(2026-12-28 漏看過)。"""
    import numpy as np
    import auction_weight as W
    import clean as C
    import hourly as H
    assert W.SLACK >= H.STAY_MIN + 20, "巡場變長,拍賣提醒要跟著多看幾分鐘(SLACK),不然會漏報或太晚報"

    def page(box=None, tpl=None):
        img = np.full((1600, 900, 3), 120, np.uint8)
        if tpl:
            t = C.imread(os.path.join(C.TPL, tpl))
            y, x = box[1] + (box[3] - box[1] - t.shape[0]) // 2, box[0] + (box[2] - box[0] - t.shape[1]) // 2
            img[y:y + t.shape[0], x:x + t.shape[1]] = t
        return img
    pages = dict(won=page(W.OK_BOX, "auction_ok.png"), search=page(W.SEARCH_BOX, "auction_search.png"))

    class Found(Exception):
        pass
    keep = (C.tap, C.goto_tab, C.imwrite, C.screen, W.time)
    try:
        for wins in (0, 1, 3):
            s = dict(page="pen", wins=wins, clock=0.0)

            def tap(x, y):
                p = s["page"]
                if p == "won":                      # 視窗擋著,只有 OK 點得到
                    if (x, y) == tuple(C.WON_OK):
                        s.update(page="plaza", wins=s["wins"] - 1)
                elif (x, y) == (110, 204):
                    s["page"] = "farm"
                elif p == "farm" and (x, y) == (450, 520):
                    s["page"] = "won" if s["wins"] else "search"
                elif p == "search" and (x, y) == (450, 1180):
                    raise Found
            C.tap, C.goto_tab, C.imwrite, C.screen = tap, lambda t: True, lambda *a: None, lambda: pages.get(s["page"], page())
            W.time = types.SimpleNamespace(time=lambda: s["clock"], sleep=lambda n: s.__setitem__("clock", s["clock"] + n), strftime=lambda f: f)
            try:
                W.scan("blue", 1)
                raise AssertionError("沒走到搜尋頁")
            except Found:
                pass
    finally:
        C.tap, C.goto_tab, C.imwrite, C.screen, W.time = keep
        os.environ["MUMU_DEV"] = "127.0.0.1:1"
    return "得標 0、1、3 隻都走得到搜尋頁"


def t_feed():
    """餵食迴圈(假的小屋和時鐘,跑真正的 routine._main):快餓的豬等不等、餓著在睡的先叫醒、等完回不到小屋。"""
    import contextlib, io
    import numpy as np
    import hourly as H
    import routine as RT
    C, R = RT.C, RT.R

    def run(pigs, *argv, home=True, wakeable=True, user=False, slow=120, heavy=()):
        """pigs:{no: (幾分鐘後餓, 在睡?)} → 餵了誰(照順序)、第幾分鐘結束、切頁幾次、代碼、輸出。user:等豬時使用者切到別頁。"""
        clk, iv = [1.8e9], 47
        last, asleep, fed, wakes = {n: clk[0] + (d - iv) * 60 for n, (d, _) in pigs.items()}, {n for n, (_, z) in pigs.items() if z}, [], []

        class Pen:
            def pigs(self):
                m = {n: (clk[0] - last[n]) / 60 for n in sorted(pigs)}
                return [dict(no=n, tex=n, addr=n, x=100 * n, y=900, bType=1, sex="♂", sick=False, status=0, linked=True, shippable=False, weight=0,
                             can_eat=m[n] >= iv, eat_in_min=max(0, round(iv - m[n])), minSinceEat=round(m[n], 1), asleep=n in asleep, foods=["雜糧"] * 3,
                             vaccinated=False, vac_uncertain=False, breed=dict(name=f"豬{n}", likes=["不挑食"], rare=1, fed_ok=3, need=1, interval_min=iv,
                                                                              grown_eta="12-29 09:00", price=1000, lifespan_h=10)) for n in m], True

        def feed(pen, q, food, group):
            clk[0] += slow
            last[q["no"]] = clk[0]
            fed.append(q["no"])
            return "ok"

        def wake():
            clk[0] += 8
            wakes.append(1)
            if wakeable:
                asleep.clear()
            return True

        def to_pen(*a):
            backs.append(1)
            return len(backs) <= 2 or home                                  # 開頭確認兩次小屋;之後照 home
        t0, buf = clk[0], io.StringIO()
        backs.clear()
        fake = types.SimpleNamespace(time=lambda: clk[0], sleep=lambda s: clk.__setitem__(0, clk[0] + s), strftime=time.strftime, localtime=time.localtime)
        patch = [(RT, "Pen", Pen), (RT, "to_pen", to_pen), (RT, "feed", feed), (RT, "wake_pen", wake), (RT, "time", fake), (RT, "DRY", False),
                 (RT, "load_state", dict), (RT, "IS_BLUE", False), (RT, "shot", lambda: np.zeros((1600, 900, 3), np.uint8)), (R, "owned", lambda: False),
                 (R, "ranch_pigs", list), (C, "subprocess", types.SimpleNamespace(run=lambda *a, **k: None)), (RT, "user_here", lambda img: user),
                 (RT, "weight_food", lambda q: "玉米" if q["no"] in heavy else None), (sys, "argv", ["routine.py", *argv])]
        keep = [(o, k, getattr(o, k)) for o, k, _ in patch]
        try:
            for o, k, v in patch:
                setattr(o, k, v)
            with contextlib.redirect_stdout(buf):
                code = RT._main()
        finally:
            for o, k, v in keep:
                setattr(o, k, v)
        return fed, (clk[0] - t0) / 60, len(wakes), code, buf.getvalue()

    backs = []                                                                                    # 回小屋幾次(會動到畫面)
    real = {1: (4, 0), 2: (6, 0), 3: (6, 0), 4: (8, 0), 5: (9, 0), 6: (11, 0), 7: (47, 0)}        # BLUE 2026-12-28 22:57 那輪的實況
    assert run(real)[:2] == ([], 0) and run({1: (2, 0)})[0] == [1]                                # 手動/AI 跑:只等 3 分鐘內的
    assert run({1: (-5, 0), 2: (-5, 0), 3: (-5, 0)}, heavy=[3])[0] == [3, 1, 2]                    # 要增重的先餵,免得先搶別頭的雜糧
    fed, end, _, code, out = run(real, "--stay", "14")
    assert fed == [1, 2, 3, 4, 5, 6] and end < 17 and code == 0 and "等快餓的豬" in out, (fed, end, out)
    fed, end, wakes, *_ = run({1: (-5, 1), 2: (10, 0)}, "--stay", "14")
    assert fed == [1, 2] and wakes == 1 and end < 13, (fed, end, wakes)                           # 餓著在睡的先叫醒,不是等 10 分鐘後
    fed, end, wakes, code, out = run({1: (-5, 1), 2: (10, 0)}, "--stay", "14", wakeable=False)
    assert fed == [2] and wakes == RT.WAKE_MAX and code == 0 and "還在睡" in out, (fed, wakes, out)
    assert run({1: (30, 0)}, "--stay", "14")[:2] == ([], 0)                                       # 沒有豬快餓:不等
    *_, code, out = run(real, "--stay", "14", home=False)
    assert code == 2 and "回不到小屋" in out, out                                                  # 等完畫面不對 → 交給 hourly 自己恢復
    fed, _, _, code, out = run({1: (5, 0), 2: (13, 0)}, "--stay", "14", user=True)
    assert fed == [] and code == 0 and len(backs) == 2 and "\n使用者在用遊戲" in out and "點數 讀不出" in out, (fed, backs, out)      # 等到一半使用者在用:不碰畫面
    fed, end, _, code, out = run({n: (9 + n / 2, 0) for n in range(1, 8)}, "--stay", "14", slow=330)
    assert code == 0 and len(fed) == 2 and 20 < end < H.ROUTINE_MAX and out.count("這輪餵太久了") == 1, (fed, end, out)       # 每頭都難餵:到第 20 分鐘就停,不會被中斷
    assert H.ROUTINE_MAX >= H.STAY_MIN + RT.FEED_TAIL / 60 + 6
    q = dict(no=9, shippable=True, can_eat=False, minSinceEat=43.5, breed=dict(interval_min=47, likes=["不挑食"], fed_ok=9, need=1), foods=["雜糧"] * 9, bType=1)
    assert RT.soon_hungry([q], 600) == 0 and RT.soon_hungry([q], 600, {9: "豬"}) == 215            # 留著餵滿 10 次的也等
    keep, got = (H.subprocess, H.T0), []
    try:
        H.subprocess = types.SimpleNamespace(run=lambda a, **k: got.append(a[2:]) or types.SimpleNamespace(returncode=0, stdout=b"", stderr=b""), TimeoutExpired=OSError)
        H.run_routine(H.cfg(False), 13.2), H.run_routine(H.cfg(False))
        H.T0, at = time.time() - 300, lambda s: time.strptime(s, "%H:%M")
        assert got == [["--stay", "13.2"], []] and H.stay_min(at("22:57")) == H.STAY_MIN - 5 and H.stay_min(at("07:57")) == 0, got
        H.T0 = time.time() - 3600
        assert H.stay_min(at("22:57")) == 0
    finally:
        H.subprocess, H.T0 = keep
    return "今晚那輪:以前餵 0 頭,現在 6 頭"


def t_scan():
    """掃遊戲記憶體的壓縮讀法:內容和一塊一塊讀的一樣;回傳不完整、沒有回應 → 自動改回舊讀法。"""
    import gzip
    import mumu_mem as mm
    base = 0x7400_0000_0000
    mem = b"".join(bytes([i % 251, i // 251]) * 2048 for i in range(460))
    regs = [(base + 4096 * 3 * i, base + 4096 * (3 * i + 1 + i % 2)) for i in range(150)]          # 超過 PACK 塊 → 分兩次指令
    want = [mem[s - base:e - base] for s, e in regs]
    keep = mm.sh, mm.FAST
    try:
        for name, spoil in (("正常", lambda d: d), ("傳到一半斷掉", lambda d: d[:len(d) // 2]), ("沒有回應", lambda d: b""), ("少一頁", None)):
            calls = []

            def sh(cmd, binary=False, timeout=60):
                if cmd.startswith("for r in"):
                    assert len(cmd) < 4000, "指令太長,adb 會沒有回應"
                    calls.append(1)
                    d = b"".join(mem[int(a) - base:int(a) - base + int(n)] for a, n in re.findall(r"(\d+):(\d+)", cmd.split(";")[0]))
                    return spoil(gzip.compress(d, 1)) if spoil else gzip.compress(d[4096:], 1)
                skip, n = (int(x) for x in re.search(r"skip=(\d+) count=(\d+)", cmd).groups())
                return mem[skip * 4096 - base:(skip + n) * 4096 - base]
            mm.sh, mm.FAST = sh, True
            assert list(mm.read_many(1, regs)) == want, name
            assert mm.FAST == (name == "正常") and len(calls) == (2 if name == "正常" else 1), (name, calls)
            assert list(mm.read_many(1, regs)) == want, name                                       # 退回之後照樣讀得到
    finally:
        mm.sh, mm.FAST = keep
    import datetime                                                                                 # 退回慢讀法 → 說一聲、記下來、健康檢查警告
    import health, hourly as H, routine as RT
    keep = (RT._main, RT.DRY, mm.FAST, H.HERE, health.RUNS)
    try:
        with tempfile.TemporaryDirectory() as d:
            for bad in (False, True):
                RT._main, RT.DRY, buf = lambda: setattr(mm, "FAST", not bad) or 0, True, io.StringIO()
                with contextlib.redirect_stdout(buf):
                    assert RT.main() == 0
                assert ("掃記憶體退回慢的讀法" in buf.getvalue()) == bad, buf.getvalue()
            assert 'slow = "掃記憶體退回慢的讀法" in out' in open(os.path.join(HERE, "hourly.py"), encoding="utf-8").read()
            health.RUNS, now = os.path.join(d, "runs.jsonl"), datetime.datetime.now()
            for n in (health.SLOW_SCANS - 1, health.SLOW_SCANS):
                with open(health.RUNS, "w", encoding="utf-8") as f:
                    for i in range(6):
                        f.write(json.dumps(dict(t=f"{now - datetime.timedelta(minutes=45 * (6 - i)):%Y-%m-%d %H:%M}", acc="money", min=9, mode="QUICK", need=0, **({"slow": True} if i < n else {}))) + "\n")
                assert any("慢的讀法" in x for x in health.patrols(now)[1]) == (n >= health.SLOW_SCANS), health.patrols(now)
    finally:
        RT._main, RT.DRY, mm.FAST, H.HERE, health.RUNS = keep
    return "正常、斷掉、沒回應、少一頁;一直退回會警告"


def t_meal():
    """餵一頭(假的遊戲和時鐘,跑真正的 routine.feed):掃描快或慢,飼料晚落地、豬走很久才吃、被搶吃,都只買一次。"""
    import contextlib, io, struct
    import bubble_log, routine as RT, soft_retry
    C, FOOD = RT.C, 1000

    def run(scan, drop, eat, eater=7):
        """掃一次 scan 秒;買完 drop 秒後飼料才出現、再往下掉 0.8 秒;拖到豬旁邊 eat 秒後被 eater 吃掉(None = 沒人吃)。"""
        clk, g, buf = [1.8e9], dict(buy=None, spot=None, moved=None, buys=0, drags=[]), io.StringIO()
        eaten = lambda: eat is not None and g["moved"] is not None and clk[0] >= g["moved"] + eat

        def scanned(v):
            clk[0] += scan
            return v() if callable(v) else v

        def pos(a):
            clk[0] += 0.03
            if a != FOOD:
                return {7: (600, 1000), 8: (200, 750)}[a]
            fall = max(0, g["buy"] + drop + 0.8 - clk[0])
            return g["spot"] or (450, round(809 - 300 * fall))

        def adb(*a):
            if a[2] == "tap" and a[3:] == ("50", "60"):
                g["buy"], g["buys"] = clk[0], g["buys"] + 1
            elif a[2] == "swipe":
                x, y, x2, y2 = map(int, a[3:7])
                fx, fy = pos(FOOD)
                g["drags"].append((x, y))
                clk[0] += 0.6
                if abs(x - fx) < 45 and abs(y - fy) < 25:                                          # 抓得到才會動
                    g["spot"], g["moved"] = (x2, y2), g["moved"] or clk[0]
        pen = types.SimpleNamespace(p=1, pos=pos, asleep=lambda a: False, addr_of=lambda *a: scanned(7), sprite_addrs=lambda: scanned([(7, ""), (8, "")]),
                                    meals_all=lambda: scanned(lambda: {n: 3 + (n == eater and eaten()) for n in (7, 8)}))
        ground = lambda pen, a=None: scanned(lambda: {FOOD: pos(FOOD)} if g["buy"] and clk[0] >= g["buy"] + drop and not eaten() else {})
        fake = types.SimpleNamespace(time=lambda: clk[0], sleep=lambda s: clk.__setitem__(0, clk[0] + s), strftime=time.strftime, localtime=time.localtime)
        patch = [(RT, "time", fake), (RT, "DRY", False), (RT, "foods_on_ground", ground), (RT, "shot", lambda: None), (RT, "yes_btn", lambda img: (50, 60)),
                 (RT, "read", lambda p, a, n: struct.pack("<Q", 0x5000)[:n]), (C, "adb", adb), (C, "set_view", lambda left, layer=None: 0), (C, "screen", lambda: None),
                 (bubble_log, "done", lambda: True), (soft_retry, "bump", lambda *a, **k: 1), (RT, "wake_pen", lambda: scanned(False))]
        keep = [(o, k, getattr(o, k)) for o, k, _ in patch]
        try:
            for o, k, v in patch:
                setattr(o, k, v)
            with contextlib.redirect_stdout(buf):
                r = RT.feed(pen, dict(no=7, tex=701, x=600, y=1000, addr=7, linked=True, breed=dict(name="豬")), "雜糧", [7])
        finally:
            for o, k, v in keep:
                setattr(o, k, v)
        return r, g, clk[0] - 1.8e9, buf.getvalue()

    took = {}
    for scan in (0.9, 4.0):                                                                       # 新、舊讀法
        for drop, eat, eater, want in ((1, 3, 7, "ok"), (6, 20, 7, "ok"), (2, 5, 8, "stolen")):
            r, g, sec, out = run(scan, drop, eat, eater)
            assert r == want and g["buys"] == 1 and len(g["drags"]) == 1 and abs(g["drags"][0][1] - 809) < 20, (scan, drop, eat, r, g, out)
            took.setdefault(scan, sec)
        r, g, sec, out = run(scan, 2, None)
        assert r == "none" and g["buys"] == 1 and "不要再買" in out and sec < 400, (scan, r, g, sec, out)
    return f"最順的一頭 {took[4.0]:.0f} 秒 → {took[0.9]:.0f} 秒"


def t_user():
    """等豬時使用者切到別頁在用:認得出來(廣告、當掉、公告不算),後面進貨、配種都不碰畫面。"""
    import contextlib, io
    import breed, event_board, game_guard, hourly as H, routine as RT
    C, seen = RT.C, []
    keep = [(o, k, getattr(o, k)) for o, k in ((C, "pen_tab"), (C, "popup"), (breed, "born"), (game_guard, "in_front"), (game_guard, "on_title"), (game_guard, "ensure"),
                                               (H, "HERE"), (H, "run_py"), (H, "run_routine"), (event_board, "due"))]
    cwd, env = os.getcwd(), os.environ.get("MUMU_DEV")
    try:
        for want, tab, pop, born, front, title in ((True, 0, None, 0, 1, 0), (True, 1, ("panel",), 0, 1, 0), (True, 0, ("no",), 0, 1, 0),
                                                   (False, 1, None, 0, 1, 0), (False, 1, ("ok",), 0, 1, 0), (False, 0, ("x",), 0, 1, 0), (False, 0, ("update",), 0, 1, 0),
                                                   (False, 0, None, 1, 1, 0), (False, 0, None, 0, 0, 0), (False, 0, None, 0, 1, 1)):
            C.pen_tab, C.popup, breed.born = lambda i: bool(tab), lambda i: pop, lambda c, i: bool(born)
            game_guard.in_front, game_guard.on_title = lambda: bool(front), lambda i: bool(title)
            assert RT.user_here("圖") is want, (tab, pop, born, front, title)
        assert RT.user_here(None) is False
        base = "小屋 5 頭(1 頭可出貨)\n餵 豬1 no1 雜糧\n%s現況:\n  no1 ♂ 豬1★1 p1 疫苗✗ (1,2) 不挑食 餵1/1 9分後可餵 預計12-29 01:00\n點數 %s\n結果:全部完成,沒有需要AI的事。\n"
        with tempfile.TemporaryDirectory() as d:
            try:
                H.HERE, game_guard.ensure, event_board.due = d, (lambda m: dict(msgs=[], done=None, fail=None)), lambda s: True
                H.run_py = lambda c, a, timeout=900: seen.append(a[0]) or (0, "")
                for money in (True, False):
                    st = os.path.join(d, H.cfg(money)["state"])
                    for user in (True, False):
                        json.dump({"pt": 9000, "equipment": {"小屋上限": 7, "木屑地板到期": "2099-01-01 00:00"}}, open(st, "w", encoding="utf-8"))
                        seen.clear()
                        H.run_routine = lambda c, stay=0: (0, base % (("使用者在用遊戲(…)\n", "讀不出(使用者在用)") if user else ("", "9000")), "")
                        with contextlib.redirect_stdout(io.StringIO()):
                            r = H.start(money, auto=True)
                        after = json.load(open(st, encoding="utf-8"))
                        assert r["user"] is user and not r["need_ai"] and ("提早收手" in r["log"]) is user and r["fed"] == ["豬1 no1 雜糧"], (money, user, r)
                        assert (not seen and after["pt"] == 9000 and after.get("pt_unsure")) if user else "pen_count.py" in seen and "buy.py" in seen, (money, user, seen, after)
            finally:
                os.chdir(cwd)                  # 暫存資料夾要先離開才刪得掉
    finally:
        for o, k, v in keep:
            setattr(o, k, v)
        os.environ.pop("MUMU_DEV", None) if env is None else os.environ.__setitem__("MUMU_DEV", env)
    return "認得出來、不碰畫面"


def t_buy():
    """進貨(賺錢號的規則):點數、頭數、順便餵的都要算到;買不起、小屋滿就不買。"""
    import hourly as H
    pig = lambda no, eat: f"  no{no} ♂ 豬{no}★1 p{no} 疫苗✗ (1,2) 不挑食 餵1/1 {eat}分後可餵 預計12-29 01:00\n"
    calls, keep = [], (H.run_py, H.record, H.strategy.get)

    def run_py(c, args, timeout=900):
        calls.append(args[0])
        n = int(args[args.index("--n") + 1]) if "--n" in args else 0
        return 0, "".join(f"進貨 A級 第 {i + 1} 頭 OK(小屋 7 頭)\n" for i in range(n)) + "餵 豬8 no8 雜糧\n現況:\n" + pig(1, 9) + "".join(
            pig(8 + i, 40) for i in range(n)) + f"點數 {9000 - 1000 * n}\n" if args[0] == "buy.py" else ""

    def go(pen_n, pt=9000):
        calls.clear()
        did, need, fed = [], [], ["豬1 no1 雜糧"]
        st = {"equipment": {"小屋上限": 7, "木屑地板到期": "2099-01-01 00:00", "放牧場": True}}
        got = H.auto_steps(True, H.cfg(True), "現況:\n" + pig(1, 9) + f"點數 {pt}\n", st, pen_n, did, need, fed=fed)
        return got, did, need, len(fed), calls.count("buy.py")
    try:
        H.run_py, H.record = run_py, lambda *a, **k: None
        H.strategy.get = lambda a: dict(buy_grade="A", reserve_pt=0)
        assert go(4) == ((6000, 7), ["進貨 A級 ×3(-3000pt)"], [], 2, 1), go(4)            # 2026-12-28 以前歷史寫「小屋 4」、漏記餵食
        assert go(7) == ((9000, 7), [], [], 1, 0), go(7)
        assert go(6, 50) == ((50, 6), [], [], 1, 0), go(6, 50)
    finally:
        H.run_py, H.record, H.strategy.get = keep
    return "買 3 頭 → 頭數 7、點數、餵食都對"


def t_first():
    """新豬當輪就吃第一餐(2026-12-29):狩獵抓的、配種生的補餵一次;用點數買的 buy.py 會餵,不重複;使用者來了就不再碰畫面。"""
    import hourly as H
    import hunt_daily
    import stock_plan
    calls, here = [], [False]
    keep = {(o, k): getattr(o, k) for o, k in (
        (H, "run_py"), (H, "record"), (H, "run_hunt"), (H, "test_pick"), (H, "hunt_plan_lines"), (H, "stock_order_lines"), (H.strategy, "get"),
        (stock_plan, "rank"), (hunt_daily, "event_option"), (hunt_daily, "backfill"), (hunt_daily, "kept_since"))}

    def run_py(c, args, timeout=900):
        calls.append(args[0])
        n = int(args[args.index("--n") + 1]) if "--n" in args else 0
        if "--ensure-pen" in args:
            return 0, ""
        if args[0] == "routine.py":
            assert "--no-ship" in args, args
            if here[0] == "卡住":
                raise H.subprocess.TimeoutExpired("routine.py", timeout)
            return 0, "餵 新豬 no9 玉米(-300pt)\n" + ("使用者在用遊戲(…),這輪收手\n" if here[0] else "現況:\n點數 8700\n")
        return 0, "".join(f"進貨 A級 第 {i + 1} 頭 OK(小屋 7 頭)\n" for i in range(n)) + "餵 豬8 no8 雜糧\n現況:\n點數 8000\n" if args[0] == "buy.py" else ""

    def go(money, pen_n, fresh, wood="2099-01-01 00:00"):
        calls.clear()
        did, need, fed = [], [], []
        st = {"equipment": {"小屋上限": 7, "木屑地板到期": wood, "放牧場": True, "廣場上限": 6}}
        with contextlib.redirect_stdout(io.StringIO()):
            got = H.auto_steps(money, H.cfg(money), "現況:\n點數 9000\n", st, pen_n, did, need, auto=True, fed=fed, fresh=fresh)
        assert not need, need
        return got, fed, [x for x in calls if x != "equip.py"], st.get("user_here", False), calls.count("equip.py")
    try:
        H.run_py, H.record, H.strategy.get = run_py, lambda *a, **k: None, lambda a: dict(buy_grade="A", reserve_pt=0)
        H.test_pick = lambda *a: None
        H.hunt_plan_lines = H.stock_order_lines = lambda x: []
        hunt_daily.event_option, hunt_daily.backfill, hunt_daily.kept_since = lambda *a: None, lambda a: [], lambda *a: set()
        stock_plan.rank = lambda acc, pt, hunted, own: ([dict(kind="hunt", btn="SPECIAL", rc="0")], None)
        H.run_hunt = lambda c, opt, did, need: (True, 0, True)
        new = ["新豬 no9 玉米(-300pt)"]
        assert go(True, 7, 1) == ((8700, 7), new, ["routine.py"], False, 1), go(True, 7, 1)                    # 配種生的自己進小屋
        assert go(True, 7, 0) == ((9000, 7), [], [], False, 1), go(True, 7, 0)                                # 沒有新豬 → 不多跑
        assert go(True, 6, 1) == ((8000, 7), ["豬8 no8 雜糧"], ["buy.py"], False, 1), go(True, 6, 1)             # 有買 → buy.py 一起餵了
        assert go(False, 5, 0) == ((8700, 7), new, ["routine.py"], False, 1), go(False, 5, 0)                  # 狩獵 2 頭 → 最後餵一次
        here[0] = True
        assert go(True, 7, 1, wood=None) == ((9000, 7), new, ["routine.py"], True, 1), go(True, 7, 1, wood=None)     # 使用者來了 → 地板到期也先不買
        here[0] = "卡住"
        assert go(True, 7, 1) == ((9000, 7), [], ["routine.py"] * 2, False, 1), go(True, 7, 1)      # 逾時 → 回到小屋、不叫醒 AI
    finally:
        for (o, k), v in keep.items():
            setattr(o, k, v)
    return "狩獵抓的、配種生的都當輪餵;買的不重複餵"


def t_pics():
    """圖鑑網站的豬圖:和網站不同的才列;確認後不再列,中途又重裁的下次再列;v3 的兩份名單跟著改。"""
    import contextlib, io, shutil, tempfile
    import event_new as E
    keep = {k: getattr(E, k) for k in ("IMG", "PICS", "STATE", "SITE_HTML", "SITE_V3")}
    read = lambda p: open(p, encoding="utf-8", newline="").read()

    def write(p, t):
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(t)

    def page():
        with contextlib.redirect_stdout(io.StringIO()) as out:
            E.cmd_page()
        got = {k: json.loads(v) for k, v in re.findall(r"^(\w+)=(.*)$", out.getvalue(), re.M)}
        assert got["PAGE_NOS"] == got["PAGE_EDITS"] == [], got
        return [x["as"] for x in got["PAGE_FILES"]], [(x["old_text"], x["new_text"]) for x in got["V3_EDITS"]]
    with tempfile.TemporaryDirectory() as d:
        try:
            for k, f in dict(IMG="img", PICS="pics.json", STATE="st.json", SITE_HTML="index.html", SITE_V3="v3.html").items():
                setattr(E, k, os.path.join(d, f))
            os.mkdir(E.IMG)
            shutil.copy(keep["SITE_HTML"], E.SITE_HTML)
            v3 = re.sub(r"const piglets=\{[^}]*\}", "const piglets={30:708,77:712,632:720}", read(keep["SITE_V3"]))
            v3 = re.sub(r"const pictures=new Set\(\[[\d, ]+\]", "const pictures=new Set([1, 30]", v3)
            write(E.SITE_V3, v3)
            for n in (30, 77, 9999):                          # 9999 不在網站清單上
                write(os.path.join(E.IMG, f"{n}.png"), f"圖 {n}")
            files, eds = page()
            assert files == ["img/30.png", "img/77.png"], files
            want = E.apply(v3, eds)
            assert "const piglets={632:720}" in want and "const pictures=new Set([77, 1, 30]" in want, eds
            write(os.path.join(E.IMG, "30.png"), "傳到一半又重裁")
            with contextlib.redirect_stdout(io.StringIO()):
                E.cmd_paged([])
            assert read(E.SITE_V3) == want
            assert page() == (["img/30.png"], []), page()
            write(E.STATE, json.dumps({"1999": {"game": {"name": "測試豬"}, "color": "米色"}}))      # 新豬還沒有圖 → 先不登,其他照常
            assert page() == (["img/30.png"], []), page()
        finally:
            for k, v in keep.items():
                setattr(E, k, v)
    return "只列不同的、確認後不再列"


def t_hunger():
    """幾分鐘會餓:和遊戲程式的算法一樣(2026-12-29 以前以為 58 分的豬 43.5 分就餓,飼料早放 3.5 分鐘、每輪都塞車)。"""
    import event_pigs
    import feed10
    import mumu_pig_state as M

    def game(hours, rate):
        """照 libcocos2dcpp.so 的飽足度函式:吃完第幾分鐘開始 < 0.7(遊戲看的是「整數分鐘」)。"""
        for m in range(1, 1000):
            if hours == 0 and (m >= 60 or int(m * rate) >= 58) or hours and m * 60 >= hours * 3600 * (2 - rate):
                return m
    for h, base in ((0, 58), (1, 60), (2, 120)):
        assert [M.hunger_min(base), M.hunger_min(base, False)] == [game(h, 1.25), game(h, 1)], (base, M.hunger_min(base))
    bd = M.breeds()
    assert {b["interval_min"] for no, b in bd.items() if no not in M.SHORT} <= {58, 60, 120, 180} and bd[632]["interval_min"] == 30     # 新的間距要先想清楚怎麼算
    assert event_pigs.unknown(9999)["interval_min"] == 58
    assert [feed10.cadence(dict(interval_min=M.hunger_min(x))) for x in (58, 60, 120, 180)] == [48, 48, 96, 144]
    return f"58 分的豬木屑地板 {M.hunger_min(58)} 分餓"


def t_breeds():
    """程式和圖鑑網站的品種資料要一樣(2026-12-29:24 種 ★5~6 活動豬的餵食間距程式用猜的,會只餵到一半的次數;#1016 的放牧也不同)。"""
    import mumu_pig_state as M
    html = open(os.path.join(HERE, "圖鑑網站", "index.html"), encoding="utf-8").read()
    gap = json.loads(re.search(r"const XT=(\{.*?\});", html, re.S).group(1))
    site = {p["no"]: p for p in map(json.loads, re.findall(r'\{"n":"[^"]*","s":\d+,[^{}]*?"no":\d+\}', html))}
    odd, n = [], 0
    for no, b in M.breeds().items():
        p = site.get(no)
        if not p:
            continue
        n += 1
        mine = dict(食物=set(b["foods"]) - {"不挑食"}, 時數=float(b["lifespan"]), 星=b["rare"], 放牧=bool(b["isExer"]), 間距=b["interval_min"])
        page = dict(食物=set(p["f"].split("+")) - {"不挑"}, 時數=float(p["t"]), 星=p["s"], 放牧=bool(p["g"]),
                    間距=(round(gap[str(no)][0] * 60) or 58) if str(no) in gap else mine["間距"])
        odd += [f"#{no} {b['name']} {k}:程式 {mine[k]}、網站 {page[k]}" for k in mine if mine[k] != page[k]]
    assert n > 250 and not odd, (n, odd[:5])
    return f"{n} 隻的食物、時數、星、放牧、間距都一樣"


def t_times():
    """巡場時刻表:patrol_times.py 和 Windows 排程的定義一樣;避開日報、週任務;拍賣檢查大多不用等。"""
    import auction_weight as W
    import hourly as H
    import mumu_pig_state as M
    import patrol_times as P
    assert 1440 % P.ROUND == 0 and 0 < P.ROUND - M.hunger_min(58) <= 3, "一天要剛好整數輪;一輪要比 47 分長一點點"
    ps, want = open(os.path.join(HERE, "windows_tasks.ps1"), encoding="utf-8-sig").read(), []
    for acc, name in (("blue", "BLUE"), ("money", "賺錢號")):
        m = re.search(rf"name = '養豬場 {name} 自動巡場'.*?Every '[\d-]+T(\d\d):(\d\d):00' (\d+)\)", ps)
        assert m and int(m[3]) == P.ROUND and (int(m[1]) * 60 + int(m[2])) % P.ROUND == P.FIRST[acc], f"{name} 的時刻和 patrol_times.py 不一樣:{m and m.group(0)[-40:]}"
        day = [P.FIRST[acc] + k * P.ROUND for k in range(1440 // P.ROUND)]
        assert not [d for d in day if 8 * 60 + 5 <= d <= 8 * 60 + 35 or 20 * 60 + 50 <= d <= 21 * 60 + 15], f"{name} 撞到日報或週任務:{day}"
        want.append(day)
    at = lambda h, m, s=0: time.struct_time((2026, 12, 29, h, m, s, 1, 363, 0))
    assert P.to_next("blue", at(0, 45)) == 41 and P.to_next("money", at(0, 45)) == 1 and P.to_next("blue", at(23, 50)) == 0 and P.to_next("blue", at(23, 51)) == 47
    assert [P.clear("money", 3, at(0, *x)) for x in ((42, 59), (43, 1), (46, 0), (46, 20), (46, 31))] == [True, False, False, False, True]
    free = [all(P.to_next(a, at(h, 45)) >= W.MARGIN and P.ROUND - P.to_next(a, at(h, 45)) > 10 for a in P.FIRST) for h in range(24)]
    assert sum(free) >= 18, free
    assert W.SLACK >= H.STAY_MIN + 20
    return f"{P.ROUND} 分一輪、一天 {1440 // P.ROUND} 輪;24 次拍賣檢查有 {sum(free)} 次兩台都閒著"


def t_breed():
    """配種:借哪種公豬、手上有的不重複配、親代值多少、小豬要公要母、沒人配的什麼時候接手(2026-12-29)。"""
    import breed
    import breed_routes as B
    import codex_breed as CB
    import codex_watch as W
    import hourly as H
    import pill
    miss = {7, 13, 44, 77, 80, 131, 141, 163, 164, 207}
    got = set(range(1, 300)) - miss
    go = lambda b, pend=(), g=got: (lambda p: p and (p["mate"], p["res"], p["steps"], p["goal"]))(B.plan(b, g, pend))
    assert go(1)[1:] == ([44], 1, [44]) and go(2) is None                                   # 肉色 ♀ × 野豬
    assert go(6)[1:] == ([802], 2, [131]) == go(15)[1:] and go(802)[1:] == ([131], 1, [131])        # 中間種是圖鑑外的也要走
    assert go(12)[1:] == ([80], 1, [80]) and go(12, {80})[1:] == ([800], 2, [13]) and go(12, {80, 800}) is None
    assert CB.plan(1, got) and CB.plan(1, got | {44}) is None
    assert B.covered([(800, "♀"), (800, "♂")], [], got) == {800, 13} and B.covered([(12, "♀"), (64, "♀"), (20, "♂")], [[164]], got) == {80, 141, 164}
    w = B.parent_worth(got)
    assert w[51] == w[161] == (0.6, 0.0) and 0 < w[6][0] < w[8][0] and 12 not in B.parent_worth(got, [(12, "♀"), (12, "♀")], [[13]])
    assert w[64][0] > 0 == w[64][1] and B.parent_worth(got, [(64, "♀")])[20] == (0.0, 0.6)                # 中國雜種豬:先找 ♀,有了才要另一種的 ♂

    at = lambda h: time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() - h * 3600))
    row = lambda b, sex, h=1, **k: dict(bType=str(b), sex=sex, place="2", isAlive="1", placeIn=at(h), **k)
    rows = {1: row(12, "1"), 2: row(12, "1", 49), 3: row(143, "0", 60), 4: row(30, "1"), 5: row(51, "1", 3), 6: row(207, "0", rentaldate="x")}
    names, ab = B.recipes()[1], {}
    new = lambda pend=(): sorted(p["no"] for p in (lambda b: (CB.takeover(rows, dict(pigs=[]), b, set(rows), got, names, ab, True, pend), b)[1])(dict(pigs=[], log=[], mode="on"))["pigs"])
    assert new() == [2, 4, 6] and new({80, 800, 207}) == [1, 2, 4, 5, 6], (new(), new({80, 800, 207}))         # 借得到的等 48 小時;目標都在養了就不用等
    assert CB.carrying([], rows, got) == set() and 207 in CB.carrying([], {7: row(207, "0")}, got)      # 借來的公豬不算在養
    assert CB.own_boar(143, rows, got)[1] == 163 and CB.own_boar(143, rows, got | {163})[1] is None

    q = lambda b, sex: dict(no=1, bType=b, sex=sex, breed={})
    st = lambda *pigs: dict(pigs=list(pigs), mode="on", done=[])
    pig = lambda b, sex, **k: dict(no=9, bType=b, sex=sex, name="x", **k)
    mom, mix = pig(18, "♀", paired="a"), pig(2, "♀", paired="a")
    assert pill.mix_gender(st(mix), mix, got=got) == "f"                                      # 兩頭雜種互配 → 要精英 ♀
    done = got | {163, 44}
    assert pill.mix_gender(st(mom, pig(2, "♀")), mom, got=done) == "m" and pill.mix_gender(st(mom, pig(2, "♂")), mom, got=done) == "f"
    assert pill.mix_gender(st(mom), mom, [[5, "♀", "雜種豬", 3, "可出貨"]], done) == "m"           # 小屋裡在養的也算
    assert breed.active(st(), got) and not breed.active(st(), got | {163, 164, 44}) and not breed.active(st(), set())
    keep = B.collected, W.herd, W.sows, CB.load
    try:
        B.collected, W.herd, W.sows, CB.load = lambda: got, lambda: [(1, "♀")], list, lambda: dict(mode="on")
        assert "野豬" in CB.direct(1, "♀") and CB.direct(1, "♂") is None is CB.direct(2, "♀")
        pen = [[1, "♂", "精英豬", 143, "01-01 01:00"], [2, "♂", "佛豬", 43, "01-01 02:00"], [3, "♀", "雜種豬(肉色)", 1, "01-01 01:00"], [4, "♀", "雜種豬(白色)", 5, "01-01 03:00"]]
        assert "no2 " in breed.pen_mate(pig(116, "♀"), pen) and "no4 " in breed.pen_mate(pig(2, "♂"), pen)      # 要去配新圖鑑的不寫成對象
        W.herd = lambda: [(1, "♀"), (1, "♀")]
        assert CB.direct(1, "♀") is None                                                     # 已經有一頭肉色 ♀ 在等
    finally:
        B.collected, W.herd, W.sows, CB.load = keep
    out = "  no341 ♀ 婚禮豬★4 p164 疫苗✗ (1,2) 不挑食 餵14/6 38分後可餵 預計12-29 06:09\n  no345 ♂ 大 黑豬★5 p50 疫苗✓ (1,2) 只吃玉米 餵9/6 【可出貨】\n"
    assert H.pen_now(out) == [[341, "♀", "婚禮豬", 164, "12-29 06:09"], [345, "♂", "大 黑豬", 50, "可出貨"]], H.pen_now(out)
    return "路線、接手、公母、手上有的不重複"


TESTS = dict(compile=t_compile, names=t_names, adb=t_adb, json=t_json, pages=t_pages, lock=t_lock, hourly=t_hourly, notify=t_notify, guard=t_guard, hunt=t_hunt, auction=t_auction, scan=t_scan, feed=t_feed, meal=t_meal, user=t_user, buy=t_buy, first=t_first, pics=t_pics, hunger=t_hunger, breeds=t_breeds, times=t_times, breed=t_breed)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    bad = 0
    for name in sys.argv[1:] or TESTS:
        t = time.time()
        try:
            r = quiet(TESTS[name])
            print(f"OK   {name}:{r}({time.time() - t:.1f} 秒)")
        except BaseException as e:              # noqa: BLE001  一項壞了繼續看別項
            bad += 1
            print(f"失敗 {name}:{type(e).__name__} {str(e)[:400]}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
